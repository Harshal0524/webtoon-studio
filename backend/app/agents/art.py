import copy
import re

from pathlib import Path

from app.services.comfyui import generate_image


class ArtAgent:

    def __init__(self):
        self.name = "Art Agent"

    def build_character_prompt(
        self,
        character: dict,
    ) -> str:

        details = [
            character["visual_description"],
            f"Hair: {character['hair']}",
            f"Eyes: {character['eyes']}",
            f"Body type: {character['body_type']}",
            f"Clothing: {character['clothing']}",
            *character["distinguishing_features"],
        ]

        appearance = ", ".join(details)

        return (
            "Professional 2D anime character design, "
            "single character, full body portrait, "
            "standing in a neutral pose, "
            "clean line art, cel shading, "
            "consistent proportions, "
            "plain white background, "
            f"{appearance}"
        )

    async def run(
        self,
        character_bible: dict,
        run_id: str,
        run_directory: Path,
    ) -> dict:

        bible = copy.deepcopy(character_bible)

        output_directory = run_directory / "characters"

        output_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        for character in bible["characters"]:

            character_id = character["character_id"]

            if not re.fullmatch(
                r"char_[0-9]{3,}",
                character_id,
            ):
                raise ValueError("Invalid character ID.")

            prompt = self.build_character_prompt(character)

            image_path = (
                output_directory / f"{character_id}.png"
            )

            if not image_path.exists():

                image_data = await generate_image(prompt)

                if not image_data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise RuntimeError(
                        "ComfyUI did not return a PNG image."
                    )

                temporary_path = image_path.with_suffix(".tmp")

                temporary_path.write_bytes(image_data)

                temporary_path.replace(image_path)

            character["image_prompt"] = prompt

            character["portrait_url"] = (
                f"/api/production/{run_id}"
                f"/characters/{character_id}/image"
            )

        return bible