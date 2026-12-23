from fastapi import APIRouter, File, UploadFile, HTTPException
import httpx

from app.services.vision import analyze_image


router = APIRouter(
    prefix="/api/vision",
    tags=["Vision"],
)


@router.post("/analyze")
async def analyze_panel(file: UploadFile = File(...)):

    if file.content_type not in [
        "image/png",
        "image/jpeg",
        "image/webp",
    ]:
        raise HTTPException(
            status_code=400,
            detail="Unsupported image format.",
        )

    image_data = await file.read(10 * 1024 * 1024 + 1)

    if len(image_data) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Image exceeds the 10 MB limit.",
        )

    prompt = """
    Analyze this webtoon panel.

    Identify the following:

    1. Characters and their physical appearances.
    2. Character actions.
    3. Visible dialogue and text.
    4. Facial expressions and emotions.
    5. Background and environment.
    6. Camera angle and composition.
    7. Possible animation movements.

    Do not invent dialogue or characters.
    Mark uncertain details as unknown.
    """

    try:
        result = await analyze_image(image_data, prompt)

        return {
            "filename": file.filename,
            "model": "qwen2.5vl:3b",
            "analysis": result,
        }

    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Vision analysis failed: {exc}",
        )