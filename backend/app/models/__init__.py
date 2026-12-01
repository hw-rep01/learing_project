"""Re-export all models so Base.metadata sees them and imports stay tidy."""
from app.models.user import User
from app.models.content import Course, Lecture
from app.models.study import (
    AIOutput,
    APICallLog,
    AppSetting,
    ExamAttempt,
    Notification,
    StudyProgress,
)

__all__ = [
    "User",
    "Course",
    "Lecture",
    "AIOutput",
    "APICallLog",
    "AppSetting",
    "ExamAttempt",
    "Notification",
    "StudyProgress",
]
