"""Notification endpoints and admin dashboard (settings, analytics, users)."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import UserRole
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.models.content import Lecture
from app.models.study import APICallLog, AppSetting, ExamAttempt, Notification, StudyProgress
from app.models.user import User
from app.schemas.study import NotificationCreate, NotificationOut, SettingUpdate
from app.services.notification_service import mark_all_read, mark_read

notifications_router = APIRouter(prefix="/notifications", tags=["Notifications"])
admin_router = APIRouter(prefix="/admin", tags=["Admin"])


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #
@notifications_router.get("", response_model=list[NotificationOut])
def list_notifications(unread_only: bool = False, limit: int = Query(50, ge=1, le=200),
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Fetch the current user's notifications."""
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    return db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit)).all()


@notifications_router.post("/{notification_id}/read")
def read_one(notification_id: int, db: Session = Depends(get_db),
             user: User = Depends(get_current_user)):
    """Mark one notification as read."""
    if not mark_read(db, user.id, notification_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notification not found")
    return {"ok": True}


@notifications_router.post("/read-all")
def read_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Mark all notifications as read."""
    return {"updated": mark_all_read(db, user.id)}


@notifications_router.post("", status_code=status.HTTP_201_CREATED)
def send_custom(payload: NotificationCreate, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Send custom notifications (admin/section rep; None user_ids → all students)."""
    if user.role not in (UserRole.ADMIN, UserRole.SECTION_REP, UserRole.PROFESSOR):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not permitted to broadcast")
    settings = get_settings()
    if payload.type not in settings.NOTIFICATION_TYPES:
        raise HTTPException(400, f"Notification type '{payload.type}' is disabled")
    targets = payload.user_ids
    if targets is None:
        targets = [u.id for u in db.scalars(
            select(User).where(User.role == UserRole.STUDENT, User.is_active.is_(True))
        ).all()]
    created = 0
    for uid in targets:
        db.add(Notification(user_id=uid, title=payload.title, body=payload.body,
                            link=payload.link, type=payload.type))
        created += 1
    db.commit()
    return {"created": created}


# --------------------------------------------------------------------------- #
# Admin – public runtime config (no auth needed for branding only)
# --------------------------------------------------------------------------- #
@admin_router.get("/public-config")
def public_config(db: Session = Depends(get_db)):
    """Branding/UI config consumed by the frontend at startup."""
    s = get_settings()
    overrides = {row.key: row.value for row in db.scalars(select(AppSetting)).all()}

    def eff(key: str, default):
        return overrides.get(key, default)

    return {
        "app_name": eff("APP_NAME", s.APP_NAME),
        "tagline": eff("APP_TAGLINE", s.APP_TAGLINE),
        "logo_url": eff("APP_LOGO_URL", s.APP_LOGO_URL),
        "primary_color": eff("APP_PRIMARY_COLOR", s.APP_PRIMARY_COLOR),
        "secondary_color": eff("APP_SECONDARY_COLOR", s.APP_SECONDARY_COLOR),
        "default_language": eff("DEFAULT_LANGUAGE", s.DEFAULT_LANGUAGE),
        "timezone": eff("TIMEZONE", s.TIMEZONE),
        "exam_defaults": {
            "num_questions": s.EXAM_DEFAULT_NUM_QUESTIONS,
            "difficulty": s.EXAM_DEFAULT_DIFFICULTY,
            "duration_minutes": s.EXAM_DEFAULT_DURATION_MINUTES,
            "question_types": s.QUESTION_TYPES,
            "difficulties": s.DIFFICULTY_LEVELS,
        },
        "study_options": {
            "explanation_styles": s.EXPLANATION_STYLES,
            "detail_levels": s.DETAIL_LEVELS,
            "summary_formats": s.SUMMARY_FORMATS,
            "big_picture_default_terms": s.BIG_PICTURE_DEFAULT_TERMS,
            "big_picture_max_terms": s.BIG_PICTURE_MAX_TERMS,
            "explanation_default_sections": s.EXPLANATION_DEFAULT_SECTIONS,
        },
        "upload_limits": {
            "max_file_size_mb": s.MAX_FILE_SIZE_MB,
            "allowed_extensions": s.ALLOWED_FILE_EXTENSIONS,
            "max_lectures_per_course": s.MAX_LECTURES_PER_COURSE,
        },
        "notifications_enabled": s.NOTIFICATIONS_ENABLED,
    }


# --------------------------------------------------------------------------- #
# Admin – settings management
# --------------------------------------------------------------------------- #
@admin_router.get("/settings")
def list_settings(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """All overridable setting keys with env defaults + DB overrides."""
    s = get_settings()
    overrides = {row.key: row.value for row in db.scalars(select(AppSetting)).all()}
    editable_keys = [
        "APP_NAME", "APP_TAGLINE", "APP_LOGO_URL", "APP_PRIMARY_COLOR", "APP_SECONDARY_COLOR",
        "DEFAULT_LANGUAGE", "TIMEZONE", "AI_PROVIDER", "AI_MODEL_NAME", "AI_TEMPERATURE",
        "AI_MAX_TOKENS", "AI_FALLBACK_PROVIDER", "AI_REQUESTS_PER_USER_PER_HOUR",
        "MAX_FILE_SIZE_MB", "MAX_LECTURES_PER_COURSE", "MAX_COURSES_PER_USER",
        "EXAM_DEFAULT_NUM_QUESTIONS", "EXAM_DEFAULT_DIFFICULTY", "EXAM_DEFAULT_DURATION_MINUTES",
        "EXAM_MAX_NUM_QUESTIONS", "EXAM_PASSING_PERCENTAGE", "BIG_PICTURE_DEFAULT_TERMS",
        "BIG_PICTURE_MAX_TERMS", "EXPLANATION_DEFAULT_SECTIONS", "NOTIFICATIONS_ENABLED",
        "RATE_LIMIT_PER_MINUTE", "AUTH_RATE_LIMIT_PER_MINUTE", "ACCESS_TOKEN_EXPIRE_MINUTES",
        "PASSWORD_MIN_LENGTH", "PROMPT_BIG_PICTURE", "PROMPT_EXPLANATION", "PROMPT_EXAM",
        "PROMPT_GRADE", "PROMPT_CAPSULE", "PROMPT_QA",
    ]
    return [
        {
            "key": k,
            "default": getattr(s, k),
            "override": overrides.get(k),
            "effective": overrides.get(k, getattr(s, k)),
        }
        for k in editable_keys
    ]


@admin_router.put("/settings")
def upsert_setting(payload: SettingUpdate, db: Session = Depends(get_db),
                   _: User = Depends(require_admin)):
    """Create/update a runtime setting override from the admin dashboard."""
    s = get_settings()
    if not hasattr(s, payload.key):
        raise HTTPException(400, f"Unknown setting key '{payload.key}'")
    row = db.get(AppSetting, payload.key)
    if row is None:
        db.add(AppSetting(key=payload.key, value=payload.value))
    else:
        row.value = payload.value
    db.commit()
    return {"key": payload.key, "value": payload.value}


@admin_router.delete("/settings/{key}")
def delete_setting(key: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Remove an override so the .env/default applies again."""
    row = db.get(AppSetting, key)
    if row:
        db.delete(row)
        db.commit()
    return {"deleted": key}


# --------------------------------------------------------------------------- #
# Admin – users & analytics
# --------------------------------------------------------------------------- #
@admin_router.get("/users")
def all_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Full user list for administration."""
    return db.scalars(select(User).order_by(User.created_at.desc())).all()


@admin_router.patch("/users/{user_id}")
def update_user(user_id: int, is_active: bool | None = None,
                new_role: UserRole | None = Query(None, alias="role"),
                db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Enable/disable an account or change its role."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    if is_active is not None:
        target.is_active = is_active
    if new_role is not None:
        target.role = new_role
    db.commit()
    return {"id": target.id, "is_active": target.is_active, "role": target.role.value}


@admin_router.get("/analytics")
def analytics(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Platform-wide metrics: users, content, AI usage & cost."""
    total_cost = db.scalar(select(func.sum(APICallLog.cost_usd))) or 0.0
    total_calls = db.scalar(select(func.count(APICallLog.id))) or 0
    avg_latency = db.scalar(select(func.avg(APICallLog.latency_ms))) or 0
    by_provider = db.execute(
        select(APICallLog.provider, func.count(APICallLog.id), func.sum(APICallLog.cost_usd))
        .group_by(APICallLog.provider)
    ).all()
    return {
        "users": db.scalar(select(func.count(User.id))) or 0,
        "courses": db.scalar(select(func.count(Lecture.id).select_from(Lecture))) and
                   (db.scalar(select(func.count(func.distinct(Lecture.course_id)))) or 0),
        "lectures": db.scalar(select(func.count(Lecture.id))) or 0,
        "pending_approvals": db.scalar(
            select(func.count(Lecture.id)).where(Lecture.status == "PENDING_APPROVAL")
        ) or 0,
        "exam_attempts": db.scalar(select(func.count(ExamAttempt.id))) or 0,
        "study_sessions": db.scalar(select(func.count(StudyProgress.id))) or 0,
        "ai_calls": total_calls,
        "ai_total_cost_usd": round(float(total_cost), 6),
        "ai_avg_latency_ms": round(float(avg_latency), 1),
        "ai_by_provider": [
            {"provider": p, "calls": c, "cost_usd": round(float(cost or 0), 6)}
            for p, c, cost in by_provider
        ],
    }
