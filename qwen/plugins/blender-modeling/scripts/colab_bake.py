# Headless GPU Cycles bake runner for Google Colab.
#
# Runs only Cycles baking (zero EEVEE/Workbench calls, safe on headless Linux without OpenGL/EGL):
#   blender --background --factory-startup <SCENE>_colab_ready.blend \
#           --python /content/scripts/colab_bake.py -- <colab_bake_job.json> <out_dir>
#
# Writes `<out_dir>/<SCENE>_baked.blend`, baked `*_color.png` / `*_normal.png` / `*_orm.png` maps,
# and `<out_dir>/bake_result.json` for local finalization (`BM_BAKE_MODE=finalize`).

import json
import os
import sys
import traceback
import bpy

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
BM = SCRIPTS
exec(compile(open(os.path.join(SCRIPTS, "bm.py"), encoding="utf-8").read(), os.path.join(SCRIPTS, "bm.py"), "exec"), globals())


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2:
        raise SystemExit("usage: blender -b <colab_ready.blend> --python colab_bake.py -- <colab_bake_job.json> <out_dir>")
    job_path, out_dir = os.path.abspath(argv[0]), os.path.abspath(argv[1])
    os.makedirs(out_dir, exist_ok=True)
    res_path = os.path.join(out_dir, "bake_result.json")
    if os.path.exists(res_path):
        os.remove(res_path)

    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)

    sc_name = job["scene"]
    if sc_name not in bpy.data.scenes:
        raise ValueError(f"Scene {sc_name!r} not found in blend file")
    sc = bpy.data.scenes[sc_name]
    if bpy.context.window:
        bpy.context.window.scene = sc

    globals()["SCENE"] = sc_name
    globals()["CAMERA"] = job.get("camera", {})
    globals()["LIGHT"] = job.get("light")

    bake_cfg = dict(job.get("bake", {}))
    baked = bake_asset(
        sc,
        job["names"],
        out_dir,
        job["name"],
        size=bake_cfg.get("size", "auto"),
        samples=bake_cfg.get("samples", 16),
        metal=bake_cfg.get("metal"),
        normal=bake_cfg.get("normal", True),
        ao=bake_cfg.get("ao", True),
        ao_samples=bake_cfg.get("ao_samples", 16),
        ao_dist=bake_cfg.get("ao_dist", 0.85),
        ao_floor_z=bake_cfg.get("ao_floor_z", 0.0),
        groups=bake_cfg.get("groups", "auto"),
        min_px_per_m=bake_cfg.get("min_px_per_m", "auto"),
        max_sets=bake_cfg.get("max_sets", 4),
        backface_culling=bake_cfg.get("backface_culling", True),
        draft=False,
        device=bake_cfg.get("device", "GPU"),
        high_poly=bake_cfg.get("high_poly"),
        cage_extrusion=bake_cfg.get("cage_extrusion", 0.08),
        max_ray_distance=bake_cfg.get("max_ray_distance", 0.16),
    )
    with open(res_path, "w", encoding="utf-8") as f:
        json.dump(baked, f, indent=2)
    print("RESULT " + json.dumps(baked))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        err = {"error": str(exc), "trace": traceback.format_exc()}
        print("RESULT " + json.dumps(err), file=sys.stderr)
        sys.exit(1)
