from functools import lru_cache
import os
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def resolve_backend_dir(package_file: str | Path | None = None, cwd: Path | None = None) -> Path:
    """Locate the backend directory holding assets for editable and wheel installs."""
    override = os.environ.get("CUTLINE_BACKEND_DIR")
    if override:
        return Path(override).resolve()
    package_root = Path(package_file or __file__).resolve().parent.parent
    if (package_root / "assets").is_dir():
        return package_root
    base = (cwd or Path.cwd()).resolve()
    for candidate in (base, *base.parents):
        if (candidate / "assets").is_dir():
            return candidate
        if (candidate / "backend" / "assets").is_dir():
            return candidate / "backend"
    return package_root


BACKEND_DIR = resolve_backend_dir()
ANTIGRAVITY_MODEL = "gemini-4-hydrogen-xhigh"


class Settings(BaseSettings):
    antigravity_cli_path: str = Field(default="agy", validation_alias="ANTIGRAVITY_CLI_PATH")
    antigravity_timeout_seconds: int = Field(default=240, ge=1, le=600, validation_alias="ANTIGRAVITY_TIMEOUT_SECONDS")
    original_game_design_timeout_seconds: int = Field(default=360, ge=30, le=600, validation_alias="ORIGINAL_GAME_DESIGN_TIMEOUT_SECONDS")
    game_studio_timeout_seconds: int = Field(default=900, ge=60, le=3600, validation_alias="GAME_STUDIO_TIMEOUT_SECONDS")
    game_studio_repair_rounds: int = Field(default=2, ge=0, le=5, validation_alias="GAME_STUDIO_REPAIR_ROUNDS")
    antigravity_job_seconds: int = Field(default=900, ge=60, le=3600, validation_alias="ANTIGRAVITY_JOB_SECONDS")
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
    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env", ".env"),
        extra="ignore",
        populate_by_name=True,
    )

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
        return "antigravity"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir = settings.data_dir.resolve()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
