#!/usr/bin/env bash
# Prépare un environnement de développement local (PostgreSQL et Redis déjà installés).
set -euo pipefail
cd "$(dirname "$0")/../backend"
uv sync
uv run alembic upgrade head
uv run pytest
