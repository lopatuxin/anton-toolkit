# Materials: multi-layer Blender node materials, baked for the game

Blender's procedural shader nodes are what give surfaces believable wear, relief, and tonal life,
and game engines cannot run those live node graphs at runtime: glTF 2.0 carries baked image maps
(`baseColor`, `normal`, `metallicRoughness`, `occlusion`). So every Blender asset gets its
materials through `blender-materials` and `blender-material-artist`: rich layered node trees baked
into crisp texture sets the game renders identically.

Four principles decide the method:

- **Evaluate texture fit — never force a generic library photo.** Do not reuse an existing library
  or project texture solely because a folder matches the category name ("wood", "stone", "metal").
  Judge every candidate against the asset's art style, era, grain scale, and reference images.
  Clean modern factory boards from a generic library make a weathered fairytale structure look flat
  and plastic. Whenever existing textures do not fit the target look, generate dedicated seamless,
  flat-overcast (zero directional sun shadows, straight-on orthographic) base textures — plus
  paired relief or carved-ornament maps when needed — via the image generator, inspect every image
  visually before use, and regenerate any faulty image instead of patching it with code.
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
- **Bake Color + Tangent Normal + true ORM at right-sized resolution (>= 500 px/m).**
  `bake_asset()` bakes all three maps — albedo, OpenGL tangent-space normal map, and packed ORM
  (`R` = raytraced Cycles AO, `G` = varied Roughness, `B` = Metallic) — wired cleanly for glTF 2.0
  with `use_backface_culling = True` (`doubleSided: false`) on closed opaque materials. Use
  `size="auto"` (default) so tiny props and garments bake at `512` or `1024` (hitting 600–900 px/m
  at 4×–16× less VRAM instead of wasting 2K maps), medium props bake into one 1K–2K set, and large
  structures auto-split (`groups="auto"` or explicit `groups`) into 2–4 balanced 2K sets while
  respecting engine image limits (e.g. 3 sets × 3 maps = 9 images). Cross-set Cycles AO keeps the
  rest of the asset as sibling occluders so joints between sets darken seamlessly. Set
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
LIB = r"C:\projects\kuznya-mirov\art\byliny\materials"
BAKE = {
    "size": "auto",          # smallest power-of-two (512 / 1024 / 2048) hitting >= min_px_per_m
    "samples": 16,
    "normal": True,
    "ao": True,
    "ao_samples": 16,
    "ao_dist": 0.85,
    "groups": "auto",        # or {"roof": ["plank"], "walls": ["log", "timber"], "details": ["stone", "iron", "rope"]}
    "min_px_per_m": 500,
    "max_sets": 4,
    "backface_culling": True,
}

def apply(sc, names):
    piece_uv(names, preserve_objects=("FW_windlass_rope",), seed=11)
    tone = piece_tone(names, spread=5.5, warm_spread=0.05, seed=7, ground_dark=0.22, ground_h=1.1,
                      shade_from=["FW_roof_planks"], shade_dark=0.18)
    role_material("Byliny_FarmsteadWell_log", "#9a744e", lib=LIB + r"\aged_oak_logs", scale=1.8,
                  contrast=1.12, tint_strength=0.35, rough=(0.78, 0.94), variation=0.15,
                  edge_wear={"color": "#caa97e", "amount": 0.30, "rough_delta": -0.08},
                  crevice={"color": "#1a130c", "amount": 0.55, "dist": 0.35, "rough_boost": 0.10},
                  moss={"color": "#3d4e1e", "height": 0.75, "up_weight": 0.35, "crevice_weight": 0.55, "amount": 0.65})
    role_material("Byliny_FarmsteadWell_iron", "#484a4f", lib=LIB + r"\forged_iron", scale=0.55,
                  metal=0.68, rough=(0.38, 0.68), tint_strength=0.25,
                  edge_wear={"color": "#9ca2aa", "amount": 0.45, "rough_delta": -0.18},
                  crevice={"color": "#2b1910", "amount": 0.50, "dist": 0.18, "rough_boost": 0.22})
    return tone
```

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
- Size by close-up sharpness without wasting VRAM: `size="auto"` picks the smallest power-of-two
  (`512`, `1024`, or `2048`) that reaches >= 500 px/m (512px set ≈ 4 MB RGBA / 1 MB BC7; 1024px set
  ≈ 16 MB RGBA / 4 MB BC7; 2048px set ≈ 64 MB RGBA / 16 MB BC7; report both `px_per_m` and VRAM).
  Stay within the project's per-GLB image cap and share kit textures across repeated modular pieces.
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
- Never bypass `blender-materials` with a legacy single-texture helper script: skipping real
  Blender shader nodes and baked normal/AO maps guarantees flat, artificial surfaces.
