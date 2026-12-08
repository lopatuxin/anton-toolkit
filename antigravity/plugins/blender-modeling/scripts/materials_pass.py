# check.py for run_parts.py: the materials pass of the whole asset.
#
#   blender --background --factory-startup <calib.blend> --python run_parts.py
#           -- <asset_dir> <out_dir> all <scripts>/materials_pass.py
#
# Execs <asset>/materials.py, which defines apply(sc, names) (piece_uv, piece_tone, then
# role_material / apply_preset per role + any custom Blender shader nodes) and may set BAKE = {
#   "mode": "full" | "draft" | "prepare" | "finalize",
#   "size": "auto", "samples": 16, "metal": None, "normal": True, "ao": True,
#   "ao_samples": 16, "ao_dist": 0.85, "ao_floor_z": 0.0,
#   "groups": "auto", "min_px_per_m": "auto", "max_sets": 4,
#   "backface_culling": True, "draft": False, "device": "auto"
# }. Env var `BM_BAKE_MODE` overrides `BAKE["mode"]` (`draft`, `prepare`, `finalize`, `full`).
#
# Split remote-bake workflow (enforced in Antigravity so final Cycles baking runs on Google Colab):
#   1. `draft`    — fast local 512 px / 4-sample check (skips GLB export) for colour/roughness tuning.
#   2. `prepare`  — applies layered shader nodes, packs textures, writes `<SCENE>_colab_ready.blend`
#                   and `colab_bake_job.json` with zero local Cycles baking.
#   3. Colab GPU  — main session runs `scripts/colab_bake.py` on Google Colab GPU to produce
#                   `<SCENE>_baked.blend` + PNG maps + `bake_result.json`.
#   4. `finalize` — loads `<SCENE>_baked.blend` locally (zero Cycles baking), runs material_gates,
#                   EEVEE beauty renders, GLB export, and glb_report.

import json as _json

_mat_path = os.path.join(ASSET, "materials.py")
exec(compile(open(_mat_path, encoding="utf-8").read(), _mat_path, "exec"), globals())
_names = names  # model_names: the parts, or <SCENE>_MODEL for an asset built by one script
if not _names:
    raise ValueError(f"scene {SCENE} has no model objects (part_/blk_ collections or {SCENE}_MODEL)")
MODEL_NAMES = _names  # role_material checks "tone" and "grain" on these meshes only

_bake = dict(globals().get("BAKE", {}))
_mode = (os.environ.get("BM_BAKE_MODE") or _bake.get("mode") or ("draft" if _bake.get("draft", False) else "full")).strip().lower()
if _mode not in ("full", "draft", "prepare", "finalize"):
    raise ValueError(f"Unknown BM_BAKE_MODE / BAKE['mode']: {_mode!r} (expected full, draft, prepare, or finalize)")
_is_draft = (_mode == "draft")
if _mode == "full":
    check_local_bake_guard(draft=False)

result = {"mode": _mode, "tone": apply(sc, _names)}
_used = {m for o in objs_of(_names) for m in o.data.materials if m is not None}
result["warn"] = ([f"{m.name}: {m['bm_warn']}" for m in _used if "bm_warn" in m] +
                  [f"{m.name}: not rebuilt by a role_material call, bakes as it was" for m in _used if "bm_role" not in m])

_cam = globals().get("CAMERA", {})
_light = globals().get("LIGHT")  # the game's own light: the pictures show what the engine shows
_az, _el, _ppm = _cam.get("az", -35), _cam.get("elev", 55), _cam.get("px_per_m", 6.75)

if _mode == "prepare":
    result["prepare"] = prepare_colab_bake(sc, _names, OUT, SCENE, bake_cfg=_bake, camera=_cam, light=_light)
else:
    if _mode == "finalize":
        _baked_obj = load_baked_for_finalize(sc, OUT, SCENE)
        _bake_res_path = os.path.join(OUT, "bake_result.json")
        if os.path.exists(_bake_res_path):
            with open(_bake_res_path, encoding="utf-8") as _f:
                _baked = _json.load(_f)
            _baked["object"] = _baked_obj.name
        else:
            _baked_obj.data.calc_loop_triangles()
            _baked = {
                "object": _baked_obj.name,
                "paths": {"blend": os.path.join(OUT, f"{SCENE}_baked.blend")},
                "tris": len(_baked_obj.data.loop_triangles),
                "draft": False,
                "device": "remote",
            }
        result["bake"] = _baked
    else:
        _baked = bake_asset(
            sc, _names, OUT, SCENE,
            size=_bake.get("size", "auto"),
            samples=_bake.get("samples", 16),
            metal=_bake.get("metal"),
            normal=_bake.get("normal", True),
            ao=_bake.get("ao", True),
            ao_samples=_bake.get("ao_samples", 16),
            ao_dist=_bake.get("ao_dist", 0.85),
            ao_floor_z=_bake.get("ao_floor_z", 0.0),
            groups=_bake.get("groups", "auto"),
            min_px_per_m=_bake.get("min_px_per_m", "auto"),
            max_sets=_bake.get("max_sets", 4),
            backface_culling=_bake.get("backface_culling", True),
            draft=_is_draft,
            device=_bake.get("device", "auto"),
            high_poly=_bake.get("high_poly"),
            cage_extrusion=_bake.get("cage_extrusion", 0.08),
            max_ray_distance=_bake.get("max_ray_distance", 0.16),
        )
        result["bake"] = _baked

    if not _is_draft and _baked.get("px_per_m") is not None and _baked.get("target_px_per_m") is not None:
        if _baked["px_per_m"] < _baked["target_px_per_m"]:
            result["warn"].append(
                f"baked sharpness {_baked['px_per_m']} px/m is below target {_baked['target_px_per_m']} px/m"
            )

    _b = [_baked["object"]]
    result["gates"] = material_gates(sc, _names, _baked["object"], OUT, game_px_per_m=_ppm, game_elev=_el)
    if not _is_draft:
        result["map_gates"] = baked_map_gates(_baked)
        result["gates"]["fail"].extend(result["map_gates"]["fail"])
        result["gates"]["passed"] = not result["gates"]["fail"]
        result["warn"].extend(result["map_gates"]["warn"])
    if _is_draft:
        result["beauty"] = [
            beauty(sc, _b, os.path.join(OUT, "beauty_3q.png"), light=_light),
            beauty(sc, _b, os.path.join(OUT, "beauty_game.png"), az=_az, el=_el, light=_light),
        ]
    else:
        _bb = bounds(_b)
        _lo, _hi, _sz = _bb["min"], _bb["max"], _bb["size"]
        _cu_focus = (0.5 * (_lo[0] + _hi[0]), 0.5 * (_lo[1] + _hi[1]), _lo[2] + 0.36 * _sz[2])
        _cu_span = min(max(0.8, max(_sz) * 0.32), 2.6)
        result["beauty"] = [
            beauty(sc, _b, os.path.join(OUT, "beauty_3q.png"), light=_light),
            beauty(sc, _b, os.path.join(OUT, "beauty_back.png"), az=145, light=_light),
            beauty(sc, _b, os.path.join(OUT, "beauty_game.png"), az=_az, el=_el, light=_light),
            beauty(sc, _b, os.path.join(OUT, "beauty_closeup.png"), az=-28, el=18, lens=75, px=(1024, 1024),
                   light=_light, focus=_cu_focus, span=_cu_span),
        ]
        if _light:
            _small = load_rgba(beauty(sc, _b, os.path.join(OUT, "game_actual.png"), az=_az, el=_el, light=_light, px_per_m=_ppm))
            _big = np.repeat(np.repeat(_small, 4, 0), 4, 1)
            _big[..., 3] = 1
            result["game"] = save_rgba(_big, os.path.join(OUT, "game_enlarged.png"))
        else:
            result["game"] = game_view(sc, _b, OUT, elev=_el, az=_az, px_per_m=_ppm)["enlarged"]
        _glb = os.path.join(OUT, f"{SCENE}.glb")
        export_glb(bpy.data.objects[_baked["object"]], _glb, sc, vertex_color="NONE")
        result["glb"] = glb_report(_glb)
        for _m in result["glb"].get("materials", []):
            for _req in ("baseColorTexture", "metallicRoughnessTexture", "normalTexture"):
                if _req not in _m.get("maps", []):
                    result["warn"].append(f"baked material {_m['name']} missing {_req}")
