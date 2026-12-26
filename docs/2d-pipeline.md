# Webtoon Studio — 2D-first production

Blender's scene importer and asset library remain available as optional composition/pose tools. The production pipeline now works entirely with 2D images and video, without Blender or a 3D rig.

## Run locally

- Start Ollama, ComfyUI (port 8188), the existing FastAPI backend (port 8000), and Vite (port 5173) as before.
- Install FFmpeg on CachyOS/Arch: `sudo pacman -S ffmpeg`. It is only required for video preview/motion verification.
- The still-image workflow uses the existing SDXL checkpoint by default. If you have another compatible SDXL checkpoint, set `WEBTOON_IMAGE_CHECKPOINT` to its exact installed filename before launching the backend. No weights are downloaded automatically.
- Start a new production from one or two original/authorized test panels first. Enter the exact series name from Series memory so approved assets can be reused. A blank series creates a standalone run.

## Review sequence

1. Review and approve the screenplay and character bible. If an approved design from the same series and exact character name is available, you may explicitly select it. This replaces the new AI appearance profile with that approved profile, even when wording differs.
2. The Art Agent makes a front view, a side/rear turnaround sheet and an expression sheet. It uses the front image as an img2img anchor for the sheets. A series-scoped, exact appearance match also reuses an approved design automatically. Different outfits/appearance profiles or checkpoint changes normally create a different design. Generated views can still drift or have incorrect poses: review all three, replace individual PNGs if needed, then approve. A failed generation can retry missing files. Generated images are sequential with one GPU reservation per batch, not one reload per image.
3. Approved designs and revisions are stored under `storage/characters_2d/<design-id>/` with hashes, appearance metadata and a current-revision manifest. Revisions are independent copies, and already-created runs keep their own images. Only explicit artwork approval publishes the library. Back up `storage/`; it is gitignored.
4. Review the storyboard and generate keyframes. Original source panels are used for shot composition where possible. If none is present, a single-character shot can use its approved front image as an img2img fallback; other shots use text. All prompts include approved appearance details. The default is not IP-Adapter or ControlNet identity conditioning; the optional single-character IP-Adapter mode is described in [visual engines](visual-engines.md). Review and optionally replace individual keyframes before approving. Failed generation can retry missing files.
5. After approving keyframes, open **2D animation**. Click **Build preview**. It assembles a silent 1024×576, 24-fps H.264 MP4 with the exact storyboard duration and basic camera pan/push/pull/hold motion. This is a low-resource animatic, not synthesized character movement. It does not require any video-generation model. Download via the preview link.
6. Optional: configure a real image-to-video workflow and generate motion for one shot at a time. Preview the generated shot, regenerate if needed, and choose **Use generated motion clips where available** when assembling. Short clips are frozen on their last frame and longer clips are trimmed to match the shot duration. The preview reports the number of generated-motion shots, not just still-image motion. Audio, lip sync, interpolation and final cleanup are not yet implemented.

## Optional: wire up your installed image-to-video workflow

The backend deliberately does **not** assume a particular video checkpoint or custom node set. First choose a local image-to-video workflow that runs on your hardware and produces an MP4 in ComfyUI. Export its **API-format** JSON (a node-ID keyed graph with `class_type` and `inputs`, not the normal UI workflow JSON). Wrap that graph in a local JSON file with these fields:

| Field | Purpose |
|---|---|
| `workflow` | Full tested ComfyUI API-format graph |
| `output_node` | String ID of the MP4-saving node in that graph |
| `output_key` | History output field containing MP4 file records (e.g. `gifs` or `videos`, depending on the installed node) |
| `fps` | Requested model/output frame rate, default 16 |
| `frame_stride` | Frame-count stride, default 4 for models with 1 + 4k lengths; set as required by your workflow |
| `max_frames` | Workload cap, default 81; lower for VRAM-constrained tests if supported by your model |
| `timeout_seconds` | Wait limit, default 1200 seconds |

Replace the applicable values in the real graph's node `inputs` with these exact JSON string placeholders (the backend substitutes them as correctly typed values):

- `__WEBTOON_IMAGE__` — uploaded approved keyframe file name (required)
- `__WEBTOON_MOTION__` — shot-specific motion/action/continuity prompt (required)
- `__WEBTOON_SEED__` — integer seed (required)
- `__WEBTOON_FRAMES__` — model-compatible bounded frame count (required unless `__WEBTOON_DURATION__` is used)
- `__WEBTOON_DURATION__` — shot duration in seconds (optional alternative)
- `__WEBTOON_FPS__` — integer FPS (optional)

For example, in the real graph's LoadImage node the image input becomes `"image": "__WEBTOON_IMAGE__"`. The backend requires an actual MP4 output record accessible via ComfyUI's `/view` endpoint. The custom wrapper alone is not an installable workflow; model weights and custom nodes are installed separately. A built-in Wan preset is described in [visual engines](visual-engines.md). Video VRAM usage depends on your selected model, quantization and resolution; start with a single short shot. Do not run another GPU-heavy model at the same time.

Launch the backend after setting the path, e.g. in Bash:

```sh
cd ~/Projects/webtoon-studio/backend
export WEBTOON_VIDEO_WORKFLOW="$HOME/webtoon-motion-api.json"
uv run uvicorn app.main:app --reload
```

Without a custom workflow or enabled built-in video preset, the animatic remains available, but real video generation is disabled. If the workflow times out, inspect the ComfyUI queue before retrying. Only configure trusted local workflows. The application remains a local single-user studio, not a public server.

## Verification

```sh
cd backend
uv run python -m unittest discover -s tests -v
cd ../frontend
npm run build
```

The tests include mock ComfyUI image/video calls, exact and explicitly selected design reuse, approved revision changes, invalid citation handling, one-GPU-session image batching, and real FFmpeg duration checks. The graph/API integration test also exercises checkpoints and retries with mocked AI calls when LangGraph is installed. Live ComfyUI image identity and motion quality still require visual review on the owner's PC.

For the optional built-in Animagine, IP-Adapter and Wan2.2 integrations, see [visual engines](visual-engines.md).

For local dialogue, voice casting, Rhubarb mouth timing and dubbed previews, see [voice and dialogue](voice-and-dialogue.md).

For final episode export, visual mouth animation, RIFE, Real-ESRGAN and mixing see [finishing guide](final-export.md).
