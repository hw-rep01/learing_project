"""
Application configuration module.

All settings are loaded from environment variables / .env file so that
nothing is hardcoded. Pydantic-settings provides validation and type safety.
"""
from functools import lru_cache
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application settings – every value is configurable via env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ #
    # Application settings
    # ------------------------------------------------------------------ #
    APP_NAME: str = Field("AI Academic Study Platform", description="Application display name")
    APP_TAGLINE: str = Field("Study smarter with AI", description="Short marketing tagline")
    APP_LOGO_URL: str = Field("/logo.svg", description="URL of the application logo")
    APP_PRIMARY_COLOR: str = Field("#4f46e5", description="Primary brand color (hex)")
    APP_SECONDARY_COLOR: str = Field("#0ea5e9", description="Secondary brand color (hex)")
    DEFAULT_LANGUAGE: str = Field("ar", description="Default UI language (ar/en)")
    TIMEZONE: str = Field("UTC", description="Application timezone")
    DEBUG: bool = Field(False, description="Enable debug mode")
    API_V1_PREFIX: str = Field("/api/v1", description="API version prefix")

    # ------------------------------------------------------------------ #
    # Database settings
    # ------------------------------------------------------------------ #
    DATABASE_URL: str = Field(
        "sqlite:///./app.db",
        description="SQLAlchemy database URL (PostgreSQL in production)",
    )

    # ------------------------------------------------------------------ #
    # Security settings
    # ------------------------------------------------------------------ #
    SECRET_KEY: str = Field("change-me-in-production", description="JWT signing secret")
    JWT_ALGORITHM: str = Field("HS256", description="JWT signing algorithm")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(60 * 24, description="Access token lifetime (minutes)")
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(7, description="Refresh token lifetime (days)")
    PASSWORD_MIN_LENGTH: int = Field(8, description="Minimum password length")
    CORS_ORIGINS: List[str] = Field(
        default=["http://localhost:3000", "http://localhost:5173"],
        description="Comma-separated list of allowed CORS origins",
    )
    RATE_LIMIT_PER_MINUTE: int = Field(60, description="Max API requests per minute per client")
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(10, description="Max auth requests per minute per client")
    MAX_LOGIN_ATTEMPTS: int = Field(5, description="Failed logins before lockout")
    LOCKOUT_DURATION_MINUTES: int = Field(15, description="Account lockout duration")

    # ------------------------------------------------------------------ #
    # AI provider settings
    # ------------------------------------------------------------------ #
    AI_PROVIDER: str = Field("mock", description="AI provider: gemini | openai | mock")
    AI_API_KEY: str = Field("", description="API key for the configured LLM provider")
    AI_MODEL_NAME: str = Field("gemini-1.5-flash", description="LLM model name")
    AI_TEMPERATURE: float = Field(0.4, description="Sampling temperature")
    AI_MAX_TOKENS: int = Field(4096, description="Maximum tokens per response")
    AI_TIMEOUT_SECONDS: int = Field(60, description="Per-request AI timeout")
    AI_FALLBACK_PROVIDER: str = Field("mock", description="Fallback provider when primary fails")
    AI_REQUESTS_PER_USER_PER_HOUR: int = Field(30, description="AI rate limit per user per hour")
    AI_COST_PER_1K_INPUT_TOKENS: float = Field(0.0001, description="Cost tracking: $/1k input tokens")
    AI_COST_PER_1K_OUTPUT_TOKENS: float = Field(0.0004, description="Cost tracking: $/1k output tokens")

    # Editable system prompts (placeholders: {app_name}, {language}, ...)
    PROMPT_BIG_PICTURE: str = Field(
        "You are {app_name}, an academic tutor. Summarize the lecture below and "
        "extract up to {max_terms} key scientific terms with English name, Arabic "
        "name and a short explanation. Detail level: {detail_level}. "
        "Respond in JSON.",
        description="System prompt template for Big Picture stage",
    )
    PROMPT_EXPLANATION: str = Field(
        "You are an academic tutor. Explain the lecture content in {num_sections} "
        "sections, style: {explanation_style}, detail: {detail_level}. "
        "End each section with one comprehension question.",
        description="System prompt template for Interactive Explanation stage",
    )
    PROMPT_EXAM: str = Field(
        "Generate {num_questions} exam questions from the lecture. Difficulty: "
        "{difficulty}. Types: {question_types}. Provide model answers and grading "
        "notes. Respond in JSON.",
        description="System prompt template for Exam Simulator stage",
    )
    PROMPT_GRADE: str = Field(
        "Grade the student's answer against the model answer out of {max_score}. "
        "Return score, feedback and corrections. Respond in JSON.",
        description="System prompt template for smart grading",
    )
    PROMPT_CAPSULE: str = Field(
        "Produce a high-yield exam-night cheat sheet for the lecture. Format: "
        "{summary_format}, detail: {detail_level}. Also produce a mind-map as JSON "
        "tree (root -> branches -> leaves).",
        description="System prompt template for Exam Night Capsule stage",
    )
    PROMPT_QA: str = Field(
        "Answer the student's question strictly based on the provided lecture "
        "content. If the answer is not contained in the lecture, say so.",
        description="System prompt template for Ask-the-Professor Q&A",
    )

    # ------------------------------------------------------------------ #
    # Content / upload settings
    # ------------------------------------------------------------------ #
    MAX_FILE_SIZE_MB: int = Field(20, description="Maximum upload size per file (MB)")
    ALLOWED_FILE_EXTENSIONS: List[str] = Field(
        default=[".pdf", ".docx", ".png", ".jpg", ".jpeg", ".webp", ".txt"],
        description="Allowed upload extensions",
    )
    MAX_LECTURES_PER_COURSE: int = Field(50, description="Lecture cap per course")
    MAX_COURSES_PER_USER: int = Field(20, description="Course cap per owner")
    STORAGE_DIR: str = Field("./storage", description="Local file storage directory")

    # ------------------------------------------------------------------ #
    # Exam defaults
    # ------------------------------------------------------------------ #
    EXAM_DEFAULT_NUM_QUESTIONS: int = Field(10, description="Default question count")
    EXAM_DEFAULT_DIFFICULTY: str = Field("medium", description="Default difficulty (easy|medium|hard)")
    EXAM_DEFAULT_DURATION_MINUTES: int = Field(30, description="Default exam duration")
    EXAM_MAX_NUM_QUESTIONS: int = Field(50, description="Maximum question count")
    EXAM_PASSING_PERCENTAGE: float = Field(60.0, description="Pass threshold (%)")

    # ------------------------------------------------------------------ #
    # Study-stage customization defaults
    # ------------------------------------------------------------------ #
    BIG_PICTURE_DEFAULT_TERMS: int = Field(10, description="Default key-term count")
    BIG_PICTURE_MAX_TERMS: int = Field(30, description="Maximum key-term count")
    EXPLANATION_DEFAULT_SECTIONS: int = Field(5, description="Default explanation sections")
    EXPLANATION_STYLES: List[str] = Field(
        default=["simple", "detailed", "analogy", "socratic"],
        description="Available explanation styles",
    )
    DETAIL_LEVELS: List[str] = Field(
        default=["brief", "moderate", "comprehensive"],
        description="Available detail levels",
    )
    SUMMARY_FORMATS: List[str] = Field(
        default=["bullet", "outline", "table", "narrative"],
        description="Available cheat-sheet formats",
    )
    QUESTION_TYPES: List[str] = Field(
        default=["definition", "why_explain", "true_false", "mcq"],
        description="Supported question types",
    )
    DIFFICULTY_LEVELS: List[str] = Field(
        default=["easy", "medium", "hard"], description="Supported difficulty levels"
    )

    # ------------------------------------------------------------------ #
    # Notifications
    # ------------------------------------------------------------------ #
    NOTIFICATIONS_ENABLED: bool = Field(True, description="Master notification switch")
    NOTIFICATION_TYPES: List[str] = Field(
        default=["new_lecture", "grading_complete", "custom", "system"],
        description="Enabled notification categories",
    )
    NOTIFICATION_DELIVERY_METHODS: List[str] = Field(
        default=["in_app"], description="Delivery channels (in_app, email)"
    )
    SMTP_HOST: str = Field("", description="SMTP host for email notifications")
    SMTP_PORT: int = Field(587, description="SMTP port")
    SMTP_USER: str = Field("", description="SMTP username")
    SMTP_PASSWORD: str = Field("", description="SMTP password")
    SMTP_FROM: str = Field("no-reply@example.com", description="Sender address")

    # ------------------------------------------------------------------ #
    # Bootstrap admin (created on first start)
    # ------------------------------------------------------------------ #
    FIRST_ADMIN_EMAIL: str = Field("admin@example.com", description="Bootstrap admin email")
    FIRST_ADMIN_PASSWORD: str = Field("Admin123!", description="Bootstrap admin password")

    @field_validator("CORS_ORIGINS", "ALLOWED_FILE_EXTENSIONS", "EXPLANATION_STYLES",
                     "DETAIL_LEVELS", "SUMMARY_FORMATS", "QUESTION_TYPES",
                     "DIFFICULTY_LEVELS", "NOTIFICATION_TYPES",
                     "NOTIFICATION_DELIVERY_METHODS", mode="before")
    @classmethod
    def _split_csv(cls, v):
        """Allow comma-separated strings in env vars for list settings."""
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance (single source of truth)."""
    return Settings()
