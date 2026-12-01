"""Pydantic schemas for AI study stages, exams, progress and notifications."""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------------------------------- #
# Stage customization options
# --------------------------------------------------------------------------- #
class BigPictureOptions(BaseModel):
    """Customization for Stage 1 (Big Picture)."""

    max_terms: int | None = Field(None, ge=1, le=100)
    detail_level: Literal["brief", "moderate", "comprehensive"] | None = None


class ExplanationOptions(BaseModel):
    """Customization for Stage 2 (Interactive Explanation)."""

    num_sections: int | None = Field(None, ge=1, le=20)
    explanation_style: Literal["simple", "detailed", "analogy", "socratic"] | None = None
    detail_level: Literal["brief", "moderate", "comprehensive"] | None = None


class ExamOptions(BaseModel):
    """Customization for Stage 3 (Exam Simulator)."""

    num_questions: int | None = Field(None, ge=1, le=100)
    difficulty: Literal["easy", "medium", "hard"] | None = None
    question_types: list[str] | None = None


class CapsuleOptions(BaseModel):
    """Customization for Stage 4 (Exam Night Capsule)."""

    summary_format: Literal["bullet", "outline", "table", "narrative"] | None = None
    detail_level: Literal["brief", "moderate", "comprehensive"] | None = None


class QuestionAnswer(BaseModel):
    """Student answer for one exam question."""

    question_id: str
    answer: str


class ExamSubmission(BaseModel):
    """Full exam submission payload."""

    answers: list[QuestionAnswer]
    duration_seconds: int = Field(0, ge=0)


class QARequest(BaseModel):
    """Ask-the-Professor question body."""

    question: str = Field(..., min_length=3, max_length=2000)


class ProgressUpdate(BaseModel):
    """Client-side progress heartbeat."""

    lecture_id: int
    stage: str
    time_spent_seconds: int = Field(0, ge=0)
    completed: bool = False


class NotificationCreate(BaseModel):
    """Admin/section-rep custom notification."""

    user_ids: list[int] | None = None  # None => broadcast to all students
    title: str = Field(..., min_length=1, max_length=255)
    body: str = ""
    link: str = ""
    type: str = "custom"


class NotificationOut(BaseModel):
    """Notification representation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    title: str
    body: str
    link: str
    is_read: bool
    created_at: datetime


class SettingUpdate(BaseModel):
    """Admin dashboard setting override."""

    key: str
    value: str


class StageResult(BaseModel):
    """Generic wrapper returned by every AI stage endpoint."""

    lecture_id: int
    stage: str
    cached: bool
    provider_used: str
    result: dict[str, Any]
