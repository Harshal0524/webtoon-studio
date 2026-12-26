"""Local studio only. Set WEBTOON_MEMORY_DB to override the SQLite path."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.services.series_memory import Memory

router = APIRouter(prefix="/api/memory", tags=["Series memory"])


def database():
    path = Path(os.getenv("WEBTOON_MEMORY_DB", "~/.local/share/webtoon-studio/memory.sqlite3")).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return Memory(path)


class Proposal(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1, extra="forbid")
    subject: str
    predicate: str
    obj: str
    start: int = Field(ge=1)
    source: str
    origin: Literal["canon", "inferred", "adaptation"] = "canon"
    end: int | None = Field(default=None, ge=2)


class Review(BaseModel):
    reviewer: str = Field(pattern=r"\S")
    replaces: int | None = None


@router.post("/{series}/facts", status_code=201)
def propose(series: str, fact: Proposal):
    memory = database()
    with closing(memory.db):
        try:
            return {"id": memory.propose(series, **fact.model_dump())}
        except (ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(422, "Check series and episode range") from exc


@router.get("/{series}/pending")
def pending(series: str):
    memory = database()
    with closing(memory.db):
        return memory.pending(series)


@router.post("/facts/{fact_id}/approve")
def approve(fact_id: int, review: Review):
    memory = database()
    with closing(memory.db):
        try:
            memory.approve(fact_id, **review.model_dump())
        except (ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"approved": fact_id}


@router.get("/{series}/episodes/{episode}")
def snapshot(series: str, episode: int):
    if episode < 1:
        raise HTTPException(422, "Expected a positive episode")
    memory = database()
    with closing(memory.db):
        return memory.snapshot(series, episode)


@router.get("/{series}/dashboard")
def dashboard(series: str):
    """Review-only history. Production context still uses the episode snapshot."""
    memory = database()
    with closing(memory.db) as db:
        return [dict(row) for row in db.execute(
            "SELECT * FROM series_fact WHERE series=? ORDER BY start, id", (series,)
        )]


@router.delete("/{series}/pending/{fact_id}")
def discard(series: str, fact_id: int):
    memory = database()
    with closing(memory.db) as db, db:
        result = db.execute(
            "DELETE FROM series_fact WHERE series=? AND id=? AND reviewer IS NULL",
            (series, fact_id),
        )
        if not result.rowcount:
            raise HTTPException(409, "Proposal no longer pending")
        return {"discarded": fact_id}
