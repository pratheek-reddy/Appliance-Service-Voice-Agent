#!/usr/bin/env python3
import os
import sys
from pathlib import Path

try:
    import psycopg
except Exception as exc:  # pragma: no cover
    print(f"psycopg is required to seed demo data: {exc}")
    sys.exit(1)


def _should_seed(conn) -> bool:
    try:
        with conn.cursor() as cur:
            cur.execute("select count(*) from technician_service_areas")
            count = cur.fetchone()[0]
            return count == 0
    except Exception:
        return True


def main() -> int:
    database_url = os.getenv("SHS_DATABASE_URL")
    if not database_url:
        print("SHS_DATABASE_URL is not set; skipping seed.")
        return 0

    sql_path = Path(__file__).resolve().parent / "seed_demo_data.sql"
    if not sql_path.exists():
        print(f"Seed file not found: {sql_path}")
        return 1

    sql = sql_path.read_text()

    try:
        with psycopg.connect(database_url, autocommit=True) as conn:
            if not _should_seed(conn):
                print("Seed data already present; skipping.")
                return 0
            print("Seeding demo data...")
            conn.execute(sql)
    except Exception as exc:
        print(f"Seed failed: {exc}")
        return 1

    print("Seed complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
