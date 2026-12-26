import httpx

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.services.comfyui import (
    get_system_stats,
    generate_image,
    build_workflow,
    COMFYUI_URL,
)


from app.services import visual_engines as engines, motion


router = APIRouter(
    prefix="/api/comfyui",
    tags=["ComfyUI"],
)


class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


@router.get("/health")
async def comfyui_health():

    try:
        stats = await get_system_stats()

        return {
            "status": "connected",
            "stats": stats,
        }

    except httpx.HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Cannot connect to ComfyUI.",
        )


@router.post("/generate")
async def generate(request: ImageRequest):

    try:
        image = await generate_image(request.prompt)

        return Response(
            content=image,
            media_type="image/png",
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=exc.response.text,
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="ComfyUI connection failed.",
        )

    except TimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail=str(exc),
        )

    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        )

@router.get("/engines")
async def visual_engines():
    """Inspect installed model selectors and nodes, without running the GPU."""
    graph = build_workflow("engine readiness check", seed=0)
    if engines.reference_enabled():
        engines.apply_reference(graph, "readiness-placeholder.png")
    image = {"profile": engines.image_profile(),
             "checkpoint": graph["1"]["inputs"]["ckpt_name"],
             "reference": "ipadapter" if engines.reference_enabled() else "img2img"}
    video = motion.status()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            info = await engines.object_info(client, COMFYUI_URL)
    except (httpx.HTTPError, ValueError):
        return {"connected": False, "image": {**image, "ready": False,
                "issues": ["Cannot inspect ComfyUI on port 8188"]},
                "video": {**video, "ready": False, "issues": ["Cannot inspect ComfyUI"]}}
    image["issues"] = engines.workflow_issues(graph, info)
    image["ready"] = not image["issues"]
    issues = []
    if video["configured"]:
        issues = engines.workflow_issues(motion.config()["workflow"], info)
    video["issues"] = issues
    video["ready"] = video["configured"] and not issues
    return {"connected": True, "image": image, "video": video}
