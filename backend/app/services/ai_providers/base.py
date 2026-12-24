from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr


class ProviderError(Exception):
    """Public errors never include upstream request bodies or credentials."""


class MissingKey(ProviderError):
    pass


class TransientError(ProviderError):
    pass


class FallbackOnlyError(TransientError):
    """Switch provider without retrying this request locally."""


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class OCR(Output):
    ocr_text: str | None
    detected_student_name: str | None
    detected_mssv: str | None
    illegible_warnings: list[str]


class Mark(Output):
    criterion_id: str
    score: float
    reasoning: str


class Assessment(Output):
    criteria_scores: list[Mark]
    confidence: float
    feedback_vi: str
    improvement_suggestions: list[str]


class Pong(Output):
    status: Literal["ok"]


@dataclass(frozen=True)
class ImageInput:
    data: bytes
    mime_type: Literal["image/jpeg", "image/png", "image/webp"]


@dataclass(frozen=True)
class Reply:
    result: Output
    input_tokens: int
    output_tokens: int


class Provider(ABC):
    def __init__(self, key: SecretStr | None, model: str):
        if not key or not key.get_secret_value().strip():
            raise MissingKey("Chưa cấu hình khóa API.")
        self.key = key
        self.model = model

    @abstractmethod
    def generate(
        self, prompt: str, schema: type[Output], images: tuple[ImageInput, ...]
    ) -> Reply: ...
