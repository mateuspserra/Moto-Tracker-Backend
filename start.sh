#!/bin/bash
set -e

ROLE="${APP_PROCESS_ROLE:-web}"

case "$ROLE" in
  worker)
    exec celery -A app.celery_app worker --loglevel=info --concurrency="${CELERY_CONCURRENCY:-2}"
    ;;
  beat)
    exec celery -A app.celery_app beat --loglevel=info
    ;;
  *)
    if [ "${RUN_DB_UPGRADE_ON_START:-true}" = "true" ]; then
      echo "[startup] running flask db upgrade"
      flask --app app.py db upgrade
    fi
    exec gunicorn app:app \
      --bind "0.0.0.0:${PORT:-5000}" \
      --workers "${GUNICORN_WORKERS:-2}" \
      --timeout "${GUNICORN_TIMEOUT:-120}"
    ;;
esac
