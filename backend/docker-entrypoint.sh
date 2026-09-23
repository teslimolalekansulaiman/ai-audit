#!/bin/sh
# Start the API. Nothing else, by default.
#
# This used to run `alembic upgrade head` and seed demo data on every container
# start, which is right for one machine and wrong for a platform that starts
# containers concurrently: several instances racing the same migration is a
# lock fight at best, and seeding demonstration taxpayers is not a decision a
# startup script should be making about a real database.
#
# Migrations now run once, deliberately, before traffic is shifted - as a Cloud
# Run job, a Cloud Build step, or RUN_MIGRATIONS=1 here for a single local
# container. The seed is opt-in for the same reason.
set -e

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "Running migrations..."
    alembic upgrade head
fi

if [ "${SEED_DEMO_DATA:-0}" = "1" ]; then
    echo "Seeding demo data (each case skipped if already present)..."
    python -m app.seed
fi

exec "$@"
