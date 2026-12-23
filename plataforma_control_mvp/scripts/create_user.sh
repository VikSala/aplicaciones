#!/usr/bin/env bash
set -euo pipefail
docker compose exec api python -m app.create_user
