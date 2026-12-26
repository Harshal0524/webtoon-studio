from uuid import uuid4, UUID

import httpx
import re

from fastapi import APIRouter, HTTPException, UploadFile, File
from pydantic import BaseModel, ValidationError
from langgraph.types import Command

from fastapi.responses import FileResponse

from app.orchestration.director import (
    open_director,
    STORAGE_DIR,
)


router = APIRouter(
    prefix="/api/production",
    tags=["Production"],
)


class ApprovalRequest(BaseModel):
    approved: bool


@router.post("/start")
async def start_production(
    files: list[UploadFile] = File(...),
):

    if not 1 <= len(files) <= 4:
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
                detail="Unsupported image format.",
            )

        data = await file.read(10 * 1024 * 1024 + 1)

        if not data or len(data) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=400,
                detail="Invalid image size.",
            )

        images.append((file.filename or "panel", data))

    run_id = str(uuid4())

    run_directory = STORAGE_DIR / run_id
    run_directory.mkdir(parents=True, exist_ok=True)

    sources = []

    for index, (filename, data) in enumerate(images, start=1):

        path = run_directory / f"panel_{index}.img"
        path.write_bytes(data)

        sources.append({
            "filename": filename,
            "path": str(path),
        })

    config = {
        "configurable": {"thread_id": run_id}
    }

    try:
        async with open_director() as director:

            await director.ainvoke(
                {
                    "run_id": run_id,
                    "sources": sources,
                    "status": "processing",
                },
                config=config,
            )

            snapshot = await director.aget_state(config)

        return {
            "run_id": run_id,
            "status": snapshot.values["status"],
            "screenplay": snapshot.values["screenplay"],
        }

    except (httpx.HTTPError, ValidationError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Production {run_id} failed: {exc}",
        )


@router.get("/{run_id}")
async def get_production(run_id: UUID):

    config = {
        "configurable": {"thread_id": str(run_id)}
    }

    async with open_director() as director:
        snapshot = await director.aget_state(config)

    if not snapshot.values:
        raise HTTPException(
            status_code=404,
            detail="Production not found.",
        )

    return {
        "run_id": str(run_id),
        "status": snapshot.values.get("status"),
        "screenplay": snapshot.values.get("screenplay"),
        "approved": snapshot.values.get("approved"),
        "character_bible": snapshot.values.get("character_bible"),
        "characters_approved": snapshot.values.get("characters_approved"),
        "character_error": snapshot.values.get("character_error"),
        "art_approved": snapshot.values.get("art_approved"),
        "art_error": snapshot.values.get("art_error"),
        "storyboard": snapshot.values.get("storyboard"),
        "storyboard_approved": snapshot.values.get("storyboard_approved"),
        "storyboard_error": snapshot.values.get("storyboard_error"),
        "keyframes_approved": snapshot.values.get("keyframes_approved"),
    "keyframe_error": snapshot.values.get("keyframe_error"),
    }

@router.post("/{run_id}/review")
async def review_production(
    run_id: UUID,
    request: ApprovalRequest,
):

    config = {
        "configurable": {"thread_id": str(run_id)}
    }

    async with open_director() as director:

        snapshot = await director.aget_state(config)

        if not snapshot.values:
            raise HTTPException(
                status_code=404,
                detail="Production not found.",
            )

        if not any(task.interrupts for task in snapshot.tasks):
            raise HTTPException(
                status_code=409,
                detail="Production is not awaiting review.",
            )

        await director.ainvoke(
            Command(resume=request.approved),
            config=config,
        )

        snapshot = await director.aget_state(config)
    return {
        "run_id": str(run_id),
        "status": snapshot.values.get("status"),
        "screenplay": snapshot.values.get("screenplay"),
        "approved": snapshot.values.get("approved"),
        "character_bible": snapshot.values.get("character_bible"),
        "characters_approved": snapshot.values.get("characters_approved"),
        "character_error": snapshot.values.get("character_error"),
        "art_approved": snapshot.values.get("art_approved"),
        "art_error": snapshot.values.get("art_error"),
        "storyboard": snapshot.values.get("storyboard"),
        "storyboard_approved": snapshot.values.get("storyboard_approved"),
        "storyboard_error": snapshot.values.get("storyboard_error"),
        "keyframes_approved": snapshot.values.get("keyframes_approved"),
        "keyframe_error": snapshot.values.get("keyframe_error"),
    }

@router.get("/{run_id}/characters/{character_id}/image")
async def get_character_image(
    run_id: UUID,
    character_id: str,
):

    if not re.fullmatch(
        r"char_[0-9]{3,}",
        character_id,
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid character ID.",
        )

    image_path = (
        STORAGE_DIR
        / str(run_id)
        / "characters"
        / f"{character_id}.png"
    )

    if not image_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Character image not found.",
        )

    return FileResponse(
        path=image_path,
        media_type="image/png",
    )

@router.get("/{run_id}/shots/{shot_id}/keyframe")
async def get_keyframe(
    run_id: UUID,
    shot_id: str,
):

    if not re.fullmatch(
        r"shot_[0-9]{3,}",
        shot_id,
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid shot ID.",
        )

    image_path = (
        STORAGE_DIR
        / str(run_id)
        / "keyframes"
        / f"{shot_id}.png"
    )

    if not image_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Keyframe not found.",
        )

    return FileResponse(
        path=image_path,
        media_type="image/png",
    )