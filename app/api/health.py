from datetime import datetime, timezone

from fastapi import APIRouter, status

from app.config import settings
from app.errors import raise_api_error

router = APIRouter(tags=["health"])


@router.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


@router.get("/ready")
def readiness() -> dict:
    checks: dict = {"repository_backend": settings.repository_backend}
    if settings.repository_backend != "postgres":
        return {"status": "ready", "checks": checks}

    if not settings.database_url:
        raise_api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DB_URL_MISSING",
            "Database URL missing for postgres backend",
        )

    try:
        import psycopg
    except ImportError:
        raise_api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DB_DRIVER_MISSING",
            "psycopg dependency missing",
        )

    try:
        with psycopg.connect(settings.database_url, autocommit=True) as conn:
            db_ok = conn.execute("SELECT 1").fetchone() is not None
            migration_table = conn.execute(
                "SELECT to_regclass('public.schema_migrations')"
            ).fetchone()
            migrations_ok = bool(migration_table and migration_table[0])
    except Exception as exc:
        raise_api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DB_READINESS_FAILED",
            f"Database readiness check failed: {exc}",
        )

    checks["database"] = "ok" if db_ok else "failed"
    checks["schema_migrations_table"] = "ok" if migrations_ok else "missing"
    if not db_ok or not migrations_ok:
        raise_api_error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "READINESS_CHECK_FAILED",
            f"Readiness checks failed: {checks}",
        )
    return {"status": "ready", "checks": checks}
