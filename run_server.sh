#!/usr/bin/env bash
# Всегда использует venv проекта (обходит ситуацию, когда в PATH первым стоит системный uvicorn).
set -euo pipefail
cd "$(dirname "$0")"
exec ./venv/bin/python -m uvicorn backend.app:app --reload --host 0.0.0.0 --port 8000 "$@"
