"""Pydantic schemas for courses, lectures and content search."""
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import FileType, LectureStatus


class CourseCreate(BaseModel):
    """Payload to create a course."""

    code: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    semester: str = ""
    department: str = ""


class CourseUpdate(BaseModel):
    """Partial course update."""

    code: str | None = None
    name: str | None = None
    description: str | None = None
    semester: str | None = None
    department: str | None = None


class CourseOut(CourseCreate):
    """Course representation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    lecture_count: int = 0


class LectureCreate(BaseModel):
    """Metadata payload when uploading a lecture file."""

    title: str = Field(..., min_length=1, max_length=255)
    description: str = ""
    week_number: int = Field(1, ge=1, le=60)
    lecture_date: date | None = None


class TextLectureCreate(LectureCreate):
    """Lecture created directly from pasted text (no file)."""

    content: str = Field(..., min_length=10)


class LectureUpdate(BaseModel):
    """Partial lecture update."""

    title: str | None = None
    description: str | None = None
    week_number: int | None = Field(None, ge=1, le=60)
    lecture_date: date | None = None


class LectureOut(BaseModel):
    """Lecture representation returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    course_id: int
    title: str
    description: str
    week_number: int
    lecture_date: date | None
    file_type: FileType
    file_size_bytes: int
    status: LectureStatus
    word_count: int
    avg_quiz_score: float
    created_at: datetime
    updated_at: datetime


class ApprovalRequest(BaseModel):
    """Professor decision on a pending lecture."""

    decision: LectureStatus  # approved | rejected
    comment: str = ""
