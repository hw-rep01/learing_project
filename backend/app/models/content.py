"""Course and Lecture models (content management)."""
from datetime import date, datetime

from sqlalchemy import (
    Date,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import FileType, LectureStatus
from app.core.database import Base
from app.models.user import utcnow


class Course(Base):
    """A university course that groups lectures."""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(50), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    semester: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    department: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column("created_at", Date, default=lambda: date.today())

    owner = relationship("User", back_populates="courses")
    lectures = relationship(
        "Lecture", back_populates="course", cascade="all, delete-orphan", lazy="selectin"
    )


class Lecture(Base):
    """A single lecture document attached to a course."""

    __tablename__ = "lectures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    week_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    lecture_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    file_path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    file_type: Mapped[FileType] = mapped_column(Enum(FileType), default=FileType.TEXT)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    extracted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[LectureStatus] = mapped_column(
        Enum(LectureStatus), default=LectureStatus.PENDING_APPROVAL, nullable=False, index=True
    )
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    rejection_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_quiz_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    course = relationship("Course", back_populates="lectures")
    approvals = relationship("Approval", back_populates="lecture", lazy="selectin")
    ai_outputs = relationship("AIOutput", back_populates="lecture", lazy="selectin")
