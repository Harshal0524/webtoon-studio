"""Optional local native Wan preset or user-configured ComfyUI video workflow.

Model weights and any custom nodes must be installed by the owner.
"""
import asyncio
import json
import os
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from app.services.animation import MAX_VIDEO_BYTES, probe_video, shot_file
from app.services.character_assets import check_png, seed_for
from app.services.comfyui import COMFYUI_URL, upload_reference_image
from app.services.gpu_scheduler import gpu_scheduler
from app.services import visual_engines as engines

TOKENS = {"__WEBTOON_IMAGE__", "__WEBTOON_MOTION__", "__WEBTOON_SEED__",
          "__WEBTOON_FRAMES__", "__WEBTOON_FPS__", "__WEBTOON_DURATION__"}


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from walk_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from walk_strings(item)


def config():
    path = os.getenv("WEBTOON_VIDEO_WORKFLOW")
    if not path:
        preset = os.getenv("WEBTOON_VIDEO_PRESET", "").strip().lower()
        if preset == "wan22-5b":
            return engines.wan_config()
        if preset:
            raise ValueError("Unknown WEBTOON_VIDEO_PRESET; use wan22-5b or a custom workflow")
        raise ValueError("No image-to-video workflow configured (WEBTOON_VIDEO_PRESET or WEBTOON_VIDEO_WORKFLOW).")
    path = Path(path).expanduser()
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Motion workflow file exceeds 2 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("workflow"), dict):
        raise ValueError("Expected a JSON object containing a ComfyUI API workflow")
    workflow = data["workflow"]
    node = data.get("output_node")
    if not isinstance(node, str) or node not in workflow:
        raise ValueError("Motion workflow output_node must name an existing node")
    if data.get("output_key", "gifs") not in ("gifs", "videos", "images"):
        raise ValueError("Motion workflow output_key must be gifs, videos, or images")
    for item in workflow.values():
        if not isinstance(item, dict) or not isinstance(item.get("class_type"), str) or not isinstance(item.get("inputs"), dict):
            raise ValueError("Motion workflow must use ComfyUI API format, not UI format")
    used = set(walk_strings(workflow)) & TOKENS
    if not {"__WEBTOON_IMAGE__", "__WEBTOON_MOTION__", "__WEBTOON_SEED__"}.issubset(used):
        raise ValueError("Workflow requires whole-value IMAGE, MOTION and SEED placeholders")
    if not {"__WEBTOON_FRAMES__", "__WEBTOON_DURATION__"} & used:
        raise ValueError("Workflow requires a FRAMES or DURATION placeholder")
    for field, default, minimum, maximum in (("fps", 16, 1, 60), ("frame_stride", 4, 1, 16),
            ("max_frames", 81, 2, 257), ("timeout_seconds", 1200, 60, 1800)):
        value = data.get(field, default)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"Invalid motion workflow {field}")
        data[field] = value
    if data["max_frames"] <= data["frame_stride"]:
        raise ValueError("max_frames must be greater than frame_stride")
    return data


def status():
    try:
        data = config()
        if data.get("preset") == "wan22-5b":
            return {"configured": True, "message": "Wan2.2 TI2V 5B preset (512×288, up to 49 frames). Check model readiness before generating."}
        return {"configured": True, "message": "Custom local workflow configured; verify its models in ComfyUI."}
    except (OSError, ValueError, TypeError) as exc:
        return {"configured": False, "message": str(exc)}


def build_workflow(data, uploaded, shot, seed):
    # Many video models require 1 + k*stride frames. Cap the workload on local GPUs.
    duration = shot["duration_seconds"]
    count = min(data["max_frames"], duration * data["fps"] + 1)
    frames = 1 + ((count - 1) // data["frame_stride"]) * data["frame_stride"]
    frames = max(1 + data["frame_stride"], frames)
    prompt = (f"{shot['motion_prompt']}. {shot.get('action', '')}. "
              f"Camera: {shot.get('camera_movement', '')}. "
              "Keep character identity, costume, line art and color palette consistent with the input image; no text.")
    values = {"__WEBTOON_IMAGE__": uploaded, "__WEBTOON_MOTION__": prompt,
              "__WEBTOON_SEED__": seed, "__WEBTOON_FRAMES__": frames,
              "__WEBTOON_FPS__": data["fps"], "__WEBTOON_DURATION__": duration}
    def replace(value):
        if isinstance(value, str):
            return values.get(value, value)
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        return value
    return replace(data["workflow"])


async def generate(run_directory, run_id, shot, regenerate=False):
    data = config()
    shot_id = shot["shot_id"]
    source = shot_file(run_directory, shot_id, "keyframe")
    target = shot_file(run_directory, shot_id, "motion")
    if not source.is_file():
        raise ValueError("Approved keyframe is missing")
    if target.is_file() and not regenerate:
        return probe_video(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    seed = secrets.randbelow(2**32) if regenerate else seed_for(run_id, shot_id, "motion")
    async with gpu_scheduler.reserve("comfyui"):
        async with httpx.AsyncClient(timeout=60) as client:
            if data.get("preset") == "wan22-5b":
                await engines.require_workflow(client, COMFYUI_URL, data["workflow"])
            uploaded = await upload_reference_image(client, check_png(source.read_bytes()))
            workflow = build_workflow(data, uploaded, shot, seed)
            response = await client.post(f"{COMFYUI_URL}/prompt", json={"prompt": workflow})
            response.raise_for_status()
            prompt_id = response.json()["prompt_id"]
            deadline = time.monotonic() + data["timeout_seconds"]
            while time.monotonic() < deadline:
                response = await client.get(f"{COMFYUI_URL}/history/{prompt_id}")
                response.raise_for_status()
                record = response.json().get(prompt_id)
                if record:
                    state = record.get("status", {})
                    if state.get("status_str") == "error":
                        raise RuntimeError(f"ComfyUI motion failed: {str(state)[:1500]}")
                    outputs = record.get("outputs", {}).get(data["output_node"], {})
                    if data.get("preset") == "wan22-5b":
                        # Native SaveVideo has used different history keys across releases.
                        clips = [item for key in ("images", "videos", "gifs")
                                 for item in outputs.get(key, [])]
                    else:
                        clips = outputs.get(data.get("output_key", "gifs"), [])
                    video = next((item for item in clips if isinstance(item, dict)
                                  and str(item.get("filename", "")).lower().endswith(".mp4")), None)
                    if video is None:
                        if state.get("completed") or outputs:
                            raise RuntimeError("Workflow did not produce an MP4 at its configured output node")
                    else:
                        with TemporaryDirectory(dir=target.parent) as temp:
                            path = Path(temp) / "clip.mp4"
                            async with client.stream("GET", f"{COMFYUI_URL}/view", params={
                                "filename": video["filename"], "subfolder": video.get("subfolder", ""),
                                "type": video.get("type", "output")}) as result:
                                result.raise_for_status()
                                total = 0
                                with path.open("wb") as file:
                                    async for chunk in result.aiter_bytes():
                                        total += len(chunk)
                                        if total > MAX_VIDEO_BYTES:
                                            raise ValueError("Generated clip exceeds 128 MiB")
                                        file.write(chunk)
                            metadata = await asyncio.to_thread(probe_video, path)
                            if metadata["duration_seconds"] > 60:
                                raise ValueError("Generated shot clip exceeds 60 seconds")
                            path.replace(target)
                        return metadata
                await asyncio.sleep(2)
    raise TimeoutError("ComfyUI motion generation timed out. Check the local ComfyUI queue before retrying.")
