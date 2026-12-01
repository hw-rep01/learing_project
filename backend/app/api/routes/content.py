"""Course & lecture management endpoints (content CRUD, uploads, search, approvals)."""
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import LectureStatus, NotificationType, UserRole
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_professor
from app.models.content import Course, Lecture
from app.models.study import Approval
from app.models.user import User
from app.schemas.content import (
    ApprovalRequest,
    CourseCreate,
    CourseOut,
    CourseUpdate,
    LectureCreate,
    LectureOut,
    LectureUpdate,
    TextLectureCreate,
)
from app.services.notification_service import create_notification, notify_course_students
from app.utils.file_utils import classify_file_type, count_words, extract_text_from_file, validate_and_save_upload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/courses", tags=["Content"])
lectures_router = APIRouter(prefix="/lectures", tags=["Content"])


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _can_manage(user: User, course: Course) -> bool:
    """Section reps manage their own courses; professors/admins manage all."""
    return (
        user.role == UserRole.ADMIN
        or course.owner_id == user.id
        or user.role == UserRole.PROFESSOR
    )


def _get_course_or_404(db: Session, course_id: int) -> Course:
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    return course


def _course_out(db: Session, course: Course) -> CourseOut:
    count = db.scalar(
        select(func.count(Lecture.id)).where(Lecture.course_id == course.id)
    ) or 0
    return CourseOut(
        id=course.id, code=course.code, name=course.name, description=course.description,
        semester=course.semester, department=course.department, owner_id=course.owner_id,
        lecture_count=count,
    )


# --------------------------------------------------------------------------- #
# Courses
# --------------------------------------------------------------------------- #
@router.post("", response_model=CourseOut, status_code=201)
def create_course(payload: CourseCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Create a course (section rep / professor / admin)."""
    settings = get_settings()
    if user.role == UserRole.STUDENT:
        raise HTTPException(status_code=403, detail="Students cannot create courses")
    owned = db.scalar(
        select(func.count(Course.id)).where(Course.owner_id == user.id)
    ) or 0
    if owned >= settings.MAX_COURSES_PER_USER:
        raise HTTPException(429, f"Course limit reached ({settings.MAX_COURSES_PER_USER})")
    course = Course(**payload.model_dump(), owner_id=user.id)
    db.add(course)
    db.commit()
    db.refresh(course)
    return _course_out(db, course)


@router.get("", response_model=list[CourseOut])
def list_courses(
    search: Optional[str] = Query(None, max_length=200),
    semester: Optional[str] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """List/search courses with optional filters."""
    stmt = select(Course)
    if user.role == UserRole.SECTION_REP:
        stmt = stmt.where(Course.owner_id == user.id)
    if search:
        like = f"%{search}%"
        stmt = stmt.where(or_(Course.name.ilike(like), Course.code.ilike(like),
                              Course.description.ilike(like)))
    if semester:
        stmt = stmt.where(Course.semester == semester)
    if department:
        stmt = stmt.where(Course.department == department)
    return [_course_out(db, c) for c in db.scalars(stmt.order_by(Course.name)).all()]


@router.get("/{course_id}", response_model=CourseOut)
def get_course(course_id: int, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    """Fetch one course with its lecture count."""
    return _course_out(db, _get_course_or_404(db, course_id))


@router.patch("/{course_id}", response_model=CourseOut)
def update_course(course_id: int, payload: CourseUpdate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Update course metadata (owner/professor/admin only)."""
    course = _get_course_or_404(db, course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Not allowed to modify this course")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(course, key, value)
    db.commit()
    db.refresh(course)
    return _course_out(db, course)


@router.delete("/{course_id}", status_code=204)
def delete_course(course_id: int, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Delete a course and cascade its lectures."""
    course = _get_course_or_404(db, course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Not allowed to delete this course")
    db.delete(course)
    db.commit()


# --------------------------------------------------------------------------- #
# Lectures
# --------------------------------------------------------------------------- #
@router.post("/{course_id}/lectures", response_model=LectureOut, status_code=201)
def upload_lecture(
    course_id: int,
    title: str = Form(..., max_length=255),
    description: str = Form(""),
    week_number: int = Form(1, ge=1, le=60),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Upload a lecture file (PDF/DOCX/image/TXT) to a course."""
    settings = get_settings()
    course = _get_course_or_404(db, course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Only the owning section rep, a professor or admin can upload")

    lecture_count = db.scalar(
        select(func.count(Lecture.id)).where(Lecture.course_id == course.id)
    ) or 0
    if lecture_count >= settings.MAX_LECTURES_PER_COURSE:
        raise HTTPException(429, f"Lecture limit reached ({settings.MAX_LECTURES_PER_COURSE})")

    path, size = validate_and_save_upload(file)
    ftype = classify_file_type(file.filename or "")
    text = extract_text_from_file(path, ftype)

    # Professors auto-approve their own uploads; others enter approval workflow.
    initial_status = (
        LectureStatus.APPROVED if user.role == UserRole.PROFESSOR else LectureStatus.PENDING_APPROVAL
    )
    lecture = Lecture(
        course_id=course.id, title=title, description=description,
        week_number=week_number, file_path=path, file_type=ftype,
        file_size_bytes=size, extracted_text=text, status=initial_status,
        word_count=count_words(text),
        approved_by_id=user.id if initial_status == LectureStatus.APPROVED else None,
    )
    db.add(lecture)
    db.flush()
    if initial_status == LectureStatus.APPROVED:
        notify_course_students(db, course.id, f"New lecture: {title}",
                               f"Added to {course.code} (week {week_number})",
                               link=f"/lectures/{lecture.id}", exclude_user_id=user.id)
    else:
        professors = db.scalars(
            select(User).where(User.role == UserRole.PROFESSOR, User.is_active.is_(True))
        ).all()
        for prof in professors:
            create_notification(db, prof.id, "Lecture awaiting approval",
                                f"'{title}' in {course.code} needs your review",
                                link=f"/approvals?lecture={lecture.id}")
    db.commit()
    db.refresh(lecture)
    return lecture


@router.post("/{course_id}/lectures/text", response_model=LectureOut, status_code=201)
def create_text_lecture(course_id: int, payload: TextLectureCreate,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Create a lecture directly from pasted text."""
    settings = get_settings()
    course = _get_course_or_404(db, course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Not allowed to add content to this course")
    lecture_count = db.scalar(
        select(func.count(Lecture.id)).where(Lecture.course_id == course.id)
    ) or 0
    if lecture_count >= settings.MAX_LECTURES_PER_COURSE:
        raise HTTPException(429, f"Lecture limit reached ({settings.MAX_LECTURES_PER_COURSE})")

    initial_status = (
        LectureStatus.APPROVED if user.role in (UserRole.PROFESSOR,) else LectureStatus.PENDING_APPROVAL
    )
    lecture = Lecture(
        course_id=course.id, title=payload.title, description=payload.description,
        week_number=payload.week_number, file_type="text",
        extracted_text=payload.content, word_count=count_words(payload.content),
        status=initial_status,
        approved_by_id=user.id if initial_status == LectureStatus.APPROVED else None,
    )
    db.add(lecture)
    db.flush()
    if initial_status == LectureStatus.APPROVED:
        notify_course_students(db, course.id, f"New lecture: {payload.title}",
                               link=f"/lectures/{lecture.id}", exclude_user_id=user.id)
    db.commit()
    db.refresh(lecture)
    return lecture


@lectures_router.get("", response_model=list[LectureOut])
def search_lectures(
    q: Optional[str] = Query(None, max_length=200),
    course_id: Optional[int] = None,
    week: Optional[int] = None,
    status_filter: Optional[LectureStatus] = Query(None, alias="status"),
    file_type: Optional[str] = None,
    sort: str = Query("newest", pattern="^(newest|oldest|title|week)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Advanced lecture search & filtering across courses."""
    stmt = select(Lecture)
    if user.role == UserRole.STUDENT:
        stmt = stmt.where(Lecture.status == LectureStatus.APPROVED)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Lecture.title.ilike(like), Lecture.description.ilike(like),
                              Lecture.extracted_text.ilike(like)))
    if course_id:
        stmt = stmt.where(Lecture.course_id == course_id)
    if week:
        stmt = stmt.where(Lecture.week_number == week)
    if status_filter:
        stmt = stmt.where(Lecture.status == status_filter)
    if file_type:
        stmt = stmt.where(Lecture.file_type == file_type)

    order = {
        "newest": Lecture.created_at.desc(),
        "oldest": Lecture.created_at.asc(),
        "title": Lecture.title.asc(),
        "week": Lecture.week_number.asc(),
    }[sort]
    rows = db.scalars(stmt.order_by(order).limit(limit).offset(offset)).all()
    return rows


@lectures_router.get("/approvals/pending", response_model=list[LectureOut])
def pending_approvals(db: Session = Depends(get_db), user: User = Depends(require_professor)):
    """List lectures awaiting professor approval."""
    return db.scalars(
        select(Lecture).where(Lecture.status == LectureStatus.PENDING_APPROVAL)
        .order_by(Lecture.created_at.asc())
    ).all()


@lectures_router.get("/{lecture_id}", response_model=LectureOut)
def get_lecture(lecture_id: int, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Fetch a single lecture (students see approved only)."""
    lecture = db.get(Lecture, lecture_id)
    if lecture is None:
        raise HTTPException(404, "Lecture not found")
    if user.role == UserRole.STUDENT and lecture.status != LectureStatus.APPROVED:
        raise HTTPException(403, "Lecture not approved yet")
    return lecture


@lectures_router.patch("/{lecture_id}", response_model=LectureOut)
def update_lecture(lecture_id: int, payload: LectureUpdate, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Update lecture metadata (manager only)."""
    lecture = db.get(Lecture, lecture_id)
    if lecture is None:
        raise HTTPException(404, "Lecture not found")
    course = _get_course_or_404(db, lecture.course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Not allowed to modify this lecture")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(lecture, key, value)
    db.commit()
    db.refresh(lecture)
    return lecture


@lectures_router.delete("/{lecture_id}", status_code=204)
def delete_lecture(lecture_id: int, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """Delete a lecture (manager only)."""
    lecture = db.get(Lecture, lecture_id)
    if lecture is None:
        raise HTTPException(404, "Lecture not found")
    course = _get_course_or_404(db, lecture.course_id)
    if not _can_manage(user, course):
        raise HTTPException(403, "Not allowed to delete this lecture")
    db.delete(lecture)
    db.commit()


# --------------------------------------------------------------------------- #
# Approvals (professors)
# --------------------------------------------------------------------------- #
@lectures_router.post("/{lecture_id}/approve", response_model=LectureOut)
def approve_lecture(lecture_id: int, payload: ApprovalRequest, db: Session = Depends(get_db),
                    professor: User = Depends(require_professor)):
    """Approve or reject a pending lecture; notifies students/owner."""
    lecture = db.get(Lecture, lecture_id)
    if lecture is None:
        raise HTTPException(404, "Lecture not found")
    if payload.decision not in (LectureStatus.APPROVED, LectureStatus.REJECTED):
        raise HTTPException(400, "Decision must be 'approved' or 'rejected'")

    lecture.status = payload.decision
    lecture.approved_by_id = professor.id
    lecture.rejection_reason = payload.comment if payload.decision == LectureStatus.REJECTED else ""
    db.add(Approval(lecture_id=lecture.id, professor_id=professor.id,
                    decision=payload.decision.value, comment=payload.comment))

    course = _get_course_or_404(db, lecture.course_id)
    if payload.decision == LectureStatus.APPROVED:
        notify_course_students(db, course.id, f"New lecture: {lecture.title}",
                               f"Approved in {course.code} (week {lecture.week_number})",
                               link=f"/lectures/{lecture.id}")
    else:
        create_notification(db, course.owner_id, "Lecture rejected",
                            f"'{lecture.title}' was rejected: {payload.comment}",
                            link=f"/courses/{course.id}", ntype=NotificationType.SYSTEM)
    db.commit()
    db.refresh(lecture)
    return lecture
