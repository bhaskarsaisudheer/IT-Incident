from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    triage_engine: str = "auto"
    embedding_provider: str = "local"
    approval_token: str = ""
    chroma_path: str = str(ROOT / "chroma_data")
    incident_db: str = str(ROOT / "data" / "runtime" / "incidents.json")
    upload_dir: str = str(ROOT / "data" / "runbooks" / "uploads")


def get_settings() -> Settings:
    return Settings()
