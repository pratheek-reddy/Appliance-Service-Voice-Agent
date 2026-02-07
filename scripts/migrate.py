#!/usr/bin/env python3
from __future__ import annotations

import os
from pathlib import Path

try:
    import psycopg
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "psycopg is required. Install dependencies with: pip install \".[dev]\""
    ) from exc


ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "migrations"


def ensure_schema_migrations_table(conn: psycopg.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            filename TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )


def applied_migrations(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute("SELECT filename FROM schema_migrations").fetchall()
    return {row[0] for row in rows}


def apply_migration(conn: psycopg.Connection, filename: str, sql: str) -> None:
    with conn.transaction():
        conn.execute(sql)
        conn.execute(
            "INSERT INTO schema_migrations (filename) VALUES (%s)",
            (filename,),
        )


def main() -> int:
    database_url = os.getenv("SHS_DATABASE_URL")
    if not database_url:
        raise SystemExit("SHS_DATABASE_URL is required to run migrations.")

    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        print("No migration files found.")
        return 0

    with psycopg.connect(database_url, autocommit=True) as conn:
        ensure_schema_migrations_table(conn)
        done = applied_migrations(conn)

        pending = [file for file in files if file.name not in done]
        if not pending:
            print("No pending migrations.")
            return 0

        for file in pending:
            sql = file.read_text(encoding="utf-8")
            apply_migration(conn, file.name, sql)
            print("Applied", file.name)

    print("Migrations complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
