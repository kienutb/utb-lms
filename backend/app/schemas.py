from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ApiResponse[T](BaseModel):
    ok: Literal[True] = True
    data: T


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict = Field(default_factory=dict)


class ApiError(BaseModel):
    ok: Literal[False] = False
    error: ErrorDetail


class RubricCriterion(BaseModel):
    criterion_id: str
    title: str
    description: str
    max_score: float = Field(ge=0)
    sample_answer: str | None = None


class CriterionScore(BaseModel):
    criterion_id: str
    title: str
    score: float = Field(ge=0)
    max_score: float = Field(ge=0)
    reasoning: str


class TokenUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    latency_ms: int = Field(ge=0)


class AIGradeResultPayload(BaseModel):
    provider_used: Literal["gemini", "openai"]
    model_used: str
    fallback_triggered: bool
    ocr_text: str | None
    detected_student_name: str | None
    detected_mssv: str | None
    illegible_warnings: list[str]
    criteria_scores: list[CriterionScore]
    raw_total: float = Field(ge=0)
    rounded_total: float = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    feedback_vi: str
    improvement_suggestions: list[str]
    token_usage: TokenUsage


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["auto", "gemini", "openai"] = "auto"
    quality: Literal["fast", "accurate"] = "fast"
    rounding_step: Literal[0, 0.25, 0.5] = 0.25
    concurrency: int = Field(default=3, ge=1, le=10)
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
