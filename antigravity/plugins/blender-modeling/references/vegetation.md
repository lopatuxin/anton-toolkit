# Vegetation: trees, bushes, groundcover, and foliage atlases

Read this reference on demand when modelling, authoring materials for, or reviewing trees, bushes,
grass/groundcover, or foliage/conifer texture atlases. It distills lessons from real game assets so
foliage stays crisp both up close and from the target game camera.

## 1. Scale, references, and age-specific trunks

- **Real-world scale from real photos.** Build every tree and bush at natural height and crown
  proportions measured from photographs of the actual species — never bonsai/miniature silhouettes
  that make leaves look oversized next to props and characters.
- **Age determines trunk construction — never shrink a mature tree to make a sapling.**
  - *Mature trees*: fuse trunk, root flare, and primary boughs into one continuous mesh (voxel
    remesh + smooth + weighted decimate) so limb junctions have no stabbed-tube seams. Extend the
    root collar below ground (`Z = -0.35..-0.50 m` where the project allows slope grounding) *before*
    UV unwrap and bark baking so slopes never expose floating bases or stretched texture bands.
  - *Saplings and young conifers*: build smooth tapered parametric trunks without voxel remeshing
    and without flared mature buttress roots — voxel minimum thickness turns small trunks into
    stumpy old posts.
  - *Young broadleafs and mid-sized trees*: use slender branches, compact bases, and smoother,
    younger bark rather than copying deep mature fissures.
- **Bushes and low groundcover.**
  - Build bushes from curved, diamond-trimmed twig cards with readable leaves, per-cluster dome
    normals, and a 360-degree low skirt reaching the ground — avoid large rectangular fans that read
    as flat paper cutouts.
  - Low groundcover mats (clover, shore grass, understory) should conform to terrain slope (and
    usually disable shadow casting) rather than sinking far below `Z = 0`, which buries flat mats on
    steep banks and causes shadow shimmer.

## 2. Bark UVs, LOD1, and safe canopy-only edits

- **Orient bark relief and UVs along each branch's skeleton.** Projecting seamless bark along world
  axes draws horizontal rings across tilted boughs; fragmented automatic unwraps waste most of the
  texture on island margins. Follow the branch centerline (parallel-transported frames without
  `atan2` seams) for both high-poly bark relief and UV layout.
- **Clean LOD1 silhouettes.** Strip thin secondary twigs before decimating `trunk_LOD1` — thin
  branches collapse into jagged spikes on distant LODs. Restrict LOD1 UV transfer to nearby faces so
  seams do not pull dark streaks across neighbouring bark islands.
- **Never re-unwrap a baked trunk to tweak only foliage or wind.** Re-running automatic UV packing
  packs trunk islands differently and shifts previously baked bark PNGs off the geometry. For
  canopy-only updates (new foliage atlas, card layout, `alphaCutoff`, wind weights), import the
  shipped trunk geometry and UVs verbatim from the existing GLB and swap only the canopy meshes,
  staging to a temporary GLB and replacing atomically only after audits pass.

## 3. 3D foliage and conifer atlases calibrated to the game camera

- **Bake real 3D twigs, leaves, and needles — never flat 2D paintings or glossy generic sets.**
  Model real 3D sprigs (curved/serrated leaves with midrib and veins, or 3D split-keel conifer
  needles and cones) and bake top-down in Cycles into `Color + Normal + ORM` (raytraced leaf-on-leaf
  AO, `ao_dist` around 0.15–0.25 m) with RGB edge dilation over transparent pixels so mipmaps never
  bleed dark halos. Reject library leaf maps whose average roughness is below `0.60` (glossy leaves
  turn chalky/plastic under sky light).
- **Size leaves and needles for `CAMERA["px_per_m"]`, not literal botany alone.** At a 35–60 px/m
  isometric or tactical camera, 5–8 mm conifer needles shrink below 0.25 px and blur into featureless
  mush. Enlarge individual leaves and needle clusters enough that distinct leaves, herringbone bough
  arms, or radiating needle bursts survive downscaling to game-camera pixel density while staying
  believable up close.
- **Keep real internal sky gaps and wide UV fill.**
  - Fill ~40–44% of sheet width per quadrant in a 2×2 atlas instead of wasting a third of the sheet
    on empty margins.
  - Use **1–2 depth layers with clear internal sky channels**, never 3 airtight layers that fuse into
    solid pillows: target roughly 45–55% alpha fill on dense inner tiles, 38–48% on mid tiles,
    28–36% on airy rim tiles, and 22–28% on wispy silhouette tips.
  - Put airy and wispy tiles heavily on outer crown rims; reserve dense tiles for the inner core.
- **Use unclamped `FLOAT_COLOR` for 3D branch shading.** Store per-leaf/needle colour variation and
  sunlit tip boosts in `bm.loops.layers.float_color` (read via `ShaderNodeAttribute`), not 8-bit
  `bm.loops.layers.color`, which clamps values above `1.0` and flattens highlight-to-shadow depth.
  Keep interior twigs dark and muted under needles so they do not sparkle as bright orange dots.
- **Check downscaled quadrants before rebuilding trees.** Inspect Color, Normal, ORM, and `128 px` /
  `64 px` downscaled crops of the atlas: if individual leaves or needle arms already turn into a
  uniform green smudge at `128 px`, fix the atlas scale and spacing before touching tree geometry.

Correct: 2×2 spruce atlas baked from 3D split-keel needles (~5–6 cm long) in 6–7 separated
herringbone arms with 26–52% tile fill, `FLOAT_COLOR` shading, and crisp `128 px` readability.
Incorrect: 6 mm needles packed in three overlapping layers at 80% fill with 8-bit clamped vertex
colours — looks dense in a 2K close-up and turns into blurry green foam in the game.

## 4. Canopy cards, normals, wind, and engine/packer alignment

- **Curved cards and backface flags.** Build canopy cards as lightly cupped 4-tri silhouettes (fan,
  bough frond, weeping curtain) with `doubleSided: true` (`use_backface_culling = False`) and
  `alphaMode: MASK`. Trunks and closed wood always export `doubleSided: false`.
- **Normals and lobe-level AO.** Align dome split normals with triangle winding so faces never fight
  their normal direction. Compute macro interior AO per major branch lobe rather than from a single
  tree centre so multi-lobed crowns keep interior depth.
- **Unified wind without tearing.** When the target engine animates wind, trunk and foliage must
  share the same primary sway amplitude (including in the shadow pass), with secondary flutter
  weighted by distance from wood (`0.0` at trunk/bough contact, rising toward free tips) so branches
  never detach from trunks. Deadwood snags stay static.
- **Engine shader and mipmap awareness.** When foliage still looks flat or mushy in the live engine
  despite a clean atlas, check the engine and packer rather than over-darkening textures:
  - Direct sun lighting on foliage should respect baked leaf-on-leaf AO (`ORM.r`) and avoid overly
    wide diffuse wrap that erases baked normal relief.
  - Alpha-cutout mipmap coverage preservation must cap upward alpha scaling on mips 1–3 so narrow
    internal gaps do not seal shut, and must never crush solid `255` leaf interiors down toward the
    cutoff when coverage already matches.

## 5. Verification in the live engine

Blender EEVEE dithers alpha cutout and exaggerates sky specular, so a crown that looks crisp in
EEVEE can thin out into sticks or fuse into blobs in the game's thresholded shader and BC7 mipmaps.
Always verify vegetation in the target game engine (whenever runnable) across three views — tight
close-up (bark seams, root grounding, leaf relief), game-camera view (no blurry mush, crisp shadows),
and distant overview (full silhouettes without thinning) — alongside triangle and VRAM budgets.
