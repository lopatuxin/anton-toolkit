---
name: colab-render
description: >-
  Offloads heavy Blender Cycles baking and rendering plus script-driven YouTube video rendering
  (Blender animations, FFmpeg assembly/encoding, neural video processing) to Google Colab GPUs
  through the colab MCP server while keeping 3D modeling and live viewport work local.
  Use when: "рендер в colab", "запеки в colab", "отрендери в colab", "сделай рендер на сервере", "/colab-render"
---

# Offloading heavy baking and rendering to Google Colab

Keep interactive 3D modeling, blockout, edits, and live scene inspection on the owner's local Windows PC through the `blender` MCP. Offload heavy GPU workloads to Google Colab through the `colab` MCP (backed by the owner's Google AI Ultra compute units) so the local 4 GB GPU and CPU are not bottlenecked.

## Stay local vs. offload to Colab

- **Offload to Colab (`colab` MCP):**
  - Cycles still renders and Cycles animation frame sequences from Blender.
  - Cycles texture, lighting, and Ambient Occlusion baking (multi-set 2K/4K bakes).
  - Script-driven YouTube video rendering: Blender 3D animation clips, `FFmpeg` assembly/transcoding, and AI/neural audio/video/image processing when inputs are compact (tens or hundreds of MB).
- **Keep local (`blender` MCP / local tools):**
  - All 3D modeling, blockout, edits, assembly, and live viewport review.
  - CPU-bound Blender physics baking (cloth, fluid, smoke) unless the owner explicitly wants to free the local PC, because Colab's main advantage is its GPU, not CPU cores.
  - Quick Workbench/EEVEE checks and YouTube edits dominated by tens of gigabytes of raw camera footage where Google Drive upload/download takes longer than rendering locally.
  - GUI video editors (Premiere, DaVinci Resolve, CapCut) do not run on Colab.

## GPU selection

- **NVIDIA A100 or H100:** Cycles 3D rendering, Cycles texture/light/AO baking, and heavy neural/AI processing. Do not choose A100 or H100 solely for MP4 video encoding — these datacenter GPUs lack hardware `NVENC` encoders.
- **NVIDIA L4:** `FFmpeg` video assembly and MP4 transcoding (`h264_nvenc`, `hevc_nvenc`, `av1_nvenc`) and medium Cycles jobs. Uses far fewer compute units per hour than A100/H100 and provides two modern `NVENC` engines.
- **NVIDIA T4:** Lightweight scripts or H.264/HEVC encoding (no AV1).

## Connection and storage workflow

1. Call `open_colab_browser_connection` on the `colab` MCP server. Tell the owner in plain Russian to confirm the opened Colab browser tab and select the target GPU (`A100`/`H100` for Cycles or `L4` for video encoding) under Runtime -> Change runtime type; notebook tools unlock automatically via `notifications/tools/list_changed`.
2. In the first cell, verify the allocated hardware with `!nvidia-smi` and mount Google Drive:

```python
from google.colab import drive
drive.mount('/content/drive')
```

3. Store reusable tools and all outputs on Google Drive (`/content/drive/MyDrive/colab-work/<job>/`), never only under `/content`, because Colab wipes the ephemeral local disk when a session disconnects.
4. For file transfer between Windows and Google Drive:
   - Use the installed `gdrive` plugin CLI (`gdrive` skill: `gdrive mutate mkdir`, `gdrive mutate upload`, `gdrive readonly ls`, `gdrive readonly download`) to upload inputs into `/content/drive/MyDrive/colab-work/<job>/` and download finished outputs back to the local workspace automatically (make sure the Colab browser session uses the same Google account connected to `gdrive`).
   - Before uploading a `.blend` scene, pack external textures (`bpy.ops.file.pack_all()`) or ship a compact zip of the asset folder and required textures so Linux does not break on Windows `C:\...` paths.
   - Only if `gdrive` is unavailable or on a different account than Colab, ask the owner in plain Russian to transfer the prepared compact archive via Google Drive (giving exact local and Drive paths).

## Headless Blender on Colab

1. Match the owner's local Blender major.minor version (currently `5.2.1` LTS: `https://download.blender.org/release/Blender5.2/blender-5.2.1-linux-x64.tar.xz`). Cache the extracted Linux directory once under `/content/drive/MyDrive/colab-tools/blender-5.2.1` and copy or symlink it to `/content/blender` in later sessions instead of re-downloading.
2. Force Cycles GPU explicitly in headless mode via a `-P /content/set_colab_gpu.py` script:

```python
import bpy

scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'GPU'

cprefs = bpy.context.preferences.addons['cycles'].preferences
types = {d[0] for d in cprefs.get_device_types(bpy.context)}
cprefs.compute_device_type = 'OPTIX' if 'OPTIX' in types else 'CUDA'
cprefs.get_devices()

enabled = []
for dev in cprefs.devices:
    use = dev.type in ('OPTIX', 'CUDA')
    dev.use = use
    if use:
        enabled.append(dev.name)

if not enabled:
    scene.cycles.device = 'CPU'
print(f"Cycles device={scene.cycles.device} backend={cprefs.compute_device_type} enabled={enabled}")
```

3. Run still or animation renders with `-b` (background) and `-P /content/set_colab_gpu.py`. For animations, always render an image sequence (`PNG`/`EXR`) straight to Google Drive (`-o /content/drive/MyDrive/colab-work/<job>/frames/frame_#### -a`) so an interruption never discards finished frames.

## Gotchas for blender-modeling and YouTube renders

- **`bm_mat.py` forces CPU locally:** `blender-modeling/scripts/bm_mat.py` sets `cs.cycles.device = 'CPU'` for the local 4 GB GPU. When offloading `materials_pass.py` to Colab, copy the scripts into `/content/scripts/`, switch that Colab copy to GPU (`OPTIX`/`CUDA` via the snippet above), and rewrite Windows `LIB` paths in the Colab copy of `materials.py` to Linux `/content/...` paths. Never edit the Windows project paths in place.
- **Headless EEVEE / Workbench:** `bm_review.py` uses `BLENDER_EEVEE` (`beauty()`) and `BLENDER_WORKBENCH` (`render_objs()`), which can fail on headless Linux without an OpenGL/EGL context. Offload the heavy Cycles bake to Colab, pull back the baked `.blend` and PNG maps, and run fast `beauty()`/`glb_report` and live viewport checks (`show_baked`) locally when EEVEE/Workbench fails headlessly.
- **YouTube MP4 encoding:** Assemble rendered Blender frame sequences or script-driven YouTube cuts with `FFmpeg`. On NVIDIA L4/T4, encode with `-c:v h264_nvenc` (or `hevc_nvenc`); on A100/H100 (no `NVENC`), use `-c:v libx264 -preset medium -crf 18` or switch the encoding step to L4. Follow the episode's agreed dimensions, fps (`1920x1080`, `30 fps` by default), and audio treatment rules from `yt-montage`.
- **Visual check before delivery:** Always inspect the returned renders, baked maps, or sample frames locally with your own eyes before presenting the result to the owner.
