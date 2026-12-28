#!/bin/sh
# Build the web app into web/ (served by the API) and update the database tables.
set -e
(cd frontend && npm ci && NEXT_OUTPUT=export NEXT_PUBLIC_API_URL= npm run build)
rm -rf web && cp -R frontend/out web
python -m alembic upgrade head
