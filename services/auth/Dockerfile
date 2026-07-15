# Build this with the REPO ROOT as context (see docker-compose.yml),
# not this folder, because it needs to copy in shared/ as well.
FROM python:3.11-slim

WORKDIR /service

COPY services/auth/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ ./shared/
COPY services/auth/app/ ./app/

EXPOSE 8001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
