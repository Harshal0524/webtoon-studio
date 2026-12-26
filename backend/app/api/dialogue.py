"""Review voice casting, generate local speech and export timing for approved shots."""
import asyncio
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.animation import media_lock
from app.orchestration.director import STORAGE_DIR, open_director
from app.services import dialogue

router = APIRouter(prefix="/api/production", tags=["Dialogue and voice"])


class Assignment(BaseModel):
    speaker: str = Field(min_length=1, max_length=200)
    voice: str = Field(min_length=1, max_length=50)
    speed: float = Field(ge=0.75, le=1.3)


class CastRequest(BaseModel):
    cast: list[Assignment] = Field(max_length=240)
    remember_series: bool = False


class GenerateRequest(BaseModel):
    regenerate: bool = False


class DubRequest(BaseModel):
    use_motion: bool = True


async def approved_context(run_id):
    async with open_director() as director:
        state = (await director.aget_state({"configurable": {"thread_id": str(run_id)}})).values
    if not state:
        raise HTTPException(404, "Production not found")
    if not state.get("keyframes_approved") or not state.get("storyboard"):
        raise HTTPException(409, "Approve storyboard keyframes first")
    return STORAGE_DIR / str(run_id), state.get("series") or "", state["storyboard"]


def status(run_id, root, series, board):
    try:
        return dialogue.status(root, str(run_id), series, board)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{run_id}/dialogue")
async def get_dialogue(run_id: UUID):
    return status(run_id, *await approved_context(run_id))


@router.put("/{run_id}/dialogue/cast")
async def update_cast(run_id: UUID, request: CastRequest):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            dialogue.save_cast(root, series, dialogue.plan(board),
                               [item.model_dump() for item in request.cast], request.remember_series)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return status(run_id, root, series, board)


@router.post("/{run_id}/dialogue/generate")
async def generate_dialogue(run_id: UUID, request: GenerateRequest):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            await asyncio.to_thread(dialogue.generate, root, series, board, request.regenerate)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return status(run_id, root, series, board)


@router.post("/{run_id}/dialogue/mouth-cues")
async def generate_mouth_cues(run_id: UUID):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            await asyncio.to_thread(dialogue.generate_cues, root, series, board)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return status(run_id, root, series, board)


@router.post("/{run_id}/dialogue/dubbed")
async def create_dubbed(run_id: UUID, request: DubRequest):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            await asyncio.to_thread(dialogue.render_dubbed, root, series, board, request.use_motion)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return status(run_id, root, series, board)


async def media_info(run_id):
    root, series, board = await approved_context(run_id)
    try:
        manifest = dialogue.require_active(root, series, board)
        return dialogue.revision_dir(root, manifest), manifest
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise HTTPException(404, "No current generated dialogue") from exc


def media_file(path, media_type, filename=None):
    if not path.is_file():
        raise HTTPException(404, "Media has not been generated")
    return FileResponse(path, media_type=media_type, filename=filename, content_disposition_type="inline")


@router.get("/{run_id}/dialogue/audio")
async def get_dialogue_audio(run_id: UUID):
    folder, _ = await media_info(run_id)
    return media_file(folder / "timeline.wav", "audio/wav", f"{run_id}-dialogue.wav")


@router.get("/{run_id}/dialogue/lines/{line_id}")
async def get_line_audio(run_id: UUID, line_id: str):
    folder, manifest = await media_info(run_id)
    if not any(line["line_id"] == line_id for line in manifest["lines"]):
        raise HTTPException(404, "Dialogue line not found")
    return media_file(folder / f"{line_id}.wav", "audio/wav")


@router.get("/{run_id}/dialogue/mouth-cues")
async def get_mouth_cues(run_id: UUID):
    folder, _ = await media_info(run_id)
    return media_file(folder / "mouth-cues.json", "application/json", f"{run_id}-mouth-cues.json")


@router.get("/{run_id}/dialogue/dubbed")
async def get_dubbed(run_id: UUID):
    folder, _ = await media_info(run_id)
    return media_file(folder / "dubbed.mp4", "video/mp4", f"{run_id}-dubbed.mp4")


@router.get("/{run_id}/dialogue/subtitles")
async def get_subtitles(run_id: UUID):
    folder, _ = await media_info(run_id)
    return media_file(folder / "dialogue.srt", "application/x-subrip", f"{run_id}-dialogue.srt")
