#!/bin/bash
set -e

# Inicia o Celery worker em background
celery -A app.celery_app worker --loglevel=info --detach

# Inicia o Gunicorn (servidor web)
gunicorn app:app
