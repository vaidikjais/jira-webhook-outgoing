"""Simple configuration for demo."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Minimal settings for demo."""

    database_url: str = "sqlite+aiosqlite:///./jira_demo.db"
    webhook_secret: str = "demo-secret-change-me"

    class Config:
        env_file = ".env"


settings = Settings()
