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
    exec gunicorn app:app \
      --bind "0.0.0.0:${PORT:-5000}" \
      --workers "${GUNICORN_WORKERS:-2}" \
      --timeout "${GUNICORN_TIMEOUT:-120}"
    ;;
esac
