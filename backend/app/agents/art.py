"""Generate compact 2D reference sets, with a shared front-view anchor."""
import copy
from io import BytesIO
from contextlib import AsyncExitStack
from pathlib import Path

from PIL import Image, ImageOps

from app.services.comfyui import image_generation_session
from app.services.visual_engines import reference_enabled
from app.services.character_assets import (VIEWS, appearance, atomic_bytes, character_path,
                                            check_png, design_id, design_source, approved_record, reuse, seed_for)

SIZE = 768


def reference_png(data, size=(SIZE, SIZE)):
    with Image.open(BytesIO(data)) as image:
        image = ImageOps.pad(ImageOps.exif_transpose(image).convert("RGB"), size,
                             method=Image.Resampling.LANCZOS, color=(255, 255, 255))
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


class ArtAgent:
    def __init__(self):
        self.name = "Art Agent"

    def build_character_prompt(self, character: dict, view="front") -> str:
        details = appearance(character)
        description = "; ".join(f"{k}: {', '.join(v) if isinstance(v, list) else v}"
                                for k, v in details.items())
        views = {
            "front": "one full-body character, exact front view, neutral standing pose, feet visible",
            "turnaround": "two clean full-body views of the SAME character, side profile on left, rear view on right, separated, equal scale",
            "expressions": "three head-and-shoulder portraits of the SAME character, neutral, happy, concerned, separated, identical hairstyle and outfit",
        }
        return ("Professional original 2D anime character reference, clean line art, flat cel shading, "
                "consistent proportions, plain white background, no text or labels, "
                f"{views[view]}. Maintain these specific features and outfit: {description}.")

    async def run(self, character_bible: dict, run_id: str, run_directory: Path,
                  series: str = "", library: Path | None = None) -> dict:
        bible = copy.deepcopy(character_bible)
        output = run_directory / "characters"
        output.mkdir(parents=True, exist_ok=True)
        async with AsyncExitStack() as stack:
            generate = None
            for character in bible["characters"]:
                character_id = character["character_id"]
                source = design_source()
                key = design_id(series or run_id, character, source)
                chosen = character.get("selected_design_id")
                if chosen:
                    if not series or library is None:
                        raise ValueError("Selected character design has no series library")
                    record = approved_record(library, chosen, series, character["name"])
                    source = record["design_source"]
                    if design_id(series, character, source) != chosen:
                        raise ValueError("Selected design appearance changed")
                    key = chosen
                reused = bool(series and library is not None and reuse(library, key, output, character_id))
                if chosen and not reused:
                    raise ValueError("Selected approved design is no longer available")
                # A per-run receipt prevents using old or partial artwork for a changed design.
                front_path = character_path(output, character_id, "front")
                receipt = front_path.with_suffix(".design")
                if not reused and (not receipt.is_file() or receipt.read_text().strip() != key):
                    for view in VIEWS:
                        character_path(output, character_id, view).unlink(missing_ok=True)
                if not reused:
                    for view in VIEWS:
                        path = character_path(output, character_id, view)
                        if path.is_file():
                            try:
                                check_png(path.read_bytes())
                                continue
                            except (OSError, ValueError):
                                path.unlink()
                        anchor = reference_png(front_path.read_bytes()) if view != "front" else None
                        if generate is None:
                            generate = await stack.enter_async_context(image_generation_session())
                        ipadapter = reference_enabled()
                        image = await generate(prompt=self.build_character_prompt(character, view),
                            width=SIZE, height=SIZE, reference_image=None if ipadapter else anchor,
                            identity_image=anchor if ipadapter else None,
                            denoise=0.82 if view == "turnaround" else 0.72,
                            seed=seed_for(key, view))
                        atomic_bytes(path, check_png(image))
                        # Each completed view can be reused after a retry within this run.
                        atomic_bytes(receipt, key.encode())
                else:
                    atomic_bytes(receipt, key.encode())
                character["design_id"] = key
                character["design_source"] = source
                character["art_reused"] = reused
                character["image_prompt"] = self.build_character_prompt(character)
                base = f"/api/production/{run_id}/characters/{character_id}"
                character["portrait_url"] = f"{base}/image"
                character["references"] = [{"view": view, "url": f"{base}/references/{view}"} for view in VIEWS]
        return bible
