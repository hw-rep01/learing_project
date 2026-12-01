"""Common enums and constants shared across models and schemas."""
import enum


class UserRole(str, enum.Enum):
    """The three supported account types plus platform administrator."""

    STUDENT = "student"
    SECTION_REP = "section_rep"
    PROFESSOR = "professor"
    ADMIN = "admin"


class LectureStatus(str, enum.Enum):
    """Approval workflow states for lecture content."""

    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class FileType(str, enum.Enum):
    """Supported lecture file categories."""

    PDF = "pdf"
    IMAGE = "image"
    DOCX = "docx"
    TEXT = "text"


class QuestionType(str, enum.Enum):
    """Exam question categories."""

    DEFINITION = "definition"
    WHY_EXPLAIN = "why_explain"
    TRUE_FALSE = "true_false"
    MCQ = "mcq"


class StageName(str, enum.Enum):
    """The four AI study stages."""

    BIG_PICTURE = "big_picture"
    EXPLANATION = "explanation"
    EXAM = "exam"
    CAPSULE = "capsule"


class NotificationType(str, enum.Enum):
    """Notification categories (configurable via settings)."""

    NEW_LECTURE = "new_lecture"
    GRADING_COMPLETE = "grading_complete"
    CUSTOM = "custom"
    SYSTEM = "system"
