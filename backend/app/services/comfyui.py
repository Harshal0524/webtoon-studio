import asyncio
import secrets
import os
import time
from contextlib import asynccontextmanager

import httpx

from app.services.gpu_scheduler import gpu_scheduler
from uuid import uuid4

COMFYUI_URL = "http://127.0.0.1:8188"
CHECKPOINT = os.getenv("WEBTOON_IMAGE_CHECKPOINT", "sd_xl_base_1.0.safetensors")


async def get_system_stats() -> dict:

    async with httpx.AsyncClient(timeout=10.0) as client:

        response = await client.get(
            f"{COMFYUI_URL}/system_stats"
        )

        response.raise_for_status()

        return response.json()


def build_workflow(prompt: str, seed: int | None = None) -> dict:

    return {
        "1": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {
                "ckpt_name": CHECKPOINT
            }
        },
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": prompt,
                "clip": ["1", 1]
            }
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": (
                    "blurry, low quality, distorted face, "
                    "extra limbs, watermark, text"
                ),
                "clip": ["1", 1]
            }
        },
        "4": {
            "class_type": "EmptyLatentImage",
            "inputs": {
                "width": 768,
                "height": 768,
                "batch_size": 1
            }
        },
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "seed": secrets.randbelow(2**32) if seed is None else seed,
                "steps": 20,
                "cfg": 7.0,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["1", 0],
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0]
            }
        },
        "6": {
            "class_type": "VAEDecode",
            "inputs": {
                "samples": ["5", 0],
                "vae": ["1", 2]
            }
        },
        "7": {
            "class_type": "SaveImage",
            "inputs": {
                "filename_prefix": "webtoon_studio/character",
                "images": ["6", 0]
            }
        }
    }

async def upload_reference_image(
    client: httpx.AsyncClient,
    image_data: bytes,
) -> str:

    filename = f"{uuid4().hex}.png"

    response = await client.post(
        f"{COMFYUI_URL}/upload/image",
        files={
            "image": (
                filename,
                image_data,
                "image/png",
            )
        },
        data={
            "type": "input",
            "subfolder": "webtoon_studio",
            "overwrite": "false",
        },
    )

    response.raise_for_status()

    result = response.json()

    subfolder = result.get("subfolder", "")

    if subfolder:
        return f"{subfolder}/{result['name']}"

    return result["name"]

async def _generate_image(
        prompt: str,
        width: int = 768,
        height: int = 768,
        reference_image: bytes | None = None,
        denoise: float = 0.65,
        seed: int | None = None,
) -> bytes:

    workflow = build_workflow(prompt, seed=seed)

    workflow["4"]["inputs"]["width"] = width
    workflow["4"]["inputs"]["height"] = height

    async with httpx.AsyncClient(timeout=60.0) as client:

        if reference_image is not None:

            uploaded_image = await upload_reference_image(
                client,
                reference_image,
            )

            workflow["8"] = {
                "class_type": "LoadImage",
                "inputs": {
                    "image": uploaded_image,
                },
            }

            workflow["4"] = {
                "class_type": "VAEEncode",
                "inputs": {
                    "pixels": ["8", 0],
                    "vae": ["1", 2],
                },
            }

            workflow["5"]["inputs"]["denoise"] = denoise

        response = await client.post(
            f"{COMFYUI_URL}/prompt",
            json={"prompt": workflow},
        )

        response.raise_for_status()

        prompt_id = response.json()["prompt_id"]

        deadline = time.monotonic() + 600

        while time.monotonic() < deadline:

            history_response = await client.get(
                f"{COMFYUI_URL}/history/{prompt_id}"
            )

            history_response.raise_for_status()

            history = history_response.json()

            if prompt_id in history:

                record = history[prompt_id]

                status = record.get("status", {})

                if status.get("status_str") == "error":
                    raise RuntimeError(
                        f"ComfyUI generation failed: {status}"
                    )

                images = (
                    record
                    .get("outputs", {})
                    .get("7", {})
                    .get("images", [])
                )

                if not images:
                    raise RuntimeError(
                        "Workflow completed without an output image."
                    )

                image = images[0]

                image_response = await client.get(
                    f"{COMFYUI_URL}/view",
                    params={
                        "filename": image["filename"],
                        "subfolder": image.get("subfolder", ""),
                        "type": image.get("type", "output"),
                    }
                )

                image_response.raise_for_status()

                return image_response.content

            await asyncio.sleep(1)

    raise TimeoutError("ComfyUI generation timed out.")

async def generate_image(
    prompt: str,
    width: int = 768,
    height: int = 768,
    reference_image: bytes | None = None,
    denoise: float = 0.65,
    seed: int | None = None,
) -> bytes:

    async with gpu_scheduler.reserve("comfyui"):

        return await _generate_image(
            prompt=prompt,
            width=width,
            height=height,
            reference_image=reference_image,
            denoise=denoise,
            seed=seed,
        )

@asynccontextmanager
async def image_generation_session():
    """One GPU reservation for a serial image batch, not one model reload per image."""
    async with gpu_scheduler.reserve("comfyui"):
        yield _generate_image
