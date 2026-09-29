#!/bin/bash
# Apply all pending migrations to the database.
set -e
cd "$(dirname "$0")/.."
source venv312/bin/activate
alembic upgrade head
echo "Migrations applied."
