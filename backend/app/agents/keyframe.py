"""Generate 2D keyframes from reviewed designs and original panel composition."""
import copy
import re
from io import BytesIO
from contextlib import AsyncExitStack
from pathlib import Path

from PIL import Image, ImageOps

from app.services.character_assets import appearance, atomic_bytes, character_path, check_png, seed_for
from app.services.comfyui import image_generation_session


class KeyframeAgent:
    def __init__(self):
        self.name = "Keyframe Agent"
        self.width = 1024
        self.height = 576
        self.use_source_panels = True

    def prepare_reference(self, path: Path) -> bytes:
        with Image.open(path) as image:
            image = ImageOps.pad(ImageOps.exif_transpose(image).convert("RGB"),
                (self.width, self.height), method=Image.Resampling.LANCZOS, color=(128, 128, 128))
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            return buffer.getvalue()

    def build_prompt(self, shot: dict, character_map: dict) -> str:
        descriptions = []
        for character_id in shot["character_ids"]:
            character = character_map[character_id]
            details = appearance(character)
            descriptions.append(f"{character['name']}: " + "; ".join(
                f"{key}: {', '.join(value) if isinstance(value, list) else value}"
                for key, value in details.items()))
        return ("Cinematic 2D anime still frame, clean line art, cel shading, detailed background, "
                "widescreen composition, no speech bubbles, no subtitles, no text. "
                f"Shot type: {shot['shot_type']}. Scene: {shot['keyframe_prompt']}. "
                f"Action: {shot['action']}. Preserve approved character designs: {'; '.join(descriptions)}.")

    async def run(self, storyboard: dict, character_bible: dict, run_id: str, run_directory: Path) -> dict:
        storyboard = copy.deepcopy(storyboard)
        character_map = {c["character_id"]: c for c in character_bible["characters"]}
        output_directory = run_directory / "keyframes"
        output_directory.mkdir(parents=True, exist_ok=True)
        async with AsyncExitStack() as stack:
            generate = None
            for shot in storyboard["shots"]:
                shot_id = shot["shot_id"]
                if not re.fullmatch(r"shot_[0-9]{3,}", shot_id):
                    raise ValueError("Invalid shot ID.")
                prompt = self.build_prompt(shot, character_map)
                output_path = output_directory / f"{shot_id}.png"
                reference_image = None
                source_panel = None
                reference_character = None
                if self.use_source_panels:
                    for number in shot["source_panels"]:
                        if type(number) is not int or not 1 <= number <= 4:
                            continue
                        panel_path = run_directory / f"panel_{number}.img"
                        if panel_path.is_file():
                            reference_image = self.prepare_reference(panel_path)
                            source_panel = number
                            break
                # An approved single-character front view is a useful image-to-image
                # fallback when an original composition panel is unavailable. Multiple
                # portraits are not composited into a misleading pseudo-scene.
                if reference_image is None and len(shot["character_ids"]) == 1:
                    char_id = shot["character_ids"][0]
                    path = character_path(run_directory / "characters", char_id, "front")
                    if path.is_file():
                        reference_image = self.prepare_reference(path)
                        reference_character = char_id
                if output_path.exists():
                    try:
                        check_png(output_path.read_bytes())
                    except (OSError, ValueError):
                        output_path.unlink()
                if not output_path.exists():
                    if generate is None:
                        generate = await stack.enter_async_context(image_generation_session())
                    image_data = await generate(prompt=prompt, width=self.width, height=self.height,
                        reference_image=reference_image, denoise=0.65 if source_panel else 0.8,
                        seed=seed_for(run_id, shot_id))
                    atomic_bytes(output_path, check_png(image_data))
                shot["keyframe_url"] = f"/api/production/{run_id}/shots/{shot_id}/keyframe"
                shot["generation_prompt"] = prompt
                shot["reference_panel"] = source_panel
                shot["reference_character"] = reference_character
                shot["reference_kind"] = "panel" if source_panel else "character" if reference_character else "text"
        return storyboard
