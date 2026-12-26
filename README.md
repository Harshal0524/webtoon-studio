# Webtoon Studio

A local, review-driven 2D production studio: analyze original or authorized webtoon panels, maintain series memory, approve an AI screenplay and character artwork, plan shots, generate animation and dialogue, then export a finished episode. Blender remains an optional tool; the main workflow does not require 3D rigs.

## Start and test the full pipeline

The studio uses Ollama (11434), ComfyUI (8188), FastAPI (8000), and Vite (5173). Install FFmpeg for any video/audio export. Existing installations and storage remain usable.

1. Start Ollama and the installed ComfyUI instance. The default still generation uses SDXL and the story/vision agents use the already configured Ollama models.
2. From the backend directory, launch with `uv run uvicorn app.main:app --reload`. From the frontend directory use `npm install` if needed, then `npm run dev`.
3. Open the production studio at `http://localhost:5173`. Start with one short original/authorized panel scene that has a dialogue line. Review/approve each creative stage.
4. Under **Visual engines**, confirm any configured model files. **2D animation** and **Dialogue & voice** permit individual review and preview.
5. In **Final episode export**, choose resolution, voice, motion, optional lip-sync and frame enhancement. Import any local authorized soundtrack or effects. Enable generation of missing motion/dialogue if the engines are ready. Render the final episode; the background job reports progress, and the export includes the MP4, mixed WAV, subtitles when dialogue is used, and a JSON render report.
6. Review the export visually and audibly before release. A completed job does not establish artistic quality or accuracy.

For installation and usage:

- [2D production pipeline and base setup](docs/2d-pipeline.md)
- [Animagine, IP-Adapter and Wan2.2](docs/visual-engines.md)
- [Kokoro voice and Rhubarb timing](docs/voice-and-dialogue.md)
- [Visual lip-sync, frame enhancement, sound mixer and final export](docs/final-export.md)

The app is a local, single-user production MVP. Optional models must be installed and enabled by the owner; they are not downloaded automatically. With only FFmpeg and approved stills, the studio can still produce a silent final video. Generated motion, synthetic voice, mouth animation, enhanced frames, music and effects are included only when selected and successfully produced. The project does not fetch music, auto-create a soundtrack, guarantee consistent AI-generated imagery, or replace creative review. Keep the backend running during background exports.

## Automated checks

```bash
cd backend
uv run python -m unittest discover -s tests -v
cd ../frontend
npm run build
```

The tests exercise actual FFmpeg export and sprite composition with test fixtures and mocked optional model calls. Run the local short-scene acceptance test in the finishing guide with your own installed models before producing longer episodes.
