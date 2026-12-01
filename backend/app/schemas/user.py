"""Pydantic schemas for user management and authentication."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.config import get_settings
from app.core.constants import UserRole


class UserBase(BaseModel):
    """Shared user fields."""

    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=255)
    role: UserRole = UserRole.STUDENT
    department: str = ""
    section_name: str = ""
    avatar_url: str = ""
    language: str = "ar"


class UserCreate(UserBase):
    """Registration payload."""

    password: str

    @field_validator("password")
    @classmethod
    def check_password_length(cls, v: str) -> str:
        """Enforce configurable minimum password length."""
        min_len = get_settings().PASSWORD_MIN_LENGTH
        if len(v) < min_len:
            raise ValueError(f"Password must be at least {min_len} characters")
        return v


class UserUpdate(BaseModel):
    """Editable profile fields (self-service)."""

    full_name: str | None = None
    department: str | None = None
    section_name: str | None = None
    avatar_url: str | None = None
    language: str | None = None
    password: str | None = None


class UserOut(UserBase):
    """User representation returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime


class TokenPair(BaseModel):
    """JWT response."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    """JSON login body."""

    email: EmailStr
    password: str
