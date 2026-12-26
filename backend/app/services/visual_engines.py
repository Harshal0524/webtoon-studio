"""Local engine configuration and inexpensive ComfyUI capability checks.

No downloads, model loading or GPU allocation occur during a check.
"""
import os

import httpx

ANIMAGINE = "animagine-xl-4.0-opt.safetensors"
IPADAPTER = "ip-adapter-plus_sdxl_vit-h.safetensors"
CLIP_VISION = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
WAN_MODEL = "wan2.2_ti2v_5B_fp16.safetensors"
WAN_CLIP = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan2.2_vae.safetensors"


def image_profile():
    profile = os.getenv("WEBTOON_IMAGE_PROFILE", "sdxl").strip().lower()
    if profile not in ("sdxl", "animagine"):
        raise ValueError("WEBTOON_IMAGE_PROFILE must be sdxl or animagine")
    return profile


def checkpoint():
    return os.getenv("WEBTOON_IMAGE_CHECKPOINT") or (
        ANIMAGINE if image_profile() == "animagine" else "sd_xl_base_1.0.safetensors"
    )


def reference_enabled():
    value = os.getenv("WEBTOON_REFERENCE_ENGINE", "img2img").strip().lower()
    if value not in ("img2img", "ipadapter"):
        raise ValueError("WEBTOON_REFERENCE_ENGINE must be img2img or ipadapter")
    return value == "ipadapter"


def ipadapter_models():
    return (os.getenv("WEBTOON_IPADAPTER_MODEL", IPADAPTER),
            os.getenv("WEBTOON_CLIP_VISION", CLIP_VISION))


def image_recipe():
    """Only new recipes change design IDs; retain the existing default IDs."""
    if image_profile() == "sdxl" and not reference_enabled():
        return None
    return {"profile": image_profile(), "reference": "ipadapter" if reference_enabled() else "img2img",
            "ipadapter_models": ipadapter_models() if reference_enabled() else None}


def node(class_type, **inputs):
    return {"class_type": class_type, "inputs": inputs}


def apply_reference(workflow, filename, weight=0.75):
    """Condition an SDXL model independently of the img2img latent."""
    adapter, vision = ipadapter_models()
    workflow.update({
        "9": node("LoadImage", image=filename),
        "10": node("IPAdapterModelLoader", ipadapter_file=adapter),
        "11": node("CLIPVisionLoader", clip_name=vision),
        "12": node("IPAdapterAdvanced", model=["1", 0], ipadapter=["10", 0],
                   clip_vision=["11", 0], image=["9", 0], weight=weight,
                   weight_type="linear", combine_embeds="concat",
                   start_at=0.0, end_at=0.85, embeds_scaling="V only"),
    })
    workflow["5"]["inputs"]["model"] = ["12", 0]


def workflow_issues(workflow, info):
    """Check class names and the exact installed model selectors exposed by object_info."""
    issues = []
    selectors = {"CheckpointLoaderSimple": "ckpt_name", "IPAdapterModelLoader": "ipadapter_file",
                 "CLIPVisionLoader": "clip_name", "UNETLoader": "unet_name",
                 "CLIPLoader": "clip_name", "VAELoader": "vae_name"}
    for entry in workflow.values():
        kind = entry["class_type"]
        if kind not in info:
            issues.append(f"Missing ComfyUI node: {kind}")
            continue
        selector = selectors.get(kind)
        if not selector or selector not in entry["inputs"]:
            continue
        inputs = info[kind].get("input", {})
        field = inputs.get("required", {}).get(selector) or inputs.get("optional", {}).get(selector)
        if field and isinstance(field[0], list):
            model = entry["inputs"][selector]
            if model not in field[0]:
                issues.append(f"Missing model in {kind}: {model}")
    return list(dict.fromkeys(issues))


async def object_info(client, url):
    response = await client.get(f"{url}/object_info")
    response.raise_for_status()
    return response.json()


async def require_workflow(client, url, workflow):
    issues = workflow_issues(workflow, await object_info(client, url))
    if issues:
        raise RuntimeError("ComfyUI setup incomplete: " + "; ".join(issues))


def wan_config():
    """Native Wan2.2 TI2V 5B API graph using ComfyUI's model/node interfaces."""
    return {
        "preset": "wan22-5b",
        "output_node": "12", "output_key": "images", "fps": 24,
        "frame_stride": 4, "max_frames": 49, "timeout_seconds": 1800,
        "workflow": {
            "1": node("UNETLoader", unet_name=WAN_MODEL, weight_dtype="default"),
            "2": node("CLIPLoader", clip_name=WAN_CLIP, type="wan", device="default"),
            "3": node("VAELoader", vae_name=WAN_VAE),
            "4": node("LoadImage", image="__WEBTOON_IMAGE__"),
            "5": node("CLIPTextEncode", clip=["2", 0], text="__WEBTOON_MOTION__"),
            "6": node("CLIPTextEncode", clip=["2", 0],
                      text="blurry, flickering, distorted anatomy, extra limbs, text, watermark, sudden scene changes"),
            "7": node("Wan22ImageToVideoLatent", vae=["3", 0], start_image=["4", 0],
                      width=512, height=288, length="__WEBTOON_FRAMES__", batch_size=1),
            "8": node("ModelSamplingSD3", model=["1", 0], shift=8.0),
            "9": node("KSampler", model=["8", 0], positive=["5", 0], negative=["6", 0],
                      latent_image=["7", 0], seed="__WEBTOON_SEED__", steps=20, cfg=5.0,
                      sampler_name="uni_pc", scheduler="simple", denoise=1.0),
            "10": node("VAEDecode", samples=["9", 0], vae=["3", 0]),
            "11": node("CreateVideo", images=["10", 0], fps="__WEBTOON_FPS__"),
            "12": node("SaveVideo", video=["11", 0], filename_prefix="webtoon_studio/motion",
                       format="mp4", codec="h264"),
        },
    }
