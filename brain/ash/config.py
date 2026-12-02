"""All settings, read from environment variables prefixed ASH_ (or a .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ASH_", env_file=".env", extra="ignore")

    # --- storage and secrets -------------------------------------------------
    data_dir: Path = Path("./data")
    # Fernet key (urlsafe base64, 32 bytes). Generate with `ash keygen`.
    master_key: str = ""
    # Bearer token every client sends. Generate with `ash keygen`.
    api_token: str = ""
    # Shared secret held by the phone behind biometric lock, used to unlock the vault.
    vault_device_secret: str = ""

    # --- model backends --------------------------------------------------------
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Check Groq's current model list before relying on these defaults.
    groq_model: str = "llama-3.3-70b-versatile"
    groq_fast_model: str = "llama-3.1-8b-instant"
    groq_stt_model: str = "whisper-large-v3-turbo"

    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.2:3b"
    # A local reply slower than this (seconds) counts as "too slow" for non-private requests.
    ollama_slow_seconds: float = 20.0

    # Interim cloud mode: private requests may run on Groq, and each one is logged.
    interim_cloud: bool = True

    request_timeout: float = 60.0

    # --- tools -------------------------------------------------------------------
    brave_api_key: str = ""
    gmail_client_id: str = ""
    gmail_client_secret: str = ""
    gmail_refresh_token: str = ""
    gmail_sender: str = ""

    # --- behaviour ---------------------------------------------------------------
    timezone: str = "Africa/Lagos"
    owner_name: str = "Meji"
    buffer_days: int = 7
    person_review_days: int = 90
    person_review_grace_days: int = 14
    quiet_minutes: float = 2.0
    follow_up_seconds: float = 8.0
    remind_lead_hours: float = 24.0
    # How far ahead an item can be nudged early when Meji seems free.
    free_nudge_window_hours: float = 72.0
    briefing_time: str = "08:00"  # local time, "" to disable
    scheduler_interval_seconds: float = 30.0
    extractor_interval_seconds: float = 120.0
    # Daily database backups kept in data_dir/backups. 0 = off (default), because a backup keeps
    # forgotten and expired items until it rotates out.
    backup_keep: int = 0
    max_tool_rounds: int = 6
    history_turns: int = 12

    # --- notifications -------------------------------------------------------------
    ntfy_url: str = ""  # e.g. https://ntfy.sh/your-private-topic
    expo_push_enabled: bool = True
    # "generic": pushes only say "you have a reminder"; the app fetches details over Tailscale.
    # "full": pushes carry the reminder text (it passes through Expo/Google servers).
    push_content: str = "generic"

    # --- voice -----------------------------------------------------------------------
    piper_binary: str = "piper"
    piper_voice: str = ""  # path to a .onnx voice; empty disables server TTS
    local_whisper_model: str = "small.en"

    # --- memory search -----------------------------------------------------------
    vector_backend: str = Field(default="auto", description="auto | chroma | keyword")

    web_dir: Path = Path(__file__).resolve().parents[2] / "web"
    prompts_dir: Path = Path(__file__).resolve().parents[1] / "prompts"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ash.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
