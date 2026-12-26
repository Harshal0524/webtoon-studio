"""Run from repository root with blender -b -t 1 --factory-startup --python-exit-code 1 -P blender/test_episode.py"""
import json
import os
from pathlib import Path
import sys
import tempfile
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webtoon_studio as addon

addon.register()
library = tempfile.TemporaryDirectory()
os.environ["WEBTOON_CHARACTER_LIBRARY"] = library.name
original = bpy.context.scene
shot = dict(location="Hall", estimated_duration=2, action="Wait", camera_direction="Wide",
            characters=["Mira"])
episode = dict(version=1, series="North", episode=2, scenes=[shot, shot],
               facts=[dict(subject="Mira", predicate="coat", object="red", origin="canon")])
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "episode.json"
    path.write_text(json.dumps(episode))
    assert bpy.ops.webtoon.import_episode(filepath=str(path)) == {"FINISHED"}
scene = bpy.context.scene
assert scene != original and original.name in bpy.data.scenes
assert scene.render.fps == 24 and scene.frame_end == 96
assert sorted(m.frame for m in scene.timeline_markers) == [1, 49]
assert len({m.camera.name for m in scene.timeline_markers}) == 2
assert json.loads(scene.objects["Mira"]["facts"]) == episode["facts"]
assert addon.build(dict(episode, scenes=[])).frame_end == 120
count = len(bpy.data.scenes)
try:
    addon.build(dict(episode, scenes=[dict(shot, estimated_duration=-1)]))
except ValueError:
    pass
assert len(bpy.data.scenes) == count
addon.unregister()
library.cleanup()
print("Blender import passed")
