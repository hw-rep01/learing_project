"""Notification service – in-app creation, broadcast and delivery hooks."""
import logging
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import NotificationType, UserRole
from app.models.study import Notification
from app.models.user import User

logger = logging.getLogger(__name__)


def create_notification(
    db: Session,
    user_id: int,
    title: str,
    body: str = "",
    link: str = "",
    ntype: NotificationType = NotificationType.SYSTEM,
) -> Optional[Notification]:
    """Create one in-app notification if notifications are enabled."""
    settings = get_settings()
    if not settings.NOTIFICATIONS_ENABLED:
        return None
    if ntype.value not in settings.NOTIFICATION_TYPES:
        logger.info("Notification type '%s' disabled by config", ntype.value)
        return None
    notif = Notification(user_id=user_id, title=title, body=body, link=link, type=ntype.value)
    db.add(notif)
    db.flush()
    _maybe_send_email(notif)
    return notif


def notify_course_students(
    db: Session, course_id: int, title: str, body: str = "", link: str = "",
    ntype: NotificationType = NotificationType.NEW_LECTURE,
    exclude_user_id: Optional[int] = None,
) -> int:
    """Broadcast a notification to all students; returns count created."""
    from app.models.content import Course  # local import avoids cycles

    course = db.get(Course, course_id)
    course_label = f"{course.code}: " if course else ""
    students = db.scalars(
        select(User).where(User.role == UserRole.STUDENT, User.is_active.is_(True))
    ).all()
    count = 0
    for student in students:
        if exclude_user_id and student.id == exclude_user_id:
            continue
        if create_notification(db, student.id, f"{course_label}{title}", body, link, ntype):
            count += 1
    db.commit()
    return count


def mark_read(db: Session, user_id: int, notification_id: int) -> bool:
    """Mark a single notification as read (ownership enforced)."""
    result = db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user_id)
        .values(is_read=True)
    )
    db.commit()
    return result.rowcount > 0


def mark_all_read(db: Session, user_id: int) -> int:
    """Mark every unread notification of a user as read."""
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.commit()
    return result.rowcount


def _maybe_send_email(notification: Notification) -> None:
    """Optional email delivery when SMTP is configured (best-effort)."""
    settings = get_settings()
    if "email" not in settings.NOTIFICATION_DELIVERY_METHODS or not settings.SMTP_HOST:
        return
    try:  # pragma: no cover - requires SMTP server
        import smtplib
        from email.message import EmailMessage

        user_email = notification.user.email if notification.user else ""
        if not user_email:
            return
        msg = EmailMessage()
        msg["From"] = settings.SMTP_FROM
        msg["To"] = user_email
        msg["Subject"] = notification.title
        msg.set_content(notification.body or notification.title)
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)
    except Exception as exc:  # never break the request because of email issues
        logger.warning("Email notification failed: %s", exc)
