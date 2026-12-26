# Local visual engines (2D)

All integrations are optional. No new dependencies or weights are installed automatically, and no assets leave the local machine. The existing SDXL + img2img stills, FFmpeg animatic and custom video workflow remain available.

## 1. Anime image checkpoint (Animagine XL 4.0 Opt)

Download [animagine-xl-4.0-opt.safetensors](https://huggingface.co/cagliostrolab/animagine-xl-4.0/blob/main/animagine-xl-4.0-opt.safetensors) into your existing `ComfyUI/models/checkpoints/` directory. Review the OpenRAIL++-M terms on its [model card](https://huggingface.co/cagliostrolab/animagine-xl-4.0).

Launch the backend with `WEBTOON_IMAGE_PROFILE=animagine`. This selects the optimized checkpoint unless `WEBTOON_IMAGE_CHECKPOINT` explicitly overrides it. It also changes the quality/negative prompt tags, sampler to Euler ancestral, 28 steps and CFG 5.0. We retain the current smaller 768px reference and 1024×576 shot sizes for resource-conscious testing; this is not identical to the model card's recommended larger resolutions. Generated designs still require artistic review.

## 2. Reference conditioning (SDXL IP-Adapter Plus)

Use ComfyUI Manager to install [ComfyUI_IPAdapter_plus](https://github.com/cubiq/ComfyUI_IPAdapter_plus) in the **existing ComfyUI environment**; restart ComfyUI after installation. Review the upstream instructions (this extension is maintenance-only). Download and place:

| Model | Directory |
| --- | --- |
| [ip-adapter-plus_sdxl_vit-h.safetensors](https://huggingface.co/h94/IP-Adapter/blob/main/sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors) | `ComfyUI/models/ipadapter/` |
| [CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors](https://github.com/cubiq/ComfyUI_IPAdapter_plus#installation) (use the ViT-H link and rename as specified there) | `ComfyUI/models/clip_vision/` |

Set `WEBTOON_REFERENCE_ENGINE=ipadapter` to enable. The app feeds the front reference through IPAdapterAdvanced at weight 0.75; the panel, if present, separately initializes the latent. Sheets and single-character shots without source panels use reference conditioning with text-to-image, not a front-view composition lock. No FaceID or InsightFace dependency. Multi-character shots **do not** receive global mixed-identity conditioning: they keep the panel/text behavior. Masked per-character conditioning and pose control are future work.

An automatic reuse still requires an exact design and generation recipe match; changing the engine normally creates a new design. You can explicitly select a compatible prior approved design from the same series/name (including prior default SDXL designs), even when the engine has changed. Old manifests made with a non-default checkpoint whose filename is no longer known may not be verifiable. Existing approved files are not rewritten.

## 3. Native Wan2.2 TI2V 5B preset

Update ComfyUI to a release supporting its [official Wan2.2 5B workflow](https://docs.comfy.org/tutorials/video/wan/wan2_2). Download these model files into the corresponding directories:

| Model | Directory |
| --- | --- |
| [wan2.2_ti2v_5B_fp16.safetensors](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/blob/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors) | `models/diffusion_models/` |
| [umt5_xxl_fp8_e4m3fn_scaled.safetensors](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/blob/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors) | `models/text_encoders/` |
| [wan2.2_vae.safetensors](https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/blob/main/split_files/vae/wan2.2_vae.safetensors) | `models/vae/` |

Set `WEBTOON_VIDEO_PRESET=wan22-5b`. The backend builds a native image-to-video workflow; no manual API graph export is needed. The preset uses 512×288, 24fps, a maximum of 49 frames (~2 seconds), 20 sampling steps and an MP4 output. Longer storyboard shots are held on their last frame as before. A custom `WEBTOON_VIDEO_WORKFLOW`, if set, takes precedence.

The official docs describe native offloading with 8GB VRAM; the RTX 3080 10GB is a reasonable test target, not a guarantee. The three weights total roughly 17GB of disk space and a system with 16GB RAM may need extra swap or a smaller/quantized custom workflow. Close GPU-heavy apps and test only one shot. No automatic model downloads, process installation, or swap modifications.

## Launch and verify

After each model installation, restart ComfyUI. Use the existing backend virtual environment. Example Bash invocation after downloading all three sets of files:

```sh
cd ~/Projects/webtoon-studio/backend
env WEBTOON_IMAGE_PROFILE=animagine WEBTOON_REFERENCE_ENGINE=ipadapter WEBTOON_VIDEO_PRESET=wan22-5b uv run uvicorn app.main:app --reload
```

Enable only the variables for models you actually installed. For the default route, omit all three (and unset any old overrides). The app's **Visual engines → Check models** button or `GET /api/comfyui/engines` reports registered nodes and installed model selectors, not a guarantee that a render will fit in memory.

1. With all options off, verify the normal production and silent preview still work.
2. Enable Animagine and IP-Adapter, then start a new original/authorized test production. Approve the front reference and inspect the other views, then inspect single-character storyboard keyframes. The keyframe caption identifies IP-Adapter conditioning.
3. Enable Wan and generate just one approved keyframe's motion. Play the result and then build the preview with generated motion clips enabled.
4. If the readiness check lists a node or model missing, fix that exact item and restart ComfyUI. If Wan runs out of system or GPU memory, revert to the animatic or a locally tested custom workflow.

Backend verification: `cd backend && uv run python -m unittest discover -s tests -v`. Frontend: `cd frontend && npm run build`. The engine tests use mock ComfyUI contracts; the live GPU models themselves still need local testing.
