from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    release_pointer: Path = Path("releases/current.json")

    llm_backend: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    llm_connect_timeout_s: float = 3.0
    llm_request_timeout_s: float = 90.0
    llm_max_queue_wait_s: float = 20.0

    min_input_chars: int = 15
    max_input_chars: int = 30000
    max_body_bytes: int = 256 * 1024

    log_dir: Path = Path("logs")
    log_input_text: bool = False

    image_tag: str = "local"
