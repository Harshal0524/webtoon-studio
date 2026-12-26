# Webtoon Studio for Blender

Install `webtoon_studio.py` as a legacy add-on from disk in Blender's Add-ons preferences and enable **Webtoon Studio Episode**. Tested with Blender 4.3.2.

1. Start the studio backend and frontend as usual. In **Series memory**, enter the series name, open it and choose an episode.
2. Analyze one to four panel images. This runs the Story Agent separately from a saved production. Review the evidence, enter your name, then approve or discard each proposed fact. A replacement closes the previous open fact starting at the selected episode. Approval requires resolving any overlapping validity ranges.
3. **Export memory** downloads only the approved episode snapshot. For timed scenes, first load a production with an approved screenplay under Production. Check the title and episode before choosing **Export with approved screenplay**. Production IDs are not automatically linked to episode numbers.
4. In Blender choose **File → Import → Webtoon Studio Episode (.json)**. Each import creates a separate scene. Scrub the 24 fps timeline to inspect the cuts. Each screenplay scene gets a camera and marker, with direction and action in the camera object's custom properties. A memory-only package creates a five-second layout.
5. The Subjects collection contains named roots with approved facts in custom properties. Registered characters have editable model collections parented to their roots. Unregistered subjects retain their layout empties. Open the episode JSON in Blender's Text Editor for dialogue and scene notes.

## Reusable character assets (v0.2)

1. In Blender's 3D View, press **N** and open the **Webtoon** tab. Click **Create Character Template** and enter the character's name. This creates an original, unrigged mannequin as a starting point. Alternatively, create or import your own model into a separate character-only collection. Keep the character's feet at the origin, facing negative Y, with the model at actual scale. Put any armature and parents in the same collection.
2. Select the character collection in the Outliner (make it active), then click **Save Character Collection**. Enter the exact series and character/subject names used in your episode JSON, and confirm the collection. Re-saving a name requires enabling **Replace existing**; it creates a new revision, not a destructive overwrite.
3. Import an episode JSON as before. Matching assets are appended into the **Subjects** collection as independent editable objects, positioned by the named root empty. The Webtoon tab shows how many subjects have matching assets. The root custom properties identify the asset and revision, or explain a loading error. Unregistered subjects still get an empty.
4. Export or import a later episode from the same series to reuse the same saved character. Changing one episode's objects does not modify the library or another episode. New imports use the newest saved revision; previously imported scenes retain their own copies.

The local asset directory is `~/.local/share/webtoon-studio/characters/` by default. Set `WEBTOON_CHARACTER_LIBRARY` before starting Blender to override it. Back up this folder and your source `.blend` files; it is not automatically synced to GitHub. External textures must remain accessible or be packed in the source .blend before saving. A character is keyed by exact series and subject name (case-sensitive); aliases, episode-specific wardrobe variants, automatic rigging and motion are not implemented yet. Episode JSON v1 is unchanged. Register only models you own or have permission to use.

For a headless smoke test from the repository root run

```sh
blender -b -t 1 --factory-startup --python-exit-code 1 -P blender/test_episode.py
blender -b -t 1 --factory-startup --python-exit-code 1 -P blender/test_character_assets.py
```
