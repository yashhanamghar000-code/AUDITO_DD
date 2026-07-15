# AUDITO — microservice architecture

This is your original AUDITO-base monolith (`backend/app/`), split into 5
independent services that talk to each other over HTTP + Redis instead of
Python imports. No new business logic was invented — every rule, prompt,
bug-fix comment, and workaround from your original code is preserved
exactly; only the file boundaries and call paths changed.

```
AUDITO/
├── frontend/
│   ├── frontend_audito/     # your actual frontend app, unchanged
│   └── README.md            # updated API contract (ports 8001/8002/8004)
│
├── shared/                  # imported by auth, ingestion, llm, worker
│   ├── db.py                 # Postgres engine/session (see note below)
│   ├── models.py              # User, Conversation, ChatMessage, UploadedFile
│   ├── history.py              # all the DB read/write helper functions
│   ├── security.py              # JWT create/verify + password hashing
│   └── schemas.py                # pydantic request/response models
│
├── services/
│   ├── auth/            # :8001 — register/login/me/logout
│   ├── ingestion/        # :8002 — public /api/upload + internal /parse
│   │   └── app/
│   │       ├── parser/    # pdf/docx/text/image parsing, dispatched by ext
│   │       ├── ocr/        # tesseract OCR, shared by pdf + image parsers
│   │       └── chunking/    # RecursiveCharacterTextSplitter logic
│   ├── retrieval/        # :8003 — INTERNAL ONLY, not published to host
│   │   ├── qdrant.py       # dense vector store (was vectorstore.py)
│   │   ├── retriever.py     # hybrid search + BM25, calls qdrant.py + reranker.py
│   │   └── reranker.py       # cross-encoder, loaded once at boot
│   ├── llm/              # :8004 — public /api/chat, LangGraph orchestration
│   │   ├── prompts/        # system prompts, extracted verbatim from workflow.py
│   │   ├── generator.py      # decompose + generate LLM calls
│   │   └── workflow.py        # LangGraph state machine, calls retrieval over HTTP
│   └── worker/           # no port — Celery consumer
│       └── tasks.py        # calls ingestion's /parse, then retrieval's /ingest
│
├── docker-compose.yml
└── .env.example          # one shared .env read by every service
```

## Who calls whom

```
Frontend
  ├──> auth       (register/login/me)
  ├──> ingestion  ──enqueue──> Redis ──> worker
  │                                        ├──> ingestion  (/parse)
  │                                        └──> retrieval  (/ingest)
  └──> llm        ──> retrieval (/search, hybrid search + rerank)
```

- **ingestion** and **llm** are the only services the frontend talks to
  besides auth. **retrieval** is never exposed to the internet — it's
  reachable only on the docker-compose internal network.
- **worker** doesn't import ingestion's or retrieval's code at all. It
  only knows their HTTP URLs and Celery task names. That's what makes
  these independently deployable services rather than one app split
  across folders.

## Running it

```bash
cd AUDITO
cp .env.example .env   # fill in MY_API_KEY, AZURE_OPENAI_ENDPOINT, JWT_SECRET_KEY, etc.
docker compose up --build
```

| Service   | URL                     |
|-----------|-------------------------|
| auth      | http://localhost:8001   |
| ingestion | http://localhost:8002   |
| llm       | http://localhost:8004   |
| Postgres  | localhost:5432          |
| Qdrant    | localhost:6333          |
| Redis     | localhost:6379          |

Scale the worker independently once you have real load:
```bash
docker compose up --scale worker=3
```
That's the actual point of this split — you can now scale ingestion/worker
(CPU-heavy parsing) completely separately from llm (API-call-bound) or
retrieval (embedding-model-bound), instead of one container doing all of it.

## Honest trade-offs I did NOT fully solve (flagging, not hiding)

1. **Shared Postgres, not per-service databases.** `shared/db.py` and
   `shared/models.py` are imported by 4 different services, all pointing
   at the same Postgres instance. True microservice data-ownership means
   auth owns a users DB nobody else touches directly, ingestion owns its
   own files DB, etc., with services calling each other's APIs instead of
   querying each other's tables. I kept one shared DB because splitting it
   requires designing new inter-service APIs just to ask "does this user
   exist" — a real next step, not something to fake with more folders.

2. **No API gateway.** The frontend currently calls 3 different ports
   directly (8001/8002/8004). A gateway (nginx, Kong, or even a thin
   FastAPI reverse proxy) in front of all of them, giving the frontend one
   base URL, is the natural next addition — I didn't add one since it's a
   new piece of infrastructure, not a refactor of code you already had.

3. **Every service still calls `Base.metadata.create_all()` on boot.**
   Harmless (idempotent) but means 4 services all touch schema creation.
   Real fix is Alembic migrations owned by one service (probably auth,
   since it's simplest), run once, with other services just connecting.

4. **No retries on inter-service HTTP calls.** If retrieval is mid-restart
   when worker calls `/ingest`, that upload just fails — there's no retry/
   backoff. Fine for a single-machine dev setup, worth adding
   (`tenacity` or Celery's own task retry) before this sees real traffic.

None of these are silent — this README says so, and I'd rather you know
exactly what's still monolithic-in-spirit than have you find out the hard
way at 2am.

## Your TODO items, now mapped onto services

| Item | Where it lives now |
|------|---------------------|
| Auth, JWT | `services/auth/`, `shared/security.py` |
| Upload API | `services/ingestion/app/main.py` |
| Parsing (OCR, pdfplumber) | `services/ingestion/app/parser/`, `.../ocr/` |
| Chunking | `services/ingestion/app/chunking/` |
| Embedding + vector store | `services/retrieval/retriever.py`, `.../qdrant.py` |
| Reranking | `services/retrieval/reranker.py` |
| Worker / Redis queue | `services/worker/` (now actually wired in — this was the unfinished piece in AUDITO-base) |
| LangGraph / chat orchestration | `services/llm/workflow.py` |
| System prompts | `services/llm/prompts/system_prompts.py` |
| Postgres models, chat history | `shared/models.py`, `shared/history.py` |
| UI | `frontend/frontend_audito/` (untouched) |
