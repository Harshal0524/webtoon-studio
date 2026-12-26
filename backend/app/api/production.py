from uuid import uuid4, UUID
import asyncio

import httpx
import re

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field, ValidationError
from langgraph.types import Command

from fastapi.responses import FileResponse

from app.services.character_assets import (character_path, check_png, atomic_bytes,
                                           apply_design_choices, design_options, approved_record, library_path)

from app.orchestration.director import (
    open_director,
    STORAGE_DIR,
    CHARACTER_LIBRARY,
)


router = APIRouter(
    prefix="/api/production",
    tags=["Production"],
)


review_lock = asyncio.Lock()


class ApprovalRequest(BaseModel):
    approved: bool
    reuse_designs: dict[str, str] = Field(default_factory=dict, max_length=64)


@router.post("/start")
async def start_production(
    files: list[UploadFile] = File(...),
    series: str = Form(default="", max_length=120),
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
                    "series": series.strip(),
                    "sources": sources,
                    "status": "processing",
                },
                config=config,
            )

            snapshot = await director.aget_state(config)

        return {
            "run_id": run_id,
            "series": snapshot.values.get("series", ""),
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
        "series": snapshot.values.get("series", ""),
        "status": snapshot.values.get("status"),
        "screenplay": snapshot.values.get("screenplay"),
        "approved": snapshot.values.get("approved"),
        "character_bible": snapshot.values.get("character_bible"),
        "characters_approved": snapshot.values.get("characters_approved"),
        "character_error": snapshot.values.get("character_error"),
        "art_approved": snapshot.values.get("art_approved"),
        "art_error": snapshot.values.get("art_error"),
        "asset_warning": snapshot.values.get("asset_warning"),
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

    async with review_lock, open_director() as director:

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

        resume = request.approved
        if request.reuse_designs:
            if not request.approved or snapshot.values.get("status") != "awaiting_character_review":
                raise HTTPException(409, "Existing designs may only be selected when approving characters")
            try:
                bible = apply_design_choices(CHARACTER_LIBRARY, snapshot.values.get("series", ""),
                                             snapshot.values["character_bible"], request.reuse_designs)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            resume = {"approved": True, "character_bible": bible}

        await director.ainvoke(
            Command(resume=resume),
            config=config,
        )

        snapshot = await director.aget_state(config)
    return {
        "run_id": str(run_id),
        "series": snapshot.values.get("series", ""),
        "status": snapshot.values.get("status"),
        "screenplay": snapshot.values.get("screenplay"),
        "approved": snapshot.values.get("approved"),
        "character_bible": snapshot.values.get("character_bible"),
        "characters_approved": snapshot.values.get("characters_approved"),
        "character_error": snapshot.values.get("character_error"),
        "art_approved": snapshot.values.get("art_approved"),
        "art_error": snapshot.values.get("art_error"),
        "asset_warning": snapshot.values.get("asset_warning"),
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

@router.get("/{run_id}/characters/{character_id}/references/{view}")
async def get_character_reference(run_id: UUID, character_id: str, view: str):
    try:
        path = character_path(STORAGE_DIR / str(run_id) / "characters", character_id, view)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not path.is_file():
        raise HTTPException(404, "Character reference not found")
    return FileResponse(path=path, media_type="image/png")


async def replacement_png(file: UploadFile):
    if file.content_type != "image/png":
        raise HTTPException(400, "Select a PNG image")
    data = await file.read(10 * 1024 * 1024 + 1)
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "PNG must be between 1 byte and 10 MiB")
    try:
        return check_png(data)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, "Invalid or oversized PNG") from exc


@router.post("/{run_id}/characters/{character_id}/references/{view}")
async def replace_reference(run_id: UUID, character_id: str, view: str, file: UploadFile = File(...)):
    data = await replacement_png(file)
    try:
        path = character_path(STORAGE_DIR / str(run_id) / "characters", character_id, view)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    async with review_lock, open_director() as director:
        state = (await director.aget_state({"configurable": {"thread_id": str(run_id)}})).values
        if state.get("status") != "awaiting_art_review":
            raise HTTPException(409, "Reference sheets can only be replaced during artwork review")
        characters = state.get("character_bible", {}).get("characters", [])
        if not any(c.get("character_id") == character_id for c in characters) or not path.is_file():
            raise HTTPException(404, "Character reference not found")
        atomic_bytes(path, data)
    return {"replaced": view}


@router.post("/{run_id}/shots/{shot_id}/keyframe")
async def replace_keyframe(run_id: UUID, shot_id: str, file: UploadFile = File(...)):
    data = await replacement_png(file)
    if not re.fullmatch(r"shot_[0-9]{3,}", shot_id):
        raise HTTPException(400, "Invalid shot ID")
    path = STORAGE_DIR / str(run_id) / "keyframes" / f"{shot_id}.png"
    async with review_lock, open_director() as director:
        state = (await director.aget_state({"configurable": {"thread_id": str(run_id)}})).values
        if state.get("status") != "awaiting_keyframe_review":
            raise HTTPException(409, "Keyframes can only be replaced during keyframe review")
        if not any(s.get("shot_id") == shot_id for s in state.get("storyboard", {}).get("shots", [])) or not path.is_file():
            raise HTTPException(404, "Keyframe not found")
        atomic_bytes(path, data)
    return {"replaced": shot_id}


@router.get("/{run_id}/character-library")
async def get_character_library(run_id: UUID):
    async with open_director() as director:
        state = (await director.aget_state({"configurable": {"thread_id": str(run_id)}})).values
    if not state:
        raise HTTPException(404, "Production not found")
    if state.get("status") != "awaiting_character_review":
        raise HTTPException(409, "Design selection is available during character review")
    result = {}
    for character in state.get("character_bible", {}).get("characters", []):
        entries = design_options(CHARACTER_LIBRARY, state.get("series", ""), character["name"])
        result[character["character_id"]] = [{"design_id": entry["design_id"], "appearance": entry["appearance"],
            "front_url": f"/api/production/{run_id}/character-library/{entry['design_id']}/front"} for entry in entries]
    return result


@router.get("/{run_id}/character-library/{key}/front")
async def get_library_front(run_id: UUID, key: str):
    async with open_director() as director:
        state = (await director.aget_state({"configurable": {"thread_id": str(run_id)}})).values
    if state.get("status") != "awaiting_character_review":
        raise HTTPException(404, "Design not available for this run")
    for character in state.get("character_bible", {}).get("characters", []):
        try:
            entry = approved_record(CHARACTER_LIBRARY, key, state.get("series", ""), character["name"])
            return FileResponse(library_path(CHARACTER_LIBRARY, key) / entry["revision"] / "front.png", media_type="image/png")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    raise HTTPException(404, "Design not available for this run")
