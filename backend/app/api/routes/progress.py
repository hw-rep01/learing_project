"""Progress tracking service & endpoints – stats, weak points, revision advice."""
import logging
from collections import Counter
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.constants import StageName
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.content import Lecture
from app.models.study import ExamAttempt, StudyProgress
from app.models.user import User
from app.schemas.study import ProgressUpdate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/progress", tags=["Progress"])

ALL_STAGES = [s.value for s in StageName]


def get_or_create(db: Session, user_id: int, lecture_id: int) -> StudyProgress:
    """Fetch or lazily create a progress row for (user, lecture)."""
    prog = db.scalar(
        select(StudyProgress).where(
            StudyProgress.user_id == user_id, StudyProgress.lecture_id == lecture_id
        )
    )
    if prog is None:
        prog = StudyProgress(user_id=user_id, lecture_id=lecture_id, completed_stages=[],
                             weak_topics=[], revision_suggestions=[])
        db.add(prog)
        db.flush()
    return prog


def record_stage(db: Session, user_id: int, lecture_id: int, stage: str,
                 seconds: int, completed: bool) -> StudyProgress:
    """Heartbeat: add study time and optionally mark a stage complete."""
    prog = get_or_create(db, user_id, lecture_id)
    prog.time_spent_seconds += max(0, min(seconds, 24 * 3600))  # sanity clamp
    if completed and stage in ALL_STAGES and stage not in prog.completed_stages:
        prog.completed_stages = [*prog.completed_stages, stage]
    db.commit()
    db.refresh(prog)
    return prog


def record_exam_result(db: Session, user_id: int, lecture_id: int, grade: dict[str, Any],
                       duration_seconds: int) -> StudyProgress:
    """Update progress after grading: scores, weak topics & revision suggestions."""
    prog = get_or_create(db, user_id, lecture_id)
    pct = grade.get("percentage", 0.0)
    prog.last_score = pct
    prog.best_score = max(prog.best_score, pct)
    prog.attempts += 1
    prog.time_spent_seconds += max(0, min(duration_seconds, 24 * 3600))
    prog.weak_topics = grade.get("weak_question_ids", [])[:10]
    prog.revision_suggestions = _build_suggestions(pct, prog)
    if pct > 0 and "exam" not in prog.completed_stages:
        prog.completed_stages = [*prog.completed_stages, "exam"]
    db.flush()
    return prog


def _build_suggestions(pct: float, prog: StudyProgress) -> list[str]:
    """Simple rule-based revision advice (fully local, no AI cost)."""
    out = []
    if pct < 50:
        out.append("Re-study the Big Picture and Interactive Explanation stages before retrying.")
    elif pct < 80:
        out.append("Review your incorrect answers, then re-run the exam with higher difficulty.")
    else:
        out.append("Excellent! Schedule a spaced repetition review using the Exam Night Capsule.")
    if prog.weak_topics:
        out.append(f"Focus on {len(prog.weak_topics)} weak question(s): {', '.join(prog.weak_topics[:5])}.")
    missing = [s for s in ALL_STAGES if s not in prog.completed_stages]
    if missing:
        out.append(f"Stages not completed yet: {', '.join(missing)}.")
    return out


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@router.post("")
def update_progress(payload: ProgressUpdate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Record a study heartbeat / stage completion."""
    lecture = db.get(Lecture, payload.lecture_id)
    if lecture is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lecture not found")
    prog = record_stage(db, user.id, payload.lecture_id, payload.stage,
                        payload.time_spent_seconds, payload.completed)
    return {"lecture_id": prog.lecture_id, "completed_stages": prog.completed_stages,
            "time_spent_seconds": prog.time_spent_seconds}


@router.get("/lectures/{lecture_id}")
def lecture_progress(lecture_id: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    """Progress detail for one lecture."""
    prog = db.scalar(
        select(StudyProgress).where(
            StudyProgress.user_id == user.id, StudyProgress.lecture_id == lecture_id
        )
    )
    if prog is None:
        return {"lecture_id": lecture_id, "completed_stages": [], "time_spent_seconds": 0,
                "last_score": 0, "best_score": 0, "attempts": 0, "weak_topics": [],
                "revision_suggestions": []}
    return {
        "lecture_id": lecture_id,
        "completed_stages": prog.completed_stages,
        "time_spent_seconds": prog.time_spent_seconds,
        "last_score": prog.last_score,
        "best_score": prog.best_score,
        "attempts": prog.attempts,
        "weak_topics": prog.weak_topics,
        "revision_suggestions": prog.revision_suggestions,
        "last_studied_at": prog.last_studied_at.isoformat(),
    }


@router.get("/summary")
def my_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Aggregate dashboard statistics for the current student."""
    rows = db.scalars(select(StudyProgress).where(StudyProgress.user_id == user.id)).all()
    total_time = sum(r.time_spent_seconds for r in rows)
    lectures_studied = len(rows)
    fully_done = sum(1 for r in rows if set(r.completed_stages or []) >= set(ALL_STAGES))
    avg_score = round(sum(r.last_score for r in rows) / lectures_studied, 1) if rows else 0.0
    best = max((r.best_score for r in rows), default=0.0)
    attempts = sum(r.attempts for r in rows)

    weak_counter: Counter[str] = Counter()
    for r in rows:
        weak_counter.update(r.weak_topics or [])

    suggestions = [s for r in rows for s in (r.revision_suggestions or [])][:5]
    return {
        "lectures_studied": lectures_studied,
        "total_time_seconds": total_time,
        "lectures_fully_completed": fully_done,
        "average_score": avg_score,
        "best_score": best,
        "exam_attempts": attempts,
        "most_frequent_weak_points": [w for w, _ in weak_counter.most_common(5)],
        "revision_suggestions": suggestions,
    }
