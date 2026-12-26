"""Run: blender -b -t 1 --factory-startup --python-exit-code 1 -P blender/test_character_assets.py"""
import json
import os
from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webtoon_studio as addon


def root(scene, name):
    return next(obj for obj in scene.objects if obj.get("subject") == name)


episode = dict(version=1, series="North", episode=1,
               facts=[dict(subject="Mira", predicate="coat", object="red", origin="canon")],
               scenes=[dict(location="Hall", estimated_duration=2, action="Wait",
                            camera_direction="Wide", characters=["Mira", "Ren"])])

addon.register()
with tempfile.TemporaryDirectory() as directory:
    os.environ["WEBTOON_CHARACTER_LIBRARY"] = directory
    assert bpy.ops.webtoon.create_character_template(character_name="Mira") == {"FINISHED"}
    template = bpy.context.collection
    assert len(template.all_objects) == 18
    assert all(obj.type == "MESH" for obj in template.all_objects)
    assert bpy.ops.webtoon.save_character(series="North", character_name="Mira",
                                          collection_name=template.name) == {"FINISHED"}
    series, name, asset_id = addon.asset_identity("North", "Mira")
    manifest = Path(directory) / asset_id / "asset.json"
    first = json.loads(manifest.read_text())
    assert first["series"] == series and first["name"] == name
    assert (manifest.parent / (first["revision"] + ".blend")).is_file()
    try:
        addon.save_character(template, series, name)
    except ValueError as exc:
        assert "already exists" in str(exc)
    else:
        raise AssertionError("Accidental overwrite was allowed")

    first_scene = addon.build(episode)
    second_scene = addon.build(dict(episode, episode=2))
    a = root(first_scene, "Mira")
    b = root(second_scene, "Mira")
    assert a["asset_status"] == b["asset_status"] == "loaded"
    assert a["asset_id"] == b["asset_id"] == asset_id
    assert a["asset_revision"] == b["asset_revision"] == first["revision"]
    assert root(first_scene, "Ren")["asset_status"] == "missing"
    assert len(a.children) == len(b.children) == 18
    assert not set(a.children) & set(b.children)
    assert not {obj.data for obj in a.children} & {obj.data for obj in b.children}
    assert json.loads(a["facts"]) == episode["facts"]
    bpy.context.window.scene = first_scene
    bpy.context.view_layer.update()
    head = next(obj for obj in a.children if obj.name.startswith("Head"))
    depsgraph = bpy.context.evaluated_depsgraph_get()
    assert abs(head.evaluated_get(depsgraph).matrix_world.translation.x - a.location.x) < .001
    assert abs(head.evaluated_get(depsgraph).matrix_world.translation.z - 1.65) < .001

    other_series = addon.build(dict(episode, series="South"))
    assert root(other_series, "Mira")["asset_status"] == "missing"
    case_sensitive = addon.build(dict(episode, series="north"))
    assert root(case_sensitive, "Mira")["asset_status"] == "missing"

    second = addon.save_character(template, series, name, replace=True)
    assert second["id"] == asset_id and second["revision"] != first["revision"]
    assert (manifest.parent / (first["revision"] + ".blend")).is_file()
    third_scene = addon.build(dict(episode, episode=3))
    assert root(third_scene, "Mira")["asset_revision"] == second["revision"]
    assert a["asset_revision"] == first["revision"]

    (manifest.parent / (second["revision"] + ".blend")).unlink()
    broken = addon.build(episode)
    assert root(broken, "Mira")["asset_status"] == "error"
    assert "missing" in root(broken, "Mira")["asset_error"]
    assert broken.camera is not None

    # Episode names cannot be used as filesystem paths.
    malicious = addon.asset_identity("../../outside", "../character")[2]
    assert len(malicious) == 64 and "/" not in malicious

addon.unregister()
print("Character asset tests passed")
