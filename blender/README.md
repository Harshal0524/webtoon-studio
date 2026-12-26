# Webtoon Studio for Blender

Install `webtoon_studio.py` as a legacy add-on from disk in Blender's Add-ons preferences and enable **Webtoon Studio Episode**. Tested with Blender 4.3.2.

1. Start the studio backend and frontend as usual. In **Series memory**, enter the series name, open it and choose an episode.
2. Analyze one to four panel images. This runs the Story Agent separately from a saved production. Review the evidence, enter your name, then approve or discard each proposed fact. A replacement closes the previous open fact starting at the selected episode. Approval requires resolving any overlapping validity ranges.
3. **Export memory** downloads only the approved episode snapshot. For timed scenes, first load a production with an approved screenplay under Production. Check the title and episode before choosing **Export with approved screenplay**. Production IDs are not automatically linked to episode numbers.
4. In Blender choose **File → Import → Webtoon Studio Episode (.json)**. Each import creates a separate scene. Scrub the 24 fps timeline to inspect the cuts. Each screenplay scene gets a camera and marker, with direction and action in the camera object's custom properties. A memory-only package creates a five-second layout.
5. The Subjects collection contains named empties with approved facts in custom properties. Open the episode JSON in Blender's Text Editor for dialogue and scene notes. These empties and the default camera angles are layout guides. Add models and animation before rendering.

For a headless smoke test from the repository root run

```sh
blender -b -t 1 --factory-startup --python-exit-code 1 -P blender/test_episode.py
```
