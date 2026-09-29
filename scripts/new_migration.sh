#!/bin/bash
# Create a new migration from the diff between models and DB.
# Usage: scripts/new_migration.sh "add_column_to_missions"
set -e
if [ -z "$1" ]; then
    echo "Usage: $0 <migration_name>"
    exit 1
fi
cd "$(dirname "$0")/.."
source venv312/bin/activate
alembic revision --autogenerate -m "$1"
echo "Review the generated file in alembic/versions/ before applying."
