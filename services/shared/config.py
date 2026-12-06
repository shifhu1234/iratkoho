from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Iratkohó"
    app_version: str = "0.2.0"
    app_env: str = "development"
    log_level: str = "INFO"
    simulate_failure_enabled: bool = True

    # PostgreSQL
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_user: str = "iratkoho"
    postgres_password: str = "CHANGE_ME_LOCAL_POSTGRES_PASS"
    postgres_db: str = "iratkoho"
    database_url: str | None = None

    # Redis
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = "CHANGE_ME_LOCAL_REDIS_PASS"
    redis_db: int = 0
    redis_url: str | None = None

    # MinIO / S3
    minio_endpoint: str = "minio:9000"
    minio_root_user: str = "iratkoho_minio"
    minio_root_password: str = "CHANGE_ME_LOCAL_MINIO_PASS"
    minio_secure: bool = False
    minio_bucket_uploads: str = "iratkoho-uploads"
    minio_bucket_outputs: str = "iratkoho-outputs"

    # Upload limits & retry defaults
    max_upload_size_mb: int = 25
    default_max_retries: int = 3

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def computed_redis_url(self) -> str:
        if self.redis_url:
            return self.redis_url
        if self.redis_password:
            return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/{self.redis_db}"
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
