"""AI Study Companion endpoints – the four stages, Q&A and exam grading."""
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import StageName
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.content import Lecture
from app.models.study import AIOutput, ExamAttempt
from app.models.user import User
from app.schemas.study import (
    BigPictureOptions,
    CapsuleOptions,
    ExamOptions,
    ExamSubmission,
    ExplanationOptions,
    QARequest,
)
from app.services import study_service

router = APIRouter(prefix="/study", tags=["AI Study Companion"])


def _get_approved_lecture(lecture_id: int, db: Session) -> Lecture:
    lecture = db.get(Lecture, lecture_id)
    if lecture is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lecture not found")
    study_service.check_lecture_available(lecture)
    return lecture


# --------------------------------------------------------------------------- #
# Stage 1: Big Picture
# --------------------------------------------------------------------------- #
@router.post("/big-picture/{lecture_id}")
def big_picture(lecture_id: int, options: BigPictureOptions = BigPictureOptions(),
                db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Stage 1 – overview + English/Arabic key terms (customizable)."""
    lecture = _get_approved_lecture(lecture_id, db)
    out = study_service.big_picture(db, lecture, options.model_dump(exclude_none=True), user.id)
    return {"lecture_id": lecture_id, "stage": "big_picture", **out}


# --------------------------------------------------------------------------- #
# Stage 2: Interactive Explanation + Ask the Professor
# --------------------------------------------------------------------------- #
@router.post("/explain/{lecture_id}")
def explain(lecture_id: int, options: ExplanationOptions = ExplanationOptions(),
            mode: str = Query("step_by_step", pattern="^(step_by_step|full)$"),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Stage 2 – step-by-step or full explanation with comprehension questions."""
    lecture = _get_approved_lecture(lecture_id, db)
    out = study_service.explanation(db, lecture, options.model_dump(exclude_none=True), mode, user.id)
    return {"lecture_id": lecture_id, "stage": "explanation", **out}


@router.post("/ask/{lecture_id}")
def ask(lecture_id: int, payload: QARequest, db: Session = Depends(get_db),
        user: User = Depends(get_current_user)):
    """'Ask the Professor' grounded Q&A box."""
    lecture = _get_approved_lecture(lecture_id, db)
    out = study_service.ask_professor(db, lecture, payload.question, user.id)
    return {"lecture_id": lecture_id, **out}


# --------------------------------------------------------------------------- #
# Stage 3: Exam Simulator
# --------------------------------------------------------------------------- #
@router.post("/exam/{lecture_id}/generate")
def generate_exam(lecture_id: int, options: ExamOptions = ExamOptions(),
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Stage 3 – generate a customized exam (question count/difficulty/types)."""
    lecture = _get_approved_lecture(lecture_id, db)
    out = study_service.generate_exam(db, lecture, options.model_dump(exclude_none=True), user.id)
    answers = out.pop("_answers")
    # Persist the answer key server-side so grading is deterministic & secure.
    attempt = ExamAttempt(
        user_id=user.id, lecture_id=lecture.id,
        questions_json=[{**q, **(answers.get(str(q.get("id")), {}))} for q in out["questions"]],
    )
    db.add(attempt)
    db.commit()
    return {"lecture_id": lecture_id, "attempt_id": attempt.id, "stage": "exam", **out}


@router.post("/exam/{attempt_id}/submit")
def submit_exam(attempt_id: int, payload: ExamSubmission, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Grade a submitted exam, store results and update progress."""
    attempt = db.get(ExamAttempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam attempt not found")
    if attempt.grade_json:
        raise HTTPException(status.HTTP_409_CONFLICT, "This attempt was already graded")
    lecture = _get_approved_lecture(attempt.lecture_id, db)

    grade = study_service.grade_exam(db, attempt.questions_json or [],
                                     [a.model_dump() for a in payload.answers],
                                     user.id, lecture)
    attempt.answers_json = [a.model_dump() for a in payload.answers]
    attempt.grade_json = grade
    attempt.score = grade["score"]
    attempt.max_score = grade["max_score"]
    attempt.passed = grade["passed"]
    attempt.duration_seconds = payload.duration_seconds

    # Update lecture aggregate score (average percentage across attempts)
    all_scores = db.scalars(
        select(ExamAttempt.score).where(ExamAttempt.lecture_id == lecture.id)
    ).all()
    total_max = db.scalars(
        select(ExamAttempt.max_score).where(ExamAttempt.lecture_id == lecture.id)
    ).all()
    denom = sum(total_max) or 1
    lecture.avg_quiz_score = round(sum(all_scores) / denom * 100, 1)

    # Progress tracking update – record_exam_result lives in this router's module deps
    from app.api.routes.progress import record_exam_result

    record_exam_result(db, user.id, lecture.id, grade, payload.duration_seconds)
    db.commit()

    # Notify student of grading completion
    from app.core.constants import NotificationType
    from app.services.notification_service import create_notification

    create_notification(
        db, user.id, "Exam graded",
        f"You scored {grade['percentage']}% ({'passed' if grade['passed'] else 'needs revision'})",
        link=f"/lectures/{lecture.id}/exam", ntype=NotificationType.GRADING_COMPLETE,
    )
    db.commit()
    return {"attempt_id": attempt.id, **grade}


@router.get("/exam/{lecture_id}/history")
def exam_history(lecture_id: int, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    """List the student's past attempts for a lecture."""
    attempts = db.scalars(
        select(ExamAttempt)
        .where(ExamAttempt.user_id == user.id, ExamAttempt.lecture_id == lecture_id)
        .order_by(ExamAttempt.created_at.desc())
    ).all()
    return [
        {
            "id": a.id,
            "score": a.score,
            "max_score": a.max_score,
            "percentage": round(a.score / a.max_score * 100, 1) if a.max_score else 0,
            "passed": a.passed,
            "duration_seconds": a.duration_seconds,
            "created_at": a.created_at.isoformat(),
        }
        for a in attempts
    ]


# --------------------------------------------------------------------------- #
# Stage 4: Exam Night Capsule
# --------------------------------------------------------------------------- #
@router.post("/capsule/{lecture_id}")
def capsule(lecture_id: int, options: CapsuleOptions = CapsuleOptions(),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Stage 4 – cheat sheet + mind map data (print/PDF handled client-side)."""
    lecture = _get_approved_lecture(lecture_id, db)
    out = study_service.capsule(db, lecture, options.model_dump(exclude_none=True), user.id)
    return {"lecture_id": lecture_id, "stage": "capsule", **out}


# --------------------------------------------------------------------------- #
# Cached stage results (avoid re-running AI)
# --------------------------------------------------------------------------- #
@router.get("/cached/{lecture_id}")
def cached_results(lecture_id: int, stage: Optional[str] = None,
                   db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Return previously generated AI outputs for a lecture."""
    stmt = select(AIOutput).where(AIOutput.lecture_id == lecture_id)
    if stage:
        stmt = stmt.where(AIOutput.stage == StageName(stage))
    rows = db.scalars(stmt.order_by(AIOutput.created_at.desc())).all()
    return [
        {
            "stage": r.stage.value,
            "provider": r.provider_used,
            "result": r.result_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
