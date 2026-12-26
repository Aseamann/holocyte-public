"""Large protein structures inside the bacteria that holocyte/pack.py builds, set by the [skeleton] table of a config.

mreb   Double filaments just under the inner membrane (Thermotoga). The cell's own count of MreB sets their length.
core   The rod inside the attachment tip of Mycoplasma pneumoniae: a button, two plates and a bowl. The plates have the
       size and repeats measured in frozen cells, and hold the copies the proteome gives.

Everything here is laid before the crowd, so nothing else overlaps it, and each copy laid leaves the loose pool.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from . import strands as ST

ROOT = Path(__file__).resolve().parents[1]


def _quat(m):
    return Rotation.from_matrix(m).as_quat()


class Skeleton:
    def __init__(self, cfg: dict, cell: dict, manifest: dict, lib: dict, log=print):
        self.cfg, self.cell, self.log = cfg, cell, log
        self.entries = {e["locus"]: e for e in manifest["entries"] if e.get("locus")}
        self.lib = lib
        self.filaments, self.places, self.record = [], {}, {}

    def pack(self, types, inst, grid, rnd, stats) -> dict:
        """Lay everything. Returns how many instances of each type are now placed."""
        by = {t["locus"]: t for t in types if t["locus"]}
        self.laid = defaultdict(int)
        rng = np.random.default_rng(self.cfg.get("seed", 5))

        def put(t, p, m, r=None):
            inst.append((*[float(v) for v in p], *[float(v) for v in _quat(m)], t["id"]))
            q = p + m @ np.array(t["centroid"])
            grid.add(tuple(float(v) for v in q), r or t["r_eff"])
            t["anchored"] = True
            self.laid[t["id"]] += 1
            stats[t["compartment"]][0] += 1
            stats[t["compartment"]][1] += 1
        if "mreb" in self.cfg:
            self.mreb(self.cfg["mreb"], by, put, rng)
        if "core" in self.cfg:
            self.core(self.cfg["core"], by, put, rng, grid)
        return self.laid

    # ---- MreB
    def _onto(self, t, chain):
        """Rotation and shift from this type's own frame onto one chain of the double filament."""
        e = self.entries[t["locus"]]
        with np.load(Path(self.lib["_dir"]) / f"{e['accession']}.npz") as z:
            res, num = z["residue"][:, :3].astype(float), z["resi"].astype(int)
        seq = "".join(e["sequence"][k - 1] for k in num)
        r, shift, rms, n = ST._fit((seq, res), chain)
        return r, shift, rms, n

    def mreb(self, c, by, put, rng):
        pair, step, info = ST.mreb_chains(ROOT / "data/cache/anatomy")
        kinds = [by[k] for k in c["loci"]]
        poses = {t["id"]: [self._onto(t, ch) for ch in pair] for t in kinds}
        worst = max(p[2] for v in poses.values() for p in v)
        pool = [t for t in kinds for _ in range(round(t["copies"]))]
        rng.shuffle(pool)
        rows = len(pool) // 2
        per = round(c["length"] / step)
        n = max(1, round(rows / per))
        R = self.cell["radius"] - self.cell["membrane_thickness"] - info["loop"] + .8
        h = self.cell["length"] / 2 - 40
        k = 0
        for i in range(n):
            m = rows // n + (i < rows % n)
            x = -h + (i + .5 + rng.uniform(-.2, .2)) * 2 * h / n
            a0, tilt = rng.uniform(0, 2 * math.pi), math.tan(math.radians(rng.normal(0, 5)))
            s = (np.arange(m) - m / 2) * step
            path = np.column_stack([x + s * tilt, R * np.cos(a0 + s / R), R * np.sin(a0 + s / R)])
            for q, z in zip(path, np.gradient(path, axis=0)):
                z = z / np.linalg.norm(z)
                out = np.array([0, q[1], q[2]])
                out -= z * (out @ z)
                out /= np.linalg.norm(out)
                frame = np.stack([out, np.cross(z, out), z], 1)
                for ch in range(2):
                    t = pool[k]
                    r, shift, _, _ = poses[t["id"]][ch]
                    put(t, q + frame @ shift, frame @ r)
                    k += 1
            self.filaments.append(path)
        for t in kinds:
            t["note"] = c["note"]
            t["provenance"]["placement"] = c["placement"]
            t["compartment"], t["color"] = "cytoskeleton", c["color"]
        self.record["mreb"] = dict(filaments=n, length_nm=round(rows * step), copies=k, step_nm=step, radius=round(R, 1), fit_rms_nm=worst,
                                   middle=[[round(float(v), 1) for v in f[len(f) // 2]] for f in self.filaments])
        self.log(f"  skeleton: {k} MreB in {n} double filaments, {rows * step:.0f} nm in all, fit {worst:.2f} nm")

    # ---- the core of the Mycoplasma tip
    def core(self, c, by, put, rng, grid):
        """Along +x: bowl, back part of the plates, a bend, front part of the plates, button."""
        front = np.array([c["front"], 0, 0.])
        bend = math.radians(c["bend"])
        self.places["core"] = [front[0] - 150, 0, 0]
        count = {}

        def plate(p, y0):
            """One plate: rows of molecules, `repeat` apart along the core and spread over its width and thickness."""
            t = by[p["locus"]]
            room = round(t["copies"])
            L1, L2 = p["length"]
            nx = int((L1 + L2) / p["repeat"])
            nz = max(1, int(round(room / nx / p["layers"])))
            made = 0
            for i in range(nx):
                d = (i + .5) * p["repeat"]                # distance back from the front end of the plate
                for ly in range(p["layers"]):
                    for iz in range(nz):
                        if made == room:
                            break
                        z = ((iz + .5) / nz - .5) * p["width"] + (.25 if (i + ly) % 2 else -.25) * p["width"] / nz
                        y = ((ly + .5) / p["layers"] - .5) * p["thickness"]
                        a = 0 if d < L1 else -bend
                        base = front - [d, 0, 0] if d < L1 else front - [L1, 0, 0] - (d - L1) * np.array([math.cos(bend), math.sin(bend), 0])
                        turn = Rotation.from_euler("z", -a).as_matrix()
                        pos = base + turn @ np.array([0, y0 + y, z]) + rng.normal(0, .5, 3)
                        spin = Rotation.from_euler("x", rng.integers(4) * 90, degrees=True).as_matrix()
                        axis = self._long(t)              # long axis of the model along the core
                        put(t, pos, turn @ spin @ axis, min(t["r_eff"], p["repeat"] * .5))
                        made += 1
            count[p["locus"]] = made
            t["note"] = p["note"]
            return made, nx * p["layers"] * nz

        gap = c["gap"]
        thin, thick = c["thin"], c["thick"]
        plate(thin, (gap + thin["thickness"]) / 2)
        plate(thick, -(gap + thick["thickness"]) / 2)

        def fill(rule, inside, label):
            """Copies of several proteins at random inside a shape, clear of what is there."""
            pool = [by[k] for k in rule["loci"] for _ in range(round(by[k]["copies"]))]
            pool.sort(key=lambda t: -t["r_eff"])
            made = 0
            for t in pool:
                for _ in range(4000):
                    p = inside()
                    if grid.free(tuple(p), t["r_eff"], slack=.8):
                        put(t, p - (m := Rotation.random(random_state=rng).as_matrix()) @ np.array(t["centroid"]), m)
                        made += 1
                        break
            count[label] = [made, len(pool)]
            for k in rule["loci"]:
                by[k]["note"] = rule["note"]

        b = c["button"]
        bc = front + [b["size"][0] / 2 + 1, 0, 0]

        def in_button():
            while True:
                u = rng.uniform(-1, 1, 3)
                if u @ u <= 1:
                    return bc + u * np.array(b["size"]) / 2
        fill(b, in_button, "button")
        w = c["bowl"]
        L1, L2 = thick["length"]
        back = front - [L1, 0, 0] - L2 * np.array([math.cos(bend), math.sin(bend), 0])
        axis = np.array([math.cos(bend), math.sin(bend), 0])      # opens toward the plates
        frame = np.stack([axis, np.cross([0, 0, 1.], axis), [0, 0, 1.]], 1)

        def in_bowl():
            """Half a thick shell, open toward the plates."""
            while True:
                u = rng.normal(0, 1, 3)
                u /= np.linalg.norm(u)
                if u[0] > .15:
                    continue
                r = w["radius"] - w["thickness"] * rng.random()
                return back + frame @ (u * r + [w["radius"] * .1, 0, 0])
        fill(w, in_bowl, "bowl")
        # A clear zone around the core keeps ribosomes and DNA out, as in frozen cells.
        self.clear = dict(front=front, bend=bend, L1=L1, L2=L2, half=np.array([(gap + thin["thickness"] + thick["thickness"]) / 2, thin["width"] / 2]) + c["clear"],
                          bowl=back + axis * w["radius"] * .1, r=w["radius"] + 8)
        self.record["core"] = dict(count, front=[round(float(v), 1) for v in front], back=[round(float(v), 1) for v in back - axis * w["radius"] * .9],
                                   length_nm=round(float(np.linalg.norm(bc + [b["size"][0] / 2, 0, 0] - back + axis * w["radius"] * .9)), 1))
        self.log(f"  core: {count}, {self.record['core']['length_nm']} nm long")

    def _long(self, t):
        e = self.entries[t["locus"]]
        s = np.array(self.lib[e["accession"]]["spheres"])[:, :3]
        _, v = np.linalg.eigh(np.cov((s - s.mean(0)).T))
        x = v[:, -1]
        y = np.cross([0, 0, 1.], x) if abs(x[2]) < .9 else np.cross([0, 1., 0], x)
        y /= np.linalg.norm(y)
        return np.stack([x, y, np.cross(x, y)])           # rows: the long axis becomes +x

    def blocked(self, p, r, kind) -> bool:
        """The pale zone around the Mycoplasma core holds no ribosomes and no DNA."""
        if not hasattr(self, "clear") or kind not in ("nucleoid", "ribosome"):
            return False
        c = self.clear
        d = np.asarray(p, float) - c["front"]
        if d[0] < -c["L1"]:
            q = d + [c["L1"], 0, 0]
            a = np.array([math.cos(c["bend"]), math.sin(c["bend"])])
            x, y = -(q[0] * a[0] + q[1] * a[1]), -q[0] * a[1] + q[1] * a[0]
            inside = 0 <= x < c["L2"]
        else:
            y, inside = d[1], True
        return bool(inside and abs(y) < c["half"][0] + r and abs(d[2]) < c["half"][1] + r) or bool(np.linalg.norm(p - c["bowl"]) < c["r"] + r)
