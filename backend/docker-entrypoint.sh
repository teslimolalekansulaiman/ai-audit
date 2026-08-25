#!/bin/sh
# Bring the schema up to date and load demo data before serving.
# The seed is a no-op once the database already holds cases.
set -e

echo "Running migrations..."
alembic upgrade head

echo "Seeding demo data (skipped if already present)..."
python -m app.seed

exec "$@"
