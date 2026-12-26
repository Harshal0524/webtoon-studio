import logging
import sqlite3

from app.agents.memory import extract, queue
from app.api.memory import database, snapshot
from app.services.gpu_scheduler import GPUUnavailable
from starlette.concurrency import run_in_threadpool
import httpx

from fastapi import APIRouter, File, UploadFile, HTTPException
from pydantic import ValidationError

from app.agents.story import StoryAgent


router = APIRouter(
    prefix="/api/agents/story",
    tags=["Agents"],
)

story_agent = StoryAgent()

MAX_PANELS = 4
MAX_FILE_SIZE = 10 * 1024 * 1024


@router.post("/run")
async def run_story_agent(
    files: list[UploadFile] = File(...),
    series: str | None = None,
    episode: int | None = None,
):

    if not 1 <= len(files) <= MAX_PANELS:
        raise HTTPException(
            status_code=400,
            detail="Upload between 1 and 4 panels.",
        )

    images = []

    for file in files:

        if file.content_type not in [
            "image/png",
            "image/jpeg",
            "image/webp",
        ]:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported format: {file.filename}",
            )

        image_data = await file.read(MAX_FILE_SIZE + 1)

        if not image_data or len(image_data) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid file size: {file.filename}",
            )

        images.append(
            (file.filename or "panel", image_data)
        )

    try:
        if series is None and episode is None:
            return await story_agent.run(images)
        if not series or episode is None:
            raise HTTPException(422, "Supply both series and episode")
        facts = await run_in_threadpool(snapshot, series, episode)
        result = await story_agent.run(images, facts=facts)
        try:
            panels = result["panels"]
            batch = await extract(panels, facts)
            proposals = await run_in_threadpool(
                lambda: queue(database(), series, episode, panels, batch)
            )
            result["memory"] = {"status": "awaiting_review" if proposals else "unchanged",
                                "proposals": proposals}
        except (ValueError, httpx.HTTPError, GPUUnavailable, sqlite3.Error, OSError, KeyError):
            logging.getLogger(__name__).warning("Memory extraction failed", exc_info=True)
            result["memory"] = {"status": "failed", "proposals": []}
        return result

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"AI service error: {exc}",
        )

    except ValidationError:
        raise HTTPException(
            status_code=502,
            detail="The AI generated an invalid screenplay.",
        )
