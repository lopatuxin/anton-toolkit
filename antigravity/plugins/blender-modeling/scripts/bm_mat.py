# Materials: layered Blender node materials from photo or generated base textures - preserving
# rich natural colour variation, per-piece tone & warmth spread, sharp edge wear (Pointiness),
# per-pixel crevice grime (Cycles AO), directional moss/weathering, roughness breakup, and real
# Normal + procedural Bump relief - checked against the reference by numbers and baked into
# crisp Color + Tangent Normal + ORM (AO, Roughness, Metallic) texture sets the game can read.
# Recipes and workflow: references/materials.md.

import bpy, bmesh, math, os, random
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


# COLOUR

def _srgb_to_linear(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_lab(rgb):
    """sRGB 0..1 (..., 3) to CIE Lab (D65): L* lightness 0..100, a* green-red, b* blue-yellow.
    Two colours 2-3 apart in Lab are a visible difference, more than 10 another colour."""
    xyz = _srgb_to_linear(rgb) @ np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722],
                                           [0.0193, 0.1192, 0.9505]]).T
    xyz = xyz / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def _linear_to_srgb(c):
    c = np.asarray(c, np.float64)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(np.clip(c, 0, None), 1 / 2.4) - 0.055)


def _hex(rgb):
    return "#" + "".join(f"{int(round(max(0.0, min(1.0, v)) * 255)):02x}" for v in rgb)


# TONE PER PIECE

def _islands(bm):
    """Face index -> piece number: faces joined by edges are one piece (one log, one board)."""
    bm.faces.ensure_lookup_table()
    lab, n = [-1] * len(bm.faces), 0
    for f in bm.faces:
        if lab[f.index] >= 0:
            continue
        lab[f.index], stack = n, [f]
        while stack:
            g = stack.pop()
            for e in g.edges:
                for h in e.link_faces:
                    if lab[h.index] < 0:
                        lab[h.index] = n
                        stack.append(h)
        n += 1
    return lab, n


def _bvh_of(names):
    dg = depsgraph_of(objs_of(list(names)))
    verts, polys = [], []
    for o in objs_of(list(names)):
        co, ps, _ = _world_mesh(o, dg)
        base = len(verts)
        verts += [tuple(p) for p in co]
        polys += [tuple(base + i for i in p) for p in ps]
    return BVHTree.FromPolygons(verts, polys) if polys else None


def piece_tone(names, spread=5.0, seed=0, ground=0.0, ground_h=1.2, ground_dark=0.2,
               shade_from=(), shade_dist=1.5, shade_dark=0.15, warm_spread=0.045, layer="tone"):
    """Write the colour attribute `layer` (face corners) on every object: an RGB multiplier <= 1
    that role_material multiplies into the colour.
    - a tone and subtle warm/cool hue shift (`warm_spread`) per piece (mesh island: one log,
      one board, one stone), random by `seed`, so neighbours differ naturally in both lightness
      (`spread` std in L*) and warmth rather than looking uniform;
    - darker towards the ground by `ground_dark` at `ground`, fading out over `ground_h` metres;
    - darker under an overhang: a ray straight up hitting `shade_from` within `shade_dist` metres
      darkens it by up to `shade_dark`.
    Returns the piece count per object and the tone spread written, in L*."""
    rnd = random.Random(seed)
    tree = _bvh_of(shade_from) if shade_from and shade_dark else None
    width = math.sqrt(12) * spread  # a uniform draw this wide has this standard deviation
    pieces, tones = {}, []
    for o in objs_of(names):
        me = o.data
        bm = bmesh.new()
        bm.from_mesh(me)
        lab, n = _islands(bm)
        bm.free()
        if not n:
            continue
        piece_l = np.array([((55 - rnd.random() * width + 16) / 71) ** 3 for _ in range(n)])
        tones += piece_l.tolist()
        if warm_spread:
            warms = np.array([rnd.uniform(-warm_spread, warm_spread) for _ in range(n)])
            piece_rgb = np.stack([
                np.clip(piece_l * (1.0 + warms), 0.05, 1.0),
                np.clip(piece_l * (1.0 + 0.18 * warms), 0.05, 1.0),
                np.clip(piece_l * (1.0 - 1.15 * warms), 0.05, 1.0),
            ], axis=-1)
        else:
            piece_rgb = np.repeat(piece_l[:, None], 3, axis=1)
        nv, nl, npoly = len(me.vertices), len(me.loops), len(me.polygons)
        co = np.empty(nv * 3)
        me.vertices.foreach_get("co", co)
        mw = o.matrix_world
        co = co.reshape(-1, 3) @ np.array(mw.to_3x3()).T + np.array(mw.translation)
        lv = np.empty(nl, np.int64)
        me.loops.foreach_get("vertex_index", lv)
        tot = np.empty(npoly, np.int64)
        me.polygons.foreach_get("loop_total", tot)
        f_rgb = piece_rgb[np.array(lab)[np.repeat(np.arange(npoly), tot)]]
        t = np.clip((co[lv, 2] - ground) / max(1e-4, ground_h), 0.0, 1.0)
        g_mul = 1.0 - ground_dark * (1.0 - t * t * (3.0 - 2.0 * t))
        f_rgb = f_rgb * g_mul[:, None]
        if tree is not None:
            sh = np.ones(nv)
            up = Vector((0.0, 0.0, 1.0))
            for i, p in enumerate(co):
                hit = tree.ray_cast(Vector(p) + up * 0.02, up, shade_dist)
                if hit[0] is not None:
                    sh[i] = 1 - shade_dark * (1 - hit[3] / shade_dist)
            f_rgb = f_rgb * sh[lv, None]
        attr = me.color_attributes.get(layer)
        if attr is not None and (attr.domain != 'CORNER' or attr.data_type != 'BYTE_COLOR'):
            me.color_attributes.remove(attr)
            attr = None
        attr = attr or me.color_attributes.new(layer, 'BYTE_COLOR', 'CORNER')
        rgba = np.ones((nl, 4), np.float32)
        rgba[:, :3] = np.clip(f_rgb, 0.0, 1.0)
        attr.data.foreach_set("color", rgba.ravel())
        me.update()
        pieces[o.name] = n
    L = 71 * np.cbrt(np.array(tones)) - 16 if tones else np.zeros(1)
    return {"pieces": pieces, "tone_spread_L": round(float(L.std()), 2)}


def piece_uv(names, layer="grain", preserve_objects=(), preserve_uv=None, seed=0):
    """Write a UV map `layer` that runs along each piece (mesh island), in metres: u along the
    piece's long axis, v around it (a round piece - log, post, pole: angle x radius) or across
    it (a flat one - board, plank, beam: along its width), with a per-piece random UV offset
    so neighbouring planks and logs never show repeated knots side by side.
    For objects listed in `preserve_objects` (or carrying `preserve_uv`), copies their authored
    UV coordinates (e.g. strand-aligned rope or carved trim strip UVs) into `layer` untouched."""
    rnd = random.Random(seed)
    keep_set = set(preserve_objects or ())
    out = {}
    for o in objs_of(names):
        me = o.data
        m3 = np.array(o.matrix_world.to_3x3())
        bm = bmesh.new()
        bm.from_mesh(me)
        lab, n = _islands(bm)
        src_uv = None
        if o.name in keep_set or (preserve_uv and preserve_uv in bm.loops.layers.uv):
            src_name = preserve_uv if (preserve_uv and preserve_uv in bm.loops.layers.uv) else (
                me.uv_layers.active.name if me.uv_layers.active else None
            )
            if src_name and src_name != layer and src_name in bm.loops.layers.uv:
                src_uv = bm.loops.layers.uv[src_name]
        uvl = bm.loops.layers.uv.get(layer) or bm.loops.layers.uv.new(layer)
        if src_uv is not None:
            for f in bm.faces:
                for l in f.loops:
                    l[uvl].uv = tuple(l[src_uv].uv)
            bm.to_mesh(me)
            bm.free()
            me.update()
            out[o.name] = n
            continue
        groups = {}
        for f in bm.faces:
            groups.setdefault(lab[f.index], []).append(f)
        for faces in groups.values():
            idx = sorted({v.index for f in faces for v in f.verts})
            bm.verts.ensure_lookup_table()
            P = np.array([tuple(bm.verts[i].co) for i in idx]) @ m3.T
            c0 = P.mean(0)
            _, _, vt = np.linalg.svd(P - c0, full_matrices=False)
            axes = list(vt) + [np.cross(vt[0], vt[1])] if len(vt) < 3 else list(vt)
            a, b, c = axes[0], axes[1], axes[2]
            Q = P - c0
            eb, ec = np.ptp(Q @ b), np.ptp(Q @ c)
            round_ = ec > 0.5 * eb
            r = 0.25 * (eb + ec)
            off_u, off_v = rnd.uniform(0.0, 5.0), rnd.uniform(0.0, 5.0)
            flip_u = -1.0 if rnd.random() < 0.5 else 1.0
            for f in faces:
                fc = np.array(f.calc_center_median()) @ m3.T - c0
                fn = np.array(f.normal) @ m3.T
                fa = math.atan2(fc @ c, fc @ b)
                for l in f.loops:
                    d = np.array(tuple(l.vert.co)) @ m3.T - c0
                    if round_:
                        ang = math.atan2(d @ c, d @ b)
                        ang += -2 * math.pi if ang - fa > math.pi else (2 * math.pi if fa - ang > math.pi else 0.0)
                        l[uvl].uv = (flip_u * float(d @ a) + off_u, ang * r + off_v)
                    else:
                        da, db, dc = abs(float(fn @ a)), abs(float(fn @ b)), abs(float(fn @ c))
                        if da >= db and da >= dc:
                            l[uvl].uv = (float(d @ b) + off_u, float(d @ c) + off_v)
                        elif db >= dc:
                            l[uvl].uv = (flip_u * float(d @ a) + off_u, float(d @ c) + off_v)
                        else:
                            l[uvl].uv = (flip_u * float(d @ a) + off_u, float(d @ b) + off_v)
        bm.to_mesh(me)
        bm.free()
        me.update()
        out[o.name] = n
    return out


# ROLE MATERIALS

def _image_stats(img):
    """Mean linear luminance, mean linear RGB (to tint without stripping natural colour variety),
    and whether streaks run along the image's v axis (vertical grain), cached on the image."""
    if "bm_mean_lum" not in img or "bm_mean_rgb" not in img:
        px = np.empty(len(img.pixels), np.float32)
        img.pixels.foreach_get(px)
        rgb = px.reshape(img.size[1], img.size[0], 4)[::4, ::4, :3]
        del px
        if not img.colorspace_settings.is_data and not img.is_float:
            rgb = _srgb_to_linear(rgb)
        lum = rgb @ np.array([0.2126, 0.7152, 0.0722])
        img["bm_mean_lum"] = float(lum.mean())
        img["bm_mean_rgb"] = [max(1e-3, float(rgb[..., k].mean())) for k in range(3)]
        img["bm_grain_v"] = bool(np.abs(np.diff(lum, axis=1)).mean() > np.abs(np.diff(lum, axis=0)).mean())
    return max(1e-4, float(img["bm_mean_lum"])), tuple(float(x) for x in img["bm_mean_rgb"]), bool(img["bm_grain_v"])


def role_material(name, color=None, lib=None, scale=1.6, contrast=1.0, rough=(0.76, 0.94), metal=0.0,
                  tone="tone", dirt=None, ao=0.35, ao_dist=0.32, ao_local=False, ground=0.0,
                  uv="auto", names=None, bands=None, preserve_color=True, tint_strength=0.60,
                  variation=0.14, edge_wear=None, crevice=None, moss=None,
                  normal_strength=1.0, bump_strength=0.25, bump_distance=0.008,
                  rough_variation=0.08):
    """Rebuild material `name` in place (objects keep their slots) as a rich multi-layer Blender
    node material ready for baking (Color + Tangent Normal + ORM).

    Base colour:
    - With `preserve_color=True` (default): keeps the base texture's natural multi-tone hues
      (knots, grain streaks, stone minerals, rust specks, carved depth) instead of flattening it
      through RGBToBW! If `color` (hex) is given, smoothly blends `tint_strength` (0..1) toward
      `color` using channel-balanced normalisation; pass `color=None` or `tint_strength=0.0` to
      keep a generated or photo texture's native palette intact.
    - With `preserve_color=False`: legacy monochrome luminance-pattern mode multiplied by `color`.

    Procedural Blender node layers (all baked into the shipping textures):
    - `tone`: per-piece lightness + warm/cool RGB shift from `piece_tone`.
    - `variation`: multi-scale 3D Noise weathering (broad sun-bleach / water stains + fine grime)
      modulating both Base Color and Roughness.
    - `edge_wear`: `{"color": hex, "amount": 0..1, "rough_delta": float, "low": 0.505, "high": 0.56}`
      uses Geometry Pointiness broken up by 3D Noise to highlight chipped wood edges / burnished metal.
    - `crevice` / `ao`: raytraced Cycles Ambient Occlusion (`ao_local=False` catches joints between
      separate parts!) darkens crevices toward `crevice["color"]` and roughens dirty hollows.
    - `moss`: `{"color": hex, "height": m, "up_weight": 0..1, "crevice_weight": 0..1, "amount": 0..1,
      "rough": 0.95}` grows damp moss in low areas, upward ledges, and joints via 3D Noise.
    - `dirt` & `bands`: world-Z weathering bands (ground grime, overhang colour shifts).
    - Relief: loads library `normal` map (`normal_strength`) and layers `ShaderNodeBump`
      (`bump_strength`, `bump_distance`) from `height` map or texture micro-detail + fine Noise,
      so both library and AI-generated base textures bake crisp tangent-space Normal maps.
    - Roughness: combines base roughness/ARM (or albedo-derived detail) with macro Noise
      (`rough_variation`), crevice grime matte boost, moss matte override, and edge wear delta.

    Returns the material so callers in `materials.py` can extend its `node_tree` with custom
    Blender nodes (e.g. hammered Voronoi iron, soot plumes, carved relief masks) before baking."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.pop("bm_warn", None)
    m["bm_role"] = True
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    L = nt.links.new
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])
    rgb = (*hex_linear(color), 1.0) if color else (0.5, 0.5, 0.5, 1.0)
    m.diffuse_color = rgb

    pool = names if names is not None else globals().get("MODEL_NAMES")
    meshes = {o.data for o in objs_of(pool)} if pool else set(bpy.data.meshes)
    users = [me for me in meshes if any(x is m for x in me.materials)]
    grain = uv == "grain" or (uv == "auto" and bool(users) and all("grain" in me.uv_layers for me in users))
    warns = []
    if uv == "auto" and users and not grain:
        warns.append("no 'grain' UV map on every mesh with this material: box projection")

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0 / max(1e-4, scale),) * 3
    if grain:
        um = nt.nodes.new("ShaderNodeUVMap")
        um.uv_map = "grain"
        L(um.outputs["UV"], mp.inputs["Vector"])
    else:
        L(tc.outputs["Object"], mp.inputs["Vector"])

    def mix(a, b, blend='MULTIPLY', fac=1.0, clamp_result=False):
        x = nt.nodes.new("ShaderNodeMix")
        x.data_type, x.blend_type = 'RGBA', blend
        x.clamp_factor = True
        x.clamp_result = clamp_result
        if isinstance(fac, (int, float)):
            x.inputs[0].default_value = float(fac)
        else:
            L(fac, x.inputs[0])
        for sock, v in ((x.inputs[6], a), (x.inputs[7], b)):
            if isinstance(v, tuple):
                sock.default_value = v
            else:
                L(v, sock)
        return x.outputs[2]

    def vec_scale(sock_rgb, scale_xyz):
        vm = nt.nodes.new("ShaderNodeVectorMath")
        vm.operation = 'MULTIPLY'
        L(sock_rgb, vm.inputs[0])
        vm.inputs[1].default_value = scale_xyz
        return vm.outputs["Vector"]

    def image(path, data):
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(path, check_existing=True)
        t.image.colorspace_settings.is_data = data
        t.projection, t.projection_blend = ('FLAT', 0.0) if grain else ('BOX', 0.25)
        L(mp.outputs["Vector"], t.inputs["Vector"])
        return t

    def math_(op, a, b, clamp=False):
        x = nt.nodes.new("ShaderNodeMath")
        x.operation = op
        x.use_clamp = clamp
        for sock, v in ((x.inputs[0], a), (x.inputs[1], b)):
            if isinstance(v, (int, float)):
                sock.default_value = float(v)
            else:
                L(v, sock)
        return x.outputs[0]

    def remap(v, a, b, c, d, clamp=True):
        x = nt.nodes.new("ShaderNodeMapRange")
        x.clamp = clamp
        L(v, x.inputs["Value"])
        x.inputs["From Min"].default_value, x.inputs["From Max"].default_value = float(a), float(b)
        x.inputs["To Min"].default_value, x.inputs["To Max"].default_value = float(c), float(d)
        return x.outputs["Result"]

    maps = lib_maps(lib) if (lib and os.path.isdir(lib)) else ({"color": lib} if (lib and os.path.isfile(lib)) else {})
    detail_bw = None
    if maps.get("color"):
        ci = image(maps["color"], False)
        nt.nodes.active = ci
        mean_lum, mean_rgb, streaks_v = _image_stats(ci.image)
        if grain and streaks_v:
            mp.inputs["Rotation"].default_value = (0.0, 0.0, math.pi / 2)
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        L(ci.outputs["Color"], bw.inputs["Color"])
        detail_bw = bw.outputs["Val"]
        if preserve_color:
            base_c = ci.outputs["Color"]
            if color and tint_strength > 1e-4:
                # White-balance around the texture's mean RGB so internal colour variety survives,
                # then tint smoothly toward the target reference colour
                bal = vec_scale(base_c, (rgb[0] / mean_rgb[0], rgb[1] / mean_rgb[1], rgb[2] / mean_rgb[2]))
                if tint_strength < 0.999:
                    col = mix(base_c, bal, 'MIX', float(tint_strength))
                else:
                    col = bal
            else:
                col = base_c
            if abs(float(contrast) - 1.0) > 1e-3:
                gm = nt.nodes.new("ShaderNodeGamma")
                gm.inputs["Gamma"].default_value = float(contrast)
                L(col, gm.inputs["Color"])
                col = gm.outputs["Color"]
        else:
            pattern = math_('DIVIDE', detail_bw, mean_lum)
            col = mix(rgb, math_('POWER', pattern, float(contrast)))
    else:
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value = 4.0, 8.0
        nz.inputs["Roughness"].default_value = 0.65
        L(mp.outputs["Vector"], nz.inputs["Vector"])
        detail_bw = nz.outputs["Fac"]
        pattern = remap(nz.outputs["Fac"], 0.25, 0.75, 0.78, 1.22)
        col = mix(rgb, math_('POWER', pattern, float(contrast)))

    # Per-piece tone + warm/cool shift from piece_tone
    if tone and not (users and all(tone in me.color_attributes for me in users)):
        warns.append(f"no '{tone}' colour attribute on every mesh with this material: tone left out")
        tone = None
    if warns:
        m["bm_warn"] = "; ".join(warns)
    if tone:
        ca = nt.nodes.new("ShaderNodeVertexColor")
        ca.layer_name = tone
        col = mix(col, ca.outputs["Color"], 'MULTIPLY', 1.0)

    # Shared geometry & multi-scale 3D weathering noise nodes
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep_pos = nt.nodes.new("ShaderNodeSeparateXYZ")
    L(geo.outputs["Position"], sep_pos.inputs["Vector"])
    sep_nrm = nt.nodes.new("ShaderNodeSeparateXYZ")
    L(geo.outputs["Normal"], sep_nrm.inputs["Vector"])

    nz_macro = nt.nodes.new("ShaderNodeTexNoise")
    nz_macro.inputs["Scale"].default_value = 1.65
    nz_macro.inputs["Detail"].default_value = 6.0
    nz_macro.inputs["Roughness"].default_value = 0.65
    L(geo.outputs["Position"], nz_macro.inputs["Vector"])

    nz_micro = nt.nodes.new("ShaderNodeTexNoise")
    nz_micro.inputs["Scale"].default_value = 9.5
    nz_micro.inputs["Detail"].default_value = 8.0
    nz_micro.inputs["Roughness"].default_value = 0.70
    L(geo.outputs["Position"], nz_micro.inputs["Vector"])

    # Multi-scale organic weathering colour breakup (breaks uniform machine-clean look)
    if variation and variation > 1e-4:
        w_mix = mix(nz_macro.outputs["Fac"], nz_micro.outputs["Fac"], 'MIX', 0.35)
        w_bw = nt.nodes.new("ShaderNodeRGBToBW")
        L(w_mix, w_bw.inputs["Color"])
        var_mul = remap(w_bw.outputs["Val"], 0.25, 0.75, 1.0 - float(variation), 1.0 + float(variation))
        col = mix(col, var_mul, 'MULTIPLY', 1.0)

    # Per-pixel Cycles Ambient Occlusion crevice grime (catches inter-part joints too when ao_local=False)
    ao_sock = None
    crev_cfg = dict(crevice) if isinstance(crevice, dict) else None
    use_ao_amt = float(crev_cfg.get("amount", ao)) if crev_cfg else float(ao or 0.0)
    use_ao_dist = float(crev_cfg.get("dist", ao_dist)) if crev_cfg else float(ao_dist)
    if use_ao_amt > 1e-4 or moss:
        oc = nt.nodes.new("ShaderNodeAmbientOcclusion")
        oc.only_local = bool(crev_cfg.get("local", ao_local)) if crev_cfg else bool(ao_local)
        oc.samples = 16
        oc.inputs["Distance"].default_value = use_ao_dist
        ao_sock = oc.outputs["AO"]
        if crev_cfg and crev_cfg.get("color"):
            crev_mask = math_('MULTIPLY', remap(ao_sock, 0.12, 0.88, 1.0, 0.0), use_ao_amt, clamp=True)
            col = mix(col, (*hex_linear(crev_cfg["color"]), 1.0), 'MIX', crev_mask)
        elif use_ao_amt > 1e-4:
            col = mix(col, remap(ao_sock, 0.0, 1.0, 1.0 - use_ao_amt, 1.0), 'MULTIPLY', 1.0)

    # Sharp edge wear via Geometry Pointiness broken up by 3D Noise
    wear_mask = None
    if isinstance(edge_wear, dict) and edge_wear.get("amount", 0.0) > 1e-4:
        ew_lo = float(edge_wear.get("low", 0.506))
        ew_hi = float(edge_wear.get("high", 0.565))
        ew_raw = remap(geo.outputs["Pointiness"], ew_lo, ew_hi, 0.0, 1.0)
        ew_brk = remap(nz_micro.outputs["Fac"], 0.28, 0.72, 0.25, 1.0)
        wear_mask = math_('MULTIPLY', math_('MULTIPLY', ew_raw, ew_brk), float(edge_wear["amount"]), clamp=True)
        wear_rgb = (*hex_linear(edge_wear.get("color", "#d8c4a4")), 1.0)
        col = mix(col, wear_rgb, 'MIX', wear_mask)

    # World-Z dirt and weathering bands
    bands = list(bands or [])
    if dirt:
        bands.insert(0, {"color": dirt.get("color", "#4a4234"), "full": ground, "none": ground + dirt.get("height", 0.8),
                         "amount": dirt.get("amount", 0.6), "noise": True})
    broken = remap(nz_macro.outputs["Fac"], 0.30, 0.70, 0.25, 1.0)
    for b in bands:
        h = remap(sep_pos.outputs["Z"], float(b["full"]), float(b["none"]), 1.0, 0.0)
        fac = math_('MULTIPLY', math_('MULTIPLY', h, broken) if b.get("noise", True) else h,
                    float(b.get("amount", 0.6)), clamp=True)
        col = mix(col, (*hex_linear(b["color"]), 1.0), 'MIX', fac)

    # Directional moss / lichen layer (damp ground height + upward ledges + crevices x 3D Noise)
    moss_mask = None
    if isinstance(moss, dict) and moss.get("amount", 0.0) > 1e-4:
        m_h = float(moss.get("height", 0.9))
        m_low = remap(sep_pos.outputs["Z"], ground, ground + m_h, 1.0, 0.0) if m_h > 0 else 0.0
        m_up = math_('MULTIPLY', remap(sep_nrm.outputs["Z"], 0.35, 0.85, 0.0, 1.0), float(moss.get("up_weight", 0.35)))
        m_zone = math_('MAXIMUM', m_low, m_up, clamp=True) if isinstance(m_low, bpy.types.NodeSocket) else m_up
        if ao_sock is not None and moss.get("crevice_weight", 0.45) > 0:
            m_cr = math_('MULTIPLY', remap(ao_sock, 0.15, 0.85, 1.0, 0.0), float(moss.get("crevice_weight", 0.45)))
            m_zone = math_('ADD', m_zone, m_cr, clamp=True)
        m_noise = remap(nz_macro.outputs["Fac"], 0.32, 0.68, 0.0, 1.0)
        moss_mask = math_('MULTIPLY', math_('MULTIPLY', m_zone, m_noise), float(moss["amount"]), clamp=True)
        col = mix(col, (*hex_linear(moss.get("color", "#3b4c1d")), 1.0), 'MIX', moss_mask)

    L(col, bsdf.inputs["Base Color"])

    # Roughness breakup (kills flat plastic look: base map + macro noise + crevice matte + moss + wear)
    rmap = maps.get("arm") or maps.get("rough")
    if rmap:
        ri = image(rmap, True)
        r_src = ri.outputs["Color"]
        if maps.get("arm") == rmap:
            sc_ = nt.nodes.new("ShaderNodeSeparateColor")
            L(r_src, sc_.inputs["Color"])
            r_src = sc_.outputs[1]
        r_val = remap(r_src, 0.0, 1.0, rough[0], rough[1])
    elif detail_bw is not None:
        # Derive varied surface roughness from inverse albedo micro-detail (dark crevices rougher, raised ridges smoother)
        r_val = remap(detail_bw, 0.10, 0.85, rough[1], rough[0])
    else:
        r_val = float(0.5 * (rough[0] + rough[1]))

    if rough_variation and rough_variation > 1e-4:
        r_jit = remap(nz_macro.outputs["Fac"], 0.25, 0.75, -float(rough_variation), float(rough_variation))
        r_val = math_('ADD', r_val, r_jit, clamp=True)
    if ao_sock is not None:
        r_boost = float(crev_cfg.get("rough_boost", 0.08)) if crev_cfg else 0.06
        if r_boost > 1e-4:
            r_val = math_('ADD', r_val, math_('MULTIPLY', remap(ao_sock, 0.15, 0.85, 1.0, 0.0), r_boost), clamp=True)
    if wear_mask is not None and edge_wear.get("rough_delta", 0.0) != 0.0:
        r_val = math_('ADD', r_val, math_('MULTIPLY', wear_mask, float(edge_wear["rough_delta"])), clamp=True)
    if moss_mask is not None:
        m_rough = float(moss.get("rough", 0.95))
        r_mix = nt.nodes.new("ShaderNodeMix")
        r_mix.data_type = 'FLOAT'
        r_mix.clamp_factor = True
        L(moss_mask, r_mix.inputs[0])
        if isinstance(r_val, (int, float)):
            r_mix.inputs[2].default_value = float(r_val)
        else:
            L(r_val, r_mix.inputs[2])
        r_mix.inputs[3].default_value = m_rough
        r_val = r_mix.outputs[0]

    if isinstance(r_val, (int, float)):
        bsdf.inputs["Roughness"].default_value = max(0.04, min(1.0, float(r_val)))
    else:
        L(remap(r_val, 0.0, 1.0, 0.04, 1.0), bsdf.inputs["Roughness"])

    # Metallic (supports metal map when present)
    if maps.get("metal"):
        mi = image(maps["metal"], True)
        L(mi.outputs["Color"], bsdf.inputs["Metallic"])
    else:
        bsdf.inputs["Metallic"].default_value = float(metal)

    # Real surface relief: Normal Map + procedural / height Bump (crucial for non-plastic baked normals!)
    nrm_out = None
    if maps.get("normal") and normal_strength > 1e-4:
        ni = image(maps["normal"], True)
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.space = 'TANGENT'
        nm.inputs["Strength"].default_value = float(normal_strength)
        L(ni.outputs["Color"], nm.inputs["Color"])
        nrm_out = nm.outputs["Normal"]

    h_sock = None
    if maps.get("height"):
        hi = image(maps["height"], True)
        h_sock = hi.outputs["Color"]
    elif detail_bw is not None:
        # Combine texture micro-detail with fine 3D noise so AI-generated & photo albedos get crisp tactile bump
        h_mix = mix(detail_bw, nz_micro.outputs["Fac"], 'MIX', 0.25)
        h_bw = nt.nodes.new("ShaderNodeRGBToBW")
        L(h_mix, h_bw.inputs["Color"])
        h_sock = h_bw.outputs["Val"]

    eff_bump = float(bump_strength)
    if maps.get("normal") and not maps.get("height"):
        # When a full normal map already exists, keep procedural micro-bump subtle so details stay crisp
        eff_bump = min(eff_bump, 0.14)
    if h_sock is not None and eff_bump > 1e-4:
        bp = nt.nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = eff_bump
        bp.inputs["Distance"].default_value = float(bump_distance)
        L(h_sock, bp.inputs["Height"])
        if nrm_out is not None:
            L(nrm_out, bp.inputs["Normal"])
        nrm_out = bp.outputs["Normal"]

    if nrm_out is not None:
        L(nrm_out, bsdf.inputs["Normal"])
    return m


# PRESETS & CAMERA-AWARE SHARPNESS

def load_material_presets(path):
    """Load an owner-approved project material style preset library from `.json` or `.py`
    (a Python preset file defines `PRESETS = {role: {kwarg: value, ...}}`). Relative `lib` paths
    inside presets resolve against the preset file's folder."""
    base_dir = os.path.dirname(os.path.abspath(path))
    if path.lower().endswith(".json"):
        import json
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    else:
        ns = {"__file__": path, "PRESET_DIR": base_dir}
        exec(compile(open(path, encoding="utf-8").read(), path, "exec"), ns)
        raw = ns.get("PRESETS", {})
    out = {}
    for role, cfg in raw.items():
        item = dict(cfg)
        lib = item.get("lib")
        if isinstance(lib, str) and lib and not os.path.isabs(lib):
            item["lib"] = os.path.normpath(os.path.join(base_dir, lib))
        out[role] = item
    return out


def apply_preset(name, preset, **overrides):
    """Rebuild material `name` from an approved project preset dict via `role_material()`, merging
    any per-asset overrides (nested dict keys like `edge_wear`, `crevice`, `moss` merge cleanly)."""
    merged = {}
    for k, v in dict(preset).items():
        merged[k] = dict(v) if isinstance(v, dict) else v
    for k, v in overrides.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k].update(v)
        else:
            merged[k] = v
    return role_material(name, **merged)


def target_px_per_m(camera=None, override=None):
    """Resolve baked texel density (px/m) from the target game's CAMERA when `override` is None
    or 'auto'. Gives ~3x screen density clamped to 128..512 px/m for top-down/isometric/strategy
    cameras, and 500 px/m for first-person / close-up / unspecified cameras."""
    if override is not None and override != "auto":
        return float(override)
    cam = camera if isinstance(camera, dict) else {}
    if cam.get("close_up") or cam.get("fpv"):
        return 500.0
    cam_ppm = cam.get("px_per_m")
    if cam_ppm is None or float(cam_ppm) <= 0:
        return 500.0
    return float(max(128, min(512, int(round(float(cam_ppm) * 3.0)))))


def _configure_cycles_device(cs, device="auto"):
    """Select Cycles GPU when available and requested ('auto' or 'GPU'), falling back safely to CPU."""
    if str(device).upper() == "CPU":
        cs.cycles.device = 'CPU'
        return 'CPU'
    try:
        addon = bpy.context.preferences.addons.get("cycles")
        if addon is not None:
            cprefs = addon.preferences
            for backend in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
                try:
                    cprefs.compute_device_type = backend
                    cprefs.get_devices()
                    gpus = [d for d in cprefs.devices if d.type == backend]
                    if gpus:
                        for d in cprefs.devices:
                            d.use = (d.type == backend)
                        cs.cycles.device = 'GPU'
                        return f'GPU:{backend}'
                except Exception:
                    continue
    except Exception:
        pass
    cs.cycles.device = 'CPU'
    return 'CPU'


# Flipped to True in Antigravity packages by scripts/build-antigravity.mjs (or set BM_REQUIRE_REMOTE_BAKE=1).
LOCAL_FINAL_BAKE_BLOCKED = False


def is_colab_env():
    """Return True when running inside a remote Google Colab Linux runtime."""
    return (
        os.path.exists("/content")
        or bool(os.environ.get("COLAB_GPU"))
        or bool(os.environ.get("COLAB_RELEASE_TAG"))
    )


def check_local_bake_guard(draft=False, max_size=None):
    """Block full/final local Cycles baking when remote Colab baking is enforced.
    Allows: Google Colab runtimes, explicit owner opt-in (BM_ALLOW_LOCAL_BAKE=1), and
    lightweight local drafts (draft=True, <= 512 px / 4 samples)."""
    if is_colab_env() or os.environ.get("BM_ALLOW_LOCAL_BAKE") == "1":
        return
    if draft:
        if max_size is not None and int(max_size) > 512:
            raise RuntimeError(
                f"Local draft bake size {max_size} exceeds 512 px cap. Keep local drafts <= 512 px "
                "and offload final baking to Google Colab via colab_bake.py."
            )
        return
    require_remote = LOCAL_FINAL_BAKE_BLOCKED or os.environ.get("BM_REQUIRE_REMOTE_BAKE") == "1"
    if require_remote and os.name == "nt":
        raise RuntimeError(
            "Local final Cycles baking is blocked on this PC (only draft=True <=512px/4-sample checks "
            "may run locally). Run with BM_BAKE_MODE=prepare (or BAKE['mode']='prepare') to save a "
            "packed *_colab_ready.blend locally, offload baking to Google Colab using scripts/colab_bake.py "
            "and the colab-render skill, then run BM_BAKE_MODE=finalize locally. Set BM_ALLOW_LOCAL_BAKE=1 "
            "only if the owner explicitly requests a local bake."
        )


def prepare_colab_bake(sc, names, out_dir, name, bake_cfg=None, camera=None, light=None):
    """Pack all external textures and save `<name>_colab_ready.blend` plus `colab_bake_job.json`
    so the main session can offload final Cycles baking to Google Colab GPU with zero local baking."""
    import json as _json
    os.makedirs(out_dir, exist_ok=True)
    try:
        bpy.ops.file.pack_all()
    except Exception:
        pass
    blend_path = os.path.join(out_dir, f"{name}_colab_ready.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path, copy=True, check_existing=False)
    cfg = dict(bake_cfg or {})
    cfg["draft"] = False
    cfg["device"] = "GPU"
    cfg.pop("mode", None)
    job = {
        "scene": sc.name,
        "name": name,
        "names": list(names),
        "blend": os.path.basename(blend_path),
        "bake": cfg,
        "camera": dict(camera or {}),
        "light": dict(light) if isinstance(light, dict) else None,
    }
    job_path = os.path.join(out_dir, "colab_bake_job.json")
    with open(job_path, "w", encoding="utf-8") as f:
        _json.dump(job, f, indent=2)
    return {
        "mode": "prepare",
        "colab_ready_blend": blend_path,
        "job_json": job_path,
        "scene": sc.name,
        "names": list(names),
        "bake": cfg,
    }


def load_baked_for_finalize(sc, out_dir, name):
    """Load `<name>_baked` object from `<out_dir>/<name>_baked.blend` (produced by Colab GPU bake)
    into `<SCENE>_BAKE` collection and repair relative image paths in `<out_dir>`."""
    blend_path = os.path.join(out_dir, f"{name}_baked.blend")
    if not os.path.exists(blend_path):
        raise FileNotFoundError(
            f"Missing baked blend for finalize mode: {blend_path}. Download <SCENE>_baked.blend and "
            "baked PNG maps from Google Colab into out_dir first."
        )
    col = coll(sc, "BAKE")
    clear(col)
    obj_name = f"{name}_baked"
    with bpy.data.libraries.load(blend_path, link=False) as (src, dst):
        if obj_name not in src.objects:
            raise ValueError(f"{blend_path} has no object {obj_name!r}")
        dst.objects = [obj_name]
    obj = dst.objects[0]
    col.objects.link(obj)
    for m in obj.data.materials:
        if m is None or not m.use_nodes:
            continue
        for node in m.node_tree.nodes:
            if node.bl_idname == "ShaderNodeTexImage" and node.image is not None:
                img = node.image
                cand = os.path.join(out_dir, os.path.basename(bpy.path.abspath(img.filepath)))
                if os.path.exists(cand):
                    img.filepath = cand
                    img.reload()
    return obj


# BAKE

def _uv_stats(me, layer, face_indices=None):
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    uv = bm.loops.layers.uv[layer]
    world, area = 0.0, 0.0
    faces = [bm.faces[i] for i in face_indices] if face_indices is not None else bm.faces
    for f in faces:
        world += f.calc_area()
        p = [l[uv].uv for l in f.loops]
        area += abs(sum(p[i].x * p[(i + 1) % len(p)].y - p[(i + 1) % len(p)].x * p[i].y for i in range(len(p)))) / 2
    bm.free()
    return area, world


def _bake_pass(sc, obj, img, socket, samples, high_poly=None, cage_extrusion=0.08, max_ray_distance=0.16):
    """Bake what feeds the Principled `socket` of every material of `obj` (or `high_poly` when
    baking Selected to Active) into `img`, through a temporary Emission shader; restored afterwards."""
    undo = []
    hp_objs = list(high_poly or ())
    hp_hide = {o: o.hide_render for o in hp_objs}
    vl = bpy.context.view_layer
    try:
        src_mats = {m for o in (hp_objs or [obj]) for m in o.data.materials if m is not None and m.use_nodes}
        for m in src_mats:
            nt = m.node_tree
            bsdf = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
            out = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial" and n.is_active_output), None)
            if bsdf is None or out is None:
                continue
            em = nt.nodes.new("ShaderNodeEmission")
            src = bsdf.inputs[socket]
            if src.links:
                nt.links.new(src.links[0].from_socket, em.inputs["Color"])
            else:
                v = src.default_value
                em.inputs["Color"].default_value = (v, v, v, 1.0) if isinstance(v, float) else tuple(v)
            old = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].links else None
            nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
            undo.append(("em", nt, em, out, old))
        for m in {m for m in obj.data.materials if m is not None and m.use_nodes}:
            nt = m.node_tree
            was_active = nt.nodes.active
            ti = nt.nodes.new("ShaderNodeTexImage")
            ti.image = img
            nt.nodes.active = ti
            undo.append(("ti", nt, ti, was_active))
        if hp_objs:
            for o in hp_objs:
                o.hide_render = False
                o.select_set(True)
            obj.select_set(True)
            vl.objects.active = obj
        sc.cycles.samples = samples
        bpy.ops.object.bake(
            type='EMIT', use_clear=True, margin=max(2, img.size[0] // 64),
            margin_type='ADJACENT_FACES', target='IMAGE_TEXTURES',
            use_selected_to_active=bool(hp_objs),
            cage_extrusion=float(cage_extrusion) if hp_objs else 0.0,
            max_ray_distance=float(max_ray_distance) if hp_objs else 0.0,
        )
    finally:
        for o, was_hidden in hp_hide.items():
            o.hide_render = was_hidden
            o.select_set(False)
        for rec in reversed(undo):
            if rec[0] == "ti":
                _, nt, ti, was_active = rec
                nt.nodes.remove(ti)
                if was_active is not None:
                    nt.nodes.active = was_active
            else:
                _, nt, em, out, old = rec
                nt.nodes.remove(em)
                if old is not None:
                    nt.links.new(old, out.inputs["Surface"])


def _bake_native_pass(sc, obj, img, bake_type, samples, high_poly=None, cage_extrusion=0.08, max_ray_distance=0.16):
    """Bake native Cycles NORMAL (tangent OpenGL) or AO pass directly from Principled materials
    (supporting optional `high_poly` Selected-to-Active baking)."""
    undo = []
    hp_objs = list(high_poly or ())
    hp_hide = {o: o.hide_render for o in hp_objs}
    vl = bpy.context.view_layer
    try:
        for m in {m for m in obj.data.materials if m is not None and m.use_nodes}:
            nt = m.node_tree
            was_active = nt.nodes.active
            ti = nt.nodes.new("ShaderNodeTexImage")
            ti.image = img
            nt.nodes.active = ti
            undo.append((nt, ti, was_active))
        if hp_objs:
            for o in hp_objs:
                o.hide_render = False
                o.select_set(True)
            obj.select_set(True)
            vl.objects.active = obj
        sc.cycles.samples = samples
        if bake_type == 'NORMAL':
            sc.render.bake.normal_space = 'TANGENT'
            sc.render.bake.normal_r = 'POS_X'
            sc.render.bake.normal_g = 'POS_Y'
            sc.render.bake.normal_b = 'POS_Z'
        bpy.ops.object.bake(
            type=bake_type, use_clear=True, margin=max(2, img.size[0] // 64),
            margin_type='ADJACENT_FACES', target='IMAGE_TEXTURES',
            use_selected_to_active=bool(hp_objs),
            cage_extrusion=float(cage_extrusion) if hp_objs else 0.0,
            max_ray_distance=float(max_ray_distance) if hp_objs else 0.0,
        )
    finally:
        for o, was_hidden in hp_hide.items():
            o.hide_render = was_hidden
            o.select_set(False)
        for nt, ti, was_active in undo:
            nt.nodes.remove(ti)
            if was_active is not None:
                nt.nodes.active = was_active


def _partition_groups(obj, groups, size, min_px_per_m, max_sets):
    """Resolve material slots of `obj` into 1..max_sets bake groups `[(group_name, set_of_slot_indices)]`."""
    me = obj.data
    n_slots = len(me.materials)
    slot_names = [m.name if m else f"slot_{i}" for i, m in enumerate(me.materials)]
    slot_area = [0.0] * n_slots
    for p in me.polygons:
        if p.material_index < n_slots:
            slot_area[p.material_index] += p.area
    used_slots = [i for i in range(n_slots) if slot_area[i] > 0.0]
    if not used_slots:
        return [("all", set(range(n_slots)))]

    if isinstance(groups, dict) and groups:
        out = []
        claimed = set()
        for g_name, patterns in groups.items():
            pats = [str(p).lower() for p in patterns]
            idxs = {i for i in used_slots if i not in claimed and any(
                slot_names[i].lower() == p or slot_names[i].lower().endswith("_" + p) or p in slot_names[i].lower()
                for p in pats
            )}
            if idxs:
                out.append((g_name, idxs))
                claimed.update(idxs)
        leftover = set(used_slots) - claimed
        if leftover:
            out.append(("other", leftover))
        return out

    if groups == "auto" and min_px_per_m and min_px_per_m > 0 and max_sets > 1 and len(used_slots) > 1:
        total_area = sum(slot_area[i] for i in used_slots)
        est_ppm = size * math.sqrt(0.55 / max(1e-6, total_area))
        if est_ppm < min_px_per_m:
            k = min(max_sets, len(used_slots), max(2, int(math.ceil((min_px_per_m / est_ppm) ** 2))))
            # Greedy LPT bin packing by surface area so every bake set achieves balanced high px/m
            bins = [[] for _ in range(k)]
            bin_areas = [0.0] * k
            for i in sorted(used_slots, key=lambda idx: slot_area[idx], reverse=True):
                b = min(range(k), key=lambda bi: bin_areas[bi])
                bins[b].append(i)
                bin_areas[b] += slot_area[i]
            return [(f"set{bi + 1}", set(b)) for bi, b in enumerate(bins) if b]

    return [("all", set(used_slots))]


def _make_subset_mesh(src_obj, keep_slot_set, name):
    """Clone `src_obj` keeping only polygons whose material_index is in `keep_slot_set`."""
    me = src_obj.data.copy()
    me.name = name + "_mesh"
    bm = bmesh.new()
    bm.from_mesh(me)
    drop = [f for f in bm.faces if f.material_index not in keep_slot_set]
    if drop:
        bmesh.ops.delete(bm, geom=drop, context='FACES')
    bm.to_mesh(me)
    bm.free()
    # Keep only actually referenced material slots so Cycles never complains about unused slots
    used = sorted({p.material_index for p in me.polygons})
    if used and len(used) < len(me.materials):
        old_mats = list(me.materials)
        remap = {old_i: new_i for new_i, old_i in enumerate(used)}
        new_idxs = [remap[p.material_index] for p in me.polygons]
        me.materials.clear()
        for old_i in used:
            me.materials.append(old_mats[old_i])
        me.polygons.foreach_set("material_index", np.array(new_idxs, np.int32))
    me.update()
    o = bpy.data.objects.new(name, me)
    o.matrix_world = src_obj.matrix_world.copy()
    return o


def bake_asset(sc, names, out_dir, name, size="auto", samples=16, metal=None, normal=True,
               ao=True, ao_samples=16, ao_dist=0.85, ao_floor_z=0.0,
               groups="auto", min_px_per_m="auto", max_sets=4, backface_culling=True,
               draft=False, device="auto", high_poly=None, cage_extrusion=0.08, max_ray_distance=0.16):
    """Bake the asset into the copy that ships: one mesh (modifiers applied, world space), one UV
    map ("bake") per bake set packed to fill [0, 1], and 1..max_sets baked PBR materials each
    carrying Color + Tangent Normal + ORM (R baked Cycles AO, G varied Roughness, B Metallic)
    wired the way the glTF 2.0 exporter understands.

    When `high_poly` (object name, collection name, or list of names) is provided, bakes physical
    3D relief and shader outputs from `high_poly` onto the game-ready target mesh via Selected to
    Active (`cage_extrusion`, `max_ray_distance`)."""
    if not bpy.app.background:
        raise RuntimeError("bake_asset runs in a Blender without a window (run_parts.py), never in the live one")
    check_local_bake_guard(draft=draft, max_size=None if size == "auto" else size)
    os.makedirs(out_dir, exist_ok=True)
    col = coll(sc, "BAKE")
    clear(col)
    obj = export_copy(objs_of(names), f"{name}_baked", col)
    hp_objs = objs_of(high_poly) if high_poly else None
    me = obj.data
    uv = me.uv_layers.get("bake") or me.uv_layers.new(name="bake")
    me.uv_layers.active = uv

    resolved_ppm = target_px_per_m(globals().get("CAMERA"), min_px_per_m)
    eff_samples = min(int(samples), 4) if draft else int(samples)
    eff_ao_samples = min(int(ao_samples), 4) if draft else int(ao_samples)
    cap_size = 2048 if size == "auto" else int(size)
    if draft:
        cap_size = min(cap_size, 512)
    group_list = _partition_groups(obj, groups, cap_size, resolved_ppm, max_sets)
    multi = len(group_list) > 1

    cs, vl = bpy.context.scene, bpy.context.view_layer
    r = cs.render
    keep = dict(engine=r.engine, device=cs.cycles.device, samples=cs.cycles.samples, world=cs.world)

    baked_mats = []
    poly_group = np.zeros(len(me.polygons), np.int32)
    set_reports = {}
    all_paths = {}
    total_area_uv, total_world = 0.0, 0.0
    used_device = 'CPU'

    # Prepare temporary ground plane + white AO world for real Cycles AO pass
    # Hide all existing scene objects from Cycles render during bake so source parts & `obj`
    # never sit coincident on top of `target` and self-occlude Cycles AO rays!
    prev_hide_render = {o: o.hide_render for o in cs.objects}
    for o in cs.objects:
        o.hide_render = True
    g_plane = None
    w_ao = None
    try:
        r.engine = 'CYCLES'
        used_device = _configure_cycles_device(cs, device)
        if ao:
            w_ao = bpy.data.worlds.new(f"{name}_bake_ao_world")
            w_ao.use_nodes = True
            bg = next((n for n in w_ao.node_tree.nodes if n.bl_idname == "ShaderNodeBackground"), None)
            if bg is not None:
                bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
                bg.inputs["Strength"].default_value = 1.0
            w_ao.light_settings.distance = float(ao_dist)
            if ao_floor_z is not None:
                pm = bpy.data.meshes.new("_bm_ao_floor")
                bm_f = bmesh.new()
                bmesh.ops.create_grid(bm_f, x_segments=1, y_segments=1, size=60.0)
                for v in bm_f.verts:
                    v.co.z = float(ao_floor_z) - 0.004
                bm_f.to_mesh(pm)
                bm_f.free()
                g_plane = bpy.data.objects.new("_bm_ao_floor", pm)
                cs.collection.objects.link(g_plane)

        for g_idx, (g_name, slot_set) in enumerate(group_list):
            face_idxs = [p.index for p in me.polygons if p.material_index in slot_set]
            for fi in face_idxs:
                poly_group[fi] = g_idx
            other_slots = set(range(len(me.materials))) - slot_set

            # Build temporary target (only this group's polygons) and occluder (rest of asset)
            target = _make_subset_mesh(obj, slot_set, f"_bake_tgt_{g_name}")
            cs.collection.objects.link(target)
            occ_obj = None
            if other_slots:
                occ_obj = _make_subset_mesh(obj, other_slots, f"_bake_occ_{g_name}")
                if len(occ_obj.data.polygons) > 0:
                    cs.collection.objects.link(occ_obj)
                else:
                    bpy.data.meshes.remove(occ_obj.data)
                    bpy.data.objects.remove(occ_obj, do_unlink=True)
                    occ_obj = None

            try:
                for x in vl.objects:
                    x.select_set(False)
                target.select_set(True)
                vl.objects.active = target
                t_me = target.data
                t_uv = t_me.uv_layers.get("bake") or t_me.uv_layers.new(name="bake")
                t_me.uv_layers.active = t_uv

                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.0, area_weight=0.0,
                                         correct_aspect=True, scale_to_bounds=False)
                bpy.ops.uv.average_islands_scale()
                bpy.ops.uv.pack_islands(rotate=True, margin_method='FRACTION', margin=0.003, shape_method='CONCAVE')
                bpy.ops.object.mode_set(mode='OBJECT')

                # Copy packed "bake" UVs from `target` back onto the matching polygons of `obj`
                dst_uv = me.uv_layers["bake"].data
                src_uv_data = t_me.uv_layers["bake"].data
                for dst_pi, src_poly in zip(face_idxs, t_me.polygons):
                    dst_poly = me.polygons[dst_pi]
                    for dl, sl in zip(dst_poly.loop_indices, src_poly.loop_indices):
                        dst_uv[dl].uv = tuple(src_uv_data[sl].uv)

                if metal is None:
                    def _metallic(mat_):
                        b = next((n for n in mat_.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None) if mat_ and mat_.use_nodes else None
                        return b is not None and (bool(b.inputs["Metallic"].links) or b.inputs["Metallic"].default_value > 0)
                    use_metal = any(_metallic(m) for m in t_me.materials)
                else:
                    use_metal = bool(metal)

                g_area, g_world = _uv_stats(t_me, "bake")
                if draft:
                    g_size = min(cap_size, 512)
                elif size == "auto":
                    g_size = 2048
                    if g_world > 0 and g_area > 0:
                        need = resolved_ppm / math.sqrt(g_area / g_world)
                        for cand in (512, 1024, 2048):
                            if cand >= need:
                                g_size = cand
                                break
                else:
                    g_size = int(size)

                def _run_bake(fn, *fargs):
                    nonlocal used_device
                    try:
                        fn(*fargs)
                    except RuntimeError:
                        if cs.cycles.device == 'GPU':
                            cs.cycles.device = 'CPU'
                            used_device = 'CPU(fallback)'
                            fn(*fargs)
                        else:
                            raise

                prefix = f"{name}_{g_name}" if multi else name
                imgs = {}
                passes = [("color", "Base Color", False), ("rough", "Roughness", True)] + ([("metal", "Metallic", True)] if use_metal else [])
                for key, socket, is_data in passes:
                    img = bpy.data.images.new(f"{prefix}_{key}", g_size, g_size, alpha=False)
                    img.colorspace_settings.is_data = is_data
                    _run_bake(_bake_pass, cs, target, img, socket, eff_samples if key == "color" else max(4, eff_samples // 2),
                              hp_objs, cage_extrusion, max_ray_distance)
                    imgs[key] = img

                if normal:
                    n_img = bpy.data.images.new(f"{prefix}_normal", g_size, g_size, alpha=False)
                    n_img.colorspace_settings.is_data = True
                    _run_bake(_bake_native_pass, cs, target, n_img, 'NORMAL', max(4, eff_samples // 2),
                              hp_objs, cage_extrusion, max_ray_distance)
                    imgs["normal"] = n_img

                if ao and w_ao is not None:
                    prev_w = cs.world
                    cs.world = w_ao
                    a_img = bpy.data.images.new(f"{prefix}_ao", g_size, g_size, alpha=False)
                    a_img.colorspace_settings.is_data = True
                    _run_bake(_bake_native_pass, cs, target, a_img, 'AO', eff_ao_samples,
                              hp_objs, cage_extrusion, max_ray_distance)
                    cs.world = prev_w
                    imgs["ao"] = a_img

                g_paths = {
                    "color": os.path.join(out_dir, f"{prefix}_color.png"),
                    "orm": os.path.join(out_dir, f"{prefix}_orm.png"),
                }
                c_img = imgs["color"]
                c_img.filepath_raw, c_img.file_format = g_paths["color"], 'PNG'
                c_img.save()

                n_out_img = None
                if "normal" in imgs:
                    g_paths["normal"] = os.path.join(out_dir, f"{prefix}_normal.png")
                    n_out_img = imgs["normal"]
                    n_out_img.filepath_raw, n_out_img.file_format = g_paths["normal"], 'PNG'
                    n_out_img.save()

                px = np.empty(g_size * g_size * 4, np.float32)
                imgs["rough"].pixels.foreach_get(px)
                orm = px.reshape(-1, 4).copy()
                orm[:, 1] = np.clip(orm[:, 0], 0.04, 1.0)
                if "ao" in imgs:
                    ap = np.empty(g_size * g_size * 4, np.float32)
                    imgs["ao"].pixels.foreach_get(ap)
                    raw_ao = np.clip(ap.reshape(-1, 4)[:, 0], 0.0, 1.0)
                    # Preserve deep crevice depth without clipping completely to black
                    orm[:, 0] = np.clip(0.15 + 0.85 * raw_ao, 0.0, 1.0)
                else:
                    orm[:, 0] = 1.0
                if use_metal:
                    mp_ = np.empty(g_size * g_size * 4, np.float32)
                    imgs["metal"].pixels.foreach_get(mp_)
                    orm[:, 2] = np.clip(mp_.reshape(-1, 4)[:, 0], 0.0, 1.0)
                else:
                    orm[:, 2] = 0.0
                orm[:, 3] = 1.0
                o_img = bpy.data.images.new(f"{prefix}_orm_packed", g_size, g_size, alpha=False)
                o_img.colorspace_settings.is_data = True
                o_img.pixels.foreach_set(orm.ravel())
                o_img.filepath_raw, o_img.file_format = g_paths["orm"], 'PNG'
                o_img.save()

                for k in [k for k in imgs if k not in ("color", "normal")]:
                    bpy.data.images.remove(imgs[k])

                # Build clean glTF-ready baked material for this group
                bm_ = bpy.data.materials.new(f"{prefix}_baked")
                bm_.use_nodes = True
                bm_.use_backface_culling = bool(backface_culling)
                nt = bm_.node_tree
                bsdf = node_of(bm_, "ShaderNodeBsdfPrincipled")
                tc_n = nt.nodes.new("ShaderNodeTexImage")
                tc_n.image = c_img
                nt.links.new(tc_n.outputs["Color"], bsdf.inputs["Base Color"])
                nt.nodes.active = tc_n

                to_n = nt.nodes.new("ShaderNodeTexImage")
                to_n.image = o_img
                sep = nt.nodes.new("ShaderNodeSeparateColor")
                nt.links.new(to_n.outputs["Color"], sep.inputs["Color"])
                nt.links.new(sep.outputs[1], bsdf.inputs["Roughness"])
                nt.links.new(sep.outputs[2], bsdf.inputs["Metallic"])
                g_occ = nt.nodes.new("ShaderNodeGroup")
                g_occ.node_tree = _gltf_output()
                nt.links.new(sep.outputs[0], g_occ.inputs["Occlusion"])

                if n_out_img is not None:
                    tn_n = nt.nodes.new("ShaderNodeTexImage")
                    tn_n.image = n_out_img
                    nm_n = nt.nodes.new("ShaderNodeNormalMap")
                    nm_n.space = 'TANGENT'
                    nm_n.inputs["Strength"].default_value = 1.0
                    nt.links.new(tn_n.outputs["Color"], nm_n.inputs["Color"])
                    nt.links.new(nm_n.outputs["Normal"], bsdf.inputs["Normal"])

                baked_mats.append(bm_)
                total_area_uv += g_area
                total_world += g_world
                g_ppm = round(g_size * math.sqrt(g_area / g_world), 1) if g_world else 0.0
                set_reports[g_name] = {
                    "size": g_size, "uv_fill": round(g_area, 3), "px_per_m": g_ppm,
                    "world_m2": round(g_world, 2), "paths": g_paths,
                }
                if not multi:
                    all_paths.update(g_paths)
                else:
                    all_paths[g_name] = g_paths
            finally:
                if target.mode != 'OBJECT':
                    bpy.ops.object.mode_set(mode='OBJECT')
                t_mesh = target.data
                bpy.data.objects.remove(target, do_unlink=True)
                bpy.data.meshes.remove(t_mesh)
                if occ_obj is not None:
                    o_mesh = occ_obj.data
                    bpy.data.objects.remove(occ_obj, do_unlink=True)
                    bpy.data.meshes.remove(o_mesh)
    finally:
        r.engine, cs.cycles.device, cs.cycles.samples, cs.world = keep["engine"], keep["device"], keep["samples"], keep["world"]
        for o, was_hidden in prev_hide_render.items():
            try:
                o.hide_render = was_hidden
            except ReferenceError:
                pass
        if g_plane is not None:
            pm_ = g_plane.data
            bpy.data.objects.remove(g_plane, do_unlink=True)
            bpy.data.meshes.remove(pm_)
        if w_ao is not None:
            bpy.data.worlds.remove(w_ao)

    me.materials.clear()
    for bm_ in baked_mats:
        me.materials.append(bm_)
    me.polygons.foreach_set("material_index", poly_group)
    for a in list(me.color_attributes):
        me.color_attributes.remove(a)
    for u in [u for u in me.uv_layers if u.name != "bake"]:
        me.uv_layers.remove(u)
    me.uv_layers["bake"].active = True
    me.uv_layers["bake"].active_render = True
    me.update()

    all_paths["blend"] = os.path.join(out_dir, f"{name}_baked.blend")
    bpy.ops.wm.save_as_mainfile(filepath=all_paths["blend"], copy=True, check_existing=False)
    me.calc_loop_triangles()
    min_ppm = min((sr["px_per_m"] for sr in set_reports.values()), default=0.0)
    avg_fill = round(total_area_uv / max(1, len(set_reports)), 3)
    # Approximate uncompressed RGBA+mipmap VRAM (bytes = size^2 * 4 * 1.333 per image)
    n_maps_per_set = 2 + (1 if normal else 0)
    vram_mb = round(
        sum(n_maps_per_set * sr["size"] * sr["size"] * 4 * 1.333 for sr in set_reports.values())
        / (1024 * 1024),
        1,
    )
    return {
        "object": obj.name,
        "paths": all_paths,
        "size": max((sr["size"] for sr in set_reports.values()), default=cap_size),
        "sets": set_reports,
        "set_count": len(set_reports),
        "uv_fill": avg_fill,
        "px_per_m": min_ppm,
        "target_px_per_m": resolved_ppm,
        "vram_mb": vram_mb,
        "tris": len(me.loop_triangles),
        "draft": bool(draft),
        "device": used_device,
    }


def show_baked(sc, blend, name, hide_parts=True):
    """Append the baked copy from the materials pass's .blend into the asset's scene
    (collection <SCENE>_BAKED) so the owner sees what the game gets. hide_parts hides the part
    and blockout collections meanwhile; show_parts puts them back."""
    col = coll(sc, "BAKED")
    clear(col)
    with bpy.data.libraries.load(blend, link=False) as (src, dst):
        if name not in src.objects:
            raise ValueError(f"{blend} has no object {name!r}")
        dst.objects = [name]
    col.objects.link(dst.objects[0])
    if hide_parts:
        for c in sc.collection.children:
            if c.name[len(sc.name) + 1:].startswith(("part_", "blk_", "MODEL")):
                c.hide_viewport = c.hide_render = True
    return dst.objects[0].name


def show_parts(sc):
    """Back from show_baked: parts visible (a built part hides its blockout), the baked copy
    hidden."""
    for c in sc.collection.children:
        tag = c.name[len(sc.name) + 1:]
        if tag.startswith("part_") or tag == "MODEL":
            c.hide_viewport = c.hide_render = False
        elif tag.startswith("blk_"):
            built = _existing(sc, "part_" + tag[4:])
            c.hide_viewport = c.hide_render = bool(built and built.objects)
        elif tag == "BAKED":
            c.hide_viewport = c.hide_render = True


# CHECKS

_ID_COLOURS = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, 0, 1), (0, 1, 1), (1, 0.5, 0),
               (0.5, 0, 1), (0, 0.5, 0), (0.5, 0.5, 1), (1, 0.5, 0.5), (0.5, 1, 0.5)]


def _role_masks(sc, names, cam, size, path):
    """One flat render with every material in its own colour: role (material name) -> mask,
    with the parts in front hiding the parts behind, as in the reference."""
    mats = []
    for o in objs_of(names):
        for m in o.data.materials:
            if m is not None and m not in mats:
                mats.append(m)
    left_out = [m.name for m in mats[len(_ID_COLOURS):]]
    mats = mats[:len(_ID_COLOURS)]
    keep = {m.name: tuple(m.diffuse_color) for m in mats}
    try:
        for m, c in zip(mats, _ID_COLOURS):
            m.diffuse_color = (*c, 1.0)
        img = load_rgba(render_objs(sc, objs_of(names), cam, size, path, "id"))
    finally:
        for m in mats:
            m.diffuse_color = keep[m.name]
    out = {}
    for m, c in zip(mats, _ID_COLOURS):
        out[m.name] = (np.abs(img[..., :3] - _linear_to_srgb(c)).max(-1) < 0.1) & (img[..., 3] > 0.5)
    return out, left_out


def _game_blocks(L, mask, kh, kw):
    """Mean L* of kh x kw blocks (one game pixel) where the mask covers at least half the block."""
    h, w = (L.shape[0] // kh) * kh, (L.shape[1] // kw) * kw
    Lm = (L * mask)[:h, :w].reshape(h // kh, kh, w // kw, kw).sum((1, 3))
    cnt = mask[:h, :w].reshape(h // kh, kh, w // kw, kw).sum((1, 3))
    ok = cnt >= kh * kw / 2
    return Lm[ok] / cnt[ok]


def material_gates(sc, names, baked, out_dir, game_px_per_m=6.75, game_elev=55, max_ab=6.0, max_rel_l=8.0,
                   spread=(0.6, 1.5), min_px=300):
    """The baked asset against the reference, per reference view and per role (material of the
    source objects `names`), on pixels where both show that role."""
    os.makedirs(out_dir, exist_ok=True)
    out = {"views": {}, "fail": [], "warn": []}
    for e in [o for o in sc.objects if o.get("bm_view") and not o.get("bm_detail_only")]:
        view = e["bm_view"]
        cam, (w, h) = frame_camera(sc, e, 1024)
        masks, left_out = _role_masks(sc, names, cam, (w, h), os.path.join(out_dir, f"roles_{view}.png"))
        if left_out:
            out["warn"].append(f"{view}: more than {len(_ID_COLOURS)} materials, not checked: {', '.join(left_out)}")
        for role, mk in masks.items():
            if not mk.any():
                out["warn"].append(f"{view} {role}: does not show in this view")
        alb = load_rgba(render_objs(sc, objs_of([baked]), cam, (w, h), os.path.join(out_dir, f"albedo_{view}.png"), "albedo"))
        lit = load_rgba(render_objs(sc, objs_of([baked]), cam, (w, h), os.path.join(out_dir, f"lit_{view}.png"), "material"))
        ref = resize_nearest(load_rgba(e["bm_image"]), w, h)
        refmask = resize_nearest(load_rgba(e["bm_mask"])[..., 0] < 0.5, w, h)
        k = max(1, int(round((w / e["bm_w"]) / game_px_per_m)))
        kv = max(1, int(round(k / math.cos(math.radians(game_elev)))))
        lab_ref, lab_alb, lab_lit = to_lab(ref[..., :3]), to_lab(alb[..., :3]), to_lab(lit[..., :3])
        whole = refmask & (alb[..., 3] > 0.5)
        if whole.sum() < min_px:
            out["warn"].append(f"{view}: model and reference barely overlap")
            continue
        base_ref, base_lit = lab_ref[..., 0][whole].mean(), lab_lit[..., 0][whole].mean()
        roles = {}
        for role, mk in masks.items():
            mk = mk & whole
            if mk.sum() < min_px:
                continue
            r_ab, a_ab = lab_ref[mk][:, 1:].mean(0), lab_alb[mk][:, 1:].mean(0)
            rel = (lab_lit[..., 0][mk].mean() - base_lit) - (lab_ref[..., 0][mk].mean() - base_ref)
            sr = _game_blocks(lab_ref[..., 0], mk, kv, k)
            sm = _game_blocks(lab_lit[..., 0], mk, kv, k)
            ratio = float(sm.std() / sr.std()) if len(sr) > 3 and sr.std() > 0.5 else None
            row = {"px": int(mk.sum()), "ref_hex": _hex(ref[..., :3][mk].mean(0)),
                   "model_hex": _hex(alb[..., :3][mk].mean(0)),
                   "d_ab": round(float(np.hypot(*(a_ab - r_ab))), 2), "rel_l": round(float(rel), 2),
                   "ref_ab": [round(float(x), 1) for x in r_ab], "model_ab": [round(float(x), 1) for x in a_ab],
                   "spread_ratio": round(ratio, 2) if ratio is not None else None,
                   "ref_spread_l": round(float(sr.std()), 2) if len(sr) else None,
                   "model_spread_l": round(float(sm.std()), 2) if len(sm) else None}
            roles[role] = row
            if row["d_ab"] > max_ab:
                out["fail"].append(f"{view} {role}: hue/saturation off by {row['d_ab']} (a*b* {row['model_ab']} against {row['ref_ab']})")
            if abs(row["rel_l"]) > max_rel_l:
                out["fail"].append(f"{view} {role}: {'lighter' if rel > 0 else 'darker'} than on the reference by {abs(row['rel_l']):.1f} L* against the rest")
            if ratio is not None and not (spread[0] <= ratio <= spread[1]):
                out["warn"].append(f"{view} {role}: variation at game size {ratio:.2f} of the reference's")
        grey = np.array([0.43, 0.43, 0.43], np.float32)

        def flat(img):
            return img[..., :3] * img[..., 3:] + grey * (1 - img[..., 3:])
        gut = np.full((h, 8, 3), 0.15, np.float32)
        sheet_ = np.concatenate([ref[..., :3], gut, flat(lit), gut, flat(alb)], 1)
        out["views"][view] = {"roles": roles, "game_px_block": [kv, k],
                              "compare": save_rgba(sheet_.astype(np.float32), os.path.join(out_dir, f"matcompare_{view}.png"))}
    if not any(v["roles"] for v in out["views"].values()):
        out["fail"].append("no role was measured in any view: check the reference views and that the model renders")
    out["passed"] = not out["fail"]
    return out


def baked_map_gates(bake_res, min_normal_p90=0.025, min_normal_std=0.012, min_rough_std=0.010):
    """Verify that baked Normal and ORM maps carry real tactile relief and roughness breakup
    rather than flat/plastic output. Runs automatically on every final materials pass."""
    fail, warn, sets_out = [], [], {}
    sets = (bake_res or {}).get("sets") or {}
    if not sets and isinstance((bake_res or {}).get("paths"), dict):
        sets = {"all": {"paths": bake_res["paths"]}}
    for g_name, sr in sets.items():
        paths = sr.get("paths") or {}
        row = {}
        n_path = paths.get("normal")
        if n_path and os.path.exists(n_path):
            n_img = load_rgba(n_path)
            valid = n_img[..., 2] > 0.5
            if valid.any():
                xy = np.hypot(n_img[..., 0][valid] - 0.5, n_img[..., 1][valid] - 0.5)
                xy_p90, xy_std = float(np.percentile(xy, 90)), float(xy.std())
                row["normal_xy_p90"] = round(xy_p90, 4)
                row["normal_xy_std"] = round(xy_std, 4)
                if xy_p90 < min_normal_p90 and xy_std < min_normal_std:
                    fail.append(
                        f"{g_name}: flat normal map (xy_p90={xy_p90:.4f}, xy_std={xy_std:.4f}) — "
                        "surface lacks real 3D relief"
                    )
        o_path = paths.get("orm")
        if o_path and os.path.exists(o_path):
            o_img = load_rgba(o_path)
            valid = (o_img[..., 3] > 0.5) & (o_img[..., 0] > 0.001)
            if valid.any():
                r_ch, g_ch = o_img[..., 0][valid], o_img[..., 1][valid]
                rough_std = float(g_ch.std())
                ao_span = float(np.percentile(r_ch, 95) - np.percentile(r_ch, 5))
                row["rough_std"] = round(rough_std, 4)
                row["ao_span"] = round(ao_span, 4)
                if rough_std < min_rough_std:
                    fail.append(
                        f"{g_name}: uniform flat roughness (std={rough_std:.4f}) — "
                        "surface will read as plastic"
                    )
                if ao_span < 0.04:
                    warn.append(f"{g_name}: weak AO contrast (span={ao_span:.3f}) — check crevice depth")
        sets_out[g_name] = row
    return {"passed": not fail, "fail": fail, "warn": warn, "sets": sets_out}
