from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock, call

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai.errors import APIError
from openai import APIStatusError

from app.main import app
from app.routers import ai_settings
from app.schemas import AIGradeResultPayload, AISettings, RubricCriterion
from app.services import ai_grader
from app.services.ai_grader import AIGraderService, round_score
from app.services.ai_providers import gemini, openai_client
from app.services.ai_providers.base import (
    OCR,
    Assessment,
    ImageInput,
    Pong,
    ProviderError,
)

rubric = [
    RubricCriterion(
        criterion_id="c1", title="Ý 1", description="Tính tổng", max_score=10
    )
]
ocr = OCR(
    ocr_text="1+2=3",
    detected_student_name="Nguyễn Văn A",
    detected_mssv="2023a0001",
    illegible_warnings=[],
)
assessment = Assessment(
    criteria_scores=[{"criterion_id": "c1", "score": 7.625, "reasoning": "Đúng"}],
    confidence=0.9,
    feedback_vi="Tốt",
    improvement_suggestions=[],
)
image = ImageInput(b"mock", "image/png")
url = "/api/v1/settings/ai/test"


def google_reply(obj):
    return NS(
        text=obj.model_dump_json(),
        usage_metadata=NS(prompt_token_count=5, candidates_token_count=2),
    )


def openai_reply(obj):
    return NS(
        choices=[NS(message=NS(parsed=obj, refusal=None))],
        usage=NS(prompt_tokens=6, completion_tokens=3),
    )


@pytest.fixture
def sdk(monkeypatch):
    g, o = MagicMock(), MagicMock()
    monkeypatch.setattr(gemini.genai, "Client", g)
    monkeypatch.setattr(openai_client, "OpenAI", o)
    sleep = Mock()
    monkeypatch.setattr(
        ai_grader, "time", NS(sleep=sleep, monotonic=ai_grader.time.monotonic)
    )
    return NS(
        g=g.return_value.__enter__.return_value.models.generate_content,
        o=o.return_value.__enter__.return_value.chat.completions.parse,
        sleep=sleep,
    )


def config(**options):
    return AISettings(gemini_api_key="fake-g", openai_api_key="fake-o", **options)


@pytest.mark.parametrize(
    "provider,quality,model",
    [
        ("auto", "fast", "gemini-2.5-flash"),
        ("gemini", "accurate", "gemini-2.5-pro"),
        ("openai", "fast", "gpt-4o-mini"),
        ("openai", "accurate", "gpt-4o"),
    ],
)
def test_grade(sdk, provider, quality, model):
    sdk.g.side_effect = [google_reply(ocr), google_reply(assessment)]
    sdk.o.side_effect = [openai_reply(ocr), openai_reply(assessment)]
    grade = AIGraderService(config(provider=provider, quality=quality)).grade(
        rubric=rubric, images=[image]
    )
    assert isinstance(grade, AIGradeResultPayload)
    assert grade.model_used == model and not grade.fallback_triggered
    assert grade.raw_total == 7.625 and grade.rounded_total == 7.75
    assert (
        grade.detected_mssv == "2023a0001" and grade.criteria_scores[0].title == "Ý 1"
    )
    if provider == "openai":
        sdk.g.assert_not_called()
        first, second = [c.kwargs for c in sdk.o.call_args_list]
        assert (
            first["response_format"] is OCR and second["response_format"] is Assessment
        )
        assert first["messages"][0]["content"][1]["image_url"]["url"].startswith(
            "data:image/png"
        )
        prompt = second["messages"][0]["content"][0]["text"]
        assert grade.token_usage.input_tokens == 12
    else:
        sdk.o.assert_not_called()
        first, second = [c.kwargs for c in sdk.g.call_args_list]
        assert (
            first["config"].response_schema is OCR
            and second["config"].response_schema is Assessment
        )
        assert first["contents"][1].inline_data.data == image.data
        prompt = second["contents"][0]
        assert grade.token_usage.input_tokens == 10
    assert first["model"] == second["model"] == model
    assert "1+2=3" in prompt and "Tính tổng" in prompt


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("offline"),
        httpx.ReadTimeout("timeout"),
        APIError(429, {}),
        APIError(503, {}),
        APIError(403, {"error": {"status": "RESOURCE_EXHAUSTED"}}),
        APIError(404, {"error": {"message": "model not found"}}),
    ],
)
def test_fallback_after_ocr(sdk, error):
    sdk.g.side_effect = [google_reply(ocr), error, error, error]
    sdk.o.side_effect = [openai_reply(ocr), openai_reply(assessment)]
    grade = AIGraderService(config(quality="accurate")).grade(
        rubric=rubric, text="mock"
    )
    assert (
        grade.fallback_triggered
        and grade.provider_used == "openai"
        and grade.model_used == "gpt-4o"
    )
    assert sdk.sleep.call_args_list == [call(0.5), call(1.0)]


@pytest.mark.parametrize(
    "error", [APIError(401, {}), APIError(400, {}), APIError(403, {}), NS(text="bad")]
)
def test_no_fallback(sdk, error):
    sdk.g.side_effect = [error]
    with pytest.raises(ProviderError):
        AIGraderService(config()).grade(rubric=rubric, text="mock")
    assert sdk.g.call_count == 1
    sdk.o.assert_not_called()


@pytest.mark.parametrize(
    "scores", [[], [("wrong", 1)], [("c1", 11)], [("c1", 2), ("c1", 2)]]
)
def test_invalid_scores(sdk, scores):
    data = assessment.model_dump()
    data["criteria_scores"] = [
        {"criterion_id": k, "score": v, "reasoning": "mock"} for k, v in scores
    ]
    sdk.g.side_effect = [google_reply(ocr), google_reply(Assessment(**data))]
    with pytest.raises(ProviderError):
        AIGraderService(config()).grade(rubric=rubric, text="mock")
    sdk.o.assert_not_called()


def test_gemini_recovers_without_fallback(sdk):
    sdk.g.side_effect = [
        google_reply(ocr),
        APIError(429, {}),
        google_reply(assessment),
    ]
    grade = AIGraderService(config(rounding_step=0)).grade(rubric=rubric, text="mock")
    assert grade.provider_used == "gemini" and not grade.fallback_triggered
    assert grade.rounded_total == grade.raw_total == 7.625
    assert sdk.g.call_count == 3
    sdk.sleep.assert_called_once_with(0.5)
    sdk.o.assert_not_called()


def test_rounding():
    assert round_score(7.623, 0) == 7.623
    assert round_score(7.625, 0.25) == 7.75
    assert round_score(7.25, 0.5) == 7.5
    with pytest.raises(ValueError):
        round_score(5, 0.1)


def test_ping(sdk, monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(ai_settings, "load_ai_settings", AISettings)
    assert client.post(url, json={"provider": "bad"}).status_code == 422
    assert client.post(url, json={"provider": "auto", "key": "fake"}).status_code == 422
    response = client.post(url, json={"provider": "auto"})
    assert (
        response.status_code == 400
        and response.json()["error"]["code"] == "AI_KEY_MISSING"
    )
    monkeypatch.setattr(ai_settings, "load_ai_settings", config)
    sdk.g.side_effect = APIError(503, {"error": {"message": "fake-g"}})
    response = client.post(url, json={"provider": "gemini"})
    assert response.status_code == 502 and "fake-g" not in response.text
    sdk.o.assert_not_called()
    sdk.o.return_value = openai_reply(Pong(status="ok"))
    result = client.post(url, json={"provider": "auto"}).json()["data"]
    assert result["fallback_triggered"] and result["provider"] == "openai"
    sdk.o.side_effect = APIStatusError(
        "fake-o",
        response=httpx.Response(
            500, request=httpx.Request("POST", "https://mock.invalid")
        ),
        body=None,
    )
    response = client.post(url, json={"provider": "auto"})
    assert (
        response.status_code == 502
        and response.json()["error"]["code"] == "AI_PROVIDER_ERROR"
    )
    assert "fake-o" not in response.text and sdk.o.call_count == 4


def test_shared_capacity(sdk):
    active = peak = 0
    lock = Lock()
    barrier = Barrier(2, timeout=5)

    def generate(**kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        barrier.wait()
        with lock:
            active -= 1
        return google_reply(Pong(status="ok"))

    sdk.g.side_effect = generate
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(lambda _: AIGraderService(config(concurrency=2)).ping(), range(6))
        )
    assert peak == 2 and len(results) == 6
