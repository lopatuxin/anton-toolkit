---
name: blender-modeling
description: "Builds and corrects any 3D model in Blender — buildings, vehicles, props, clothing, armor, furniture, machines, plants, trees, rocks, environment kits — adapted to the target game's camera, budgets, and style: scales process depth by asset tier (prop, standard, hero), reuses project geometry kits and approved material presets, runs automated joint checks before dispatching seam fixers, routes materials through blender-materials, and runs camera-aware review before showing the owner. Invoke whenever any task creates, rebuilds, or edits a 3D model in Blender — never bypass with standalone modeling scripts. Not for FreeCAD (freecad-design) or rigging/animation only (animate-from-reference). Runs in the main conversation. Use when: \"сделай модель\", \"смоделируй в блендере\", \"собери в blender\", \"поправь модель\", \"/blender-modeling\""
---

<!-- Generated from plugins/blender-modeling/skills/blender-modeling/SKILL.md; edit that source, then run npm run build. -->

## Qwen runtime

Read PLUGIN_ROOT/qwen-runtime.md before using this procedure.


# Blender modeling — the director

A model built by code fails in known ways: a stack of boxes that only reads from one angle, a
straight prism where the real thing tapers, parts floating off each other, faces fighting in one
plane, toy bevels, a silhouette drifted from the reference. The builder does not see these on a
full-frame render and is biased toward calling the work done. So every phase ends on numbers and
close-ups, a picture only locates the next fix, and a reviewer with fresh eyes looks before the
owner does.

One context cannot carry a whole model: the first test (a post windmill) filled 886k of a 1M
context and stopped at 85% overlap. You are the director. You keep what must be decided once —
reference, brief, calibration, blockout, the split into parts, assembly, materials, export — and
each part goes to its own builder agent through the parts workflow. Keep your own context for
numbers and decisions: read the agents' results and look at the few pictures you need, not at
every render they made.

The helpers live in `PLUGIN_ROOT/scripts/` and run inside Blender (numpy is bundled;
there is no system Python). Every `execute_blender_code` call is a fresh exec, so a call that
needs them starts with

```python
BM = r"PLUGIN_ROOT/scripts"
exec(open(BM + "/bm.py", encoding="utf-8").read())
```

and returns data by assigning a dict to `result`. Read before the first call:
`PLUGIN_ROOT/references/parts.md` (asset folder, dims.py, part files, the background
runner), `PLUGIN_ROOT/references/live-blender.md` (live-Blender traps);
`PLUGIN_ROOT/references/techniques.md` has the construction recipes, and
`PLUGIN_ROOT/references/vegetation.md` covers trees, bushes, groundcover, and foliage
atlases (read it only for vegetation assets).

## Mandatory gate

Every 3D model created, rebuilt, or fixed in Blender runs through this skill — including plants,
trees, rocks, props, and environment kits needed inside a wider location or scene task. Choose the
asset's tier (`prop`, `standard`, or `hero`) to match its role and the target game's camera rather
than running a full hero pipeline on every small prop or bypassing the skill with standalone
scripts. All material authoring still goes through `blender-materials` (`blender-material-artist`),
reusing owner-approved style presets of the project whenever they already exist.

Correct: open `blender-modeling`, pick the right tier (`prop`/`standard`/`hero`), reuse the
project's geometry kit (`_lib/`) and approved material presets, run automated gates, author/bake
materials via `blender-materials`, and review appropriately for the tier and game camera.
Incorrect: script a batch of environment models and bake flat single-texture materials directly in
the main session, OR spin up 20+ agents and 4×2K textures on a small repeated prop.

## Where things live

- **The model is scripts in the project**, never hand edits in the scene: the master script
  `<asset>.py` (setup, blockout, assembly, export), `dims.py` (shared numbers and the parts) and
  one `parts/<id>.py` per part. Layout and contracts are in parts.md. Asset scripts never name the
  plugin folder: the caller loads the helpers first.
- **Reuse project geometry kits and approved materials first.** Every game project builds up its
  own reusable vocabulary — hewn logs, planks, stone blocks, hardware, wheels, foliage cards in
  `<project_art>/_lib/` (loaded automatically via `KIT_LIBS` in `dims.py` / `load_kit()`), and
  owner-approved material style presets in `<project_materials>/<style>/presets.py` (or `.json`,
  loaded via `load_material_presets()` / `apply_preset()`). Before coding a new asset, inspect the
  project's `_lib/`, approved material presets, and sibling finished assets of the same style and
  reuse them directly. After the first flagship asset of a new style is approved by the owner,
  extract its clean parametric building blocks into `_lib/` and save its approved textures and
  material recipes into the style preset file so every later asset in that style builds 3–5× faster
  with consistent craft.
- **The project's technical conventions come first.** Before the first model in a project, read its
  model conventions: the README next to existing model scripts, its CLAUDE.md and rules, its memory
  notes about models. Axes, origin, units, export format, engine image/triangle caps, game camera
  (`CAMERA` with `px_per_m`, `elev`, `close_up`) and light (`LIGHT`) come from the project and
  govern silhouette detail, bake sharpness, and review severity automatically. Material authoring
  still always runs through `blender-materials` and `blender-material-artist`.
- **The live Blender is where the owner looks**: setup, blockout and every assembly run there
  through MCP, in the asset's own scene. Builder agents never touch it — they work in Blender
  without a window on `work/calib.blend`. On this machine the owner asked (2026-10-22) for model
  work through the MCP, not background Blender; the agents' background runs are the exception he
  approved on 2026-10-24 for parallel parts.

## Quality bar

Calibrate geometric craft, texture sharpness, and review strictness to the **target game's viewing
distance and camera** (`CAMERA` in `dims.py` — top-down/isometric vs third-person vs first-person
or close-up showcase) while keeping every model solid and authentic:

- **Holds up close, not only from far away.** Every asset must read cleanly both at the target game
  camera and on tight close-up inspection: crisp surface relief, natural roughness breakup,
  believable material match, true real-world scale of surface details, and clean junctions. Never
  use a distant or isometric game camera as permission to ship blurry textures, flat relief, or
  visibly intersecting shapes; balance budgets without cutting close-up authenticity, and report any
  real engine cap to the owner with numbers before shipping.
- **Continuous forms stay continuous.** Parts that form one continuous body in reality merge cleanly
  with smooth transitions rather than separate primitives visibly stabbed into each other.
- **Numbers are measured.** Every number in dims.py comes from the reference (silhouette profiles,
  mask rows and columns, a landmark of known size), with its source in the comment; whatever the
  references do not show goes to INFERRED in the brief. Most of the port's review findings were
  numbers set by eye.
- **Surfaces are what the real thing is.** A texture is chosen for the kind and state of the real
  surface (material, how it was made and finished, its age), checked against a photograph of the
  real object — not for a matching name. Gloss, metalness and transparency follow the real
  material too.
- **Nothing see-through is empty.** Wherever the eye looks through or into the model (glass, an
  open door, a gap), modelled depth stands behind it; a dark plate or a hollow shell is the known
  failure.
- **An ensemble is one asset per object.** Several objects with their own reference sheets get one
  asset each plus an assembly scene placed by the concept; roles they share (the same roof iron,
  the same weathered wood) are defined once for all of them, or parallel agents drift apart.
- **Close renders in Blender and in the game.** Inspect a tight surface/joint close-up in Blender
  (`beauty_closeup.png`) AND, whenever the project has a runnable engine, verify a close-up
  screenshot inside the live game before showing the owner.

## Asset budgets and scene cost

High modern visual quality comes from strong silhouettes, clean shading, and rich baked PBR maps
(albedo, tangent normal, AO, roughness), not from raw polygon bloat or oversized textures. Always
budget each model by its **asset class** AND its **expected instance count** in the scene
(`tris × instances` drives real GPU cost):

- **Tiny props, footwear, handhelds, small clutter (< 1 m)** (shoes, sacks, barrels, crates,
  weapons, shields, small stones): **300–2,000 tris**; bake at **`512` or `1024` px** (never
  `2048` px on an item under ~1.5 m² where `512`–`1024` already exceeds `500–800 px/m`).
- **Repeated modular environment kits (20–100+ instances)** (fence sections, railings, grass/fern/
  reed clumps, pebbles, saplings, bushes): budget by total scene count — keep grass/reeds at
  **100–800 tris**, saplings/bushes at **800–2,500 tris**, and fence/rail modules at
  **1,000–2,500 tris**; prefer shared kit atlases/materials across sibling pieces over unique 2K
  sets per piece.
- **Large repeated natural assets (10–80 instances)** (full trees, boulders, cliff modules):
  **3,000–8,000 tris** for trees (trunk/boughs + alpha-cutout foliage cards, never individually
  modeled leaves or needles) and **2,000–8,000 tris** for boulders/cliff modules (drive fine rock
  crags through baked normal/AO maps, not dense uniform subdivisions).
- **Hero characters (body + all worn outfit parts combined)**: **8,000–18,000 tris** total — split
  triangles proportionally to surface area (footwear/belt/gloves **500–1,500 tris**, tunic/trousers
  **1,500–3,500 tris**, head/body **4,000–8,000 tris**).
- **Unique landmarks, vehicles, hero buildings (1–5 instances)**: **6,000–25,000 tris** depending
  on scale and close-up complexity.

Geometry and culling rules that apply to every part:

- **Match segment counts to physical radius**: cords, straps, nails, twigs (< 3 cm) use **4–6
  sides**; posts, railings, limbs (3–15 cm) **6–10 sides**; logs, barrels, pillars **10–16 sides**.
  Keep bevels to **1–2 segments** on small/repeated props and **2–3** only on large hero silhouettes.
  Never leave high-level Subdivision Surface modifiers un-decimated when baked normal maps carry the
  micro-detail. Delete faces permanently buried underground or sealed inside closed solids.
- **Single-sided vs double-sided materials**: every closed opaque mesh MUST export single-sided
  (`use_backface_culling = True` → glTF `doubleSided: false`) with outward-facing normals so the
  engine can backface-cull it. Set `use_backface_culling = False` (`doubleSided: true`) ONLY on
  thin zero-thickness surfaces (alpha-cutout foliage/grass cards, open cloth rims) — never ship
  closed rocks/characters as `doubleSided: true` or thin foliage cards as `doubleSided: false`.

Correct: a 2.8 m modular fence section repeated 54 times in a farmstead is budgeted at 1,500 tris
(8-sided logs, 1-segment chamfers, wood splits baked into a 1024px Normal/ORM set, `doubleSided:
false`); a pair of woven shoes (`lapti`) is 1,200 tris with weave relief baked into one 512px set
(> 800 px/m).
Incorrect: modelling every individual weave strip or heavy multi-segment bevel so a pair of shoes
hits 11,400 tris with three 2048px maps, or building a 10,000-tri fence module repeated 54 times
(540,000 tris for a single fence) with `doubleSided: true` on closed solids.

## Asset tiers (speed without losing craft)

Pick one tier in Phase 0 (`TIER` in `brief.md` and `dims.py`) so simple and medium assets do not
pay the overhead of a multi-round hero build:

- **`prop`** (small clutter, handhelds, footwear, simple furniture, rocks, bushes, modular fence or
  kit pieces): 1 reference image (3/4 or front+side), **1 part** (`PARTS = {"main": ...}` — no
  split, no `blender-joint-checker`), silhouette gate `0.85` (or size + visual check when using a
  single 3/4 reference), 1 `blender-material-artist` pass reusing approved project presets
  (`min_px_per_m="auto"`), skip `blender-reviewer` unless it sets a new style or fails gates.
- **`standard`** (secondary buildings, barns, gates, carts, bridges, medium machines): front + side
  ortho views (skip back when symmetric or simple), **1–3 cohesive parts**, silhouette gate `0.88`,
  automated `check_joints(sc)` on assembly (dispatch `blender-joint-checker` ONLY on pairs in
  `failed_pairs`), reuse project `_lib/` parts and approved material presets, 1 `blender-reviewer`
  pass fixing only `high` blockers.
- **`hero`** (flagship landmarks, hero characters, key vehicles, first style-setting structure of a
  biome or architectural set): full ortho views + 3/4 style sheet approved by the owner, **2–5
  parts**, silhouette gate `0.90`, automated `check_joints(sc)` first (dispatch
  `blender-joint-checker` ONLY on failed or visually broken seams), establish and promote reusable
  `_lib/` geometry helpers and approved material presets, 1 camera-calibrated `blender-reviewer`
  pass fixing `high` blockers and genuine `medium` defects visible at the target viewing distance.

### Video close-up / realistic render mode (direct Blender render)

Game budgets (`512–1024 px` single-atlas bakes, merged static meshes, aggressive decimation) apply
ONLY to real-time game exports. When building a close-up realistic 3D model for YouTube or video
explainers (for example cutaway mechanisms, engines, transmissions, or «Как оно внутри»):

- **Render animated clips directly in Blender (EEVEE or Cycles).** Do not merge hundreds of
  close-up mechanical parts into one static mesh or bake them into one `1024 px` game-prop atlas
  for a browser WebGL player. Keep live multi-layer Blender studio shaders (smooth machined steel,
  satin cast aluminum, gear teeth, bronze, copper) on individual animated objects, and never pile
  heavy coarse Noise/Voronoi bump onto smooth metal just to chase game normal-map variance gates.
- **Require volumetric 3/4 + profile references.** Never model a cast housing from a single flat
  orthographic side profile alone — flat profiles invite boxy slab extrusions that pass a 2D front
  silhouette check while looking like square blocks in 3D. Every cast housing must be sculpted or
  revolved to match the 3/4 reference.
- **Kinematic pivots and collision clearance (blocking).** Record every moving sub-part's true
  axis/curve and stroke in `brief.md` and `dims.py` (chain links moving along a closed curve, each
  planetary/worm gear spinning on its own axis, sliding collars/pistons/clutch plates compressing).
  Verify non-zero clearance across the full motion travel so rotating drums/disks never clip into
  housings or adjacent motors, and render a 3–5 second motion preview clip for owner inspection
  before full video assembly.
- **Never ship through a failed gate.** A `passed: false` result on silhouette, mesh, clearance, or
  material checks is a hard blocker — fix the model or obtain explicit owner sign-off on a measured
  deviation before continuing. Never hide a missing mechanical animation behind a side-lit colored
  point light wash.

## Phase 0 — reference and brief

No reference, no model. Use what the owner gave; otherwise draw one through the session's
configured image generator: match views to `TIER` (`prop`: 1 clean 3/4 or front+side image;
`standard`: front + side orthographic views at one scale on a plain light background, level with
the object's middle, plus optional 3/4; `hero`: front, side, and back when asymmetric, plus one
3/4 concept in the target style). One picture per request; look at it before using it. A generated
sheet for `hero` (or a new style) goes to the owner before modelling: an approved picture is the
spec. Crop each orthographic view into its own file (`ref/front.png`, `ref/right.png`, ...),
sharing one ground line. Views are named like Blender's numpad views, by where the viewer stands:
`right` is seen from +X with the asset's front (-Y) at the image's left — for an asset facing -Y
that is its own left side. Check on each drawing which end is the front before naming the file; a
mirrored side view builds a mirrored model.

A real or historical thing (a village windmill of the 1930s, a GAZ-AA, a merchant's house) is drawn
from photographs of the real thing, never from a text description alone: a sheet invented from
words comes out as a generic object of the wrong type, and the owner rejects it. Find photos of
surviving examples of the right region and period (open-air museums, Wikimedia Commons,
public-domain archives such as Prokudin-Gorsky), name each file with its source, licence and size
and download only with the owner's yes, then pass them to the image generator as references to copy
the construction from, with the project's concept art only for style.

Write `<asset>/brief.md`:

```text
ASSET       name, category, TIER (prop | standard | hero), what it is in the game
VIEWS       per image: which view, orthographic or perspective; perspective is for detail only
SIZE        real size per axis with the evidence (door 2 m, storey 3 m, wheel, human 1.75 m)
PROPORTIONS 6-12 ratios read off the orthographic views that the blockout must hit
PARTS       every part in build order (1 for prop, 1-3 for standard, 2-5 for hero): method, reused _lib/ helpers, attaches to
SILHOUETTE  the 3-5 features that make it read from the game camera
MATERIALS   per part: role, approved project style preset to reuse (or new texture needed)
TARGET      engine and format, game camera (elev, px_per_m, close_up), asset class & expected scene instances, triangle & texture budget
INFERRED    everything the references do not show, and what was assumed
```

Ask the owner only what the pictures and the project cannot answer. Choose the construction
method per part from the references (`techniques.md`, "Choosing the method"): revolve, mirror,
array, loft through sections, profile extrusion, boards — not boxes by default.

## Phase 1 — calibration

In the asset's scene: `add_ref_view` for every orthographic view at the real size from the brief
(it also writes the view's silhouette mask), `add_ruler`, and the project's game camera. When the
silhouette includes parts of unknown size (sails, poles, a ladder to the ground), scale by a
feature of known size instead — `ppm` from a door, a log, a wheel measured in pixels — and anchor
on the footprint (`anchor="base"`). Check that the views agree: the same landmark (eaves, ridge,
axle, door top) at the same world height in every view.

Sheets drawn by a model rarely agree exactly: one view a few percent larger, a "side" view that
is really a 3/4, details mirrored or at other angles. Pick the most informative orthographic view
as primary, scale the others to it on a landmark, and demote a view that is not orthographic to
detail-only. Where the sheet contradicts how the real thing is built (lattices mirrored left and
right, a part with nothing holding it), build it the real way and record the deviation in the
brief; the gate is then read on the bands that matter, not on the contradicting part. Measure
real proportions on the clearest view: a wrong wall height read off a view cluttered by sails
cost a whole rebuild in the first test.

Before measuring any height, check that each view is seen level, not from slightly above — an
image model draws "orthographic" sheets as renders from a few degrees up. The signs: a lighter
band above the front face of every horizontal surface (seat, roof, table top), with cracks or
grain running along it; far legs or feet ending higher than the near ones; far parts shifted
inward. That band is the top face, not thickness: measure heights at the near top edge, take the
thickness from the band below it, record the view angle in the brief, and draw the parts'
`region` boxes below the band. The whole-view overlap then stays under 0.90 by the band's area —
report that number, do not chase it. On the first bench the seat's top-face band was read as a
9 cm plank instead of 5 cm, and a builder carved "wear" into it: one wasted round.

## Phase 2 — the split and the blockout

Decide the parts first (parts.md, "Choosing the parts") and write `dims.py`: SCENE, SIZE, CAMERA,
BUDGET_TRIS, every number more than one part uses (attachment heights, pivots, axes), `M(role)`
with placeholder colours, and `PARTS` with each part's description and `touches`. The master
script and the gates read it, so it exists before the first blockout run.

Blockout: primary masses only, each part's masses in its own `blockout_coll(sc, id)`, named
`<asset prefix>_blk_...` (object names are shared by every asset in the open Blender), at the
measured positions, pivots where parts turn. Gate: the overall size
within 5%, `whole_gates(sc, out, need=0.85)` on every view (its default, 0.90, is the gate of the
finished parts). Read `compare` (reference | clay | overlay) for each view. No detail before this
passes — detail on wrong proportions is the most expensive mistake in the whole pipeline.

Then finish PARTS: each part's `region` boxes per view, measured on the reference where the part
makes the outline, its `size` and gate. Then `save_scene_copy(sc, ASSET + r"\work\calib.blend")`.

## Phase 3 — parts, in rounds

Run the workflow for all parts of the chosen `TIER` (`1` part for `prop`, `1–3` for `standard`,
`2–5` for `hero`), with `joints: []` on round 1 so seam agents are not launched blindly:

```text
Workflow({scriptPath: "PLUGIN_ROOT/workflows/blender-parts.js", args: {
  asset, blender, scripts: "PLUGIN_ROOT/scripts", round: 1,
  parts: [{id, notes}], joints: [], review: false }})
```

`blender` is the newest `C:\Program Files\Blender Foundation\Blender *\blender.exe` (or the
running Blender's path). Tell the owner in one line that the parts are being built and how many
agents work. The run is backgrounded: wait for its notification.

After each round — never while one runs: assembly rewrites the masks and calib.blend that the
running agents read:

1. Assemble in the live Blender: `build("parts")` of the master script builds every part file,
   re-saves calib.blend and returns `whole_gates` — overlap per view split by part, size, mesh
   gates over the whole, and automated `joints` (`check_joints(sc)`) listing any `failed_pairs`
   (open gap, floating piece, or inter-part coplanar faces).
2. Read the builders' results and `whole["joints"]`. Answer the builders' questions (a shared
   number in `dims.py` that is wrong is yours to fix, then rebuild only the affected parts).
3. Dispatch `blender-joint-checker` **only** for pairs flagged in `whole["joints"]["failed_pairs"]`
   (or showing a visible seam gap on the assembly render). When `check_joints` passes cleanly, skip
   joint-checker agents altogether.
4. Send a follow-up round only to parts with a failed gate or unresolved joint, with concrete
   measurements. Stop as soon as gates pass (`passed: true`, tier gate `0.85`/`0.88`/`0.90`) —
   never chase 98% overlap once the gate passes and the silhouette reads cleanly. Max 2 rounds on
   `prop`/`standard`, 3 on `hero`. The reviewer runs once at the end (below).

Before explaining why a gate misses, measure it: `silhouette_iou(..., regions={...})` splits the
missing overlap by part. In the first test the explanation came first — "the sheet mirrors the
sails" — and was wrong: the sails had been measured by their tip corners instead of their axis
(49° instead of 43°) with the lattice on one side instead of centred. The breakdown found it, and
the front match went from 67% to 85%. An owner's decision that departs from the sheet (four legs
where six are drawn) has a measured cost: report it as a number. No verdict words ("looks good",
"close", "matches") in your own critique: they are how a slab gets shipped.

## Phase 4 — finish and materials

Geometry finish (bevels, shading) is the builders'. First the mesh gate on the whole:
`whole_gates` with the budget — fail on floating pieces, anything below the ground, edges shared
by three faces, flipped faces, over budget; read every warning.

Materials are always made through the `blender-materials` skill and its `blender-material-artist`
agent — never improvised inside a modelling script and never bypassed with an older flat
single-texture helper script, even for props, rigged clothing, or projects that have legacy
surfacing scripts. Reuse owner-approved style textures and presets already created for the current
game (`load_material_presets` / `apply_preset`) first; only generate new seamless flat-lit base
textures for new roles or when an unvetted library photo does not fit the style. Build multi-layer
Blender node materials and bake Color + Tangent Normal + ORM using camera-aware sharpness
(`min_px_per_m="auto"`, `size="auto"` in `BAKE`, deriving ~3× the target game camera's `px_per_m`
clamped to `128..512`, or `500 px/m` for first-person/close-up/unspecified cameras). Iterate look
and colour in fast `draft=True` mode (512 px, 4 samples) when tuning new roles, then run one final
bake at full target resolution.
The parts' `M(role)` names are the roles.
Correct: finish geometry, load `blender-materials`, reuse approved project presets (or generate
missing style textures), dispatch `blender-material-artist` with `min_px_per_m="auto"`, and inspect
beauty renders plus baked maps before showing the owner.
Incorrect: write a surfacing script directly in the main session using one tiled library photo and
vertex colours, OR force 4×2K textures on a top-down prop where one 1K–2K set already gives 3×
screen sharpness.

## Phase 5 — export and what shipped

Export the baked copy through `export_glb` with `vertex_color="NONE"` (or the project's exporter),
then `glb_report` on the file: size matches the brief, the lowest point is on the ground,
triangles within budget for the asset class and instance count, every baked material carries
`baseColorTexture`, `normalTexture`, `metallicRoughnessTexture`, and `occlusionTexture`, texture
resolution is right-sized (`512`/`1024`/`2048`) for its surface area, closed opaque materials
export `doubleSided: false` while thin foliage/cloth cards export `doubleSided: true`, within the
engine's image cap, and `TEXCOORD_0` with no unintended `COLOR_0`. A number that differs from the
master is an export bug, not a rounding issue.

## Reviewer on the finished model

On `prop` tier, skip `blender-reviewer` when all gates pass and the director's visual check of
`beauty_3q`, `beauty_game`, and `glb_report` is clean (run it only if the prop sets a new visual
style or fails a gate). On `standard` and `hero` tiers, the reviewer runs once when the model is
ready — parts through their gates, materials baked — and before the owner sees it: Agent tool,
`subagent_type: "blender-modeling:blender-reviewer"`, with the asset folder, blender.exe, the
scripts folder, the materials pass folder, `TIER`, and an output folder `work\final\review`. Not
after every round of parts or materials: on the bench test a review per round took 37% of all
tokens and about 50 of 90 minutes, re-checking parts that had not changed.

Filter findings by `TIER`:
- Always fix `high` findings (broken silhouette/proportions, separate shapes visibly stabbed into a
  continuous form, floating/clipping joints, flat/blurry or mismatched materials, weak relief, wrong
  detail scale, missing baked maps, or severe budget bloat) regardless of camera distance.
- On `hero` tier, also fix `medium` craft or tonal polish findings. On `standard` tier, do not
  launch a full rebuild/rebake round solely for `medium` polish items — pass them to the owner.
- `low` findings are never sent to any agent: list them briefly for the owner alongside remaining
  measured deviations. When no qualifying fix items exist, skip the fix round completely.

## Promoting reusable assets (after owner approval)

When the owner approves the first `hero` or style-setting asset of a project's biome or
architectural theme, promote its reusable pieces so every later model builds in a fraction of the
time:
- Move clean, generic parametric part helpers (hewn logs, rough planks, chiseled stones, iron
  straps, railings, wheels) into `<project_art>/_lib/<theme>.py` and reference them via `KIT_LIBS`
  in subsequent assets' `dims.py`.
- Save its approved seamless textures and tuned `role_material` parameter dicts into
  `<project_materials>/<style>/presets.py` (or `.json`) so subsequent assets call
  `load_material_presets()` and `apply_preset()` directly.

## Showing the owner

He judges by eye. Show `beauty` renders (EEVEE, sun and sky, light settings for a small GPU) from
the front 3/4 and the back 3/4 and one from the game camera's angle, the `compare` sheet of the
main view, with the remaining measured deviations and everything inferred, in plain Russian.
Workbench pictures are for checks, not for him. Switch the window to the asset's scene
(`show(scene)`) only for that, and only when no other session is working in Blender; then set the
viewport to the textured view he looks at (live-blender.md, "The owner's view of a finished
model") — left in Solid shading the model shows grey. Do not
describe the model as matching the reference where a number says otherwise.

## Gotchas

- Build each asset in its own scene and clear only its own collections: other sessions use the same
  Blender, and their scene is not yours to reset.
- `bpy.context` belongs to the window's scene; the helpers evaluate the scene that holds the objects.
  In your own code use `depsgraph_of(objs)`, never `bpy.context.evaluated_depsgraph_get()`.
- `bpy.data.libraries.write` of a scene crashes Blender 5.2 outright — in the live Blender that
  takes the owner's window and every session's work with it. `save_scene_copy` saves a copy of
  the whole file instead.
- The MCP tool `execute_blender_code_for_cli` hangs on this machine (times out on any code); the
  agents call blender.exe directly through `run_parts.py`.
- A reference drawn by a model is not orthographic by accident: views often disagree in proportions.
  Calibrate each view on its own and note the disagreement in the brief.
- `fill_holes` makes both silhouettes outer outlines: see-through lattices and windows are checked
  by close-ups and by `views`, not by IoU.
- Workbench renders are for form. Material looks are checked with `beauty` and in the project's
  engine — transparency, glossy highlights and sky colour read differently there.
- Materials must survive the export: any node chain the exporter cannot read is silently
  dropped and the game gets another colour, so materials are baked (blender-materials) and read
  in `glb_report` after every export.
- The mesh gates find what eyes miss, and every finding in the first test was real: boards with
  gaps need studs behind them, each course of a stacked frame must overlap the course below, a
  shaft must lie on a bearing, log ends of neighbouring courses in one plane flicker. Fix the
  model, not the threshold.
