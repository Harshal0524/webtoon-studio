"""Install this file as a legacy Blender add-on. No external dependencies."""
bl_info = {
    "name": "Webtoon Studio Episode",
    "author": "Webtoon Studio",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "File > Import",
    "category": "Import-Export",
}

import json
from pathlib import Path

import bpy
from bpy_extras.io_utils import ImportHelper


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
        obj.location = ((index % 6 - 2.5) * 2, index // 6 * 2, 0)
        obj["subject"] = name
        obj["facts"] = json.dumps(facts, ensure_ascii=False)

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
            context.window.scene = build(data)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def menu(self, context):
    self.layout.operator(ImportEpisode.bl_idname, text="Webtoon Studio Episode (.json)")


def register():
    bpy.utils.register_class(ImportEpisode)
    bpy.types.TOPBAR_MT_file_import.append(menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu)
    bpy.utils.unregister_class(ImportEpisode)
