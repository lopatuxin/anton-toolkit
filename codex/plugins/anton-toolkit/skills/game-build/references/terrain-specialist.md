# Terrain Specialist — Forms, Materials, Lighting, and Verification

Use this protocol only when creating, rebuilding, or fixing a game landscape (heightfield, terrain mesh, ground materials/splatting, terrain shaders, or desert/forest/mountain topography). Keep general engine work outside this file.

## 1. Forms and Geometry

- **Readable macro topography in real meters.** Terrain must read as intentional landforms (ridges, slopes, plateaus, gullies, roads/building pads), not uniform Perlin noise.
  - From real/imported heightmaps: preserve exact resolution, vertical scale, and map orientation without mirroring; verify against a minimap or top-down reference before styling.
  - Procedural terrain: layer macro landforms → structural terraces/ridges → erosion gullies → explicit flattened pads and road embankments.
- **Chunked adaptive LOD mesh with skirts.** Partition the map into regular chunks (e.g., 16×16) with exact per-chunk `min_y..max_y` AABB for frustum culling and 3–4 distance-based LOD grids (fine near camera, coarse far away). Add perimeter skirts dropping below the chunk edge so adjacent chunks at different LODs never open cracks or bright seam pixels.
- **Exact world-space macro normals.** Compute terrain macro normals via central differences using actual cell spacing (`world_size / (grid_size - 1)`), never a hardcoded step.

## 2. Materials and Anti-Tiling

- **Inspect source texture channels before coding.** Check whether normal/bump maps are tangent-space RGB (`B ≈ 255`), DXT5nm (`AG`), or height maps before wiring decoders or shaders.
- **Compressed GPU formats and mip hygiene.**
  - Albedo layers: `BC7 sRGB` (or engine BC equivalent) with mipmaps averaged in **linear** light (never gamma).
  - Normal layers: `BC5` (2-channel XY) with **renormalized** mipmaps; reconstruct `Z = sqrt(max(0, 1 - x² - y²))` in the shader.
  - Normalize layer dimensions into uniform `Texture2DArray` sheets with linear mip filtering and anisotropic filtering (`8x`).
- **Multi-layer splatting without patch seams (critical gotcha).**
  - Pack 5 weights into one `Rgba8Unorm` texture (`w4 = max(0, 1 - (w0+w1+w2+w3))`) when weights sum to 1.
  - Whenever patches bind different tile sets to slots `0..N-1`, clamp splat UV inside the active patch by `min(0.5 / textureDimensions(splat_tex), patch_span * 0.5)` so linear filtering never blends weights across a patch boundary into another patch's tile indices.
- **Eliminate visible tiling squares at every camera distance.** Never ship plain `world_xz / tile_size` sampling:
  1. Use **3-tap hexagonal/simplex stochastic tiling** with per-cell hash UV offsets and sharpened blend weights (`pow(w, 4)`). Compute analytic `dpdx`/`dpdy` in uniform control flow and sample via `textureSampleGrad` so mip selection stays artifact-free under per-layer branching.
  2. Blend **dual scale (near + far)** by camera distance (e.g., ~12–16 m detail near ground blending into ~38–48 m pattern at altitude) to eliminate checkerboard shimmer from high camera angles.
  3. Apply **broad 2-octave macro tonal variation** (~50 m and ~150 m noise, ~±10–12%) and **slope-driven rock/soil shift** (`1 - macro_n.y`) so steep ridges read as rock rather than stretched flat ground.
  4. Blend detail normals in the terrain tangent frame (`T = (1, dh/dx, 0)`, `B = (0, dh/dz, 1)`, `N = macro_n`) and attenuate detail normal strength at far distances to prevent specular aliasing.

## 3. Lighting, Atmosphere, and Performance

- **Desert / outdoor PBR balance.** Combine warm directional sun, cool sky hemisphere ambient, and warm ground bounce so shaded slopes keep sculptural form instead of turning flat gray or black.
- **Curvature cavity shading.** Subtle ridge brightening and gully darkening (`h_center - avg_neighbors`) improves topographical readability from tactical height.
- **Angle-aware atmospheric haze (critical gotcha).** Distance-only fog washes out top-down tactical views into milky haze. Attenuate haze as view ray approaches vertical (`grazing = 1 - smoothstep(0.28, 0.82, abs(view_dir.y))`), keep elevation fade for valleys, and verify forward sun scatter uses `dot(-view_dir, sun_dir)` (glow on the solar side, not opposite).
- **Filmic tone mapping and early-Z.** Finish with ACES Filmic tone mapping into an sRGB surface. Render opaque terrain **before** the sky pass (`depth_compare: LessEqual`) so hardware early-Z skips sky shading behind hills.
- **Budget discipline.** Track exact GPU memory for height, splat, tile arrays (all mips), geometry, and framebuffers against the project's VRAM budget; keep per-frame CPU allocations at zero.

## 4. Mandatory Visual Inspection Gate

Do not declare terrain ready on compile/tests alone. Render and inspect **four views** with your own eyes on the real engine before handing off:

1. **Tactical overview** — macro landforms, silhouette, horizon haze, sky transition.
2. **Steep slope / elevation change** — sunlight vs sky shadow contrast, slope material shift, zero LOD cracks.
3. **Close-up ground view** — micro-normal crispness, zero patch boundary lines, zero repeating squares.
4. **High top-down view** — clear readability without milky fog washout, zero high-altitude checkerboard tiling, verified map orientation.

Record measured **average / p95 FPS** on a camera flyover and **total VRAM** against the target budget. Fix any visible seam, tiling square, or washed-out view before reporting done.
