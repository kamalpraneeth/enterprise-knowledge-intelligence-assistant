"""
Application configuration via environment variables.
Uses pydantic-settings for validation and type safety.
Groq Free Tier is the primary LLM provider; Google Gemini is optional.
"""
import json
from typing import Any, List
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_INSECURE_SECRET_KEYS = {
    "",
    "change-this-secret-key-in-production-min-32-chars",
    "your-secret-key-min-32-chars-change-in-production",
    "secret",
    "changeme",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App & Security
    APP_ENV: str = "development"
    APP_VERSION: str = "3.0.0"
    SECRET_KEY: str = "change-this-secret-key-in-production-min-32-chars"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALLOW_SELF_REGISTRATION: bool = True
    ENABLE_DEMO_SEED: bool = True
    PUBLIC_DEMO_MODE: bool = True
    DEMO_ADMIN_PASSWORD: str = "AdminPass123!"
    DEMO_KM_PASSWORD: str = "KMPass123!"
    DEMO_EMPLOYEE_PASSWORD: str = "EmployeePass123!"

    # Database (PostgreSQL + pgvector, Neon-compatible)
    DATABASE_URL: str = "postgresql+asyncpg://ekia_user:ekia_password@localhost:5432/ekia_db"
    SYNC_DATABASE_URL: str = "postgresql://ekia_user:ekia_password@localhost:5432/ekia_db"

    # Primary LLM Provider (Groq Free Tier — verified active production models)
    LLM_PROVIDER: str = "groq"  # groq | gemini | fake
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_FALLBACK_MODEL: str = "qwen/qwen3.8-27b"

    # Optional LLM / Free Embedding Provider (Google Gemini via google-genai)
    GOOGLE_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Optional Explicit Model Override & Shared LLM Parameters
    LLM_MODEL: str = ""
    LLM_TEMPERATURE: float = 0.1
    LLM_MAX_TOKENS: int = 1024
    LLM_TIMEOUT: float = 45.0
    LLM_MAX_RETRIES: int = 3

    # Embedding Configuration (Decoupled from LLM provider; Groq has no embedding API)
    EMBEDDING_PROVIDER: str = "auto"  # auto | gemini | huggingface | local_tfidf | fake
    EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSION: int = 768
    HF_API_TOKEN: str = ""
    HF_EMBEDDING_MODEL: str = "BAAI/bge-base-en-v1.5"

    # RAG, Prompt Engineering & Agent Orchestration
    PROMPT_VERSION: str = "answer_v2"
    AGENT_ORCHESTRATOR: str = "langgraph"  # langgraph | custom
    CHUNK_SIZE: int = 300
    CHUNK_OVERLAP: int = 50
    TOP_K_RETRIEVAL: int = 6
    SIMILARITY_THRESHOLD: float = 0.30
    HYBRID_SEARCH_ENABLED: bool = True
    CONVERSATION_MEMORY_TURNS: int = 4
    MAX_AGENT_STEPS: int = 6

    # File Upload
    MAX_FILE_SIZE_MB: int = 10
    ALLOWED_EXTENSIONS: str = "pdf,txt,docx,md,csv"

    # CORS
    CORS_ORIGINS: Any = "http://localhost:3000,http://localhost:3001"

    # Rate Limiting & Persistent Quotas
    RATE_LIMIT_PER_MINUTE: int = 20
    DEMO_DAILY_REQUEST_LIMIT: int = 30
    GLOBAL_DAILY_LLM_REQUEST_LIMIT: int = 800
    GLOBAL_DAILY_TOKEN_LIMIT: int = 180000

    # Logging
    LOG_LEVEL: str = "INFO"

    @model_validator(mode="after")
    def validate_and_normalize(self) -> "Settings":
        # Normalize Gemini API key alias
        if not self.GOOGLE_API_KEY and self.GEMINI_API_KEY:
            self.GOOGLE_API_KEY = self.GEMINI_API_KEY

        # Enforce strong SECRET_KEY in production
        if self.APP_ENV.lower() == "production":
            if self.SECRET_KEY.strip() in _INSECURE_SECRET_KEYS or len(self.SECRET_KEY.strip()) < 32:
                raise ValueError(
                    "SECURITY ERROR: A strong random SECRET_KEY (>= 32 characters) is mandatory when APP_ENV=production."
                )
        return self

    @property
    def is_production(self) -> bool:
        """Return True when running in production environment."""
        return self.APP_ENV.lower().strip() in ("production", "prod")

    @property
    def active_llm_model(self) -> str:
        """Resolve the active LLM model name based on configured provider."""
        if self.LLM_MODEL and self.LLM_MODEL.strip():
            return self.LLM_MODEL.strip()
        provider = self.LLM_PROVIDER.lower().strip()
        if provider == "groq":
            return self.GROQ_MODEL
        if provider == "gemini":
            return self.GEMINI_MODEL
        return "fake-deterministic-llm"

    @property
    def resolved_embedding_provider(self) -> str:
        """Resolve effective embedding provider without mixing fake vectors in prod."""
        if self.APP_ENV.lower() == "test":
            return "fake"
        p = self.EMBEDDING_PROVIDER.lower().strip()
        if p != "auto":
            return p
        if self.GOOGLE_API_KEY and not self.GOOGLE_API_KEY.startswith("your-"):
            return "gemini"
        if self.HF_API_TOKEN and not self.HF_API_TOKEN.startswith("your-"):
            return "huggingface"
        return "local_tfidf"

    @property
    def cors_origins_list(self) -> List[str]:
        v = self.CORS_ORIGINS
        if isinstance(v, list):
            return [str(o).strip() for o in v if str(o).strip()]
        if isinstance(v, str):
            v_strip = v.strip()
            if v_strip.startswith("[") and v_strip.endswith("]"):
                try:
                    parsed = json.loads(v_strip)
                    if isinstance(parsed, list):
                        return [str(o).strip() for o in parsed if str(o).strip()]
                except Exception:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return ["http://localhost:3000", "http://localhost:3001"]

    @property
    def allowed_extensions_list(self) -> List[str]:
        return [ext.strip().lower() for ext in self.ALLOWED_EXTENSIONS.split(",") if ext.strip()]

    @property
    def max_file_size_bytes(self) -> int:
        return self.MAX_FILE_SIZE_MB * 1024 * 1024


settings = Settings()
