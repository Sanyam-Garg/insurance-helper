from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/insurance_helper"
    database_url_sync: str = "postgresql+psycopg://postgres:postgres@localhost:5432/insurance_helper"

    data_dir: Path = PROJECT_ROOT / "data"
    pdf_storage_dir: Path = PROJECT_ROOT / "data" / "pdfs"

    llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "qwen2.5:7b-instruct"
    ollama_embed_model: str = "nomic-embed-text"
    embedding_dim: int = 768

    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir = (PROJECT_ROOT / "backend" / settings.data_dir).resolve() if not settings.data_dir.is_absolute() else settings.data_dir
    settings.pdf_storage_dir = (
        (PROJECT_ROOT / "backend" / settings.pdf_storage_dir).resolve()
        if not settings.pdf_storage_dir.is_absolute()
        else settings.pdf_storage_dir
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.pdf_storage_dir.mkdir(parents=True, exist_ok=True)
    return settings
