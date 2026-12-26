# Finishing and final episode export

The studio now has a single final-output workspace, with optional automatic generation of missing motion and dialogue. It uses approved keyframes and dialogue, not unreviewed screenplay output. All media is local, and prior silent/dubbed previews remain intact.

## Fastest first test (no extra models)

1. Start the backend, frontend, Ollama and ComfyUI as described in the earlier guides. Keep the backend running during export. Install FFmpeg and ffprobe (`sudo pacman -S ffmpeg` on CachyOS).
2. Load an existing approved production or create a new very short production. Approve its keyframes.
3. In **Final episode export**, choose 1024×576, 24 fps, Lanczos, no lip-sync. Turn off dialogue if Kokoro is not installed; turn off missing-motion generation if Wan is not configured. Render. The final MP4 contains an audio track (silence if nothing is selected). Confirm the duration and inspect the report.
4. Install/enable the earlier optional visual and voice models. Enable **Generate missing motion clips** and **Generate missing voice audio** if required, then render again. Existing generated clips are reused. A failed model job is reported and can be retried; it is not passed off as real motion or speech.
5. Enable the additional finishing tools below one at a time for your first acceptance test, then select all desired features in the same final render. A single job processes shots sequentially; progress remains visible on return to the page. Backend restarts interrupt jobs (already completed assets remain), so avoid restarting while a job is running.

## Actual visual lip-sync

Two explicit modes are provided. Choose speaking shots deliberately; **unselected shots keep their original motion or camera animatic**.

### Rhubarb + 2D mouth sprites (CPU)

Install Rhubarb per [voice setup](voice-and-dialogue.md). Generate approved dialogue; if mouth cues are missing, the final exporter generates them once when sprite lip-sync is selected.

For each speaking character in a selected shot, supply an original/authorized transparent PNG atlas with nine equally sized cells in a **3×3** layout, row-major:

```
A B C
D E F
G H X
```

Use the [Rhubarb mouth shape definitions](https://github.com/DanielSWolf/rhubarb-lip-sync#mouth-shapes) as the artist guide. Include the appropriate patch of skin/face around the mouth where needed to cover the original closed mouth. X is the idle pose. The same mouth artwork can be uploaded to multiple shots; the mouth rectangle is a per-shot/per-speaker placement on the padded 1024×576 frame. The overlay preview shows the location, and the export alpha-composites actual pixel frames based on the measured speech timings. Adjust before final export.

Select the shots with a complete placement for every speaker; the exporter intentionally replaces those shots with a locked approved still plus animated mouth layers so the mouth cannot drift with camera or character movement. This is limited 2D animation rather than a fully tracked moving face. Multiple speakers in one shot are supported if you place each mouth separately.

### MuseTalk 1.5 (experimental GPU adapter)

For moving video, the optional [MuseTalk 1.5](https://github.com/TMElyralab/MuseTalk) adapter uses the project's official normal inference CLI, with a small batch size of 2 and float16. Install it in a **separate** Python environment using its upstream instructions, including all dependencies/weights; first run its own sample successfully. Set:

```bash
export WEBTOON_MUSETALK_DIR="$HOME/Projects/MuseTalk"
export WEBTOON_MUSETALK_PYTHON="$HOME/Projects/MuseTalk/.venv/bin/python"
```

Adjust the interpreter path if using Conda. The adapter expects the installed `scripts/inference.py`, `models/musetalkV15/unet.pth`, and `models/musetalkV15/musetalk.json`; other upstream model dependencies still need to be installed. The application stages each chosen shot and its exact speech audio, invokes the local inference module, checks duration, discards the model's audio, and uses the original timing/mix.

Use only **single visible speaking faces** that you explicitly select. A single speaker label does not prove a face is visible or that the model will detect it. Anime-style faces may fail, drift, or lose line-art fidelity; inspect the result. The tool may exceed the RTX 3080's available VRAM/RAM despite modest settings. Failed selected shots stop the final job instead of silently reporting lip-sync success. Use the sprite mode or unselect the problematic shot.

MuseTalk's project describes MIT code and usable weights, but its upstream commercial-use FAQ also says to clarify HDTF dataset-related commercial use with the HDTF maintainers; third-party checkpoints have separate terms. Review those conditions before commercial release.

## RIFE and Real-ESRGAN (GPU, optional)

Download official Linux release archives from [RIFE ncnn Vulkan](https://github.com/nihui/rife-ncnn-vulkan/releases) and [Real-ESRGAN ncnn Vulkan](https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan/releases). Keep each binary with its bundled models, and make it executable. Example path configuration (adjust to actual extracted locations):

```bash
export WEBTOON_RIFE="$HOME/.local/share/webtoon-studio/rife/rife-ncnn-vulkan"
export WEBTOON_RIFE_MODEL="$HOME/.local/share/webtoon-studio/rife/rife-v4.6"
export WEBTOON_REALESRGAN="$HOME/.local/share/webtoon-studio/realesrgan/realesrgan-ncnn-vulkan"
export WEBTOON_REALESRGAN_MODELS="$HOME/.local/share/webtoon-studio/realesrgan/models"
```

Use a RIFE v4 model supporting 2× directory interpolation. The Real-ESRGAN bundle must contain the `realesr-animevideov3` 2× model. Read each upstream license and use the included model files; no third-party installation is performed by the studio.

Restart the backend with the environment variables above in addition to your earlier visual/voice variables. **Refresh status** checks executable and model directory presence, not whether Vulkan/CUDA or model inference will work. If enabled, the app requests free GPU memory from its scheduler and processes a single shot at a time. It extracts numbered frames at 24 fps, runs RIFE to exactly double the frame count (48 fps), then optionally runs Real-ESRGAN 2× on each frame before resizing the enhanced frame to 1920×1080. Frame order/count and final durations are checked. Interpolation never spans a cut. Large shots may need substantial disk scratch space and time; a conservative disk check stops jobs without enough space. The studio does not fabricate intermediate frames if RIFE fails.

No optional enhancement model is required: 24 fps + Lanczos is the baseline; 48 fps frame duplication is a compatibility option, not improved motion.

## Soundtrack, effects and mixing

Import your own original or authorized local audio (WAV/MP3/FLAC/OGG/M4A/AAC/OPUS, up to 64 MiB each). The studio does not fetch protected songs or generate a soundtrack. It normalizes imported files to local stereo PCM; music may be up to ten minutes, individual effects up to 60 seconds, and a production may import up to 20 assets. Choose included tracks, gain, and episode-relative or shot-relative start; shot starts reflect any dialogue-based extension, so effects move with the retimed shot. Music may loop to the episode length. Effects are not looped. Review relative gain; a limiter reduces peaks but does not replace a professional mix.

Final export uses the exact effective shot duration, preserving the whole dialogue line (silence and frame padding as necessary), and mixes selected audio with the voice timeline. FFmpeg encodes H.264 video and AAC audio, includes a selectable text subtitle track when an SRT exists, and keeps a separate mixed WAV and SRT. No automatic music or sound-effect creation, full animation quality assurance, or fully automatic multi-face tracking is claimed.

## Review, outputs and limits

- The job is background, local and single-server-process. It survives closing the browser, not killing/restarting the backend. Refresh progress while rendering. Failed/interrupted jobs are retryable; already generated motion/voices survive, and the previous successful export is preserved.
- Exports are in `storage/production/<run-id>/finish/exports/<revision>/`. Each successful revision includes `episode.mp4`, `mix.wav`, optional `dialogue.srt`, and `report.json`. The latest successful export is shown in the UI even if a subsequent job fails.
- The report lists each shot's mode, actual requested output dimensions/frame rate, original/effective duration, lip-synced shot count, chosen options and dialogue revision. A 48-fps duplicate-frame export is distinguished from RIFE interpolation by its options; a sprite shot is distinguished from full video face inference.
- The supported timeline is up to ten minutes and 120 shots. This application is not a public multi-user server; don't expose it directly to the internet. No external assets or engines are automatically downloaded.
- Rendering, voice acting, appearance consistency, and AI motion quality still need review on your local GPU. If you see artifacts, turn off a specific optional engine and rerender, without losing the original keyframes or previews.

## Complete acceptance checklist

- Analyze one short scene with dialogue, approve screenplay, characters, reference images, storyboard and keyframes.
- Verify still-only silent preview. Generate one real Wan motion clip if configured.
- Save voice cast, generate dialogue and listen to all lines; generate Rhubarb cue JSON.
- Supply a mouth atlas and render a sprite shot; verify playback visibly changes mouth pixels at the spoken timing. If using MuseTalk, smoke-test a single visible speaking face first.
- Import a short effect and optional music, place them and verify they can be heard at the correct time.
- Render one 24 fps export, then a short 48 fps RIFE + 1080p Real-ESRGAN export if installed.
- Download the final MP4, mix, subtitles and report. Compare reported durations and inspect all selected shots.
- Confirm a failed or interrupted optional tool does not overwrite the previous successful export.

The automated backend suite uses real FFmpeg, PCM/image fixtures and mock optional AI engines. The portable GPU model binaries and model weights are not included or exercised by these tests; test them after installing locally.
