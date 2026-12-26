"""Install this file as a legacy Blender add-on. No external dependencies."""
bl_info = {
    "name": "Webtoon Studio Episode",
    "author": "Webtoon Studio",
    "version": (0, 2, 0),
    "blender": (4, 0, 0),
    "location": "File > Import; 3D View > Sidebar > Webtoon",
    "category": "Import-Export",
}

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import bmesh
import bpy
from bpy_extras.io_utils import ImportHelper


def character_library():
    return Path(os.getenv("WEBTOON_CHARACTER_LIBRARY",
                          "~/.local/share/webtoon-studio/characters")).expanduser()


def asset_identity(series, name):
    series, name = series.strip(), name.strip()
    if not series or not name:
        raise ValueError("Series and character name are required")
    key = json.dumps([series, name], ensure_ascii=False).encode("utf-8")
    return series, name, hashlib.sha256(key).hexdigest()


def save_character(collection, series, name, replace=False):
    """Save a self-contained collection as a new local asset revision."""
    series, name, asset_id = asset_identity(series, name)
    objects = set(collection.all_objects)
    if not any(obj.type == "MESH" for obj in objects):
        raise ValueError("Character collection must contain at least one mesh")
    if any(obj.parent is not None and obj.parent not in objects for obj in objects):
        raise ValueError("Character collection has a parent outside the collection")
    if any(obj.type in {"CAMERA", "LIGHT"} for obj in objects):
        raise ValueError("Use a character-only collection without cameras or lights")
    folder = character_library() / asset_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "asset.json"
    if manifest.exists() and not replace:
        raise ValueError("Character already exists. Enable Replace existing to save a new revision.")
    revision = uuid4().hex
    filename = f"{revision}.blend"
    entry = dict(version=1, id=asset_id, series=series, name=name,
                 revision=revision, collection=collection.name)
    # Publish the manifest only after the entire .blend is written. Older revisions
    # are retained so updating an asset cannot lose the previous source file.
    with TemporaryDirectory(dir=folder) as temp:
        temp = Path(temp)
        bpy.data.libraries.write(str(temp / filename), {collection},
                                 path_remap="ABSOLUTE", fake_user=True)
        (temp / "asset.json").write_text(json.dumps(entry, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
        (temp / filename).replace(folder / filename)
        (temp / "asset.json").replace(manifest)
    return entry


def load_character(series, name):
    """Append editable, independent objects; never take file paths from episode JSON."""
    if not name.strip():
        return None
    series, name, asset_id = asset_identity(series, name)
    folder = character_library() / asset_id
    manifest = folder / "asset.json"
    if not manifest.exists():
        return None
    entry = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(entry, dict) or any(entry.get(k) != v for k, v in (
        ("version", 1), ("id", asset_id), ("series", series), ("name", name)
    )):
        raise ValueError("Invalid character asset manifest")
    revision = entry.get("revision")
    collection_name = entry.get("collection")
    if (not isinstance(revision, str) or len(revision) != 32
            or any(c not in "0123456789abcdef" for c in revision)
            or not isinstance(collection_name, str) or not collection_name):
        raise ValueError("Invalid character revision or collection name")
    path = folder / f"{revision}.blend"
    if not path.is_file():
        raise ValueError("Character .blend file is missing")
    with bpy.data.libraries.load(str(path), link=False) as (source, target):
        if collection_name not in source.collections:
            raise ValueError("Character collection is missing from its .blend file")
        target.collections = [collection_name]
    collection = target.collections[0]
    if collection is None:
        raise ValueError("Could not append character collection")
    return entry, collection


def create_template(scene, name):
    """Original, unrigged neutral mannequin, standing at origin and facing -Y."""
    name = name.strip()
    if not name:
        raise ValueError("Character name is required")
    collection = bpy.data.collections.new(f"Character - {name}")
    collection["webtoon_character"] = name
    scene.collection.children.link(collection)
    materials = {}
    for label, color in (("Slate", (0.16, 0.26, 0.37, 1)),
                         ("Porcelain", (0.72, 0.76, 0.79, 1)),
                         ("Graphite", (0.06, 0.10, 0.15, 1))):
        material = bpy.data.materials.new(f"{name} {label}")
        material.diffuse_color = color
        materials[label] = material

    def part(label, location, scale, material):
        mesh = bpy.data.meshes.new(f"{name} {label}")
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1)
        bm.to_mesh(mesh)
        bm.free()
        for face in mesh.polygons:
            face.use_smooth = True
        obj = bpy.data.objects.new(label, mesh)
        collection.objects.link(obj)
        obj.location, obj.scale = location, scale
        mesh.materials.append(materials[material])
        return obj

    part("Head", (0, 0, 1.65), (.20, .17, .25), "Porcelain")
    part("Neck", (0, 0, 1.40), (.08, .08, .14), "Porcelain")
    part("Torso", (0, 0, 1.15), (.24, .13, .30), "Slate")
    part("Hips", (0, 0, .87), (.20, .13, .16), "Graphite")
    for side, sign in (("L", 1), ("R", -1)):
        part(f"Eye.{side}", (.075 * sign, -.155, 1.68), (.026, .018, .035), "Graphite")
        part(f"Arm.{side}", (.31 * sign, 0, 1.17), (.075, .075, .22), "Slate").rotation_euler.y = sign * -.40
        part(f"Forearm.{side}", (.43 * sign, 0, .86), (.065, .065, .18), "Porcelain").rotation_euler.y = sign * -.24
        part(f"Hand.{side}", (.48 * sign, 0, .66), (.065, .05, .09), "Porcelain")
        part(f"Leg.{side}", (.11 * sign, 0, .62), (.102, .105, .25), "Graphite")
        part(f"Shin.{side}", (.11 * sign, 0, .27), (.085, .09, .24), "Graphite")
        part(f"Foot.{side}", (.11 * sign, -.065, .065), (.09, .15, .065), "Slate")
    return collection


def validate(data):
    def check(ok):
        if not ok:
            raise ValueError("Invalid Webtoon Studio v1 episode")

    check(isinstance(data, dict) and data.get("version") == 1)
    check(isinstance(data.get("series"), str) and data["series"].strip())
    check(type(data.get("episode")) is int and 1 <= data["episode"] <= 99999)
    for key, limit in (("facts", 5000), ("scenes", 500)):
        check(isinstance(data.get(key), list) and len(data[key]) <= limit)
    for fact in data["facts"]:
        check(isinstance(fact, dict) and all(isinstance(fact.get(k), str)
              for k in ("subject", "predicate", "object", "origin")))
    total = 0
    for shot in data["scenes"]:
        check(isinstance(shot, dict))
        check(all(isinstance(shot.get(k), str)
                  for k in ("location", "action", "camera_direction")))
        check(isinstance(shot.get("characters"), list)
              and all(isinstance(n, str) for n in shot["characters"]))
        duration = shot.get("estimated_duration")
        check(type(duration) is int and 0 < duration <= 3600)
        total += duration
    check(total * 24 <= 1048574)


def build(data):
    validate(data)
    title = f'{data["series"][:24]} E{data["episode"]:03d}'
    scene = bpy.data.scenes.new(title)
    scene.render.fps = 24
    scene.render.fps_base = 1
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 100
    scene["series"] = data["series"]
    scene["episode"] = data["episode"]
    notes = bpy.data.texts.new(title + " - episode.json")
    notes.write(json.dumps(data, ensure_ascii=False, indent=2))
    scene["episode_notes"] = notes.name

    def group(name):
        collection = bpy.data.collections.new(name)
        scene.collection.children.link(collection)
        return collection

    cast = group("Subjects")
    cameras = group("Shot cameras")
    subjects = {}
    for fact in data["facts"]:
        subjects.setdefault(fact["subject"], []).append(fact)
    for shot in data["scenes"]:
        for name in shot["characters"]:
            subjects.setdefault(name, [])
    for index, (name, facts) in enumerate(subjects.items()):
        obj = bpy.data.objects.new(name, None)
        cast.objects.link(obj)
        obj.empty_display_type = "CIRCLE"
        obj.show_name = True
        obj["subject"] = name
        obj["facts"] = json.dumps(facts, ensure_ascii=False)
        obj["asset_status"] = "missing"
        try:
            asset = load_character(data["series"], name)
            if asset:
                entry, collection = asset
                cast.children.link(collection)
                for child in collection.all_objects:
                    if child.parent is None:
                        child.parent = obj
                        child.matrix_parent_inverse.identity()
                obj["asset_status"] = "loaded"
                obj["asset_id"] = entry["id"]
                obj["asset_revision"] = entry["revision"]
        except (OSError, ValueError, RuntimeError, TypeError, UnicodeError) as exc:
            obj["asset_status"] = "error"
            obj["asset_error"] = str(exc)
        obj.location = ((index % 6 - 2.5) * 2, index // 6 * 2, 0)

    frame = 1
    shots = data["scenes"] or [dict(location="Layout", estimated_duration=5,
                                    action="", camera_direction="")]
    for number, shot in enumerate(shots, 1):
        name = f'S{number:03d} {shot["location"][:32]}'
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        cameras.objects.link(cam)
        cam.location = (0, -17, 5)
        cam.rotation_euler = (-cam.location).to_track_quat("-Z", "Y").to_euler()
        cam["action"] = shot["action"]
        cam["direction"] = shot["camera_direction"]
        marker = scene.timeline_markers.new(name, frame=frame)
        marker.camera = cam
        if number == 1:
            scene.camera = cam
        frame += shot["estimated_duration"] * 24
    scene.frame_end = frame - 1
    return scene


class ImportEpisode(bpy.types.Operator, ImportHelper):
    bl_idname = "webtoon.import_episode"
    bl_label = "Import Webtoon Studio Episode"
    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".json"
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        try:
            path = Path(self.filepath)
            if path.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("Episode file exceeds 16 MiB")
            data = json.loads(path.read_text(encoding="utf-8"))
            scene = build(data)
            context.window.scene = scene
            errors = [obj for obj in scene.objects if obj.get("asset_status") == "error"]
            if errors:
                self.report({"WARNING"}, f"{len(errors)} character assets failed; see their asset_error properties")
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def menu(self, context):
    self.layout.operator(ImportEpisode.bl_idname, text="Webtoon Studio Episode (.json)")


class CreateCharacterTemplate(bpy.types.Operator):
    bl_idname = "webtoon.create_character_template"
    bl_label = "Create Character Template"
    bl_options = {"REGISTER", "UNDO"}
    character_name: bpy.props.StringProperty(name="Character name", default="Character")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            collection = create_template(context.scene, self.character_name)
            context.view_layer.active_layer_collection = context.view_layer.layer_collection.children[collection.name]
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in collection.all_objects:
                obj.select_set(True)
            context.view_layer.objects.active = collection.objects.get("Torso") or collection.objects[0]
        except (ValueError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Template created. Save its collection to reuse it in episodes.")
        return {"FINISHED"}


class SaveCharacter(bpy.types.Operator):
    bl_idname = "webtoon.save_character"
    bl_label = "Save Character Collection"
    series: bpy.props.StringProperty(name="Series")
    character_name: bpy.props.StringProperty(name="Character name")
    collection_name: bpy.props.StringProperty(name="Collection")
    replace: bpy.props.BoolProperty(name="Replace existing", default=False)

    def invoke(self, context, event):
        self.series = context.scene.get("series", "")
        self.collection_name = context.collection.name
        self.character_name = context.collection.get("webtoon_character", "")
        self.replace = False
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        self.layout.prop(self, "series")
        self.layout.prop(self, "character_name")
        self.layout.prop_search(self, "collection_name", bpy.data, "collections")
        self.layout.prop(self, "replace")
        self.layout.label(text="Use the exact series and subject names from the episode.")

    def execute(self, context):
        try:
            collection = bpy.data.collections.get(self.collection_name)
            if collection is None:
                raise ValueError("Select a character collection")
            save_character(collection, self.series, self.character_name, self.replace)
        except (OSError, ValueError, RuntimeError, UnicodeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Character saved to the local library")
        return {"FINISHED"}


class CharacterAssetsPanel(bpy.types.Panel):
    bl_idname = "VIEW3D_PT_webtoon_character_assets"
    bl_label = "Character Assets"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Webtoon"

    def draw(self, context):
        layout = self.layout
        layout.operator(CreateCharacterTemplate.bl_idname, icon="MESH_UVSPHERE")
        layout.operator(SaveCharacter.bl_idname, icon="FILE_TICK")
        layout.label(text=f"Active: {context.collection.name}")
        if context.scene.get("series"):
            layout.label(text=f"Series: {context.scene['series']}")
            roots = [obj for obj in context.scene.objects if "asset_status" in obj]
            layout.label(text=f"Loaded: {sum(obj['asset_status'] == 'loaded' for obj in roots)}/{len(roots)} subjects")


CLASSES = (ImportEpisode, CreateCharacterTemplate, SaveCharacter, CharacterAssetsPanel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
