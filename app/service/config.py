"""Service settings (PLAN.md §13: pydantic-settings from env).

Every value can be overridden by an env var of the same name or a `.env` file
(`.env` is gitignored; `.env.example` is committed).
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # release pointer (P7) — resolved once at startup
    release_pointer: Path = Path("releases/current.json")

    # LLM
    llm_backend: str = "ollama"  # "ollama" | "fake" (tests/CI only)
    ollama_base_url: str = "http://localhost:11434"
    llm_connect_timeout_s: float = 3.0
    llm_request_timeout_s: float = 90.0
    llm_max_queue_wait_s: float = 20.0

    # input limits (error contract, §13)
    min_input_chars: int = 15
    max_input_chars: int = 30000
    max_body_bytes: int = 256 * 1024

    # logging
    log_dir: Path = Path("logs")
    log_input_text: bool = False  # raw text is never logged by default

    # identity
    image_tag: str = "local"
