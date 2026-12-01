"""
AI Study Companion service – implements the four study stages plus Q&A.

Responsibilities:
- Build prompts from configurable templates (DB overrides > .env defaults)
- Call the AI layer with fallback, cache results per lecture/stage/params
- Normalize outputs so the frontend always receives a stable shape
- Log usage & cost for every call
"""
import hashlib
import json
import logging
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import LectureStatus, StageName
from app.models.content import Lecture
from app.models.study import AIOutput, APICallLog
from app.services.ai_service import extract_json_block, generate_with_fallback

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Prompt / settings helpers
# --------------------------------------------------------------------------- #
def get_effective_setting(db: Session, key: str, default: Any) -> Any:
    """Return a runtime override from the admin dashboard if present."""
    from app.models.study import AppSetting

    row = db.get(AppSetting, key)
    if row is None:
        return default
    try:
        return json.loads(row.value)
    except (json.JSONDecodeError, TypeError):
        return row.value


def build_prompt(db: Session, template_key: str, **kwargs: Any) -> str:
    """Render a configurable prompt template with kwargs + app name."""
    settings = get_settings()
    template = get_effective_setting(db, template_key, getattr(settings, template_key))
    kwargs.setdefault("app_name", settings.APP_NAME)
    kwargs.setdefault("language", settings.DEFAULT_LANGUAGE)
    try:
        return template.format(**kwargs)
    except KeyError as exc:  # unknown placeholder in custom template
        logger.warning("Prompt template %s missing placeholder %s", template_key, exc)
        return template


def _params_hash(payload: dict[str, Any]) -> str:
    """Stable hash of stage parameters for cache keys."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _get_lecture_content(lecture: Lecture) -> str:
    """Ensure the lecture has usable text content before AI processing."""
    content = (lecture.extracted_text or "").strip()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No readable text could be extracted from this lecture. "
                "Upload a text-based PDF/DOCX/TXT, or add the content manually."
            ),
        )
    return content


def _log_call(db: Session, user_id: Optional[int], purpose: str, resp) -> None:
    """Persist an AI usage/cost log entry."""
    db.add(
        APICallLog(
            user_id=user_id,
            provider=resp.provider,
            model=resp.model,
            purpose=purpose,
            status="success" if resp.ok else "fallback",
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cost_usd=resp.cost_usd,
            latency_ms=resp.latency_ms,
        )
    )


def run_stage(
    db: Session,
    lecture: Lecture,
    stage: StageName,
    system_prompt: str,
    params: dict[str, Any],
    user_id: Optional[int] = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Run one AI stage with result caching and usage logging."""
    content = _get_lecture_content(lecture)
    phash = _params_hash(params)

    if use_cache:
        cached = db.scalar(
            select(AIOutput).where(
                AIOutput.lecture_id == lecture.id,
                AIOutput.stage == stage,
                AIOutput.params_hash == phash,
            )
        )
        if cached:
            return {"result": cached.result_json, "cached": True, "provider": cached.provider_used}

    resp = generate_with_fallback(system_prompt, content, purpose=stage.value, user_id=user_id)
    data = resp.data if isinstance(resp.data, dict) else extract_json_block(resp.text)
    if not isinstance(data, dict):
        data = {"text": resp.text}

    db.add(
        AIOutput(
            lecture_id=lecture.id,
            stage=stage,
            params_hash=phash,
            result_json=data,
            provider_used=resp.provider,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cost_usd=resp.cost_usd,
        )
    )
    _log_call(db, user_id, stage.value, resp)
    db.commit()
    return {"result": data, "cached": False, "provider": resp.provider}


# --------------------------------------------------------------------------- #
# Stage 1 – Big Picture
# --------------------------------------------------------------------------- #
def big_picture(db: Session, lecture: Lecture, options: dict[str, Any], user_id: int) -> dict:
    """Generate overview + multilingual key terms for a lecture."""
    settings = get_settings()
    max_terms = min(
        int(options.get("max_terms") or settings.BIG_PICTURE_DEFAULT_TERMS),
        settings.BIG_PICTURE_MAX_TERMS,
    )
    detail = options.get("detail_level") or "moderate"
    prompt = build_prompt(
        db, "PROMPT_BIG_PICTURE", max_terms=max_terms, detail_level=detail
    )
    out = run_stage(db, lecture, StageName.BIG_PICTURE, prompt, {**options, "max_terms": max_terms}, user_id)
    result = out["result"]
    result.setdefault("key_terms", [])
    result.setdefault("overview", "")
    return {**out, "result": result}


# --------------------------------------------------------------------------- #
# Stage 2 – Interactive Explanation
# --------------------------------------------------------------------------- #
def explanation(
    db: Session, lecture: Lecture, options: dict[str, Any], mode: str, user_id: int
) -> dict:
    """Step-by-step or full-mode explanation with comprehension questions."""
    settings = get_settings()
    num_sections = int(options.get("num_sections") or settings.EXPLANATION_DEFAULT_SECTIONS)
    style = options.get("explanation_style") or "simple"
    detail = options.get("detail_level") or "moderate"
    prompt = build_prompt(
        db,
        "PROMPT_EXPLANATION",
        num_sections=num_sections,
        explanation_style=style,
        detail_level=detail,
    )
    if mode == "full":
        prompt += " Provide the complete explanation at once without section splitting."
    out = run_stage(
        db, lecture, StageName.EXPLANATION,
        prompt, {**options, "mode": mode, "num_sections": num_sections}, user_id,
    )
    result = out["result"]
    result["mode"] = mode
    result.setdefault("sections", [])
    return {**out, "result": result}


def ask_professor(db: Session, lecture: Lecture, question: str, user_id: int) -> dict:
    """'Ask the Professor' grounded Q&A about the lecture."""
    prompt = build_prompt(db, "PROMPT_QA")
    content = _get_lecture_content(lecture)
    resp = generate_with_fallback(prompt, f"Lecture content:\n{content}\n\nQuestion: {question}",
                                  purpose="qa", user_id=user_id)
    data = resp.data if isinstance(resp.data, dict) else (extract_json_block(resp.text) or {})
    answer = data.get("answer") if isinstance(data, dict) else None
    if not answer:
        answer = resp.text
    _log_call(db, user_id, "qa", resp)
    db.commit()
    return {"answer": answer, "provider": resp.provider, "degraded": not resp.ok}


# --------------------------------------------------------------------------- #
# Stage 3 – Exam Simulator
# --------------------------------------------------------------------------- #
def generate_exam(db: Session, lecture: Lecture, options: dict[str, Any], user_id: int) -> dict:
    """Auto-generate exam questions with model answers (answers stripped for students)."""
    settings = get_settings()
    num_questions = min(
        int(options.get("num_questions") or settings.EXAM_DEFAULT_NUM_QUESTIONS),
        settings.EXAM_MAX_NUM_QUESTIONS,
    )
    difficulty = options.get("difficulty") or settings.EXAM_DEFAULT_DIFFICULTY
    qtypes = options.get("question_types") or settings.QUESTION_TYPES
    invalid = [t for t in qtypes if t not in settings.QUESTION_TYPES]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported question types: {invalid}. Allowed: {settings.QUESTION_TYPES}",
        )
    prompt = build_prompt(
        db, "PROMPT_EXAM",
        num_questions=num_questions, difficulty=difficulty, question_types=",".join(qtypes),
    )
    out = run_stage(
        db, lecture, StageName.EXAM, prompt,
        {**options, "num_questions": num_questions, "difficulty": difficulty,
         "question_types": sorted(qtypes)},
        user_id,
    )
    questions = out["result"].get("questions", [])
    # Student view hides model answers; server keeps them for grading.
    student_questions = []
    teacher_answers = {}
    for q in questions:
        qid = str(q.get("id") or f"q{len(student_questions)+1}")
        teacher_answers[qid] = {
            "answer": q.get("answer", ""),
            "correct": q.get("correct"),
            "options": q.get("options"),
        }
        student_questions.append(
            {k: v for k, v in q.items() if k not in ("answer", "correct") and v is not None}
        )
    return {
        "cached": out["cached"],
        "provider": out["provider"],
        "questions": student_questions,
        "_answers": teacher_answers,
        "duration_minutes": settings.EXAM_DEFAULT_DURATION_MINUTES,
        "difficulty": difficulty,
    }


def grade_exam(db: Session, questions: list[dict], answers: list[dict],
               user_id: int, lecture: Lecture) -> dict:
    """Smart grading: MCQ/TF auto-graded; free text graded by AI with heuristics fallback."""
    settings = get_settings()
    answers_by_id = {a["question_id"]: a["answer"] for a in answers}
    results = []
    total = 0.0
    max_total = 0.0
    weak_topics = []

    for q in questions:
        qid = str(q.get("id"))
        qtype = q.get("type", "definition")
        student = (answers_by_id.get(qid) or "").strip()
        model = (q.get("answer") or "").strip()
        points = 10.0
        max_total += points
        score = 0.0
        feedback = ""

        if qtype == "mcq":
            opts = q.get("options") or []
            correct_idx = None
            # Model answer may be option text or index
            if model.isdigit() and int(model) < len(opts):
                correct_idx = int(model)
            elif model and opts:
                lowered = [str(o).lower() for o in opts]
                if model.lower() in lowered:
                    correct_idx = lowered.index(model.lower())
            given = student.strip()
            if correct_idx is not None and given and (
                given == str(correct_idx)
                or given.lower() == str(opts[correct_idx]).lower()
            ):
                score = points
                feedback = "Correct choice."
            else:
                weak_topics.append(qid)
                feedback = f"Expected: {opts[correct_idx] if correct_idx is not None else model}"
        elif qtype == "true_false":
            expected = bool(q.get("correct", True))
            given = student.lower() in ("true", "صح", "صواب", "t", "yes")
            if given == expected:
                score = points
                feedback = "Correct."
            else:
                weak_topics.append(qid)
                feedback = f"Correct statement: {'True' if expected else 'False'}. {model}"
        else:
            # Free-text: local similarity heuristic first, then AI refinement.
            sim = _text_similarity(student, model)
            score = round(points * sim, 2)
            if student and sim < 0.95:
                ai = _ai_grade_single(db, q, student, points, user_id, lecture)
                if ai:
                    score = float(ai.get("score", score))
                    feedback = ai.get("feedback", "")
            if not feedback:
                feedback = "Close to the model answer." if score >= points * 0.6 else \
                    f"Model answer: {model[:200]}"
            if score < points * 0.6:
                weak_topics.append(qid)

        total += score
        results.append({
            "question_id": qid,
            "question": q.get("question", ""),
            "student_answer": student,
            "model_answer": model,
            "score": score,
            "max_score": points,
            "feedback": feedback,
        })

    percentage = round((total / max_total * 100) if max_total else 0.0, 1)
    return {
        "results": results,
        "score": round(total, 2),
        "max_score": max_total,
        "percentage": percentage,
        "passed": percentage >= settings.EXAM_PASSING_PERCENTAGE,
        "weak_question_ids": weak_topics,
    }


def _text_similarity(a: str, b: str) -> float:
    """Token-overlap Jaccard-style similarity between two answers."""
    ta = {w for w in a.lower().split() if len(w) > 2}
    tb = {w for w in b.lower().split() if len(w) > 2}
    if not tb:
        return 1.0 if not ta else 0.0
    inter = len(ta & tb)
    return round(inter / len(tb), 2)


def _ai_grade_single(db: Session, q: dict, student: str, points: float,
                     user_id: int, lecture: Lecture) -> Optional[dict]:
    """Ask the LLM to grade one free-text answer; silently skip on failure."""
    settings = get_settings()
    if settings.AI_PROVIDER == "mock":
        return None  # heuristic score already computed
    prompt = build_prompt(db, "PROMPT_GRADE", max_score=points)
    resp = generate_with_fallback(
        prompt,
        json.dumps({"question": q.get("question"), "model_answer": q.get("answer"),
                    "student_answer": student}, ensure_ascii=False),
        purpose="grading", user_id=user_id,
    )
    data = resp.data if isinstance(resp.data, dict) else extract_json_block(resp.text)
    _log_call(db, user_id, "grading", resp)
    if isinstance(data, dict) and "score" in data:
        return data
    return None


# --------------------------------------------------------------------------- #
# Stage 4 – Exam Night Capsule
# --------------------------------------------------------------------------- #
def capsule(db: Session, lecture: Lecture, options: dict[str, Any], user_id: int) -> dict:
    """High-yield cheat sheet + interactive mind map."""
    settings = get_settings()
    fmt = options.get("summary_format") or "bullet"
    detail = options.get("detail_level") or "brief"
    prompt = build_prompt(db, "PROMPT_CAPSULE", summary_format=fmt, detail_level=detail)
    out = run_stage(db, lecture, StageName.CAPSULE, prompt,
                    {**options, "summary_format": fmt, "detail_level": detail}, user_id)
    result = out["result"]
    result.setdefault("summary", [])
    mm = result.get("mind_map") or {}
    mm.setdefault("name", lecture.title)
    mm.setdefault("children", [])
    result["mind_map"] = mm
    result["format"] = fmt
    return {**out, "result": result}


def check_lecture_available(lecture: Lecture) -> None:
    """Only approved lectures are study-ready (drafts/pending hidden from students)."""
    if lecture.status != LectureStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Lecture is not approved for study yet.",
        )
