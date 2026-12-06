---
name: blender-materials
description: 'Exclusive workflow for making or fixing materials of any Blender 3D model, prop, foliage/atlas asset, or skinned garment: evaluates existing textures against the target style, generates seamless base textures when existing ones do not fit, builds layered Blender node materials (colour variety, per-piece tone/warmth, edge wear, crevice grime, moss, roughness breakup, normal/bump relief), and bakes Color, Normal, and ORM sets via blender-material-artist in background Blender. Invoke for every Blender asset once geometry is ready — including plants, props, and kits built inside a wider location task — or whenever materials look flat or plastic; never hand-write material or bake scripts. Not for modelling geometry (blender-modeling). Runs in the main conversation. Use when: "сделай материалы", "материалы ужасные", "поправь материалы", "текстуры для модели", "/blender-materials"'
---

<!-- Generated from plugins/blender-modeling/skills/blender-materials/SKILL.md; edit that source, then run npm run build. -->

## Antigravity runtime

In Antigravity, offload heavy Cycles texture/light/AO baking to Google Colab via the `colab` MCP (A100/H100 GPU) following `$env:USERPROFILE\.gemini\config\plugins\anton-toolkit\skills\colab-render\SKILL.md`, while keeping final live-Blender display (`show_baked`) and visual review local.

# Blender materials

Blender's procedural shader nodes are what makes surfaces look real rather than flat or plastic,
and a game engine cannot run those live nodes at runtime: glTF carries baked image maps (`baseColor`,
`normal`, `metallicRoughness`, `occlusion`). So materials are built with full multi-layer Blender
node graphs and baked into crisp texture sets the engine renders identically. Read
`PLUGIN_ROOT/references/materials.md` and `PLUGIN_ROOT/references/parts.md`
before starting.

## Mandatory gate

Every 3D asset built or updated in Blender — including props, foliage, trees, texture atlases, and
environment kits made inside a wider scene task — gets its materials exclusively through this skill
and `blender-material-artist`. Do not bypass it by hand-writing shaders, writing procedural
node/bake scripts inside a modelling script, or copying an older project helper script. Project
conventions govern engine limits (lighting, max images per GLB, UV channels, export format) — pass
those limits to the agent rather than skipping `blender-material-artist`.

Correct: finish geometry, evaluate/generate fitting base textures, dispatch `blender-material-artist`,
bake Color + Normal + ORM at >= 500 px/m, and inspect close-up beauty renders before showing the owner.
Incorrect: skip `blender-material-artist` and wire one tiled library photo per material with vertex
colours because the project has a legacy helper script.

## Before the agent

- **Evaluate textures critically — generate new ones when existing ones do not fit.** Never reuse a
  library or project texture simply because a file exists under a matching category name ("wood",
  "stone", "metal"). Inspect each candidate against the asset's art style, era, surface wear, grain
  scale, and reference images. When existing textures are too smooth, modern, monochrome, or out of
  style (for example, clean factory planks on a weathered fairytale timber structure), generate
  dedicated seamless, flat-overcast (zero directional sun shadows, straight-on orthographic) base
  textures — plus paired relief or carved ornament textures where needed — using the session's image
  generator. Save reusable style textures in the project's material library or `<asset>/textures/`
  and inspect every generated image visually before use; regenerate any image that carries painted
  directional shadows, perspective skew, or visible tiling seams instead of patching it with code.
- **The asset folder** has `dims.py` with `SCENE`, `CAMERA` (the game camera), and `LIGHT` (the
  game's own light, read from the project's engine), plus an up-to-date `work/calib.blend` with the
  assembled model and reference views (`detail_only=True` on non-orthographic views). For an asset
  built by one script into `<SCENE>_MODEL`, write `dims.py` with `PARTS = {}` and `save_scene_copy`
  it to `work/calib.blend`.
- **Right-sized sharpness and engine limits**: bake at >= 500 texels per metre up close using the
  smallest power-of-two resolution (`512`, `1024`, or `2048`) per set that meets `>= 500 px/m`
  (`size="auto"` in `BAKE`). Never bake `2048×2048` on tiny props or garments (< 1.5 m²) where
  `512` or `1024` already delivers 600–900 px/m at 4×–16× less VRAM. For repeated environment kits
  (fences, rocks, cliff modules, grass), prefer a shared kit material/atlas over unique 2K sets per
  piece. For medium or large structures where one 2048 atlas would fall below 500 px/m, split the
  bake into 2–4 role groups (`groups="auto"` or explicit `groups` in `BAKE`) while staying within
  the engine's per-GLB image cap (e.g. 3 sets × 3 maps = 9 images). Report any real engine limit
  that forces lower sharpness to the owner with numbers before shipping.
- **Backface culling (`doubleSided`)**: set `use_backface_culling = True` (`doubleSided: false` in
  glTF) on every closed opaque material (`bake_asset` sets this by default). Set
  `use_backface_culling = False` (`doubleSided: true`) ONLY on thin zero-thickness surfaces such as
  alpha-cutout foliage/grass cards or open cloth edges.
- **The brief's MATERIALS** line names each role's look; where it does not, the reference decides.

## The agent

Dispatch `blender-material-artist` (`subagent_type: "blender-material-artist"`)
with the asset folder, `blender.exe` (newest `C:\Program Files\Blender Foundation\Blender *\blender.exe`),
the scripts folder `PLUGIN_ROOT/scripts`, the texture folders (both generated asset/style
textures and project library), any engine limits (max images, light), an output folder
`<asset>\work\mat\r<N>`, and from round 2 the specific notes to apply. Tell the owner in one line
that the materials are being made. Read its report and verify the numbers in `<out>/result.json`.

If `blender-material-artist` reports that an existing library texture still reads too clean, generic,
or wrong for a role, generate a better seamless base texture in the main session, inspect it, and
send a follow-up round to the same agent.

A further round goes only to roles or visual defects that failed gates or close-up inspection; stop
when gates pass and close-ups hold, or after three rounds. Continue the same agent via `SendMessage`
using its returned agent id so it keeps context on its `materials.py`. The reviewer
(`subagent_type: "blender-reviewer"`) runs once on the finished asset, judging both
geometry and the baked materials (`beauty_3q`, `beauty_back`, `beauty_game`, `beauty_closeup`,
`matcompare_*`, `game_enlarged`, plus the baked normal/ORM maps) against the reference; its high and
medium material findings drive one fix round, and low findings go to the owner as a list.

## Showing the owner

In the live Blender: `show_baked(sc, r"<out>\<SCENE>_baked.blend", "<SCENE>_baked")` loads the baked
copy into the asset's scene and hides the parts; `show_parts(sc)` restores parts before any
`save_scene_copy`. Switch the window to the asset's scene only when no other session is working in
Blender, and set the textured viewport from `PLUGIN_ROOT/references/live-blender.md`
("The owner's view of a finished model"). Send `beauty_3q.png`, `beauty_back.png`, `beauty_closeup.png`,
`beauty_game.png`, `game_enlarged.png`, and the main view's `matcompare`, with the remaining
deviations as numbers in plain Russian, the baked sharpness (`px/m`), and video memory cost.

## Export

Export the baked copy with `export_glb(obj, path, scene, vertex_color="NONE")` (or the project's
exporter with the same settings), then run `glb_report`: every baked material carries
`baseColorTexture`, `normalTexture`, `metallicRoughnessTexture`, and `occlusionTexture`, with
right-sized texture dimensions (`512`/`1024`/`2048` matching surface area), `doubleSided: false` on
closed opaque meshes (`doubleSided: true` only on thin foliage/cloth cards), `TEXCOORD_0` and no
`COLOR_0` or `COLOR_1`. Never use the exporter's default vertex-colour setting.
