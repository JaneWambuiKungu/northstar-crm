#!/usr/bin/env bash
# Azure App Service start command (set in infra/main.bicep as appCommandLine).
# 1. Bring the database structure up to date. Migrations are safe to run on
#    every start: Alembic skips steps that are already applied.
# 2. Start the production web server. Workers = 2 x CPU + 1 for the B1 plan.
set -euo pipefail
flask db upgrade
exec gunicorn --bind "0.0.0.0:${PORT:-8000}" --workers 3 --timeout 60 \
  --access-logfile - --error-logfile - wsgi:app
