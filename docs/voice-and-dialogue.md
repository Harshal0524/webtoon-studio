# Local dialogue, voice casting and mouth-cue timing

The optional dialogue stage uses the **existing approved storyboard lines**. It does not generate extra dialogue, clone a person's voice, or upload text/audio to a remote service. It does not require a GPU. The silent animatic and existing visual engines remain unchanged.

## Install Kokoro-ONNX

Kokoro is an 82-million-parameter text-to-speech model; this integration uses the CPU ONNX wrapper and the released v1.0 English voices. See the [Kokoro-ONNX project](https://github.com/thewh1teagle/kokoro-onnx), its [model/voice files](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1) and [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M). The wrapper is MIT, the model/voices Apache 2.0, and espeak-ng/phonemizer have their own GPL terms. Review the terms before redistribution.

Use a separate virtual environment so the production backend does not acquire ONNX, phonemizer or soundfile dependencies. On CachyOS/Arch:

```bash
sudo pacman -S espeak-ng ffmpeg unzip
mkdir -p "$HOME/.local/share/webtoon-studio/voice"
uv venv --python 3.12 "$HOME/.local/share/webtoon-studio/voice/.venv"
uv pip install --python "$HOME/.local/share/webtoon-studio/voice/.venv/bin/python" kokoro-onnx soundfile
```

Download these two files from the official release into `$HOME/.local/share/webtoon-studio/voice/`:

- [kokoro-v1.0.onnx](https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx)
- [voices-v1.0.bin](https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin)

All generation runs in the local Python subprocess with CPUExecutionProvider. No competing GPU or PyTorch installation is required. The worker loads the model once for the requested batch.

## Install Rhubarb (optional)

Download the Linux ZIP from [Rhubarb Lip Sync releases](https://github.com/DanielSWolf/rhubarb-lip-sync/releases). Extract it into a directory outside the project, for example `$HOME/.local/share/webtoon-studio/rhubarb/`. Keep the executable and its accompanying resource directories together. Verify the actual executable path with `rhubarb --version` (or its full path). Rhubarb uses the English PocketSphinx recognizer with the exact approved text and outputs timed A–H/X mouth cues. See [its command-line documentation](https://github.com/DanielSWolf/rhubarb-lip-sync#command-line-options).

## Launch the studio

Start Ollama/ComfyUI/Vite as usual. Preserve your existing enabled visual-engine variables. In Bash, add these voice settings when launching the backend:

```bash
cd ~/Projects/webtoon-studio/backend
export WEBTOON_VOICE_PYTHON="$HOME/.local/share/webtoon-studio/voice/.venv/bin/python"
export WEBTOON_KOKORO_MODEL="$HOME/.local/share/webtoon-studio/voice/kokoro-v1.0.onnx"
export WEBTOON_KOKORO_VOICES="$HOME/.local/share/webtoon-studio/voice/voices-v1.0.bin"
# Adjust to the actual extracted Rhubarb binary (omit if you only want voice).
export WEBTOON_RHUBARB="$HOME/.local/share/webtoon-studio/rhubarb/rhubarb"
uv run uvicorn app.main:app --reload
```

The three Kokoro variables are required for synthesis; Rhubarb can be omitted. **Refresh status** checks the local paths/executable, not actual loaded model health. No downloads or installation are triggered by the application. The worker currently supports US and UK English, with ten built-in preset voices. No emotion-directed synthesis or voice cloning is included; a future provider may improve acting and multilingual support.

## Workflow

1. Start or load a production with at least one English dialogue line and approve its keyframes.
2. Under **Dialogue & voice**, pick a voice and speed (0.75–1.30×) for each speaker. Default voices are deterministic by exact series/speaker, not selected based on a character's gender or age. Review them; multiple characters may have the same default.
3. **Save voice cast** records the current choices. Optionally remember them for the same series and exact speaker spelling. The current run gets a snapshot; other series are isolated. Aliases are not automatically merged.
4. **Generate dialogue** produces a 24 kHz mono PCM WAV per line and one combined timeline WAV. Listen to individual lines and the whole track; download a subtitle SRT based on the same measured timings. You can regenerate after changing the cast. Missing or invalid media prevents publishing a new take; prior successful revisions are retained.
5. Shots receive 0.2 seconds before/between/after dialogue, and are extended to the next whole second if their speech is longer than the approved duration. This preserves dialogue order and never truncates the wording to fit. Silent shots retain their original duration and get silence. Original storyboard and silent preview stay unchanged. A limit of 60 seconds per shot / 10 minutes per production applies; exceptionally long dialogue must be split.
6. **Generate mouth cues** runs Rhubarb on each line's real audio with its transcript. Download JSON; each entry contains line-relative intervals plus absolute timeline times, speaker and shot ID. These are usable by a future 2D mouth rig or compositor. **No face or mouth pixels are changed yet.** In particular, a moving Wan video requires appropriate mouth artwork or a tracking/generative renderer before true visual lip sync.
7. **Build dubbed preview** renders the retimed visual sequence, holding the last frame of shorter generated clips as needed, and muxes the dialogue with FFmpeg into a separate H.264/AAC MP4. It does not replace the silent preview. This is a voice-only dub, not yet a final mix with music or sound effects.

Storage is local under `storage/production/<run-id>/dialogue/`, with a separate hash-scoped series cast under `storage/production/voice_casts/`. Model files, generated WAVs, cue JSON, and MP4s are not committed. Old generated dialogue revisions remain locally available on disk for recovery, while the playback UI uses only the active revision matching the saved cast and storyboard.

## Verification

```bash
cd backend
uv run python -m unittest discover -s tests -v
cd ../frontend
npm run build
```

Tests verify cast isolation, exact audio sample placement, shot extension, invalid WAV/cue rejection, cache invalidation, preservation of older takes, and real FFmpeg audio/video muxing. Model calls are mocked in the automated suite; verify live Kokoro speech and Rhubarb timing with a short scene on the user's PC.
