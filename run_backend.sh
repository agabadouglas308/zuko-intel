#!/bin/bash
source venv312/bin/activate
uvicorn backend.main:app --host 0.0.0.0 --port 8001 --reload
