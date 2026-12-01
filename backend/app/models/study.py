"""Study-related models: AI outputs, progress tracking, exams and approvals."""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Enum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import StageName
from app.core.database import Base
from app.models.user import utcnow


class AIOutput(Base):
    """Cached AI result for a lecture/stage (avoids re-calling the LLM)."""

    __tablename__ = "ai_outputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lecture_id: Mapped[int] = mapped_column(ForeignKey("lectures.id"), nullable=False, index=True)
    stage: Mapped[StageName] = mapped_column(Enum(StageName), nullable=False)
    params_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    result_json: Mapped[dict] = mapped_column(JSON, default=dict)
    provider_used: Mapped[str] = mapped_column(String(50), default="mock", nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    lecture = relationship("Lecture", back_populates="ai_outputs")


class StudyProgress(Base):
    """Per-user, per-lecture study progress and statistics."""

    __tablename__ = "study_progress"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    lecture_id: Mapped[int] = mapped_column(ForeignKey("lectures.id"), nullable=False, index=True)
    completed_stages: Mapped[list] = mapped_column(JSON, default=list)
    time_spent_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    best_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    weak_topics: Mapped[list] = mapped_column(JSON, default=list)
    revision_suggestions: Mapped[list] = mapped_column(JSON, default=list)
    last_studied_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="progress")
    lecture = relationship("Lecture")


class ExamAttempt(Base):
    """A student's attempt at an auto-generated exam with grading results."""

    __tablename__ = "exam_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    lecture_id: Mapped[int] = mapped_column(ForeignKey("lectures.id"), nullable=False, index=True)
    questions_json: Mapped[list] = mapped_column(JSON, default=list)
    answers_json: Mapped[list] = mapped_column(JSON, default=list)
    grade_json: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    user = relationship("User")
    lecture = relationship("Lecture")


class Approval(Base):
    """Professor approval/rejection audit trail for lectures."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    lecture_id: Mapped[int] = mapped_column(ForeignKey("lectures.id"), nullable=False, index=True)
    professor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)  # approved | rejected
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    lecture = relationship("Lecture", back_populates="approvals")
    professor = relationship("User")


class Notification(Base):
    """In-app notification record."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(50), default="system", nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    link: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    user = relationship("User", back_populates="notifications")


class AppSetting(Base):
    """Runtime overrides managed from the admin dashboard (DB beats .env)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class APICallLog(Base):
    """AI usage / cost-tracking log."""

    __tablename__ = "api_call_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    purpose: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="success", nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
