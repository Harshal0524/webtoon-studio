import base64
import httpx

from app.services.gpu_scheduler import gpu_scheduler

OLLAMA_URL = "http://localhost:11434"
VISION_MODEL = "qwen2.5vl:3b"


async def _analyze_image(image_data: bytes, prompt: str) -> str:

    encoded_image = base64.b64encode(image_data).decode("utf-8")

    payload = {
        "model": VISION_MODEL,
        "prompt": prompt,
        "images": [encoded_image],
        "stream": False,
        "keep_alive": 0,
        "options": {
            "num_ctx": 4096,
            "temperature": 0.2,
        },
    }

    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json=payload,
        )

        if response.is_error:
            print(
                f"[Vision Agent] Ollama error "
                f"{response.status_code}: {response.text}",
                flush=True,
            )
        response.raise_for_status()

        return response.json()["response"]

async def analyze_image(
    image_data: bytes,
    prompt: str,
) -> str:

    async with gpu_scheduler.reserve("ollama"):

        return await _analyze_image(
            image_data,
            prompt,
        )