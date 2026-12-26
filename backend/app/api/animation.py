"""User-triggered preview and optional image-to-video jobs for approved keyframes."""
import asyncio
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.orchestration.director import STORAGE_DIR, open_director
from app.services import animation, motion
from app.services.gpu_scheduler import GPUUnavailable

router = APIRouter(prefix="/api/production", tags=["2D animation"])
# Local single-worker studio. Serialize media writes to avoid competing previews.
media_lock = asyncio.Lock()


class PreviewRequest(BaseModel):
    use_motion: bool = True


class MotionRequest(BaseModel):
    regenerate: bool = False


async def approved_storyboard(run_id):
    config = {"configurable": {"thread_id": str(run_id)}}
    async with open_director() as director:
        state = (await director.aget_state(config)).values
    if not state:
        raise HTTPException(404, "Production not found")
    if not state.get("keyframes_approved") or not state.get("storyboard"):
        raise HTTPException(409, "Approve the storyboard keyframes first")
    return state["storyboard"]


def animation_status(run_id, storyboard):
    return {**animation.status(STORAGE_DIR / str(run_id), str(run_id), storyboard),
            "video_workflow": motion.status()}


@router.get("/{run_id}/animation")
async def get_animation(run_id: UUID):
    return animation_status(run_id, await approved_storyboard(run_id))


@router.post("/{run_id}/animation/preview")
async def create_preview(run_id: UUID, request: PreviewRequest):
    storyboard = await approved_storyboard(run_id)
    try:
        async with media_lock:
            await asyncio.to_thread(animation.render_preview, STORAGE_DIR / str(run_id), storyboard, request.use_motion)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return animation_status(run_id, storyboard)


@router.get("/{run_id}/animation/preview")
async def get_preview(run_id: UUID):
    await approved_storyboard(run_id)
    path = STORAGE_DIR / str(run_id) / "animation" / "preview.mp4"
    if not path.is_file():
        raise HTTPException(404, "No preview rendered yet")
    return FileResponse(path, media_type="video/mp4", filename=f"{run_id}-preview.mp4", content_disposition_type="inline")


@router.post("/{run_id}/shots/{shot_id}/motion")
async def generate_motion(run_id: UUID, shot_id: str, request: MotionRequest):
    storyboard = await approved_storyboard(run_id)
    shot = next((value for value in storyboard["shots"] if value["shot_id"] == shot_id), None)
    if shot is None:
        raise HTTPException(404, "Shot not found")
    if not animation.available():
        raise HTTPException(503, "Install ffmpeg before generating motion")
    if not motion.status()["configured"]:
        raise HTTPException(409, motion.status()["message"])
    try:
        async with media_lock:
            await motion.generate(STORAGE_DIR / str(run_id), str(run_id), shot, request.regenerate)
    except GPUUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"ComfyUI error {exc.response.status_code}: {exc.response.text[:1500]}") from exc
    except (httpx.RequestError, RuntimeError, OSError, ValueError, KeyError, TypeError, TimeoutError) as exc:
        raise HTTPException(502, str(exc)) from exc
    return animation_status(run_id, storyboard)


@router.get("/{run_id}/shots/{shot_id}/motion")
async def get_motion(run_id: UUID, shot_id: str):
    storyboard = await approved_storyboard(run_id)
    if not any(shot["shot_id"] == shot_id for shot in storyboard["shots"]):
        raise HTTPException(404, "Shot not found")
    path = animation.shot_file(STORAGE_DIR / str(run_id), shot_id, "motion")
    if not path.is_file():
        raise HTTPException(404, "No generated motion for this shot")
    return FileResponse(path, media_type="video/mp4")
