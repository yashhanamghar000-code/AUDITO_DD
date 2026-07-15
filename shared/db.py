"""
Shared Postgres engine/session factory.

Every service in this project (auth, ingestion, worker, llm) currently
points at the SAME Postgres instance, using this same file. That's a
deliberate, honest trade-off for this stage of the project — true
per-service database ownership (auth owns its own users DB, ingestion
owns its own files DB, etc., with no service directly querying another's
tables) is the "correct" microservice pattern, but it also means every
cross-service read needs a network call instead of a SQL join, which is
a lot of extra plumbing for a project this size.

Next step when you're ready: split `models.py` so each service only
imports the tables it actually owns, and give services that need another
service's data an HTTP endpoint to ask for it instead of a shared engine.
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency — use in any service's route with Depends(get_db)."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
