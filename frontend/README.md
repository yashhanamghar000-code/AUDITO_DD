# Frontend (integration notes)

Your existing frontend app lives in `frontend_audito/` — copied over as-is,
unchanged. What changed is the backend: it used to be one FastAPI app on
one port; now it's 4 separate services on 4 ports. Update your frontend's
API base URLs accordingly.

## Base URLs (local dev, per docker-compose.yml)

| Service   | URL                     | Handles |
|-----------|-------------------------|---------|
| auth      | http://localhost:8001   | register, login, me, logout |
| ingestion | http://localhost:8002   | upload, upload status, file listing/delete |
| llm       | http://localhost:8004   | chat, conversations, chat history, session clear |

(`retrieval` on 8003 is internal-only — the frontend never calls it directly.)

In production you'd normally put a reverse proxy / API gateway in front of
these three and give the frontend ONE base URL that routes `/api/auth/*` to
auth, `/api/upload*` and `/api/documents/*` to ingestion, and everything
else to llm — but for local dev, three base URLs is simplest.

## Auth (-> port 8001)
- `POST /api/auth/register` - `{ name, email, password }` -> `{ token, user }`
- `POST /api/auth/login` - `{ email, password }` -> `{ token, user }`
- `GET /api/auth/me` - header `Authorization: Bearer <token>` -> current user
- `POST /api/auth/logout` - clears client-side token (stateless JWT)

Store the returned `token` and send it as `Authorization: Bearer <token>`
on every call to every service below.

## Documents (-> port 8002)
- `POST /api/upload` - multipart form: `file`, `session_id` (+ auth header)
  -> `{ status: "queued", task_id, file_id }`
- `GET /api/upload/status/{task_id}` (+ auth header) -> `{ state, ... }` -
  poll this to drive a "parsing..." UI; `state` is one of `PENDING`,
  `PARSING`, `EMBEDDING`, `SUCCESS`, `FAILURE`
- `GET /api/conversations/{session_id}/files` (+ auth header) -> `{ files: [...] }`
- `DELETE /api/documents/{file_id}` (+ auth header) -> removes one uploaded file

## Chat (-> port 8004)
- `POST /api/chat` - form fields: `query`, `session_id`, optional
  `file_ids` (comma-separated) (+ auth header)
  -> `{ status, response, sub_queries_used, follow_up_questions, citations }`
- `GET /api/conversations` (+ auth header) -> `{ conversations: [...] }`
- `GET /api/chat/history/{user_id}/{session_id}` (+ auth header) -> `{ history: [...] }`
- `DELETE /api/session/{session_id}` (+ auth header) -> clears vectors + history
  for that session

`session_id` is any string your frontend generates per chat thread (e.g. a
UUID created when the user starts a new chat). It scopes both document
retrieval and history, so two sessions for the same user never see each
other's documents.

## What actually changed vs. the old contract
Nothing in the request/response shapes changed - only which port each
call goes to. If your frontend currently has one `API_BASE_URL` constant,
split it into `AUTH_URL`, `INGESTION_URL`, and `LLM_URL`.
