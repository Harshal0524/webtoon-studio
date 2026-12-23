import httpx

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.services.comfyui import (
    get_system_stats,
    generate_image,
)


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