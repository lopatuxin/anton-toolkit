# Materials: multi-layer Blender node materials, baked for the game

Blender's procedural shader nodes are what give surfaces believable wear, relief, and tonal life,
and game engines cannot run those live node graphs at runtime: glTF 2.0 carries baked image maps
(`baseColor`, `normal`, `metallicRoughness`, `occlusion`). So every Blender asset gets its
materials through `blender-materials` and `blender-material-artist`: rich layered node trees baked
into crisp texture sets the game renders identically.

Four principles decide the method:

- **Reuse owner-approved project style materials first; evaluate unvetted library photos
  critically.** Check `<project_materials>/<style>/presets.py` (or `.json`) and textures approved on
  earlier assets of the same game and style first. When an approved preset exists for a role, call
  `load_material_presets()` + `apply_preset()` directly instead of regenerating textures or
  re-tuning from scratch. Only generate dedicated seamless, flat-overcast base textures when a role
  is new to the style or when an unvetted generic library photo looks too clean, modern, or out of
  style. After the owner approves the first asset of a new style, save its textures and tuned
  `role_material` parameters into `<project_materials>/<style>/presets.py` for reuse across all
  future assets of that style.
- **Keep natural colour variety — never flatten textures to monochrome.** `role_material()` preserves
  the base texture's multi-tone hues (`preserve_color=True`) instead of passing it through
  `RGBToBW` and multiplying by one flat tint. Neighbouring boards, logs, and stones also vary in
  both lightness and warmth (`piece_tone(..., warm_spread=...)`), breaking up copy-paste uniformity.
- **Layer real Blender shader nodes to kill the plastic look.** Every material combines base
  textures with procedural Blender nodes: multi-scale 3D `Noise` weathering stains (`variation`),
  `Geometry → Pointiness` chipped/burnished edge wear (`edge_wear`), raytraced Cycles
  `Ambient Occlusion` crevice grime across inter-part joints (`crevice`, `ao_local=False`),
  directional damp moss (`moss`: ground height + upward `Normal.Z` + crevices × Noise), varied
  `Roughness` (`rough_variation` + crevice matte boost + moss matte + edge wear delta — never one
  flat roughness value), and real `NormalMap` + `Bump` relief. Artists can also attach custom
  Blender nodes directly to `m.node_tree` (hammered Voronoi iron, fire-scorch plumes, carved
  ornament relief, rain streaks) before baking.
- **Bake Color + Tangent Normal + true ORM at camera-aware resolution (`min_px_per_m="auto"`).**
  `bake_asset()` bakes all three maps — albedo, OpenGL tangent-space normal map, and packed ORM
  (`R` = raytraced Cycles AO, `G` = varied Roughness, `B` = Metallic) — wired cleanly for glTF 2.0
  with `use_backface_culling = True` (`doubleSided: false`) on closed opaque materials. Leave
  `min_px_per_m="auto"` (default): `target_px_per_m()` derives ~3× the target game camera's
  `px_per_m` clamped to `128..512 px/m` (e.g. `180 px/m` for a 60 px/m top-down RPG, avoiding
  wasteful 4×2K splits when 1×1K–2K already gives 3× screen sharpness), and uses `500 px/m` for
  first-person, `close_up: True`, or unspecified cameras. `size="auto"` picks the smallest
  power-of-two (`512`/`1024`/`2048`) per group that hits the target. Use `draft: True` (`512 px`,
  `4` samples, skips GLB export) during rapid look-dev iterations, then switch `draft: False` for
  one clean final bake. `device="auto"` uses Cycles GPU when available with safe CPU fallback. Set
  `backface_culling=False` (`doubleSided: true`) ONLY for thin alpha-cutout foliage/grass cards or
  open cloth rims.

## Order

```text
piece_uv(names, ...)                   UV map "grain": along each piece with per-piece UV offset
                                       (use preserve_objects / preserve_uv for authored rope/trim UVs)
piece_tone(names, ...)                 colour attribute "tone": lightness + warmth per piece, ground, overhang
role_material(name, color, lib, ...)   multi-layer Blender node material per role (returns m for extra nodes)
bake_asset(...)                        one mesh, UV "bake", 1..4 baked sets (Color + Normal + ORM)
material_gates(...)                    per role and view, against the reference
beauty + beauty_closeup + game_view    pictures judged up close and at game size
```

`materials_pass.py` runs all of it from `<asset>/materials.py` (`apply(sc, names)` plus `BAKE`) in
background Blender. The live Blender only displays the baked result (`show_baked`): the UV and bake
operators require the file's active scene and edit mode.

## materials.py

```python
LIB = r"<project_materials>/<style>"
PRESETS = load_material_presets(LIB + r"\presets.py")  # when an approved style preset exists
BAKE = {
    "size": "auto",          # smallest power-of-two (512 / 1024 / 2048) hitting target px/m
    "samples": 16,
    "normal": True,
    "ao": True,
    "ao_samples": 16,
    "ao_dist": 0.85,
    "groups": "auto",
    "min_px_per_m": "auto",  # derives from CAMERA (~3x game px/m, 128..512, or 500 for FPV/close_up)
    "max_sets": 4,
    "backface_culling": True,
    "draft": False,          # set True while iterating colour/roughness (512px / 4 samples), False for final
    "device": "auto",        # GPU when available, safe CPU fallback
    "mode": "full",          # "draft" | "prepare" | "finalize" | "full" (overridden by BM_BAKE_MODE env var)
    "high_poly": None,       # optional high-detail 3D source object(s) for Selected-to-Active relief baking
}

def apply(sc, names):
    piece_uv(names, preserve_objects=("FW_windlass_rope",), seed=11)
    tone = piece_tone(names, spread=5.5, warm_spread=0.05, seed=7, ground_dark=0.22, ground_h=1.1,
                      shade_from=["FW_roof_planks"], shade_dark=0.18)
    # Reuse approved project style presets directly (with optional per-asset tweaks):
    apply_preset("Asset_log", PRESETS["log"], moss={"height": 0.75})
    apply_preset("Asset_iron", PRESETS["iron"])
    # Or build a brand-new role from scratch via role_material(...):
    # role_material("Asset_new_role", "#9a744e", lib=LIB + r"\new_tex", scale=1.8, ...)
    return tone
```

When remote Colab baking is enforced (Antigravity packages set `LOCAL_FINAL_BAKE_BLOCKED = True` in
`bm_mat.py`, or set `BM_REQUIRE_REMOTE_BAKE=1`), `bake_asset(..., draft=False)` raises immediately on
local Windows before Cycles runs. Use the split three-stage flow instead:
- `BM_BAKE_MODE=draft` (`draft=True`): fast local `512 px / 4 samples` look-dev check.
- `BM_BAKE_MODE=prepare`: runs `apply(sc, names)`, packs all textures, and saves
  `<SCENE>_colab_ready.blend` + `colab_bake_job.json` with zero local Cycles baking.
- Google Colab GPU (main session): runs `scripts/colab_bake.py` headlessly on A100/H100 GPU to
  write `<SCENE>_baked.blend`, baked PNG maps, and `bake_result.json` (no EEVEE/Workbench calls).
- `BM_BAKE_MODE=finalize`: loads `<SCENE>_baked.blend` locally (zero Cycles baking) to run
  `material_gates`, EEVEE beauty renders, `export_glb`, and `glb_report`.
Set `BM_ALLOW_LOCAL_BAKE=1` only when the owner explicitly asks for a local final bake.

Every material slot on `names` must be rebuilt by `role_material` (or tagged `m["bm_role"] = True`
for custom node materials such as calm dark water), or the pass warns. Call `piece_uv` and
`piece_tone` before `role_material`.

## Choosing and generating base textures

- Check every candidate texture in the project library first against the reference and art style.
  Verify that roughness maps are not glossy on matte materials (wood, stone, soil, cloth should
  average >= 0.65) and that normal maps have balanced tilt near zero.
- When an existing texture looks too clean, uniform, modern, or out of style for the asset — even
  if its filename matches — generate a dedicated seamless base texture in the image generator
  (prompting: flat overcast diffuse lighting, zero directional shadows, straight-on orthographic
  view, seamless tileable surface, rich real-world age and imperfection).
- Visually inspect every generated image before plugging it into Blender. If it has painted sun
  shadows, perspective skew, or repeating artifacts, regenerate it cleanly rather than warping it
  with code.
- `role_material()` works seamlessly with both full PBR map folders (`color` + `normal` + `arm`/`rough`
  + optional `height`/`metal`) and single generated albedo images (automatically deriving varied
  surface roughness and crisp micro-bump relief from the image detail + procedural 3D Noise).

## Extending materials with custom Blender nodes

`role_material()` returns the rebuilt Blender material `m`. For hero details — carved Slavic
patterns, soot/fire scorch gradients on a specific roof corner, hammered Voronoi dimples on iron,
waterlines, or damp wood near water — wire additional nodes into `m.node_tree` (e.g., inserting a
`ShaderNodeMix` before `bsdf.inputs["Base Color"]`, modulating `bsdf.inputs["Roughness"]`, or
chaining another `ShaderNodeBump` before `bsdf.inputs["Normal"]`). Because `bake_asset()` bakes the
entire evaluated Principled BSDF, every custom node ships identically into the game.

## Colours from the reference

`material_gates` reports per role and view `ref_hex` (the reference's mean colour), `model_hex`
(baked albedo without light), `d_ab` (hue/saturation error <= 6), `rel_l` (relative lightness
within ±8 L*), and `spread_ratio` (game-pixel variation). Always judge renders under the game's
actual `LIGHT` in `dims.py` — studio Workbench light distorts wood warmth and upward roofs.

What reads both up close and at game size:
- warm/cool and tonal contrast between neighbouring logs, planks, and stones (`spread` 4–8 L*,
  `warm_spread` 0.04–0.06);
- darker, grime-packed joints and notches (`crevice` with `ao_local=False`);
- lighter worn bevels and ridges (`edge_wear`) so edges catch light cleanly without looking plastic;
- darker bottoms (15–30% over 0.8–1.2 m) and overhang shadows (10–20%);
- log ends 15–30% darker than log barrels, never glowing lighter;
- varied roughness across wood, damp stains, moss, stone, and forged metal.

## The bake and export

- Each bake set writes `<prefix>_color.png`, `<prefix>_normal.png`, and `<prefix>_orm.png`
  (`R` = Cycles AO, `G` = Roughness, `B` = Metallic) and packs into a clean glTF 2.0 material with
  only `"bake"` (`TEXCOORD_0`) and zero `COLOR_0`.
- Size by camera-aware sharpness without wasting VRAM: `min_px_per_m="auto"` and `size="auto"` pick
  the smallest power-of-two (`512`, `1024`, or `2048`) that reaches `target_px_per_m(CAMERA)`
  (512px set ≈ 4 MB RGBA / 1 MB BC7; 1024px set ≈ 16 MB RGBA / 4 MB BC7; 2048px set ≈ 64 MB RGBA /
  16 MB BC7; report both `px_per_m`, `target_px_per_m`, and VRAM). Stay within the project's per-GLB
  image cap and share kit textures across repeated modular pieces.
- Export with `export_glb(obj, path, scene, vertex_color="NONE")`, then verify `glb_report`:
  `baseColorTexture`, `normalTexture`, `metallicRoughnessTexture`, and `occlusionTexture` present on
  every baked material, `doubleSided: false` on closed opaque meshes (`doubleSided: true` only on
  thin foliage/cloth cards), `extensions == []`, and no `COLOR_0` or `COLOR_1`.

## Traps

- Workbench shows only the active image node: always judge node materials and baked relief in EEVEE
  `beauty_closeup`, `beauty_3q`, `beauty_back`, and `beauty_game` renders under `LIGHT` — and check
  the final asset in the project's own engine too.
- Setting `preserve_color=False` or forcing `tint_strength=1.0` over a low-contrast texture recreates
  the flat monochrome plastic look — keep `preserve_color=True` and preserve the texture's rich hue
  breaks.
- One uniform roughness scalar makes aged wood and iron look like painted plastic: keep
  `rough_variation`, crevice matte boosts, and edge-wear deltas active and inspect `*_orm.png`
  directly.
- Never bypass `blender-materials` with a legacy single-texture helper script or bake a 3D surface
  onto a detached flat square: bake on the actual 3D mesh (using `high_poly` Selected-to-Active when
  real surfaces have deep relief) and pass `baked_map_gates` plus the tight `beauty_closeup.png`
  check.
