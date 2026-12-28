#!/bin/sh
# Build the web app into web/ (served by the API) and update the database tables.
set -e
(cd frontend && npm ci && NEXT_OUTPUT=export NEXT_PUBLIC_API_URL= npm run build)
rm -rf web && cp -R frontend/out web
if [ -n "$DATABASE_URL" ]; then
  python -m alembic upgrade head
else
  echo "DATABASE_URL is not set: add a database, then redeploy."
fi
