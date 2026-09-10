#!/bin/bash
set -e

echo "[1/3] Starting PostgreSQL..."
docker start zuko_postgres 2>/dev/null || docker-compose up -d

echo "[2/3] Activating virtual environment..."
cd "$(dirname "$0")"
source venv312/bin/activate

echo "[3/3] Starting backend..."
./run_backend.sh
