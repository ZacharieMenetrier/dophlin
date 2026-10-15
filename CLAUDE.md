<!-- Keep this file short (<200 lines): every line loads in every session. Ask of each line:
     "would removing it make Claude make a mistake?" Rendering preferences and the GPU benchmark
     recipe live in Claude's auto memory, not here. -->

# Dophlin

A modern PS1-style exploration game: low poly, point-filtered pixel textures, rendered at full
screen resolution. Unity 6000.4 + URP 17.4 (Render Graph), developed on an M1 Pro (Metal).
Must still run on "any computer".

## Layout

- `Blender/` — Python scripts that generate the world in Blender (run inside Blender, not from a shell):
  `world.py` (tile grid, drives the others) → `mesa_generator.py` (terrain, water, falls),
  `tree.py`, `texture_apply.py`; `dophlin_unity_export.py` is the "Export to Unity" add-on.
- `Assets/Dophlin/` — all game content. `Scripts/Rendering` (URP renderer features, sun shadow
  cache, sky, fog), `Scripts/Player`, `Shaders` (hand-written HLSL), `Editor` (import + generators).
- `Assets/Editor/PaletteRecolor.cs` — recolors the atlas with a palette from `Assets/LOSPEC`.
- Third-party, don't edit: `Fantasy_Heroes_Free`, `Mixamo`, `LOSPEC`, `TutorialInfo`.
- Design docs: `Plan visuel – jeu PS1 moderne (Unity URP).md` (rendering plan, French),
  `water_plan.md` (water to-do list; tick items as they're done).

## World pipeline

- The world (terrain, water, grass, trees) is authored **only** in the Blender scripts. Change the
  generator, never the exported result. Characters, gameplay and everything else are built in Unity.
- Export writes FBX, `tex_atlas.png`, `Data/*.json`, `Data/WaterDistances*.bytes` and finally
  `Data/last_export.txt`; `DophlinImport.cs` sees that stamp, rebuilds the "World" object in the
  open scene and saves it (also `Tools > Dophlin > Rebuild World`).
- Generated, don't hand-edit (change their generator instead): `Models/*.fbx`, `Models/Trees/`,
  `Data/*`, `Textures/WaterDistances*.asset`, `Materials/Water Tile *.mat`, `Materials/Grass.mat`,
  `Textures/BlueNoise128.png`, `Textures/CloudSixWay*.png`, `Textures/tex_atlas.png` (copied from
  `Blender/tex_atlas.png`), `*_recolored.png` (PaletteRecolor).
- Data crossing Blender → Unity needs both sides changed together: the exporter writes it,
  `DophlinImport.cs` reads it (e.g. the `Shading` and `WaterDistances` classes mirror the JSON).
- Blender is Z-up, Unity Y-up; the FBX export bakes the axis conversion.

## Workflow

- Claude edits code and scripts; the user presses "Export to Unity" in Blender and enters Play
  mode. Don't run Blender scripts, the export, Play mode or scene-modifying Unity MCP actions unless
  the user asks. Reading state through the Unity/Blender MCP tools (console, hierarchy, screenshots)
  is fine.
- Create, move or rename assets through Unity (or move the `.meta` with them) so GUIDs survive.
- For bigger rendering or shader work: research recent techniques first (SIGGRAPH, GDC, HPG,
  recent blog posts) and cite them; favour cheap, recent or forgotten techniques; present the
  approach and its trade-offs, then **wait for a go** before writing code.
- Don't add Unity packages, Asset Store assets or other dependencies without asking.

## Code style

- Comments are sparse and explain why or what a block is for: a header comment per file and
  per non-obvious function, like `DophlinImport.cs` and `TexelLighting.hlsl`.
- Compact code: short one-liners are fine, no boilerplate, no defensive null checks or try/catch
  unless something can really fail.
- Units are meters; texel sizes are in meters too (e.g. 0.125 m texels on water).
