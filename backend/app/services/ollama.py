import httpx

OLLAMA_URL = "http://localhost:11434"


async def generate_response(
    prompt: str,
    model: str = "qwen3:4b",
    system: str | None = None,
    response_format: dict | None = None,
) -> str:

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "keep_alive": 0,
    }

    if system:
        payload["system"] = system

    if response_format:
        payload["format"] = response_format
        payload["options"] = {
            "temperature": 0.2,
            "num_ctx": 8192,
        }

        if model == "qwen3:4b":
            payload["think"] = False

    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json=payload,
        )

        response.raise_for_status()
        return response.json()["response"]