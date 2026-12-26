"""Region packing for human scenes (numpy): a box at the cell edge with several membranes.

Geometry (nm, from the config [region]): a plasma membrane plane at z = pm_z with the outside at +z
(glycocalyx above it), an actin cortex just below, cytosol, a mitochondrion (outer and inner
ellipsoid membranes) and ER tubules (cylinders). Membrane proteins sit in their bilayer with their
shape frame's +Z pointing to the topological outside of that membrane:
  plasma membrane -> extracellular, ER -> lumen, mitochondrial outer -> IMS, inner -> IMS.
Actin filaments are assembled with the helical symmetry measured from F-actin (PDB 8A2R).
"""
from __future__ import annotations

import math
import re

import numpy as np

from .macro import SEG
from .pack import Grid, quat_random

# ---------------------------------------------------------------- rotations
def quat_from_matrix(R: np.ndarray) -> tuple:
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        w, x, y, z = 0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        w, x, y, z = (m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        w, x, y, z = (m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        w, x, y, z = (m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s
    q = np.array([x, y, z, w])
    return tuple(q / np.linalg.norm(q))


def rot_z_to(n: np.ndarray) -> np.ndarray:
    n = n / np.linalg.norm(n)
    z = np.array([0.0, 0.0, 1.0])
    v = np.cross(z, n)
    c = float(np.dot(z, n))
    if c < -0.999999:
        return np.diag([1.0, -1.0, -1.0])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def rot_about(axis: np.ndarray, ang: float) -> np.ndarray:
    a = axis / np.linalg.norm(axis)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K


# ---------------------------------------------------------------- geometry
class Region:
    def __init__(self, cfg: dict):
        r = cfg["region"]
        self.lo, self.hi = np.array(r["box"][0], float), np.array(r["box"][1], float)
        self.pm_z = r.get("pm_z", 100.0)
        self.top = r.get("glycocalyx_top", self.hi[2])
        self.cortex_depth = r.get("cortex_depth", 60.0)
        self.t = 4.0
        # organelles are optional: a red cell has neither (mitochondrion = false, er_tubules = false)
        self.has_mito = bool(r.get("mitochondrion", True))
        self.mito_c = np.array(r.get("mito_center", [-40.0, -30.0, -140.0]))
        self.mito_r = np.array(r.get("mito_radii", [300.0, 110.0, 110.0]))
        self.ims = 9.0
        self.er = [  # (center, axis, radius, length)
            (np.array([150.0, 0.0, -20.0]), np.array([0.0, 1.0, 0.0]), 25.0, self.hi[1] - self.lo[1]),
            (np.array([0.0, 170.0, -150.0]), np.array([1.0, 0.0, 0.0]), 25.0, self.hi[0] - self.lo[0]),
        ] if r.get("er_tubules", True) else []
        if r.get("er"):
            self.er = [(np.array(c, float), np.array(a, float), float(rad), float(np.abs(np.array(a)) @ (self.hi - self.lo)))
                       for c, a, rad in r["er"]]
        self.mt_yz = r.get("microtubule_yz", [-180.0, 25.0])
        # Cristae: folds of the inner membrane, drawn as flat round sacs across the mitochondrion. The space
        # inside a sac is intermembrane space.
        self.cristae = []
        rule = (cfg.get("macro") or {}).get("cristae")
        if rule and self.has_mito:
            from .macro import flat_sacs
            self.cristae = flat_sacs(self.mito_c, self.mito_r, self.ims, rule, np.random.default_rng(rule.get("seed", 3)))
        # A myofibril is a cylinder of ordered filaments. Nothing packed at random may enter it.
        self.fibril = None
        if r.get("myofibril"):
            f = r["myofibril"]
            self.fibril = (np.array(f["center"], float), float(f["radius"]))
        # A secretory granule: a sphere of membrane around a solid core that is built elsewhere.
        self.granule = None
        if r.get("granule"):
            g = r["granule"]
            c = np.array(g["center"], float)
            self.granule = {"c": c, "r": float(g["radius"]), "core": c + np.array(g.get("core_offset", [0, 0, 0]), float),
                            "core_r": float(g["core_radius"])}

    # signed "ellipsoid level": < 1 inside (always outside when the cell has no mitochondrion)
    def ell(self, p, shrink=0.0):
        if not self.has_mito:
            return np.full(np.shape(p)[:-1], 1e9)
        d = (p - self.mito_c) / (self.mito_r - shrink)
        return np.sqrt((d ** 2).sum(-1))

    def sac(self, p, k, grow=0.0):
        """Level of the k-th crista grown by `grow` nm: below 1 inside."""
        c, a, h, w = self.cristae[k]
        d = p - c
        x = d @ a
        rho2 = np.maximum((d * d).sum(-1) - x * x, 0.0)
        return np.sqrt((x / (h + grow)) ** 2 + rho2 / (w + grow) ** 2)

    def out_of_cristae(self, p, r):
        """Is a sphere in the matrix clear of every fold?"""
        ok = np.ones(np.shape(p)[:-1], bool)
        for k in range(len(self.cristae)):
            ok &= self.sac(p, k, r + self.t / 2 + 0.3) > 1.0
        return ok

    def cristae_viewer(self):
        """Each fold as x, y, z, axis x, y, z, half thickness, radius, with y up."""
        return [[c[0], c[2], -c[1], a[0], a[2], -a[1], h, w] for c, a, h, w in self.cristae]

    def cyl_dist(self, p, k):
        c, a, r, L = self.er[k]
        d = p - c
        along = d @ a
        radial = np.linalg.norm(d - np.outer(along, a) if d.ndim > 1 else d - along * a, axis=-1)
        return radial

    def fibril_clear(self, p, r):
        """Is a sphere outside the myofibril, which runs along x?"""
        if self.fibril is None:
            return np.ones(np.shape(p)[:-1], bool)
        c, rad = self.fibril
        return np.hypot(p[..., 1] - c[1], p[..., 2] - c[2]) - r > rad + 2.0

    def granule_clear(self, p, r):
        """Is a sphere outside the granule and its membrane?"""
        if self.granule is None:
            return np.ones(np.shape(p)[:-1], bool)
        return np.linalg.norm(p - self.granule["c"], axis=-1) - r > self.granule["r"] + self.t / 2 + 0.5

    def in_halo(self, p, r):
        """Is a sphere between the granule's membrane and its core?"""
        g = self.granule
        if g is None:
            return np.zeros(np.shape(p)[:-1], bool)
        return ((np.linalg.norm(p - g["c"], axis=-1) + r < g["r"] - self.t / 2 - 0.5)
                & (np.linalg.norm(p - g["core"], axis=-1) - r > g["core_r"] + 0.5))

    def in_box(self, p, margin=0.0):
        return np.all((p >= self.lo + margin) & (p <= self.hi - margin), axis=-1)

    def compartment_ok(self, comp: str, p: np.ndarray, r: float) -> bool:
        """Is a sphere of radius r at p fully inside compartment comp?"""
        if not self.in_box(p[None], 0.0)[0]:
            return False
        z = p[2]
        t2 = self.t / 2
        e_out = self.ell(p[None], -r)[0]          # outside outer membrane with margin
        e_in_inner = self.ell(p[None], self.ims + self.t + r)[0]
        cyl = [self.cyl_dist(p[None], k)[0] for k in range(len(self.er))]
        if comp == "extracellular":
            return z - r > self.pm_z + t2 + 0.5 and z + r < self.top
        if comp in ("cytosol", "cortex"):
            if z + r > self.pm_z - t2 - 0.5:
                return False
            if comp == "cortex" and z - r < self.pm_z - self.cortex_depth:
                return False
            if comp == "cytosol" and z + r > self.pm_z - self.cortex_depth * 0.5:
                return False
            if e_out < 1.0 or not self.fibril_clear(p, r) or not self.granule_clear(p, r):
                return False
            return all(d - r > c[2] + t2 + 0.5 for d, c in zip(cyl, self.er))
        if comp == "granule":
            return bool(self.in_halo(p, r))
        if comp == "mito_matrix":
            return e_in_inner < 1.0 and bool(self.out_of_cristae(p[None], r)[0])
        if comp == "mito_ims":  # between the inner and outer membranes
            return self.ell(p[None], self.ims - t2 - r)[0] > 1.0 and self.ell(p[None], t2 + r)[0] < 1.0
        if comp == "er_lumen":
            return any(d + r < c[2] - t2 - 0.5 for d, c in zip(cyl, self.er))
        return False

    def comp_ok_vec(self, comp: str, P: np.ndarray, r: np.ndarray) -> np.ndarray:
        """Vectorized compartment_ok for soluble compartments (spheres of radius r at P)."""
        t2 = self.t / 2
        inb = np.all((P - r[:, None] >= self.lo) & (P + r[:, None] <= self.hi), axis=1)
        z = P[:, 2]
        d = (P - self.mito_c)
        def ell(shrink):
            if not self.has_mito:
                return np.full(len(P), 1e9)
            return np.sqrt(((d / (self.mito_r - shrink[:, None])) ** 2).sum(1))
        cyl_ok = np.ones(len(P), bool)
        in_cyl = np.zeros(len(P), bool)
        for c, a, rad, L in self.er:
            dd = P - c
            along = dd @ a
            radial = np.linalg.norm(dd - np.outer(along, a), axis=1)
            cyl_ok &= radial - r > rad + t2 + 0.5
            in_cyl |= radial + r < rad - t2 - 0.5
        if comp == "extracellular":
            return inb & (z - r > self.pm_z + t2 + 0.5) & (z + r < self.top)
        if comp in ("cytosol", "cortex"):
            ok = inb & (z + r < self.pm_z - t2 - 0.5) & (ell(-r) >= 1.0) & cyl_ok & self.fibril_clear(P, r) & self.granule_clear(P, r)
            if comp == "cortex":
                ok &= z - r >= self.pm_z - self.cortex_depth
            else:
                ok &= z + r <= self.pm_z - self.cortex_depth * 0.5
            return ok
        if comp == "granule":
            return inb & self.in_halo(P, r)
        if comp == "mito_matrix":
            return inb & (ell(self.ims + self.t + r) < 1.0) & self.out_of_cristae(P, r)
        if comp == "mito_ims":
            return inb & (ell(self.ims - t2 - r) > 1.0) & (ell(t2 + r) < 1.0)
        if comp == "er_lumen":
            return inb & in_cyl
        return np.zeros(len(P), bool)

    # surface sampling: returns point on the bilayer midplane and the "topological outside" normal
    def sample_membrane(self, comp: str, rng, rim: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """rim: only on the edge of a crista, where rows of ATP synthase sit."""
        if comp == "mito_inner_membrane" and self.cristae:
            wall = self.inner_wall_area()
            areas = np.array([2 * math.pi * w * w for c, a, h, w in self.cristae])     # two faces of a flat round sac
            if rim or rng.random() * (wall + areas.sum()) > wall:
                for _ in range(2000):
                    k = int(rng.choice(len(areas), p=areas / areas.sum()))
                    c, a, h, w = self.cristae[k]
                    b1 = np.cross(a, [0.0, 0.0, 1.0])
                    b1 /= np.linalg.norm(b1)
                    b2, th = np.cross(a, b1), rng.uniform(0, 2 * math.pi)
                    q = math.sqrt(rng.uniform(.62, .90)) if rim else math.sqrt(rng.random()) * .985
                    x = h * math.sqrt(1 - q * q) * (1 if rng.random() < .5 else -1)
                    out = math.cos(th) * b1 + math.sin(th) * b2
                    p = c + a * x + out * q * w
                    g = a * x / h ** 2 + out * q / w
                    if self.in_box(p[None])[0] and self.ell(p[None], self.ims + 2.0)[0] < 1.0:
                        return p, -g / np.linalg.norm(g)      # topological outside is the inside of the sac
        for _ in range(1000):
            if comp in ("plasma_membrane", "gpi_anchored", "pm_inner"):
                p = np.array([rng.uniform(self.lo[0], self.hi[0]), rng.uniform(self.lo[1], self.hi[1]), self.pm_z])
                n = np.array([0.0, 0.0, 1.0])
            elif comp in ("mito_outer_membrane", "mito_inner_membrane"):
                shrink = 0.0 if comp == "mito_outer_membrane" else self.ims
                R = self.mito_r - shrink
                u = rng.normal(size=3)
                u /= np.linalg.norm(u)
                # area-correct acceptance for the sphere -> ellipsoid map
                w = math.sqrt((u[0] * R[1] * R[2]) ** 2 + (u[1] * R[0] * R[2]) ** 2 + (u[2] * R[0] * R[1]) ** 2)
                if rng.random() * R.prod() / R.min() > w:
                    continue
                p = self.mito_c + u * R
                g = (p - self.mito_c) / R ** 2
                n = g / np.linalg.norm(g)
                if comp == "mito_outer_membrane":
                    n = -n  # outer membrane: topological outside faces the IMS (inward)
            elif comp == "er_membrane":
                k = rng.integers(len(self.er))
                c, a, r, L = self.er[k]
                b1 = np.cross(a, [0.0, 0.0, 1.0] if abs(a[2]) < 0.9 else [1.0, 0.0, 0.0])
                b1 /= np.linalg.norm(b1)
                b2 = np.cross(a, b1)
                th = rng.uniform(0, 2 * math.pi)
                rad = math.cos(th) * b1 + math.sin(th) * b2
                p = c + a * rng.uniform(-L / 2, L / 2) + rad * r
                n = -rad  # ER: topological outside is the lumen (inward)
            elif comp == "granule_membrane":
                u = rng.normal(size=3)
                u /= np.linalg.norm(u)
                p, n = self.granule["c"] + u * self.granule["r"], -u    # topological outside is the granule's inside
            else:
                raise ValueError(comp)
            if self.in_box(p[None])[0]:
                return p, n
        raise RuntimeError("no surface point in region for " + comp)

    def inner_wall_area(self) -> float:
        a, b, c = self.mito_r - self.ims
        p = 1.6075
        return 4 * math.pi * (((a * b) ** p + (a * c) ** p + (b * c) ** p) / 3) ** (1 / p)

    def membranes(self) -> list[dict]:
        """Scene-format v2 membrane list (procedural lipids in viewers)."""
        L = self.hi - self.lo
        out = [{"id": "pm", "name": "Plasma membrane", "compartment": "plasma_membrane", "shape": "plane",
                "center": [float((self.lo[0] + self.hi[0]) / 2), float((self.lo[1] + self.hi[1]) / 2), self.pm_z],
                "axis": [0.0, 0.0, 1.0], "size": [float(L[0]), float(L[1])], "thickness": self.t,
                "lipid_colors": [[0.93, 0.87, 0.74], [0.80, 0.86, 0.95]], "lipid_weights": [0.8, 0.2], "outer_sign": 1}]
        for mid, nm, shrink in ((("mito_outer", "Mitochondrial outer membrane", 0.0),
                                 ("mito_inner", "Mitochondrial inner membrane", self.ims)) if self.has_mito else ()):
            out.append({"id": mid, "name": nm, "compartment": mid + "_membrane", "shape": "ellipsoid",
                        "center": self.mito_c.tolist(), "axis": [1.0, 0.0, 0.0],
                        "radii": (self.mito_r - shrink).tolist(), "thickness": self.t,
                        "lipid_colors": [[0.95, 0.80, 0.70]] if mid == "mito_inner" else [[0.93, 0.85, 0.74]],
                        "lipid_weights": [1.0], "outer_sign": 1})
        for i, (c, a, h, w) in enumerate(self.cristae):
            out.append({"id": f"mito_crista{i + 1}", "name": "Crista membrane", "compartment": "mito_inner_membrane",
                        "shape": "ellipsoid", "center": c.tolist(), "axis": a.tolist(), "radii": [h, w, w], "thickness": self.t,
                        "lipid_colors": [[0.95, 0.80, 0.70]], "lipid_weights": [1.0], "outer_sign": -1})
        for i, (c, a, r, Ln) in enumerate(self.er):
            out.append({"id": f"er{i + 1}", "name": "Endoplasmic reticulum membrane", "compartment": "er_membrane",
                        "shape": "cylinder", "center": c.tolist(), "axis": a.tolist(), "radius": r, "length": float(Ln),
                        "thickness": self.t, "lipid_colors": [[0.88, 0.90, 0.78]], "lipid_weights": [1.0],
                        "outer_sign": -1})
        if self.granule:
            out.append({"id": "granule", "name": "Granule membrane", "compartment": "granule_membrane", "shape": "ellipsoid",
                        "center": self.granule["c"].tolist(), "axis": [1.0, 0.0, 0.0], "radii": [self.granule["r"]] * 3,
                        "thickness": self.t, "lipid_colors": [[0.92, 0.74, 0.80], [0.93, 0.87, 0.74]], "lipid_weights": [0.6, 0.4],
                        "outer_sign": -1})
        return out


# ---------------------------------------------------------------- F-actin helix from a filament PDB
def helix_from_chains(atoms: list[dict], c0: str, c1: str) -> tuple[np.ndarray, np.ndarray]:
    """Rigid transform (R, t) mapping subunit c0 onto the next subunit c1 (Kabsch on CA, nm)."""
    def ca(ch):
        return {a["resi"]: np.array([a["x"], a["y"], a["z"]]) / 10.0 for a in atoms
                if a["chain"] == ch and a["atom"] == "CA"}
    A, B = ca(c0), ca(c1)
    keys = sorted(set(A) & set(B), key=lambda k: int(re.sub(r"\D", "", k) or 0))
    P = np.array([A[k] for k in keys])
    Q = np.array([B[k] for k in keys])
    pc, qc = P.mean(0), Q.mean(0)
    H = (P - pc).T @ (Q - qc)
    U, _, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    t = qc - R @ pc
    return R, t



def filament_poses(R: np.ndarray, t: np.ndarray, origin_local: np.ndarray, n: int):
    """Poses (rotation, position) of n subunits generated by the screw (R, t), in the PDB frame,
    for a subunit whose shape frame origin sits at origin_local (PDB frame, nm)."""
    out = []
    Ri, pi = np.eye(3), origin_local.copy()
    for _ in range(n):
        out.append((Ri.copy(), pi.copy()))
        Ri = R @ Ri
        pi = R @ pi + t
    # screw axis direction: rotation axis of R
    w, v = np.linalg.eig(R)
    ax = np.real(v[:, np.argmin(np.abs(w - 1))])
    if np.dot(ax, t) < 0:
        ax = -ax
    return out, ax / np.linalg.norm(ax)


# ---------------------------------------------------------------- packing
def principal_axis(sph: np.ndarray) -> np.ndarray:
    P = sph[:, :3] - sph[:, :3].mean(0)
    w, v = np.linalg.eigh(P.T @ P)
    return v[:, -1]


def microtubule_poses(reg: "Region", mt: dict, rng):
    """alpha/beta tubulin poses for one 13-protofilament microtubule (B lattice, 3-start helix)
    along x at the configured position. Monomer rise 4.05 nm; subunit radius 11.2 nm."""
    shapes = mt["shapes"]
    def shp(t):
        o = t["sphere_offset"]
        allsph = np.concatenate(shapes)
        return allsph[o:o + t["sphere_count"]]
    A, B = mt["alpha"], mt["beta"]
    axis = np.array([1.0, 0.0, 0.0])
    center = np.array([0.0, *reg.mt_yz])  # cytosol under the cortex, clear of the ER and mitochondrion
    out = []
    Ral = {}
    for t in (A, B):
        pa = principal_axis(shp(t))
        Ral[t["id"]] = rot_z_to(np.array([0, 0, 1.0])) @ np.linalg.inv(rot_z_to(pa))  # principal axis -> +z
    L = reg.hi[0] - reg.lo[0]
    rise, R, npf = 4.05, 11.2, 13
    for k in range(npf):
        th = 2 * math.pi * k / npf
        radial = np.array([0.0, math.cos(th), math.sin(th)])
        off = k * 3 * rise / npf          # 3-start helical offset per protofilament
        Rpf = rot_z_to(axis) @ rot_about(np.array([0, 0, 1.0]), th)
        x = reg.lo[0] + 2 + off
        i = 0
        while x < reg.lo[0] + L - 2:
            t = A if i % 2 == 0 else B
            pos = np.array([x, center[1], center[2]]) + radial * R
            Rm = Rpf @ Ral[t["id"]]
            out.append((pos, Rm, t["id"]))
            x += rise
            i += 1
    return out


def pack_region(types: list[dict], reg: Region, rng, log=print, actin: dict | None = None,
                glycolipid: dict | None = None, microtubule: dict | None = None, ecm: dict | None = None,
                ifil: dict | None = None):
    """types: dicts with id, compartment, copies, r_eff, frame, centroid. Returns instances."""
    grid = Grid(cell=8.0)
    grid.max_r = max([t["r_eff"] for t in types] + [4.0])
    inst = []
    stats = {}

    def note(comp, ok):
        s = stats.setdefault(comp, [0, 0])
        s[1] += 1
        s[0] += 1 if ok else 0

    # 1. actin cortex filaments
    if actin:
        tid, R, t, origin, ax, rad = actin["type"], actin["R"], actin["t"], actin["origin"], None, actin["r_eff"]
        n_fil = actin["filaments"]
        placed = 0
        for f in range(n_fil):
            nsub = int(rng.integers(40, 110))
            poses, axis = filament_poses(R, t, origin, nsub)
            d = rng.normal(size=3)
            d[2] *= 0.15  # mostly parallel to the membrane
            d /= np.linalg.norm(d)
            W = rot_z_to(d) @ np.linalg.inv(rot_z_to(axis))
            start = np.array([rng.uniform(reg.lo[0], reg.hi[0]), rng.uniform(reg.lo[1], reg.hi[1]),
                              rng.uniform(reg.pm_z - reg.cortex_depth + 8, reg.pm_z - reg.t - 6)])
            p0 = poses[0][1]
            mine = []  # a filament's own subunits overlap by design; check only against others
            for Ri, pi in poses:
                pos = start + W @ (pi - p0)
                if not reg.in_box(pos[None], 2.0)[0] or pos[2] > reg.pm_z - reg.t - 3 or \
                        pos[2] < reg.pm_z - reg.cortex_depth - 10 or not reg.granule_clear(pos, rad * 0.8):
                    break
                if not grid.free(tuple(pos), rad * 0.8):
                    break
                mine.append((pos, Ri))
            if len(mine) < 8:
                continue
            for pos, Ri in mine:
                grid.add(tuple(pos), rad * 0.8)
                inst.append((*pos, *quat_from_matrix(W @ Ri), tid))
                placed += 1
        stats["actin filaments"] = [placed, placed]
        log(f"  actin cortex: {n_fil} filaments, {placed} subunits")

    def expand(ts):
        lst = []
        for t in ts:
            c = t["copies"]
            k = int(c) + (1 if rng.random() < c - int(c) else 0)
            lst += [t] * k
        return lst

    # 1b. microtubule (before soluble proteins so they pack around it)
    if microtubule:
        mts = microtubule_poses(reg, microtubule, rng)
        for pos, Rm, tid in mts:
            grid.add(tuple(pos), 2.4)
            inst.append((*pos, *quat_from_matrix(Rm), tid))
        stats["microtubule"] = [len(mts), len(mts)]
        log(f"  microtubule: {len(mts)} tubulin monomers")

    # 1c. extracellular matrix: collagen fibrils (banded rods) then hyaluronan chains
    if ecm and ecm.get("collagen"):
        cg = ecm["collagen"]
        R, D = cg["R"], cg["D"]
        zlo, zhi = reg.pm_z + R + 18, reg.top - R - 8
        made, segs = 0, 0
        for f in range(cg["n"] * 6):
            if made >= cg["n"]:
                break
            d = np.array([rng.normal(), rng.normal(), rng.normal() * 0.12])
            d /= np.linalg.norm(d)
            p0 = np.array([rng.uniform(reg.lo[0], reg.hi[0]), rng.uniform(reg.lo[1], reg.hi[1]), rng.uniform(zlo, zhi)])
            Rm = rot_z_to(d) @ rot_about(np.array([0, 0, 1.0]), rng.uniform(0, 2 * math.pi))
            span = float(np.linalg.norm(reg.hi - reg.lo))
            centers = [p0 + d * s for s in np.arange(-span, span, D)]
            centers = [c for c in centers if reg.in_box(c[None], 4.0)[0]]
            # collision spheres filling the cross-section (r = 8.5) every 8 nm
            e1 = Rm @ np.array([1.0, 0, 0]); e2 = Rm @ np.array([0, 1.0, 0])
            ring = [(0, 0)] + [(9 * math.cos(i * math.pi / 3), 9 * math.sin(i * math.pi / 3)) for i in range(6)] + \
                   [(17 * math.cos(i * math.pi / 6), 17 * math.sin(i * math.pi / 6)) for i in range(12)]
            col = [c + d * z + e1 * a + e2 * b for c in centers for z in np.arange(-D / 2 + 4, D / 2, 8.0) for a, b in ring]
            if not centers or not all(grid.free(tuple(q), 8.5) for q in col[::3]):
                continue
            for q in col:
                grid.add(tuple(q), 8.5)
            qd = quat_from_matrix(Rm)
            for c in centers:
                inst.append((*c, *qd, cg["type"]))
            made += 1
            segs += len(centers)
        stats["collagen fibrils"] = [made, cg["n"]]
        log(f"  collagen I: {made} fibrils, {segs} D-period segments")
    if ecm and ecm.get("hyaluronan"):
        ha = ecm["hyaluronan"]
        placed = 0
        for ch in range(ha["n"]):
            p = np.array([rng.uniform(reg.lo[0], reg.hi[0]), rng.uniform(reg.lo[1], reg.hi[1]), rng.uniform(reg.pm_z + 15, reg.top - 5)])
            t = rng.normal(size=3); t /= np.linalg.norm(t)
            for k in range(int(rng.integers(40, 160))):
                ok = False
                for _ in range(20):
                    nt = t + rng.normal(scale=0.55, size=3)
                    nt /= np.linalg.norm(nt)
                    q = p + nt * 10.0
                    mid = (p + q) / 2
                    if reg.compartment_ok("extracellular", q, 1.0) and grid.free(tuple(mid), 1.2) and grid.free(tuple(q), 1.2):
                        ok = True
                        break
                if not ok:
                    break
                grid.add(tuple(mid), 1.2)
                inst.append((*mid, *quat_from_matrix(rot_z_to(nt)), ha["type"]))
                p, t = q, nt
                placed += 1
        stats["hyaluronan segments"] = [placed, placed]
        log(f"  hyaluronan: {ha['n']} chains, {placed} segments ({placed * 10 / 1000:.1f} um)")

    # 1d. intermediate filaments, cut out of the cube that repeats through the whole cell (macro.yarn)
    if ifil:
        placed, target = 0, int(ifil["total_nm"] / SEG)
        for x, y, z, u, v, w in ifil["rows"]:
            mid, nt = np.array([x, y, z]), np.array([u, v, w])
            ends = [mid + nt * f for f in (-10.0, 0.0, 10.0)]
            if not all(reg.compartment_ok("cytosol", q, 5.5) for q in (ends[1],)) or not all(grid.free(tuple(q), 5.0) for q in (ends[1],)):
                continue
            if any(not reg.compartment_ok("cytosol", q, 3.0) and reg.in_box(q[None], 0.0)[0] for q in (ends[0], ends[2])):
                continue
            for f in (-6.5, 0.0, 6.5):
                grid.add(tuple(mid + nt * f), 5.2)
            inst.append((*mid, *quat_from_matrix(rot_z_to(nt)), ifil["type"]))
            placed += 1
        stats["intermediate filaments"] = [placed, target]
        log(f"  intermediate filaments: {placed} of {target} segments ({placed * SEG / 1000:.1f} um)")

    # 2. membrane proteins (largest first)
    memb = [t for t in types if t["compartment"] in ("plasma_membrane", "gpi_anchored", "pm_inner", "er_membrane",
                                                     "mito_outer_membrane", "mito_inner_membrane", "granule_membrane")]
    memb.sort(key=lambda t: -t["r_eff"])
    todo = expand(memb)
    log(f"  membrane molecules: {len(todo)}")
    for t in todo:
        comp = t["compartment"]
        ok = False
        for _ in range(60):
            p, n = reg.sample_membrane(comp, rng, rim=bool(reg.cristae) and t["name"].startswith("ATP synthase"))
            if comp == "gpi_anchored":
                origin = p + n * (reg.t / 2 + 0.3)
                Rm = rot_z_to(n) @ rot_about(np.array([0, 0, 1.0]), rng.uniform(0, 2 * math.pi))
            elif comp == "pm_inner":
                origin = p - n * (reg.t / 2 + t["r_eff"] + 0.4)
                Rm = np.array(quat_to_matrix(quat_random(rng)))
            elif t["frame"] == "membrane":
                origin = p
                Rm = rot_z_to(n) @ rot_about(np.array([0, 0, 1.0]), rng.uniform(0, 2 * math.pi))
            else:  # unoriented membrane protein: sit on the cytosolic face
                origin = p - n * (reg.t / 2 + t["r_eff"])
                Rm = np.array(quat_to_matrix(quat_random(rng)))
            cpos = origin + Rm @ np.array(t["centroid"])
            if not reg.in_box(cpos[None])[0]:
                continue
            if reg.granule:     # a docked granule is 10 nm away: nothing long may reach through the other membrane
                tip = origin + Rm @ np.array(t["centroid"]) * 2.2
                if comp in ("plasma_membrane", "pm_inner") and not (reg.granule_clear(cpos, t["r_eff"] * 0.6) and reg.granule_clear(tip, 0.0)):
                    continue
                if comp == "granule_membrane" and tip[2] > reg.pm_z - reg.t / 2 - 1.0:
                    continue
            if grid.free(tuple(cpos), t["r_eff"], slack=0.5):
                grid.add(tuple(cpos), t["r_eff"])
                inst.append((*origin, *quat_from_matrix(Rm), t["id"]))
                ok = True
                break
        note(comp, ok)

    # 2b. glycolipid head groups on the outer leaflet
    if glycolipid:
        area = (reg.hi[0] - reg.lo[0]) * (reg.hi[1] - reg.lo[1])
        n = int(area / 0.65 * glycolipid["fraction"])
        placed = 0
        for _ in range(n):
            p = np.array([rng.uniform(reg.lo[0], reg.hi[0]), rng.uniform(reg.lo[1], reg.hi[1]), reg.pm_z + reg.t / 2 + 0.1])
            c = p + np.array([0, 0, 1.2])
            if grid.free(tuple(c), 0.7):
                ang = rng.uniform(0, 2 * math.pi)
                inst.append((*p, *quat_from_matrix(rot_about(np.array([0, 0, 1.0]), ang)), glycolipid["type"]))
                placed += 1
        stats["glycolipids"] = [placed, n]
        log(f"  glycolipids: {placed} of {n}")

    # 3. soluble compartments (largest first)
    vol = [t for t in types if t["compartment"] in ("cytosol", "cortex", "extracellular", "mito_matrix",
                                                    "mito_ims", "er_lumen", *(("granule",) if reg.granule else ()))]
    vol.sort(key=lambda t: -t["r_eff"])
    todo = expand(vol)
    log(f"  soluble molecules: {len(todo)}")
    boxes = {
        "extracellular": (np.array([reg.lo[0], reg.lo[1], reg.pm_z]), np.array([reg.hi[0], reg.hi[1], reg.top])),
        "cortex": (np.array([reg.lo[0], reg.lo[1], reg.pm_z - reg.cortex_depth]), np.array([reg.hi[0], reg.hi[1], reg.pm_z])),
        "cytosol": (reg.lo, np.array([reg.hi[0], reg.hi[1], reg.pm_z - reg.cortex_depth * 0.5])),
        "mito_matrix": (np.maximum(reg.lo, reg.mito_c - reg.mito_r), np.minimum(reg.hi, reg.mito_c + reg.mito_r)),
        "mito_ims": (np.maximum(reg.lo, reg.mito_c - reg.mito_r), np.minimum(reg.hi, reg.mito_c + reg.mito_r)),
        "er_lumen": None,
        **({"granule": (np.maximum(reg.lo, reg.granule["c"] - reg.granule["r"]), np.minimum(reg.hi, reg.granule["c"] + reg.granule["r"]))} if reg.granule else {}),
    }
    for k, t in enumerate(todo):
        comp = t["compartment"]
        r = t["r_eff"]
        ok = False
        for attempt in range(80):
            if comp == "er_lumen":
                c, a, rad, L = reg.er[rng.integers(len(reg.er))]
                b = rng.normal(size=3)
                b -= a * np.dot(b, a)
                b /= np.linalg.norm(b)
                pos = c + a * rng.uniform(-L / 2, L / 2) + b * rng.uniform(0, max(0.1, rad - reg.t - r)) ** 1
            elif comp == "mito_ims":
                p, n = reg.sample_membrane("mito_inner_membrane", rng)
                pos = p + n * (reg.ims / 2)
            else:
                lo, hi = boxes[comp]
                pos = rng.uniform(lo, hi)
            if comp != "mito_ims" and not reg.compartment_ok(comp, pos, r):
                continue
            if grid.free(tuple(pos), r, slack=0.6 if attempt > 40 else 0.3):
                grid.add(tuple(pos), r)
                inst.append((*pos, *quat_random(rng), t["id"]))
                ok = True
                break
        note(comp, ok)
        if (k + 1) % 50000 == 0:
            log(f"    {k + 1}/{len(todo)}")
    # 4. fill and relax: insert the molecules random insertion could not place, then push overlaps
    #    apart (soft repulsion), keeping each molecule inside its compartment
    inst = relax_fill(inst, types, reg, rng, stats, vol, log)
    inst.sort(key=lambda i: i[7])
    return inst, {k: {"placed": v[0], "requested": v[1]} for k, v in stats.items()}


def relax_fill(inst, types, reg, rng, stats, vol_types, log, iters: int = 40, comps=None):
    """Top up crowded soluble compartments to their target counts and relax overlaps."""
    from scipy.spatial import cKDTree
    if comps is None:  # only the compartments this cell has
        comps = ["cortex", "cytosol"] + (["mito_matrix"] if reg.has_mito else []) + (["er_lumen"] if reg.er else []) + (["granule"] if reg.granule else [])
    tmap = {t["id"]: t for t in types}
    I = np.array(inst, float)
    tid = I[:, 7].astype(int)
    reff = np.array([tmap[t]["r_eff"] if t in tmap else 2.5 for t in tid])
    comp = np.array([tmap[t]["compartment"] if t in tmap else "" for t in tid])
    added = []
    for c in comps:
        s = stats.get(c)
        if not s or s[0] >= s[1]:
            continue
        need = s[1] - s[0]
        # missing molecules by type, in proportion to each type's shortfall
        have = {t["id"]: 0 for t in vol_types if t["compartment"] == c}
        for t in tid[comp == c]:
            have[t] = have.get(t, 0) + 1
        short = []
        for t in vol_types:
            if t["compartment"] != c:
                continue
            want = int(round(t["copies"]))
            short += [t] * max(0, want - have.get(t["id"], 0))
        rng.shuffle(short)
        lo, hi = reg.lo, reg.hi
        for t in short[:need]:
            for _ in range(200):
                p = rng.uniform(lo, hi)
                if reg.comp_ok_vec(c, p[None], np.array([t["r_eff"]]))[0]:
                    added.append((*p, *quat_random(rng), t["id"]))
                    break
    if added:
        A = np.array(added, float)
        I = np.vstack([I, A])
        tid = I[:, 7].astype(int)
        reff = np.array([tmap[t]["r_eff"] if t in tmap else 2.5 for t in tid])
        comp = np.array([tmap[t]["compartment"] if t in tmap else "" for t in tid])
        for c in comps:
            if c in stats:
                stats[c][0] = int((comp == c).sum())
    movable = np.isin(comp, list(comps))
    P = I[:, :3].copy()
    rcut = 2 * float(np.percentile(reff, 99.5))  # pair search radius; the rare huge molecules were placed first
    for it in range(iters):
        tree = cKDTree(P)
        pairs = tree.query_pairs(rcut, output_type="ndarray")
        if not len(pairs):
            break
        a, b = pairs[:, 0], pairs[:, 1]
        d = P[b] - P[a]
        dist = np.linalg.norm(d, axis=1) + 1e-9
        ov = reff[a] + reff[b] - dist
        m = ov > 0
        if not m.any():
            break
        a, b, d, dist, ov = a[m], b[m], d[m], dist[m], ov[m]
        u = d / dist[:, None]
        ma, mb = movable[a], movable[b]
        wa = np.where(ma & mb, 0.5, np.where(ma, 1.0, 0.0))
        wb = np.where(ma & mb, 0.5, np.where(mb, 1.0, 0.0))
        disp = np.zeros_like(P)
        np.add.at(disp, a, -u * (ov * wa * 0.6)[:, None])
        np.add.at(disp, b, u * (ov * wb * 0.6)[:, None])
        mv = np.where(np.linalg.norm(disp, axis=1) > 1e-6)[0]
        newP = P[mv] + disp[mv]
        ok = np.zeros(len(mv), bool)
        for c in comps:
            sel = comp[mv] == c
            if sel.any():
                ok[sel] = reg.comp_ok_vec(c, newP[sel], reff[mv][sel])
        P[mv[ok]] = newP[ok]
        if it % 10 == 0 or it == iters - 1:
            log(f"    relax {it + 1}/{iters}: {m.sum()} overlapping pairs, mean overlap {ov.mean():.2f} nm")
    I[:, :3] = P
    log(f"  relax: added {len(added)} molecules to reach target densities")
    return [tuple(row) for row in I]


def quat_to_matrix(q) -> list:
    x, y, z, w = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
