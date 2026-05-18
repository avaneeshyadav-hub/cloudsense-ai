"""
Application configuration and settings.

Centralises all environment-driven settings (API keys, model names, allowed
origins, MCP server paths, database URL, etc.) using Pydantic BaseSettings so
values are read from environment variables or a .env file automatically.
"""

import warnings
from pathlib import Path

from pydantic_settings import BaseSettings

_DEV_SECRET = "cloudsense-dev-secret-change-in-production"

_ROOT_ENV = Path(__file__).resolve().parent.parent.parent / ".env"


class Settings(BaseSettings):
    app_env: str = "development"

    secret_key: str = _DEV_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expiration_hours: int = 24

    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001"

    database_url: str = ""
    encryption_key: str = ""

    openai_api_key: str = ""
    llm_model_name: str = "gpt-4o"

    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    mcp_aws_server_path: str = "../mcp_servers/aws/server.py"
    mcp_azure_server_path: str = "../mcp_servers/azure/server.py"
    mcp_gcp_server_path: str = "../mcp_servers/gcp/server.py"

    model_config = {"env_file": str(_ROOT_ENV), "extra": "ignore"}

    @property
    def is_dev(self) -> bool:
        return self.app_env == "development"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",")]


settings = Settings()

if not settings.is_dev and settings.secret_key == _DEV_SECRET:
    raise RuntimeError(
        "SECRET_KEY must be changed from the default in non-development environments. "
        "Set SECRET_KEY in .env or environment variables."
    )

if settings.is_dev and settings.secret_key == _DEV_SECRET:
    warnings.warn("Using default SECRET_KEY — not safe for production", stacklevel=1)

if not settings.database_url:
    raise RuntimeError("DATABASE_URL must be set in .env or environment variables.")

if not settings.encryption_key:
    raise RuntimeError(
        "ENCRYPTION_KEY must be set in .env or environment variables. "
        "Generate one: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
    )
