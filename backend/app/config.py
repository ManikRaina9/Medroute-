import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "MedRoute Backend"
    ENVIRONMENT: str = "development"
    DATABASE_URL: str = "sqlite:///./medroute.db"
    SECRET_KEY: str = "medroute-insecure-secret-key-change-in-production-12345678"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours

    # AWS configuration for Textract and Bedrock
    AWS_REGION: str = "us-east-1"
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None
    AWS_SESSION_TOKEN: Optional[str] = None

    # Chatbot provider configuration ("stub" or "bedrock")
    CHAT_PROVIDER: str = "stub"
    BEDROCK_MODEL_ID: str = "amazon.nova-lite-v1:0"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
