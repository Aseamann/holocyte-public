"""Headless Blender still of a Holocyte scene (Cycles point clouds; Blender 4.2+ / 5.x).

Every coarse sphere becomes one point of a Cycles point cloud, which renders as a true sphere,
so millions of spheres stay cheap. Lipid head groups are generated procedurally.

Usage (from WSL, Blender installed on Windows):
  "/mnt/c/Program Files/Blender Foundation/Blender 5.3/blender.exe" -b --factory-startup \
     -P scripts/blender_render.py -- --scene <scene dir> --out <png> [--slab 40] [--samples 64]
Paths may be Windows paths (C:\\...) or \\\\wsl.localhost\\Ubuntu\\home\\... paths.
"""
import argparse
import base64
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", help="scene folder (not needed with --job)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--job", help="view JSON from the viewer's Render on PC (scripts/render_server.py)")
    ap.add_argument("--preview", help="also write a quick low-resolution preview here first")
    ap.add_argument("--slab", type=float, default=50.0, help="half-thickness of the cross-section slab (nm); 0 = whole cell")
    ap.add_argument("--view", default="section", choices=["section", "whole", "membrane"])
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--res", type=int, nargs=2, default=[1920, 1080])
    ap.add_argument("--gpu", action="store_true")
    return ap.parse_args(argv)


def quat_apply(q, v):
    """Rotate vectors v (N,3) by quaternions q (N,4) as x,y,z,w."""
    u, w = q[:, :3], q[:, 3:4]
    t = 2.0 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def load_scene(d: Path):
    sc = json.loads((d / "scene.json").read_text())
    shp = np.fromfile(d / sc["files"]["shapes"], dtype="<f4").reshape(-1, 5)
    ins = np.fromfile(d / sc["files"]["instances"], dtype="<f4").reshape(-1, 8)
    return sc, shp, ins


def expand(sc, shp, ins, keep):
    """World-space spheres (pos, radius, color) for instances passing `keep`."""
    P, R, C, M = [], [], [], []
    types = sc["types"]
    tid = ins[:, 7].astype(int)
    for t in types:
        if unworn(t):
            continue
        sel = ins[(tid == t["id"])]
        if not len(sel):
            continue
        sel = sel[keep(sel[:, :3], t)]
        if not len(sel):
            continue
        loc = shp[t["sphere_offset"]:t["sphere_offset"] + t["sphere_count"]]
        n, m = len(sel), len(loc)
        q = np.repeat(sel[:, 3:7], m, axis=0)
        v = np.tile(loc[:, :3], (n, 1))
        p = quat_apply(q, v) + np.repeat(sel[:, :3], m, axis=0)
        P.append(p)
        R.append(np.tile(loc[:, 3], n))
        col = np.array(t["color"], dtype=np.float32)
        flag = np.tile(loc[:, 4], n)
        c, flag = chain_tone(np.tile(col, (n * m, 1)), flag)
        c[flag == 1] = c[flag == 1] * 0.55 + 0.45  # low confidence: paler
        C.append(c)
        M.append(np.full(n * m, is_membrane_type(t)))
    return np.concatenate(P), np.concatenate(R), np.concatenate(C), np.concatenate(M)


def unworn(t):
    """The red cell holds the sugars of every blood type. Without a choice it is drawn as type O."""
    return (t.get("bloodtype") or {}).get("part") in ("A", "B")


def chain_tone(c, flag):
    """Same subunit tones as chainTone() in the viewer. Returns colors and the plain flag."""
    k = np.floor(flag / 8).astype(int)
    s = np.mod(k, 5)
    tone = np.array([1, .76, 1.17, .88, 1.07])[s]
    warm = np.array([0, -.055, .055, -.055, .055])[s]
    out = np.clip(c * tone[:, None] * np.stack([1 + warm, np.ones(len(k)), 1 - warm], 1), 0, 1)
    out[k == 30] = c[k == 30] * .42 + np.array([.24, .44, .96]) * .58
    out[k == 31] = np.array([1., .72, .24])
    return out.astype(np.float32), np.mod(flag, 8)


def is_membrane_type(t):
    return bool(t.get("membrane")) or t.get("kind") in ("membrane_protein", "lipoprotein")


def lipids_v2(sc, keep_pos, spacing=0.81, seed=3):
    """Lipid heads for scene-format v2 membranes (plane, cylinder, sphere, ellipsoid); returns
    positions and per-head colors."""
    rng = np.random.default_rng(seed)
    box = (sc.get("region") or {}).get("box")
    P, C = [], []
    j = 0.33 * spacing
    for m in sc["membranes"]:
        t = m.get("thickness", 4.0)
        c = np.array(m.get("center", [0, 0, 0]), float)
        ax = np.array(m.get("axis", [0, 0, 1]), float)
        ax /= np.linalg.norm(ax)
        b1 = np.cross(ax, [0, 1, 0] if abs(ax[1]) < 0.9 else [0, 0, 1])
        b1 /= np.linalg.norm(b1)
        b2 = np.cross(ax, b1)
        cols = np.array(m.get("lipid_colors", [[0.93, 0.87, 0.74]]), float)
        w = np.array(m.get("lipid_weights", [1.0] * len(cols)), float)
        for sg in (1, -1):
            if m["shape"] == "plane":
                sx, sy = m.get("size", [500, 500])
                u, v = np.meshgrid(np.arange(-sx / 2, sx / 2, spacing), np.arange(-sy / 2, sy / 2, spacing))
                u = u + rng.uniform(-j, j, u.shape)
                v = v + rng.uniform(-j, j, v.shape)
                pts = c + np.outer(u.ravel(), b1) + np.outer(v.ravel(), b2) + ax * sg * t / 2
            elif m["shape"] == "cylinder":
                rr = m.get("radius", 25) + sg * t / 2
                L = m.get("length", 100)
                nt = max(6, int(2 * math.pi * rr / spacing))
                x, th = np.meshgrid(np.arange(-L / 2, L / 2, spacing), np.arange(nt) * 2 * math.pi / nt)
                x = x + rng.uniform(-j, j, x.shape)
                th = th + rng.uniform(-j, j, th.shape) / rr
                pts = c + np.outer(x.ravel(), ax) + rr * (np.outer(np.cos(th.ravel()), b1) + np.outer(np.sin(th.ravel()), b2))
            else:  # sphere / ellipsoid, area-uniform by rejection
                R0 = [m["radius"]] * 3 if m["shape"] == "sphere" else m["radii"]
                R = np.array(R0, float) + sg * t / 2
                pp = 1.6075
                area = 4 * math.pi * (((R[0] * R[1]) ** pp + (R[0] * R[2]) ** pp + (R[1] * R[2]) ** pp) / 3) ** (1 / pp)
                n = int(area / spacing ** 2)
                u = rng.normal(size=(n * 4, 3))
                u /= np.linalg.norm(u, axis=1, keepdims=True)
                wv = np.sqrt((u[:, 0] * R[1] * R[2]) ** 2 + (u[:, 1] * R[0] * R[2]) ** 2 + (u[:, 2] * R[0] * R[1]) ** 2)
                u = u[rng.random(len(u)) * wv.max() < wv][:n]
                L3 = u * R
                pts = c + np.outer(L3[:, 0], ax) + np.outer(L3[:, 1], b1) + np.outer(L3[:, 2], b2)
            if box is not None:
                lo, hi = np.array(box[0]), np.array(box[1])
                pts = pts[np.all((pts >= lo) & (pts <= hi), axis=1)]
            pts = pts[keep_pos(pts)] if len(pts) else pts
            k = rng.choice(len(cols), size=len(pts), p=w / w.sum())
            P.append(pts)
            C.append(cols[k] * rng.uniform(0.93, 1.04, (len(pts), 1)))
    return np.concatenate(P), np.concatenate(C)


def authored_anatomy(sc):
    """Authored shells span a section and supply their own membrane geometry."""
    return bool(sc.get("plate") or (sc.get("context") or {}).get("anatomy"))


def type_extended(t, authored=False):
    # Match the viewer's whole-molecule exception even on illustrated cells.
    if (t.get("structure") or {}).get("id") in ("6QZP", "4YBB", "7P6Z", "5GJR"):
        return False
    return authored or t.get("kind") in ("dna", "filament") or t.get("radius", 0) > 15


def load_lod(d: Path, sc, name):
    for l in sc.get("lods", []):
        if l["name"] == name and (d / l["file"]).exists():
            return np.fromfile(d / l["file"], dtype="<f4").reshape(-1, 5)
    return None


def expand_job(sc, shp, ins, job, d: Path):
    """World spheres for a viewer job: cutaway with whole-molecule rules, focus box at atom or
    residue detail, coarse elsewhere. Returns P, R, C, membrane mask."""
    clip, fb = job["clip"], job.get("focus_box")
    snap = job.get("snapshot")
    if snap:
        ins = np.frombuffer(base64.b64decode(snap["instances"]), "<f4").reshape(-1, 8)
        eye = np.array(job["camera"]["position"])
        target = np.array(snap["center"])
        distance = np.linalg.norm(eye - target)
        axis = (eye - target) / max(distance, 1e-6)
    budget = 12000000
    overview = False
    if sc.get("overview"):
        cam = job["camera"]
        overview = np.linalg.norm(np.subtract(cam["position"], cam["target"])) >= sc["overview"]["threshold"]
    n = np.array(clip["normal"], float)
    lo, hi = clip["range"]
    lod = load_lod(d, sc, fb["detail"]) if fb else None
    if fb and lod is None:
        print("HOLOCYTE no", fb["detail"], "detail in this scene; using coarse spheres in the box", flush=True)
    P, R, C, M = [], [], [], []
    tid = ins[:, 7].astype(int)
    for t in sc["types"]:
        if bool(t.get("overview")) != overview:
            continue
        if t["id"] in job["hidden"] if job.get("hidden") is not None else unworn(t):
            continue
        sel = ins[tid == t["id"]]
        if not len(sel):
            continue
        pos = sel[:, :3]
        ext = type_extended(t, authored_anatomy(sc))
        keep = np.ones(len(sel), bool)
        if clip["enabled"] and clip["whole_molecules"] and not ext:
            sd = (pos + t.get("clipOffset", [0, 0, 0])) @ n
            keep = (sd >= lo-1e-5) & (sd <= hi+1e-5)
        inbox = np.zeros(len(sel), bool)
        if fb and lod is not None and t.get("lod", {}).get(fb["detail"]):
            dd = pos - np.array(fb["center"])
            inbox = np.ones(len(sel), bool)
            for ax, h in zip(fb["axes"], fb["half"]):
                inbox &= np.abs(dd @ np.array(ax)) < h
        col = np.array(t["color"], dtype=np.float32)
        for group, src in ((keep & ~inbox, "coarse"), (keep & inbox, "fine")):
            g = sel[group]
            if not len(g):
                continue
            if src == "coarse":
                loc = shp[t["sphere_offset"]:t["sphere_offset"] + t["sphere_count"]]
            else:
                o, c = t["lod"][fb["detail"]]
                loc = lod[o:o + c]
            m = len(loc)
            if snap:
                budget -= len(g) * m
                if budget < 0:
                    raise ValueError("More than 12 million spheres. Reduce the focus box or disable auto detail.")
            q = np.repeat(g[:, 3:7], m, axis=0)
            p = quat_apply(q, np.tile(loc[:, :3], (len(g), 1))) + np.repeat(g[:, :3], m, axis=0)
            r = np.tile(loc[:, 3], len(g))
            flag = np.tile(loc[:, 4], len(g))
            if snap and t["id"] in snap["cut"]:
                # Match the viewer's smooth cut through coarse organelle shells.
                delta = p - target
                along = np.clip(delta @ axis, 0, distance)
                gap = np.linalg.norm(delta - along[:, None] * axis, axis=1) - r
                a = np.clip((gap / snap["radius"] - .77) / .27, 0, 1)
                r = np.where(r > .5, r*a*a*(3-2*a), r)
                k = r >= .05
                p, r, flag = p[k], r[k], flag[k]
            if snap and snap["loop"] and t["name"] not in ("Plasmid", "Plasmid insert"):
                x, y, z = p.T
                gap = np.hypot(x-370, y) - 101 - 14*np.sin(3*np.arctan2(y, x-370))
                k = (z < -18-r) | (np.abs(gap) >= 11+r)
                p, r, flag = p[k], r[k], flag[k]
            if clip["enabled"] and not t.get("attachment") and (not clip["whole_molecules"] or ext):
                sd = p @ n
                k = (sd >= lo) & (sd <= hi)
                p, r, flag = p[k], r[k], flag[k]
            cc, flag = chain_tone(np.tile(col, (len(p), 1)), flag)
            cc[flag == 1] = cc[flag == 1] * 0.55 + 0.45
            cc[flag == 2] = cc[flag == 2] * 0.45 + np.array([0.86, 0.93, 0.78]) * 0.55
            cc[flag == 3] = cc[flag == 3] * 0.28 + np.array([0.90, 0.44, 0.58]) * 0.72
            P.append(p); R.append(r); C.append(cc)
            M.append(np.full(len(p), is_membrane_type(t)))
    if not P:
        return np.empty((0, 3)), np.empty(0), np.empty((0, 3)), np.empty(0, bool)
    return np.concatenate(P), np.concatenate(R), np.concatenate(C), np.concatenate(M)


def job_camera(s, cam_obj, job):
    """Match the viewer's camera: eye, target, up, vertical field of view, horizontal lens shift."""
    from mathutils import Matrix
    c = job["camera"]
    eye, tgt, up = (np.array(c[k], float) for k in ("position", "target", "up"))
    f = tgt - eye
    f /= np.linalg.norm(f)
    r = np.cross(f, up)
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    M = Matrix(((r[0], u[0], -f[0], eye[0]), (r[1], u[1], -f[1], eye[1]), (r[2], u[2], -f[2], eye[2]), (0, 0, 0, 1)))
    cam_obj.matrix_world = M
    cam = cam_obj.data
    cam.sensor_fit = "VERTICAL"
    cam.angle = math.radians(c["fov_deg"])
    w, h = job["width"], job["height"]
    cam.shift_x = c.get("shift_x", 0.0) / 2 * (w / max(w, h))  # NDC shift -> fraction of the larger side
    cam.shift_y = -c.get("shift_y", 0.0) / 2 * (h / max(w, h))  # viewer moves the image up for the phone sheet
    cam.clip_start = 0.5
    cam.clip_end = max(1e5, 2.5 * np.linalg.norm(tgt - eye))


def lipids(cell, keep_pos, spacing=0.81, seed=3):
    """Head-group spheres for both leaflets of the capsule membrane (jittered, no lattice)."""
    rng = np.random.default_rng(seed)
    Rr, L, th = cell["radius"], cell["length"], cell["membrane_thickness"]
    out = []
    j = 0.33 * spacing
    for r in (Rr, Rr - th):
        # cylinder: staggered grid in (x, arc length) with jitter
        nx, nt = int(L / spacing), int(2 * math.pi * r / spacing)
        X, T = np.meshgrid(np.arange(nx) * spacing - L / 2, np.arange(nt) * spacing)
        X = X + (np.arange(nt)[:, None] % 2) * spacing / 2 + rng.uniform(-j, j, X.shape)
        T = (T + rng.uniform(-j, j, T.shape)) / r
        cyl = np.stack([X.ravel(), r * np.cos(T.ravel()), r * np.sin(T.ravel())], 1)
        # caps: Fibonacci sphere (already irregular), small jitter
        n = int(4 * math.pi * r * r / spacing ** 2)
        i = np.arange(n) + 0.5
        phi = np.arccos(1 - 2 * i / n)
        ga = math.pi * (1 + 5 ** 0.5) * i
        v = np.stack([np.cos(phi), np.sin(phi) * np.cos(ga), np.sin(phi) * np.sin(ga)], 1) * r
        v += rng.uniform(-j * 0.5, j * 0.5, v.shape)
        v[:, 0] += np.where(v[:, 0] >= 0, L / 2, -L / 2)
        out += [cyl, v]
    P = np.concatenate(out)
    return P[keep_pos(P)]


def carve_mask(P, centers, radii, pad=0.35):
    """Boolean mask of lipid heads that do not fall inside membrane-protein spheres."""
    from mathutils.kdtree import KDTree
    keep = np.ones(len(P), bool)
    if not len(centers) or not len(P):
        return keep
    kd = KDTree(len(P))
    for i, p in enumerate(P):
        kd.insert(p, i)
    kd.balance()
    for c, r in zip(centers, radii):
        for _, i, _ in kd.find_range(c, r + pad):
            keep[i] = False
    return keep


def carve(P, centers, radii, pad=0.35):
    """Drop lipid heads that fall inside membrane-protein spheres."""
    from mathutils.kdtree import KDTree
    if not len(centers):
        return P
    kd = KDTree(len(P))
    for i, p in enumerate(P):
        kd.insert(p, i)
    kd.balance()
    drop = np.zeros(len(P), bool)
    for c, r in zip(centers, radii):
        for _, i, _ in kd.find_range(c, r + pad):
            drop[i] = True
    return P[~drop]


def make_points(name, P, R, C):
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(P))
    mesh.vertices.foreach_set("co", P.astype(np.float32).ravel())
    ra = mesh.attributes.new("radius", "FLOAT", "POINT")
    ra.data.foreach_set("value", R.astype(np.float32))
    ca = mesh.attributes.new("col", "FLOAT_COLOR", "POINT")
    ca.data.foreach_set("color", np.concatenate([C, np.ones((len(C), 1))], 1).astype(np.float32).ravel())
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    # Geometry nodes: mesh -> points with radius attribute
    ng = bpy.data.node_groups.new(name + "_gn", "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    nin = ng.nodes.new("NodeGroupInput")
    nout = ng.nodes.new("NodeGroupOutput")
    m2p = ng.nodes.new("GeometryNodeMeshToPoints")
    rad = ng.nodes.new("GeometryNodeInputNamedAttribute")
    rad.data_type = "FLOAT"
    rad.inputs["Name"].default_value = "radius"
    setm = ng.nodes.new("GeometryNodeSetMaterial")
    ng.links.new(nin.outputs[0], m2p.inputs["Mesh"])
    ng.links.new(rad.outputs["Attribute"], m2p.inputs["Radius"])
    ng.links.new(m2p.outputs["Points"], setm.inputs["Geometry"])
    ng.links.new(setm.outputs["Geometry"], nout.inputs[0])
    setm.inputs["Material"].default_value = material()
    mod = obj.modifiers.new("points", "NODES")
    mod.node_group = ng
    return obj


_MAT = None


def material():
    global _MAT
    if _MAT:
        return _MAT
    m = bpy.data.materials.new("molecule")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "col"
    nt.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.65
    for k in ("Subsurface Weight", "Subsurface"):
        if k in bsdf.inputs:
            bsdf.inputs[k].default_value = 0.08
            break
    _MAT = m
    return m


def main():
    a = args()
    job = None
    if a.job:
        job = json.loads(Path(a.job).read_text())
        a.scene = job["scene_dir"]
        a.samples, a.res, a.gpu = job["samples"], [job["width"], job["height"]], True
    d = Path(a.scene)
    sc, shp, ins = load_scene(d)
    cell = sc.get("cell")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.samples = a.samples
    s.cycles.use_denoising = True
    if a.gpu:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
                for dev in prefs.devices:
                    dev.use = True
                s.cycles.device = "GPU"
                break
            except Exception:
                continue
    s.render.resolution_x, s.render.resolution_y = a.res
    s.unit_settings.scale_length = 1e-9

    if job:
        cl = job["clip"]
        if cl["enabled"]:
            nrm, (clo, chi) = np.array(cl["normal"], float), cl["range"]
            keep = lambda p, t=None: ((p @ nrm) >= clo) & ((p @ nrm) <= chi)  # noqa: E731
        else:
            keep = lambda p, t=None: np.ones(len(p), bool)  # noqa: E731
        print("HOLOCYTE building molecules", flush=True)
        P, R, C, M = expand_job(sc, shp, ins, job, d)
    elif a.view == "section" and a.slab > 0:
        keep = lambda p, t=None: np.abs(p[:, 2]) < a.slab  # noqa: E731
    elif a.view == "membrane":
        keep = lambda p, t=None: p[:, 2] > 0  # noqa: E731
    else:
        keep = lambda p, t=None: p[:, 2] < 1e9  # noqa: E731
    if not job:
        P, R, C, M = expand(sc, shp, ins, keep)
    print(f"molecule spheres: {len(P):,}")
    make_points("molecules", P, R, C)
    LC2 = None
    snap = job and job.get("snapshot")
    if snap and job.get("lipids", True):
        heads = np.frombuffer(base64.b64decode(snap["heads"]), "<f4").reshape(-1, 4)
        LP = heads[:, :3]
        rgb = heads[:, 3].astype(np.uint32)
        LC2 = ((rgb[:, None] >> [16, 8, 0]) & 255) / 255.
    elif authored_anatomy(sc) or (job and not job.get("lipids", True)):
        LP = np.zeros((0, 3))
    else:
        print("HOLOCYTE building membrane", flush=True)
        if "membranes" in sc and not cell:
            LP, LC2 = lipids_v2(sc, lambda p: keep(p))
        else:
            LP, LC2 = lipids(cell, lambda p: keep(p)), None
    n0 = len(LP)
    keepmask = np.ones(n0, bool) if snap else carve_mask(LP, P[M], R[M])
    LP = LP[keepmask]
    print(f"carved {n0 - len(LP):,} lipid heads around membrane proteins")
    rng = np.random.default_rng(5)
    if LC2 is not None:
        LC = LC2[keepmask]
    else:
        LC = np.array([[0.93, 0.87, 0.74]]) * rng.uniform(0.9, 1.04, (len(LP), 1))
        LC[rng.random(len(LP)) < 0.12] = [0.86, 0.80, 0.90]  # a second lipid species
    make_points("lipids", LP, np.full(len(LP), 0.42), LC)
    print(f"lipid heads: {len(LP):,}")

    # camera
    cam = bpy.data.cameras.new("cam")
    cam.lens = 50
    cam.clip_end = 1e5
    co = bpy.data.objects.new("cam", cam)
    s.collection.objects.link(co)
    s.camera = co
    span = (cell["length"] + 2 * cell["radius"]) if cell else float(np.max(np.ptp(np.array(sc["bounds"]), axis=0)))
    if job:
        job_camera(s, co, job)
    elif a.view == "membrane":
        co.location = (cell["length"] * 0.2, -cell["radius"] * 0.3, cell["radius"] + 80)
        co.rotation_euler = (math.radians(25), 0, 0)
    else:
        co.location = (0, -span * 0.25, span * 1.25)
        co.rotation_euler = (math.radians(12), 0, 0)

    # lights: soft key + world fill
    ld = bpy.data.lights.new("key", "SUN")
    ld.energy = 3.0
    ld.angle = math.radians(25)
    lo = bpy.data.objects.new("key", ld)
    lo.rotation_euler = (math.radians(35), math.radians(-25), math.radians(20))
    s.collection.objects.link(lo)
    if job and job.get("frames"):
        # Keep the subject readable when an orbit reaches the shadowed
        # face of a membrane. Blender cameras and suns both look along -Z.
        fill = bpy.data.lights.new("camera fill", "SUN")
        fill.energy = 1.85
        fill.angle = math.radians(40)
        lamp = bpy.data.objects.new("camera fill", fill)
        lamp.parent = co
        lamp.rotation_euler = (math.radians(12), math.radians(-18), 0)
        s.collection.objects.link(lamp)
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.02, 0.03, 0.06, 1)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.4
    s.world = w
    s.view_settings.view_transform = "AgX" if "AgX" in [i.identifier for i in s.view_settings.bl_rna.properties["view_transform"].enum_items] else "Filmic"
    if job and job.get("style") == "goodsell":  # flatter, brighter illustration lighting
        ld.energy = 1.6
        w.node_tree.nodes["Background"].inputs["Strength"].default_value = 2.6
        material().node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 1.0
        s.view_settings.view_transform = "Standard"  # keep the palette saturated, like the viewer
    if a.preview:  # quick look first: a third of the resolution, few samples
        full_samples, full_pct = s.cycles.samples, s.render.resolution_percentage
        s.cycles.samples, s.render.resolution_percentage = 8, 35
        s.render.filepath = a.preview
        print("HOLOCYTE rendering preview", flush=True)
        bpy.ops.render.render(write_still=True)
        print("HOLOCYTE preview ready", flush=True)
        s.cycles.samples, s.render.resolution_percentage = full_samples, full_pct
    s.render.filepath = a.out
    if job and job.get("frames"):
        # Sampled in the viewer to keep the same spline and timing as Record.
        # One static scene and one camera transform per output frame.
        s.frame_start, s.frame_end = 1, len(job["frames"])
        s.render.fps = 24
        s.render.use_persistent_data = True
        co.rotation_mode = "QUATERNION"
        for i, pose in enumerate(job["frames"], 1):
            job_camera(s, co, dict(job, camera={**job["camera"], **pose}))
            co.keyframe_insert(data_path="location", frame=i)
            co.keyframe_insert(data_path="rotation_quaternion", frame=i)
        s.frame_set(1)
        if hasattr(s.render.image_settings, "media_type"):
            s.render.image_settings.media_type = "VIDEO"
        s.render.image_settings.file_format = "FFMPEG"
        s.render.ffmpeg.format = "MPEG4"
        s.render.ffmpeg.codec = "H264"
        s.render.ffmpeg.constant_rate_factor = "HIGH"
        def progress(scene):
            print("HOLOCYTE frame", scene.frame_current, flush=True)
        bpy.app.handlers.render_pre.append(progress)
        bpy.ops.render.render(animation=True)
        return
    print("HOLOCYTE rendering", flush=True)
    bpy.ops.render.render(write_still=True)
    print("wrote", a.out)


main()
