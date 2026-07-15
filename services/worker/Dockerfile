# Build this with the REPO ROOT as context (see docker-compose.yml).
FROM python:3.11-slim

WORKDIR /service

COPY services/worker/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ ./shared/
COPY services/worker/ .

CMD ["celery", "-A", "celery_app.celery_app", "worker", "--loglevel=info", "--concurrency=3"]
