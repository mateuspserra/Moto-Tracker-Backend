web: gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120
worker: celery -A app.celery_app worker --loglevel=info --concurrency=2
beat: celery -A app.celery_app beat --loglevel=info
