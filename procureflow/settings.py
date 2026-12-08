"""Configuration for the private synthetic deployment."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PROCUREFLOW_", env_file=".env", extra="ignore")

    database_url: SecretStr
    oidc_issuer: str
    oidc_jwks_url: str | None = None
    oidc_token_url: str | None = None
    api_audience: str = "procureflow-api"
    api_client_id: str = "procureflow-ui"
    mcp_audience: str = "procureflow-mcp"
    mcp_url: str = "http://127.0.0.1:8001/mcp"
    mcp_resource_url: str = "http://127.0.0.1:8001/mcp"
    mcp_allowed_hosts: str = "mcp:*,localhost:*,127.0.0.1:*"
    mcp_client_id: str = "procureflow-agent"
    mcp_client_secret: SecretStr | None = None
    policy_embedding_model: str = "word-tfidf-v1"
    policy_index_dir: Path | None = None
    policy_local_files_only: bool = False
    model_provider: Literal["ollama", "openai", "llamacpp"] = "ollama"
    model_name: str | None = None
    ollama_base_url: str | None = None
    llamacpp_base_url: str | None = None
    trace_model: bool = False

    @property
    def authorization_url(self) -> str:
        return f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/auth"

    @property
    def public_token_url(self) -> str:
        return f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/token"

    @property
    def token_url(self) -> str:
        return self.oidc_token_url or self.public_token_url

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/certs"
