from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT.parent / ".env", ROOT / ".env"), extra="ignore"
    )
    ai_default_provider: Literal["auto", "gemini", "openai"] = "auto"
    gemini_model_fast: str = "gemini-2.5-flash"
    gemini_model_accurate: str = "gemini-2.5-pro"
    openai_model_fast: str = "gpt-4o-mini"
    openai_model_accurate: str = "gpt-4o"
    ai_default_rounding_step: float = 0.25
    ai_max_concurrency: int = Field(default=3, ge=1, le=10)
    lms_base_url: str = "https://lms.utb.edu.vn"
    data_dir: Path = ROOT / "data"
    app_secret_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None


settings = Settings()
