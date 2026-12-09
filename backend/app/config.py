from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT_SECRET = "change-me-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "mysql+pymysql://taskflow:taskflow@localhost:3306/taskflow"
    jwt_secret: str = INSECURE_DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    cors_origins: str = "*"

    # Run Alembic migrations on startup (guarded by a database lock so replicas don't race).
    auto_migrate: bool = True

    # Account lockout after repeated wrong passwords.
    lockout_threshold: int = 5
    lockout_minutes: int = 15

    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    def validate_for_runtime(self) -> None:
        """Refuse to start in production with a weak or placeholder signing secret."""
        if self.is_production and ("change-me" in self.jwt_secret.lower() or len(self.jwt_secret) < 32):
            raise RuntimeError(
                "JWT_SECRET must be a random string of at least 32 characters when ENVIRONMENT=production. "
                "Generate one with: openssl rand -hex 32"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
