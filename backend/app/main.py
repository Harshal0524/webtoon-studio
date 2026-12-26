from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.api.vision import router as vision_router
from app.api.story import router as story_router
from app.api.production import router as production_router
from app.api.animation import router as animation_router
from app.api.dialogue import router as dialogue_router
from app.api.finishing import router as finishing_router
from app.api.comfyui import router as comfyui_router

import httpx

from app.schemas.chat import ChatRequest, ChatResponse
from app.services.ollama import generate_response

from fastapi import Request
from fastapi.responses import JSONResponse

from app.api.memory import router as memory_router
from app.api.gpu import router as gpu_router
from app.services.gpu_scheduler import GPUUnavailable


app = FastAPI(
    title="Webtoon Studio API",
    description="AI-powered Webtoon-to-Anime production platform",
    version="0.1.0",
)

app.include_router(vision_router)
app.include_router(story_router)
app.include_router(production_router)
app.include_router(animation_router)
app.include_router(dialogue_router)
app.include_router(finishing_router)
app.include_router(comfyui_router)
app.include_router(gpu_router)
app.include_router(memory_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "application": "Webtoon Studio",
        "status": "running",
        "version": "0.1.0",
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.post("/api/ai/chat", response_model=ChatResponse)
async def ai_chat(request: ChatRequest):
    try:
        result = await generate_response(
            prompt=request.prompt,
            model=request.model,
            system=request.system,
        )

        return ChatResponse(
            model=request.model,
            response=result,
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Ollama error: {exc.response.text}",
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="Cannot communicate with Ollama.",
        )

@app.exception_handler(GPUUnavailable)
async def gpu_unavailable_handler(
    request: Request,
    exc: GPUUnavailable,
):

    return JSONResponse(
        status_code=503,
        content={"detail": str(exc)},
    )