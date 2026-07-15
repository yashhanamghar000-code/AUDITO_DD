FROM python:3.11-slim

WORKDIR /service

COPY services/retrieval/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/retrieval/ .

RUN mkdir -p bm25_cache

EXPOSE 8003

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8003"]
