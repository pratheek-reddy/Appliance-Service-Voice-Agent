#!/usr/bin/env sh

set -e

if [ "${SHS_REPOSITORY_BACKEND}" = "postgres" ] || [ -n "${SHS_DATABASE_URL}" ]; then
  echo "Running migrations..."
  attempt=0
  until python scripts/migrate.py; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 10 ]; then
      echo "Migrations failed after ${attempt} attempts."
      exit 1
    fi
    echo "Migration attempt ${attempt} failed. Retrying in 2s..."
    sleep 2
  done

  if [ "${SHS_SEED_DEMO_DATA}" = "true" ] || [ "${SHS_SEED_DEMO_DATA}" = "TRUE" ]; then
    echo "Seeding demo data..."
    python scripts/seed_demo_data.py
  fi
fi

exec "$@"
