from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from ..schemas import ApiResponse, ErrorDetail
from ..services.ai_grader import AIGraderService
from ..services.ai_providers.base import MissingKey, ProviderError
from .health import load_ai_settings

router = APIRouter()


class PingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["auto", "gemini", "openai"]


@router.post("/settings/ai/test")
def ping_ai(body: PingRequest) -> ApiResponse[dict]:
    config = load_ai_settings().model_copy(update={"provider": body.provider})
    try:
        return ApiResponse(data=AIGraderService(config).ping())
    except MissingKey:
        raise HTTPException(
            400, ErrorDetail(code="AI_KEY_MISSING", message="Chưa cấu hình khóa API.")
        ) from None
    except ProviderError:
        raise HTTPException(
            502,
            ErrorDetail(
                code="AI_PROVIDER_ERROR", message="Kiểm tra kết nối AI thất bại."
            ),
        ) from None
