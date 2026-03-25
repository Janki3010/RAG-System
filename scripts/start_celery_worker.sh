
#!/bin/bash

if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi

if [ -f "$VENV_PATH" ]; then
    source "$VENV_PATH"
else
    echo "Error: Virtual environment not found at $VENV_PATH"
    exit 1
fi

export PYTHONPATH=$(pwd)

CELERY_WORKERS=${MAX_WORKER:-2}

echo "Starting worker for queue: process_embedded_pdf"
source $VENV_PATH
celery -A app.celery_worker.celery_config.celery_app worker \
  --loglevel=info \
  --concurrency=$CELERY_WORKERS \
  -Q pdf_embedded_process