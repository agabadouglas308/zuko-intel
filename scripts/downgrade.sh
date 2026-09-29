#!/bin/bash
# Downgrade by one revision. Use with care.
set -e
cd "$(dirname "$0")/.."
source venv312/bin/activate
alembic downgrade -1
