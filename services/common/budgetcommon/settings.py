"""Environment-driven settings, read lazily so tests can set env vars before use."""
import os

_DEV_SECRET = "dev-only-insecure-secret-change-me"


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def app_env() -> str:
    return env("APP_ENV", "dev")


def jwt_secret() -> str:
    secret = env("JWT_SECRET")
    if secret:
        return secret
    if app_env() == "dev":
        return _DEV_SECRET
    # Outside dev we refuse to run with a guessable signing key.
    raise RuntimeError("JWT_SECRET must be set when APP_ENV is not 'dev'")


def jwt_ttl_seconds() -> int:
    return int(env("JWT_TTL_SECONDS", "3600"))


def kafka_bootstrap() -> str | None:
    return env("KAFKA_BOOTSTRAP")


def cors_origins() -> list[str]:
    raw = env("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080")
    return [o.strip() for o in raw.split(",") if o.strip()]
