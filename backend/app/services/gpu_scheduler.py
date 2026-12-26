import asyncio
import subprocess
import time

from contextlib import asynccontextmanager

import httpx


OLLAMA_URL = "http://127.0.0.1:11434"
COMFYUI_URL = "http://127.0.0.1:8188"

MANAGED_MODELS = {
    "qwen3:4b",
    "qwen2.5vl:3b",
}

MIN_FREE_VRAM = {
    "ollama": 6000,
    "comfyui": 7000,
    "postprocess": 7000,
}


class GPUUnavailable(Exception):
    pass


class GPUScheduler:

    def __init__(self):
        self.lock = asyncio.Lock()
        self.active_engine = None
        self.waiting_jobs = 0

    async def get_gpu_memory(self) -> dict:

        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [
                    "nvidia-smi",
                    "--query-gpu=memory.total,memory.used,memory.free",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
            )

            total, used, free = map(
                int,
                result.stdout.splitlines()[0].split(","),
            )

            return {
                "total_mb": total,
                "used_mb": used,
                "free_mb": free,
            }

        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            IndexError,
        ) as exc:

            raise GPUUnavailable(
                "Unable to read NVIDIA GPU memory."
            ) from exc

    async def wait_for_memory(self, engine: str):

        required = MIN_FREE_VRAM[engine]
        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:

            memory = await self.get_gpu_memory()

            if memory["free_mb"] >= required:
                return

            await asyncio.sleep(1)

        raise GPUUnavailable(
            f"{engine} requires at least {required} MiB "
            "of free VRAM under the current scheduler settings."
        )

    async def wait_for_comfyui(self, client, optional=False):

        deadline = time.monotonic() + 60

        while time.monotonic() < deadline:

            try:
                response = await client.get(
                    f"{COMFYUI_URL}/queue"
                )
                response.raise_for_status()

            except httpx.ConnectError:
                if optional:
                    return False
                raise

            queue = response.json()

            if not queue["queue_running"] and not queue["queue_pending"]:
                return True

            await asyncio.sleep(1)

        raise GPUUnavailable("ComfyUI has unfinished jobs.")

    async def release_comfyui(self, client):

        available = await self.wait_for_comfyui(
            client,
            optional=True,
        )

        if not available:
            return

        response = await client.post(
            f"{COMFYUI_URL}/free",
            json={
                "unload_models": True,
                "free_memory": True,
            },
        )

        response.raise_for_status()

    async def release_ollama(self, client):

        response = await client.get(
            f"{OLLAMA_URL}/api/ps"
        )

        response.raise_for_status()

        models = response.json().get("models", [])

        for model in models:

            name = model["name"]

            if name not in MANAGED_MODELS:
                raise GPUUnavailable(
                    f"Another Ollama model is loaded: {name}"
                )

            response = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": name,
                    "prompt": "",
                    "keep_alive": 0,
                    "stream": False,
                },
            )

            response.raise_for_status()

        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:

            response = await client.get(
                f"{OLLAMA_URL}/api/ps"
            )

            response.raise_for_status()

            if not response.json().get("models"):
                return

            await asyncio.sleep(1)

        raise GPUUnavailable("Ollama models are still loaded.")

    async def prepare(self, engine: str):

        async with httpx.AsyncClient(timeout=30.0) as client:

            if engine == "ollama":
                await self.release_comfyui(client)
            elif engine == "postprocess":
                # Optional external CUDA/Vulkan tools share the studio GPU lock.
                # A stopped Ollama/ComfyUI service is fine; a running unknown model is not.
                try:
                    await self.release_ollama(client)
                except httpx.ConnectError:
                    pass
                await self.release_comfyui(client)
                await self.wait_for_memory(engine)
            elif engine == "comfyui":
                await self.release_ollama(client)
                await self.wait_for_comfyui(client)
                await self.release_comfyui(client)
                await self.wait_for_memory(engine)

    @asynccontextmanager
    async def reserve(self, engine: str):

        self.waiting_jobs += 1

        try:
            await self.lock.acquire()
        finally:
            self.waiting_jobs -= 1

        self.active_engine = engine

        try:
            await self.prepare(engine)
            yield

        finally:
            self.active_engine = None
            self.lock.release()

    async def status(self) -> dict:

        return {
            "active_engine": self.active_engine,
            "waiting_jobs": self.waiting_jobs,
            "locked": self.lock.locked(),
            "memory": await self.get_gpu_memory(),
        }


gpu_scheduler = GPUScheduler()