from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.db import Base, engine
from shared import models  # noqa: F401 -- registers all tables on Base before create_all
from app.routes_auth import router as auth_router

app = FastAPI(title="AUDITO Auth Service")

# NOTE: create_all is idempotent and only creates tables that don't exist.
# In a fuller microservice split each service would own migrations for
# only its own tables (Alembic per service). For now every service that
# talks to Postgres calls this on boot, which is harmless but worth
# tightening later.
Base.metadata.create_all(bind=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)


@app.get("/")
async def health_check():
    return {"status": "auth service active"}
