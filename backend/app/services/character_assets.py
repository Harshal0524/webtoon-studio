"""Versioned, approved 2D character references. No paths from model output."""
import hashlib
import json
import os
import re
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from app.services.comfyui import CHECKPOINT
from app.services.visual_engines import image_recipe

RECIPE_VERSION = 1
VIEWS = ("front", "turnaround", "expressions")
APPEARANCE_FIELDS = ("hair", "eyes", "body_type", "clothing", "visual_description")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()


def appearance(character):
    return {**{field: " ".join(character[field].split()) for field in APPEARANCE_FIELDS},
            "distinguishing_features": sorted(" ".join(x.split()) for x in character["distinguishing_features"])}


def design_source():
    return {"checkpoint": CHECKPOINT, "engine": image_recipe()}


def design_id(series, character, source=None):
    # An automatic reuse must match the generation recipe; a reviewer can
    # deliberately select an older approved design from another engine.
    source = design_source() if source is None else source
    payload = {"series": series.strip(), "name": character["name"].strip(),
               "appearance": appearance(character), "checkpoint": source["checkpoint"],
               "recipe": RECIPE_VERSION}
    if source.get("engine") is not None:
        payload["engine"] = source["engine"]
    return digest(payload)


def record_source(record, series, character, key):
    source = record.get("design_source")
    # Pre-engine manifests lacked generation metadata. The original default
    # checkpoint (or the currently configured legacy checkpoint) can be verified.
    candidates = [source] if source is not None else [
        {"checkpoint": CHECKPOINT, "engine": None},
        {"checkpoint": "sd_xl_base_1.0.safetensors", "engine": None},
    ]
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("checkpoint"), str):
            if design_id(series, character, candidate) == key:
                return candidate
    raise ValueError("Approved design does not match its content key")


def seed_for(*parts):
    return int(digest(parts)[:8], 16)


def character_path(directory, character_id, view):
    if not re.fullmatch(r"char_[0-9]{3,}", character_id) or view not in VIEWS:
        raise ValueError("Invalid character reference ID or view")
    filename = f"{character_id}.png" if view == "front" else f"{character_id}-{view}.png"
    return Path(directory) / filename


def check_png(data):
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format != "PNG" or max(image.size) > 4096:
                raise ValueError("Expected a valid PNG reference up to 4096 pixels")
            image.verify()
    except (Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("Invalid or oversized PNG") from exc
    return data


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp) / path.name
        target.write_bytes(data)
        os.replace(target, path)


def library_path(library, key):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Invalid character design ID")
    return Path(library) / key


def reuse(library, key, output, character_id):
    folder = library_path(library, key)
    if not folder.is_dir():
        return False
    try:
        manifest = json.loads((folder / "asset.json").read_text())
        if manifest.get("design_id") != key or manifest.get("recipe") != RECIPE_VERSION:
            return False
        # Validate all three before copying any, including content hashes.
        revision = manifest.get("revision", "")
        if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
            return False
        images = {view: check_png((folder / revision / f"{view}.png").read_bytes()) for view in VIEWS}
        if any(hashlib.sha256(data).hexdigest() != manifest["sha256"][view] for view, data in images.items()):
            return False
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False
    for view, data in images.items():
        atomic_bytes(character_path(output, character_id, view), data)
    return True


def publish_approved(library, series, run_id, run_directory, bible):
    """Only call after explicit human artwork approval. Never publish partial sets."""
    if not series:
        return
    library = Path(library)
    library.mkdir(parents=True, exist_ok=True)
    for character in bible["characters"]:
        key = character.get("design_id")
        if key is None:  # Existing runs from before the reference-sheet feature.
            continue
        source = record_source(character, series, character, key)
        folder = library_path(library, key)
        folder.mkdir(parents=True, exist_ok=True)
        images = {view: check_png(character_path(Path(run_directory) / "characters",
            character["character_id"], view).read_bytes()) for view in VIEWS}
        hashes = {view: hashlib.sha256(data).hexdigest() for view, data in images.items()}
        revision = digest(hashes)
        destination = folder / revision
        if not destination.is_dir():
            with TemporaryDirectory(dir=folder) as temp:
                staged = Path(temp) / revision
                staged.mkdir()
                for view, data in images.items():
                    (staged / f"{view}.png").write_bytes(data)
                try:
                    staged.rename(destination)
                except OSError:
                    if not destination.is_dir():
                        raise
        # Only an explicit approval publishes a new current revision. Older files
        # and already-created runs keep their independent copies.
        atomic_bytes(folder / "asset.json", json.dumps({"design_id": key, "recipe": RECIPE_VERSION,
            "revision": revision, "series": series, "name": character["name"], "approved_run_id": run_id,
            "appearance": appearance(character), "sha256": hashes, "design_source": source}, ensure_ascii=False, indent=2).encode())


def approved_record(library, key, series, name):
    """Validate a library entry and its scope before it can be offered or selected."""
    folder = library_path(library, key)
    record = json.loads((folder / "asset.json").read_text())
    if not isinstance(record, dict) or record.get("design_id") != key or record.get("recipe") != RECIPE_VERSION:
        raise ValueError("Invalid approved design manifest")
    if record.get("series") != series or record.get("name", "").strip() != name.strip():
        raise ValueError("Design does not belong to this series and character")
    revision = record.get("revision", "")
    details = record.get("appearance")
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision) or not isinstance(details, dict):
        raise ValueError("Invalid approved design revision")
    if set(details) != {*APPEARANCE_FIELDS, "distinguishing_features"} or any(not isinstance(details.get(field), str) for field in APPEARANCE_FIELDS) or not isinstance(details.get("distinguishing_features"), list) or any(not isinstance(x, str) for x in details["distinguishing_features"]):
        raise ValueError("Invalid approved appearance")
    record["design_source"] = record_source(record, series, {"name": name, **details}, key)
    for view in VIEWS:
        data = check_png((folder / revision / f"{view}.png").read_bytes())
        if hashlib.sha256(data).hexdigest() != record.get("sha256", {}).get(view):
            raise ValueError("Approved design image failed integrity check")
    return record


def design_options(library, series, name):
    if not series:
        return []
    options = []
    for manifest in Path(library).glob("*/asset.json"):
        try:
            # Filter metadata before decoding any images for unrelated characters.
            row = json.loads(manifest.read_text())
            if row.get("series") != series or row.get("name", "").strip() != name.strip():
                continue
            entry = approved_record(library, manifest.parent.name, series, name)
            options.append((manifest.stat().st_mtime, entry))
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            continue
    return [entry for _, entry in sorted(options, key=lambda x: x[0], reverse=True)[:12]]


def apply_design_choices(library, series, bible, choices):
    """Use a human-selected design verbatim even if the new LLM wording differs."""
    import copy
    result = copy.deepcopy(bible)
    characters = {c["character_id"]: c for c in result["characters"]}
    for character_id, key in choices.items():
        if not series or character_id not in characters:
            raise ValueError("Unknown character or missing series for design reuse")
        character = characters[character_id]
        try:
            record = approved_record(library, key, series, character["name"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError("The selected approved design is missing or no longer valid") from exc
        character.update(record["appearance"])
        character["selected_design_id"] = key
    return result
