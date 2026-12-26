"""Local single-worker finishing jobs with persisted progress and versioned exports."""
import asyncio
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from typing import Literal

from app.api.animation import media_lock
from app.api.dialogue import approved_context, media_file
from app.services import animation, dialogue, final_audio, finishing, lip_sync, motion
from app.services.gpu_scheduler import gpu_scheduler

router = APIRouter(prefix="/api/production", tags=["Finishing and export"])
jobs = {}


class Track(BaseModel):
    asset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    start_seconds: float = Field(default=0, ge=0, le=600)
    shot_id: str | None = None
    gain: float = Field(default=0.3, ge=0, le=2)
    loop: bool = False


class ExportRequest(BaseModel):
    use_motion: bool = True
    generate_missing_motion: bool = False
    include_dialogue: bool = True
    generate_missing_dialogue: bool = False
    lip_sync: Literal["off", "sprites", "musetalk"] = "off"
    lip_shots: list[str] = Field(default_factory=list, max_length=120)
    interpolation: Literal["off", "rife", "duplicate"] = "off"
    upscale: Literal["off", "realesrgan"] = "off"
    resolution: Literal["preview", "1080p"] = "1080p"
    voice_gain: float = Field(default=1.0, ge=0, le=2)
    tracks: list[Track] = Field(default_factory=list, max_length=20)


def current_status(run_id, root, series, board):
    try:
        result = finishing.status(root, series, str(run_id), board)
        job = result["job"]
        if job and job["state"] in ("queued", "running") and str(run_id) not in jobs:
            job.update(state="interrupted", message="Backend restarted before export completed")
            dialogue.write_json(finishing.root_dir(root) / "job.json", job)
        return result
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{run_id}/finish")
async def get_finish(run_id: UUID):
    return current_status(run_id, *await approved_context(run_id))


@router.put("/{run_id}/finish/mouths/{row_id}")
async def update_mouth(run_id: UUID, row_id: str, x: float = Form(...), y: float = Form(...),
                       width: float = Form(...), height: float = Form(...),
                       file: UploadFile | None = File(None)):
    root, series, board = await approved_context(run_id)
    try:
        data = await file.read(lip_sync.MAX_ATLAS_BYTES + 1) if file else None
        async with media_lock:
            await asyncio.to_thread(lip_sync.save_placement, root, board, row_id,
                                    {"x": x, "y": y, "width": width, "height": height}, data)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        if file:
            await file.close()
    return current_status(run_id, root, series, board)


@router.delete("/{run_id}/finish/mouths/{row_id}")
async def remove_mouth(run_id: UUID, row_id: str):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            lip_sync.delete_placement(root, board, row_id)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return current_status(run_id, root, series, board)


@router.get("/{run_id}/finish/mouths/{row_id}")
async def get_mouth(run_id: UUID, row_id: str):
    root, _, board = await approved_context(run_id)
    try:
        _, path = lip_sync.placement(root, board, row_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return media_file(path, "image/png")


@router.post("/{run_id}/finish/audio")
async def upload_audio(run_id: UUID, kind: Literal["music", "sfx"] = Form(...),
                       file: UploadFile = File(...)):
    root, series, board = await approved_context(run_id)
    try:
        data = await file.read(final_audio.MAX_UPLOAD + 1)
        async with media_lock:
            await asyncio.to_thread(final_audio.add_asset, root, file.filename or "", data, kind)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        await file.close()
    return current_status(run_id, root, series, board)


@router.delete("/{run_id}/finish/audio/{asset_id}")
async def remove_audio(run_id: UUID, asset_id: str):
    root, series, board = await approved_context(run_id)
    try:
        async with media_lock:
            final_audio.delete_asset(root, asset_id)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return current_status(run_id, root, series, board)


@router.get("/{run_id}/finish/audio/{asset_id}")
async def get_audio(run_id: UUID, asset_id: str):
    root, _, _ = await approved_context(run_id)
    try:
        path = final_audio.asset_path(root, asset_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return media_file(path, "audio/wav")


async def run_job(run_id, root, series, board, options, revision):
    path = finishing.root_dir(root) / "job.json"
    total = len(board["shots"])

    def update(state, message, completed=0):
        dialogue.write_json(path, {"id": revision, "state": state, "message": message,
                                  "completed": completed, "total": total, "updated_at": finishing.now()})

    def progress(message, completed, _):
        update("running", message, completed)

    try:
        async with media_lock:
            update("running", "Checking export tools")
            if options["generate_missing_motion"]:
                for index, shot in enumerate(board["shots"]):
                    if options["lip_sync"] == "sprites" and shot["shot_id"] in options["lip_shots"]:
                        continue  # Fixed sprite shots never use generated motion.
                    if not animation.shot_file(root, shot["shot_id"], "motion").is_file():
                        progress(f"Generating motion {shot['shot_id']}", index, total)
                        await motion.generate(root, str(run_id), shot)
            if finishing.needs_gpu(options):
                async with gpu_scheduler.reserve("postprocess"):
                    await asyncio.to_thread(finishing.make_final, root, series, board, options, revision, progress)
            else:
                await asyncio.to_thread(finishing.make_final, root, series, board, options, revision, progress)
        update("completed", "Final episode exported", total)
    except asyncio.CancelledError:
        update("interrupted", "Export interrupted")
        raise
    except Exception as exc:
        update("failed", str(exc)[:1800])
    finally:
        jobs.pop(str(run_id), None)


@router.post("/{run_id}/finish/render", status_code=202)
async def render(run_id: UUID, request: ExportRequest):
    root, series, board = await approved_context(run_id)
    key = str(run_id)
    if key in jobs:
        raise HTTPException(409, "A final export is already running")
    options = request.model_dump()
    try:
        finishing.validate_options(root, series, board, options)
        revision = uuid4().hex
        dialogue.write_json(finishing.root_dir(root) / "job.json",
                            {"id": revision, "state": "queued", "message": "Waiting for media renderer",
                             "completed": 0, "total": len(board["shots"]), "updated_at": finishing.now()})
        task = asyncio.create_task(run_job(run_id, root, series, board, options, revision))
        jobs[key] = task
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return current_status(run_id, root, series, board)


@router.get("/{run_id}/finish/exports/{revision}/{kind}")
async def get_export(run_id: UUID, revision: str, kind: Literal["video", "audio", "subtitles", "report"]):
    root, _, _ = await approved_context(run_id)
    try:
        path = finishing.export_folder(root, revision)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    names = {"video": ("episode.mp4", "video/mp4"), "audio": ("mix.wav", "audio/wav"),
             "subtitles": ("dialogue.srt", "application/x-subrip"),
             "report": ("report.json", "application/json")}
    filename, mime = names[kind]
    return media_file(path / filename, mime, f"{run_id}-{filename}")
