---
name: blender-materials
description: 'Exclusive workflow for making or fixing materials of any Blender 3D model, prop, foliage/atlas asset, or skinned garment: reuses owner-approved project style presets and textures first, generates seamless base textures only for missing or ill-fitting roles, builds layered Blender node materials, iterates quickly in draft mode, and bakes camera-aware Color, Normal, and ORM texture sets via blender-material-artist in background Blender. Invoke for every Blender asset once geometry is ready or whenever materials look flat or plastic; never hand-write material or bake scripts. Not for modelling geometry (blender-modeling). Runs in the main conversation. Use when: "сделай материалы", "материалы ужасные", "поправь материалы", "текстуры для модели", "/blender-materials"'
---

<!-- Generated from plugins/blender-modeling/skills/blender-materials/SKILL.md; edit that source, then run npm run build. -->

## Antigravity runtime

In Antigravity, the main session owns Google Colab (`colab` MCP + `$env:USERPROFILE\.gemini\config\plugins\anton-toolkit\skills\colab-render\SKILL.md`), and `bm_mat.py` hard-blocks non-draft local Cycles bakes (`LOCAL_FINAL_BAKE_BLOCKED = True`). Dispatch `blender-material-artist` only for local `draft: True` (`<= 512 px`, `4` samples) tuning and `BM_BAKE_MODE=prepare` (`<SCENE>_colab_ready.blend` + `colab_bake_job.json`), run `scripts/colab_bake.py` on Colab GPU from the main session, download `<SCENE>_baked.blend` + PNG maps, then run `BM_BAKE_MODE=finalize` locally for EEVEE beauty checks, GLB export, and `show_baked`.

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

Correct: finish geometry, reuse approved project style presets (or generate missing base textures),
dispatch `blender-material-artist` with camera-aware `min_px_per_m="auto"`, iterate in `draft=True`
if needed, bake final Color + Normal + ORM once, and inspect renders before showing the owner.
Incorrect: skip `blender-material-artist` and wire one tiled library photo per material with vertex
colours, OR regenerate already-approved project textures and run repeated full 4×2K bakes during
colour tuning.

## Before the agent

- **Reuse owner-approved project style materials first.** Check the project's shared material
  library (`<project_materials>/<style>/presets.py` or `.json`, plus textures approved on earlier
  assets of this same game and style). When an owner-approved preset or texture already exists for
  a role (e.g. weathered timber, planks, fieldstone, forged iron from an earlier approved structure
  of the same theme), pass it straight to `blender-material-artist` via `load_material_presets()`
  and `apply_preset()` — do NOT regenerate textures or rediscover shader parameters from scratch.
- **Evaluate unvetted generic library textures against a real photo before use.** Never pick a
  library texture by filename alone: open every candidate beside a photograph of the real target
  surface and reject it if relief depth, grain, or detail scale do not match. Generate dedicated
  seamless, flat-overcast base textures only for roles with no fitting texture, inspect every
  generated image visually, and regenerate any faulty image instead of patching it with code.
- **Bake on the real 3D form, never a flat shortcut.** Build and bake materials directly on the 3D
  asset mesh — and bake from a high-detail 3D source mesh (`BAKE["high_poly"]` / Selected to Active)
  whenever the real surface has deep physical relief or 3D overlapping elements — so real tangent
  normals, crevices, and form-driven weathering survive up close. Never bake a 3D surface onto a
  detached flat square or substitute a flat 2D drawing for real 3D depth. `materials_pass.py`
  automatically fails flat normal maps and uniform plastic roughness (`baked_map_gates`).
- **Promote approved materials into a reusable style preset.** Once the owner approves a new
  style's first asset, save its curated texture paths and tuned `role_material` parameter dicts in
  `<project_materials>/<style>/presets.py` (or `.json`) so all following assets in that style reuse
  them in a single pass.
- **The asset folder** has `dims.py` with `SCENE`, `CAMERA` (the game camera: `elev`, `az`,
  `px_per_m`, optional `close_up: True` for first-person / showcase assets), and `LIGHT` (the
  game's own light, read from the project's engine), plus an up-to-date `work/calib.blend` with the
  assembled model and reference views (`detail_only=True` on non-orthographic views). For an asset
  built by one script into `<SCENE>_MODEL`, write `dims.py` with `PARTS = {}` and `save_scene_copy`
  it to `work/calib.blend`.
- **Camera-aware sharpness, fast draft mode, and engine limits**: leave `min_px_per_m="auto"` and
  `size="auto"` in `BAKE` (with `device="auto"` for Cycles GPU acceleration with CPU fallback).
  `target_px_per_m()` automatically computes ~3× the target game camera's `px_per_m` clamped to
  `128..512 px/m` (so a 60 px/m top-down RPG targets ~180 px/m — fitting into 1×1K–2K instead of
  4×2K at 4× faster bake and 4× less VRAM while staying 3× sharper than screen resolution — while
  first-person, `close_up: True`, or unspecified cameras target the full `500 px/m`). Never bake
  `2048×2048` on tiny props or garments (< 1.5 m²) where `512` or `1024` already meets the target.
  For repeated environment kits, prefer a shared kit material/atlas over unique sets per piece.
  When tuning new roles, iterate with `draft: True` (`512 px`, `4` samples) and run ONE full-res
  final bake once colours and roughness pass. Report any real engine limit that forces lower
  sharpness to the owner with numbers before shipping.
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

When remote Colab baking is active (Antigravity), split the pass so the main session owns the single
Colab connection and never bakes full-resolution Cycles textures locally:
1. Dispatch `blender-material-artist` to tune materials locally with fast drafts (`draft: True`,
   `<= 512 px`, `4` samples) and finish with `BM_BAKE_MODE=prepare` (producing
   `<SCENE>_colab_ready.blend` and `colab_bake_job.json`, or a packed `.blend` + standalone bake
   script for custom foliage/atlas bakes).
2. In the main session, upload the prepared job to Google Drive and run `scripts/colab_bake.py` on
   Google Colab GPU via `colab-render`, then download `<SCENE>_baked.blend`, baked PNG maps, and
   `bake_result.json` back to `<out>`.
3. Run `BM_BAKE_MODE=finalize` locally (via `blender-material-artist` or the runner) to produce
   `material_gates`, EEVEE beauty renders, the exported `.glb`, and `glb_report` with zero local
   Cycles baking.

Correct: tune locally in `draft: True`, prepare `<SCENE>_colab_ready.blend`, bake full-resolution
maps on Colab GPU from the main session, and run `BM_BAKE_MODE=finalize` locally.
Incorrect: let `blender-material-artist` run full-resolution local Cycles baking on the owner's PC,
or ask the background subagent to open `colab` MCP itself.

If `blender-material-artist` reports that an existing library texture still reads too clean, generic,
or wrong for a role, generate a better seamless base texture in the main session, inspect it, and
send a follow-up round to the same agent.

A further round goes only to roles or visual defects that failed gates or visual inspection; stop
as soon as gates pass and renders hold (max 2 rounds on `prop`/`standard`, 3 on `hero`). Continue
the same agent via `SendMessage` using its returned agent id so it keeps context on its
`materials.py`. When `blender-reviewer` runs (`standard`/`hero` tiers), its camera-calibrated
qualifying findings drive at most one fix round, and `low` findings go to the owner as a list.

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
