import copy
import re

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from app.services.comfyui import generate_image


class KeyframeAgent:

    def __init__(self):
        self.name = "Keyframe Agent"
        self.width = 1024
        self.height = 576
        self.use_source_panels = True

    def prepare_reference(self, path: Path) -> bytes:

        with Image.open(path) as image:

            image = ImageOps.exif_transpose(image)
            image = image.convert("RGB")

            image = ImageOps.pad(
                image,
                (self.width, self.height),
                method=Image.Resampling.LANCZOS,
                color=(128, 128, 128),
            )

            buffer = BytesIO()

            image.save(buffer, format="PNG")

            return buffer.getvalue()

    def build_prompt(
        self,
        shot: dict,
        character_map: dict,
    ) -> str:

        descriptions = []

        for character_id in shot["character_ids"]:

            character = character_map[character_id]

            descriptions.append(
                character["visual_description"]
            )

        character_details = "; ".join(descriptions)

        return (
            "Cinematic 2D anime still frame, "
            "professional animation, clean line art, "
            "cel shading, detailed background, "
            "widescreen composition, "
            "no speech bubbles, no subtitles, no text. "
            f"Shot type: {shot['shot_type']}. "
            f"Scene: {shot['keyframe_prompt']}. "
            f"Characters: {character_details}."
        )

    async def run(
        self,
        storyboard: dict,
        character_bible: dict,
        run_id: str,
        run_directory: Path,
    ) -> dict:

        storyboard = copy.deepcopy(storyboard)

        character_map = {
            character["character_id"]: character
            for character in character_bible["characters"]
        }

        output_directory = run_directory / "keyframes"

        output_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        for shot in storyboard["shots"]:

            shot_id = shot["shot_id"]

            if not re.fullmatch(
                r"shot_[0-9]{3,}",
                shot_id,
            ):
                raise ValueError("Invalid shot ID.")

            prompt = self.build_prompt(
                shot,
                character_map,
            )

            output_path = (
                output_directory / f"{shot_id}.png"
            )

            reference_image = None
            source_panel = None

            if self.use_source_panels:

                for panel_number in shot["source_panels"]:

                    panel_path = (
                        run_directory
                        / f"panel_{panel_number}.img"
                    )

                    if panel_path.is_file():

                        reference_image = self.prepare_reference(
                            panel_path
                        )

                        source_panel = panel_number

                        break

            if not output_path.exists():

                image_data = await generate_image(
                    prompt=prompt,
                    width=self.width,
                    height=self.height,
                    reference_image=reference_image,
                    denoise=0.65,
                )

                if not image_data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise RuntimeError(
                        "ComfyUI did not return a PNG image."
                    )

                temporary_path = output_path.with_suffix(".tmp")

                temporary_path.write_bytes(image_data)
                temporary_path.replace(output_path)

            shot["keyframe_url"] = (
                f"/api/production/{run_id}"
                f"/shots/{shot_id}/keyframe"
            )

            shot["generation_prompt"] = prompt
            shot["reference_panel"] = source_panel

        return storyboard