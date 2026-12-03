from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    studio_ai_provider: Literal["auto", "antigravity", "amd", "kimi", "gemini"] = Field(
        default="auto", validation_alias="STUDIO_AI_PROVIDER",
    )
    antigravity_cli_path: str = Field(default="agy", validation_alias="ANTIGRAVITY_CLI_PATH")
    antigravity_text_model: str = Field(default="", validation_alias="ANTIGRAVITY_TEXT_MODEL")
    antigravity_director_model: str = Field(default="", validation_alias="ANTIGRAVITY_DIRECTOR_MODEL")
    antigravity_vision_model: str = Field(default="", validation_alias="ANTIGRAVITY_VISION_MODEL")
    antigravity_timeout_seconds: int = Field(default=180, ge=1, le=600, validation_alias="ANTIGRAVITY_TIMEOUT_SECONDS")
    antigravity_job_seconds: int = Field(default=900, ge=60, le=3600, validation_alias="ANTIGRAVITY_JOB_SECONDS")
    antigravity_auth: Literal["personal", "gemini_api", "cloud_adc"] = Field(
        default="personal", validation_alias="ANTIGRAVITY_AUTH",
    )
    deploy_origin_secret: str | None = Field(default=None, validation_alias="REEL_ORIGIN_SECRET")
    access_team_domain: str | None = Field(default=None, validation_alias="CF_ACCESS_TEAM_DOMAIN")
    access_audience: str | None = Field(default=None, validation_alias="CF_ACCESS_AUD")
    studio_upload_mib: int = Field(default=32, ge=2, le=128, validation_alias="STUDIO_UPLOAD_MIB")
    trailer_upload_mib: int = Field(default=224, ge=2, le=1024, validation_alias="TRAILER_UPLOAD_MIB")
    generation_limit_hourly: int = Field(default=12, ge=1, validation_alias="REEL_GENERATIONS_PER_HOUR")
    export_limit_hourly: int = Field(default=30, ge=1, validation_alias="REEL_EXPORTS_PER_HOUR")
    stills_limit_minute: int = Field(default=90, ge=1, validation_alias="REEL_STILLS_PER_MINUTE")
    studio_active_generations: int = Field(default=2, ge=1, le=8, validation_alias="STUDIO_ACTIVE_GENERATIONS")
    studio_recover_on_startup: bool = Field(default=False, validation_alias="STUDIO_RECOVER_ON_STARTUP")
    studio_cleanup_enabled: bool = Field(default=True, validation_alias="STUDIO_CLEANUP_ENABLED")
    studio_export_worker: Literal["inline", "external"] = Field(default="inline", validation_alias="STUDIO_EXPORT_WORKER")
    studio_claim_review: Literal["enforce", "observe"] = Field(default="enforce", validation_alias="STUDIO_CLAIM_REVIEW")
    kimi_only: bool = Field(default=False, validation_alias="STUDIO_KIMI_ONLY")
    moonshot_api_key: str | None = Field(default=None, validation_alias="MOONSHOT_API_KEY")
    amd_tokenlab_api_key: str | None = Field(default=None, validation_alias="AMD_TOKENLAB_API_KEY")
    amd_tokenlab_text_model: str = Field(default="DeepSeek-V4.1-Flash", validation_alias="AMD_TOKENLAB_TEXT_MODEL")
    amd_tokenlab_backup_text_model: str = Field(default="Qwen3.8-27B", validation_alias="AMD_TOKENLAB_BACKUP_TEXT_MODEL")
    amd_tokenlab_vision_model: str = Field(default="Gemma-4-31B-IT", validation_alias="AMD_TOKENLAB_VISION_MODEL")
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", ".env"),
        extra="ignore",
        populate_by_name=True,
    )

    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_core_model: str = Field(default="gemini-3.8-flash", validation_alias="GEMINI_CORE_MODEL")
    openrouter_api_key: str | None = Field(default=None, validation_alias="OPENROUTER_API_KEY")
    groq_api_key: str | None = Field(default=None, validation_alias="GROQ_API_KEY")
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    director_model: str | None = Field(default=None, validation_alias="STUDIO_DIRECTOR_MODEL")
    vision_provider_order: str = Field(default="gemini,openrouter,groq,anthropic", validation_alias="VISION_PROVIDER_ORDER")
    openrouter_vision_model: str = Field(default="inclusionai/ling-3.2-flash:free", validation_alias="OPENROUTER_VISION_MODEL")
    groq_vision_model: str = Field(default="qwen/qwen3.8-27b", validation_alias="GROQ_VISION_MODEL")
    anthropic_vision_model: str = Field(default="claude-haiku-5-5", validation_alias="ANTHROPIC_VISION_MODEL")
    mock_mode: bool = Field(default=False, validation_alias="CUTLINE_MOCK_MODE")
    data_dir: Path = Field(
        default=BACKEND_DIR / "data", validation_alias="CUTLINE_DATA_DIR"
    )
    frontend_origin: str = "http://localhost:3000"

    @property
    def project_access_enabled(self) -> bool:
        return bool(self.access_team_domain or self.access_audience)

    @property
    def effective_studio_provider(self) -> str:
        if self.studio_ai_provider != "auto":
            return self.studio_ai_provider
        if self.amd_tokenlab_api_key:
            return "amd"
        return "kimi" if self.kimi_only else "gemini"

    @property
    def gemini_enabled(self) -> bool:
        return bool(self.gemini_api_key) and not self.mock_mode


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir = settings.data_dir.resolve()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
