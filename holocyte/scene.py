"""Scene export (docs/SCENE_FORMAT.md): scene.json + shapes.bin + instances.bin."""
from __future__ import annotations

import array
import colorsys
import json
import math
import random
import sys
from pathlib import Path

from . import pack as P
from . import shapes as SH
from . import bacterial as SK
from . import toga as TG
from .http import CachedClient
import numpy as np

# Bump when the pipeline changes what a scene contains (shown in the viewer's corner).
SCENE_VERSION = "1.2"

# hue ranges (degrees) per compartment, Goodsell-like palette
HUES = {
    "golgi": (30, 48), "nucleoplasm": (248, 282), "cytoplasm": (195, 265), "nucleoid": (22, 38), "ribosome": (318, 338),
    "membrane": (85, 140), "attachment_organelle_membrane": (0, 14),
    "attachment_organelle": (8, 22), "lipoprotein": (40, 56), "surface": (40, 56),
    "membrane_peripheral": (160, 185), "dna": (48, 52),
    "periplasm": (150, 178), "toga": (8, 26), "cell_wall": (70, 80), "flagellum": (285, 300), "spacer": (330, 350),
    "z_disk": (172, 188), "m_band": (295, 318), "lysosome": (2, 20), "endosome": (168, 190), "peroxisome": (78, 112),
    "coated_vesicle": (268, 290), "caveola": (322, 338), "joint": (356, 372), "dyad": (92, 120),
}

CATEGORIES = [  # first keyword match wins
    ("Glycolysis", "metabolism"), ("Pyruvate", "metabolism"), ("Oxidoreductase", "metabolism"),
    ("Transferase", "metabolism"), ("Hydrolase", "metabolism"), ("Lyase", "metabolism"),
    ("Isomerase", "metabolism"), ("Ligase", "metabolism"),
    ("Protein biosynthesis", "translation"), ("Ribosomal protein", "translation"),
    ("tRNA processing", "translation"), ("Aminoacyl-tRNA synthetase", "translation"),
    ("Transcription", "transcription"), ("DNA replication", "DNA"), ("DNA repair", "DNA"),
    ("DNA-binding", "DNA"), ("Chaperone", "folding"), ("Protease", "folding"),
    ("Transport", "transport"), ("Cell adhesion", "adhesion"), ("Virulence", "adhesion"),
    ("Cell division", "division"),
]


RIBOSOMES = ("7P6Z", "4Y4P")


def category(e: dict) -> str:
    kws = set(e.get("keywords", []))
    for k, c in CATEGORIES:
        if k in kws:
            return c
    return "other"


def color_for(comp: str, rnd: random.Random) -> list[float]:
    lo, hi = HUES.get(comp, (200, 260))
    h = rnd.uniform(lo, hi) / 360.0
    l = rnd.uniform(0.52, 0.74)
    s = rnd.uniform(0.38, 0.62)
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return [round(r, 3), round(g, 3), round(b, 3)]


def r_eff(shape: dict) -> float:
    """Collision radius: blend of volume-equivalent and gyration-based radii."""
    sph = shape["spheres"]
    n = shape.get("n_residues") or 0
    nn = shape.get("n_nucleotides") or 0
    if n:
        vol = (n - nn) * 0.135 + nn * 0.30
        r_vol = (3 * vol / (4 * math.pi)) ** (1 / 3)
    else:
        r_vol = sph[0][3]
    cx = sum(s[0] for s in sph) / len(sph)
    cy = sum(s[1] for s in sph) / len(sph)
    cz = sum(s[2] for s in sph) / len(sph)
    rg = math.sqrt(sum((s[0] - cx) ** 2 + (s[1] - cy) ** 2 + (s[2] - cz) ** 2 + 0.6 * s[3] ** 2
                       for s in sph) / len(sph))
    r_g = math.sqrt(5 / 3) * rg
    return round(max(r_vol, 0.5 * (r_vol + min(shape["radius"], r_g))), 3)


def footprint_nm2(spheres: list, frame: str) -> float:
    """Area a molecule occupies in the membrane plane (nm^2).

    Membrane-framed shapes: union-ish area of spheres crossing the bilayer core (|z| < 2.5 nm).
    Others (lipoproteins, surface): projected area of the whole shape, from its radius of gyration.
    """
    if frame == "membrane":
        a = sum(math.pi * (s[3] ** 2 - min(s[3], abs(s[2])) ** 2 * (abs(s[2]) < s[3]))
                for s in spheres if abs(s[2]) < 2.5 + s[3])
        return max(4.0, 0.7 * a)
    cx = sum(s[0] for s in spheres) / len(spheres)
    cy = sum(s[1] for s in spheres) / len(spheres)
    rg2 = sum((s[0] - cx) ** 2 + (s[1] - cy) ** 2 + 0.6 * s[3] ** 2 for s in spheres) / len(spheres)
    return max(4.0, math.pi * 1.25 * rg2)


def densify_membrane(types: list, shapes: list, cell: dict, mcfg: dict, log=print) -> None:
    """Scale membrane copy numbers up to a target area occupancy (in place).

    Whole-cell proteomics under-samples hydrophobic membrane proteins, and the volume-derived total
    leaves the bilayer far emptier than measured membranes, which are roughly 20 to 30% protein by
    area (Dupuy and Engelman 2008, PNAS 105:2848; Mycoplasma membranes are protein-rich, about
    2:1 protein:lipid by mass, Razin 1998). Relative abundances within each group are kept.
    """
    if not mcfg:
        return
    R, L = cell["radius"], cell["length"]
    area = 2 * math.pi * R * L + 4 * math.pi * R * R
    groups = {"embedded": ("membrane", "attachment_organelle_membrane"),
              "surface": ("lipoprotein", "surface")}
    for g, comps in groups.items():
        target = mcfg.get(f"target_{g}_area_fraction")
        if not target:
            continue
        sel = [t for t in types if t["compartment"] in comps]
        occ = 0.0
        for t in sel:
            sph = shapes[t["sphere_offset"]:t["sphere_offset"] + t["sphere_count"]]
            t["footprint_nm2"] = round(footprint_nm2(sph, t["frame"]), 1)
            occ += t["copies"] * t["footprint_nm2"]
        k = target * area / occ if occ else 1.0
        log(f"membrane {g}: occupancy {occ / area:.1%} of {area:,.0f} nm2 -> x{k:.2f} to reach {target:.0%}")
        if k <= 1.0:
            continue
        for t in sel:
            t["copies"] = round(t["copies"] * k, 1)
            t["provenance"]["copies"] += (f"; scaled x{k:.2f} to {target:.0%} membrane area occupancy "
                                          "(proteomics under-samples membrane proteins)")


def build_scene(manifest: dict, lib: dict, cfg: dict, out_dir: Path, log=print) -> dict:
    LOD = {"residue": [], "atom": []}
    lod_off = {"residue": 0, "atom": 0}

    def add_lods(t: dict, lv: dict | None, coarse: np.ndarray | None):
        """Append a type's residue and atom spheres (same local frame as its coarse shape);
        types without them reuse the coarse spheres."""
        t["lod"] = {}
        for name in ("residue", "atom"):
            arr = lv[name] if lv is not None else coarse
            if arr is None or not len(arr):
                arr = coarse if coarse is not None else np.zeros((0, 5), np.float32)
            LOD[name].append(np.asarray(arr, np.float32))
            t["lod"][name] = [lod_off[name], int(len(arr))]
            lod_off[name] += int(len(arr))

    rnd = random.Random(cfg["packing"]["seed"])
    types, shapes = [], []
    offset = 0
    if cfg.get("toga"):
        root = Path(__file__).resolve().parents[1]
        TG.assemble(manifest, lib, cfg, CachedClient(root / cfg["paths"]["cache"], offline=cfg.get("offline", False)), log)
    entries = [e for e in manifest["entries"] if e["localization"]["compartment"] != "ribosome" and not e["abundance"].get("in_complex")]
    entries += manifest.get("complexes", [])
    scale = 1.0
    total = sum(e["abundance"]["copies_per_cell"] or 0 for e in entries)
    cap = cfg["packing"].get("max_instances") or 0
    if cap and total > cap:
        scale = cap / total
        log(f"Scaling copy numbers by {scale:.3f} to cap {cap} instances")
    for e in entries:
        eid = e.get("accession") or e["id"]
        sh = lib.get(eid)
        if not sh:
            continue
        comp = e.get("localization", {}).get("compartment") or e.get("compartment")
        if e.get("kind") == "complex":
            comp_c = "ribosome" if e["structure"]["id"] in RIBOSOMES or comp not in HUES else comp
        else:
            comp_c = comp
        copies = (e["abundance"]["copies_per_cell"] or 0) * scale
        if e.get("kind") != "complex":
            copies /= e["structure"].get("oligomer") or 1  # one assembly stands for all its chains
        if copies < 0.5:
            continue
        sph = sh["spheres"]
        cx = sum(s[0] for s in sph) / len(sph)
        cy = sum(s[1] for s in sph) / len(sph)
        cz = sum(s[2] for s in sph) / len(sph)
        st = e["structure"]
        t = {
            "id": len(types), "name": e["name"], "gene": e.get("gene") or e.get("locus", ""),
            "locus": e.get("locus", ""), "uniprot": e.get("accession", ""),
            "kind": "complex" if e.get("kind") == "complex" else (
                "membrane_protein" if comp in ("membrane", "attachment_organelle_membrane") else
                "lipoprotein" if comp == "lipoprotein" else "protein"),
            "compartment": comp, "category": "translation" if comp_c == "ribosome" else category(e),
            "color": color_for(comp_c, rnd), "radius": sh["radius"], "r_eff": r_eff(sh),
            "sphere_offset": offset, "sphere_count": len(sph),
            "copies": round(copies, 1), "placed": 0,
            "confidence": st.get("confidence", 0.0),
            "structure": {k: st[k] for k in ("source", "id", "chain", "version", "method",
                                              "resolution_A", "mean_plddt", "coverage", "oligomer", "oligomeric_state", "iptm", "assembly", "state_source") if k in st},
            "frame": sh["frame"], "orientation": sh.get("orientation"),
            "placeholder": sh.get("placeholder", False),
            **({"components": e["components"]} if e.get("components") else {}),
            "provenance": {
                "copies": e["abundance"]["source"],
                "localization": e.get("localization", {}).get("source", e.get("provenance", {}).get("definition", "")),
                "structure": f"{st.get('source')} {st.get('id', '')}".strip(),
            },
            "centroid": [round(cx, 3), round(cy, 3), round(cz, 3)],
        }
        lv = SH.load_levels(lib["_dir"], eid) if "_dir" in lib else None
        add_lods(t, lv, np.array(sph, np.float32))
        types.append(t)
        shapes += sph
        offset += len(sph)

    densify_membrane(types, shapes, manifest["cell"], cfg.get("membrane", {}), log)

    # DNA segment type: 5 beads along local Z, 10.2 nm (30 bp)
    pk = cfg["packing"]
    seg_bp = pk["dna_segment_bp"]
    seg_len = seg_bp * 0.34
    nb = 5
    dna_sph = [[0.0, 0.0, (i - (nb - 1) / 2) * seg_len / nb, 1.05, 4] for i in range(nb)]
    dna = {"id": len(types), "name": "Chromosomal DNA (30 bp segment)", "gene": "", "locus": "",
           "uniprot": "", "kind": "dna", "compartment": "nucleoid", "category": "DNA",
           "color": [0.93, 0.80, 0.38], "radius": seg_len / 2 + 1.05, "r_eff": 2.2,
           "sphere_offset": offset, "sphere_count": nb, "copies": 0, "placed": 0, "confidence": 1.0,
           "structure": {"source": "procedural", "id": "B-DNA coarse bead chain"},
           "frame": "segment", "orientation": None, "placeholder": False,
           "provenance": {"copies": f"genome {pk['dna_bp']} bp / {seg_bp} bp per segment",
                          "localization": "nucleoid, confined worm-like chain (persistence 50 nm)",
                          "structure": "procedural"}, "centroid": [0, 0, 0]}
    add_lods(dna, SH.dna_levels(seg_len, seg_bp), None)
    types.append(dna)
    shapes += dna_sph
    n_dna = pk["dna_bp"] // seg_bp

    env = None
    if cfg.get("toga"):
        env = TG.Envelope(cfg["toga"], manifest["cell"], log)
        for t, sph, lv in env.types(types, len(types), offset + nb):
            types.append(t)
            shapes += sph
            add_lods(t, lv, None)

    skel = SK.Skeleton(cfg["skeleton"], manifest["cell"], manifest, lib, log) if cfg.get("skeleton") else None
    log(f"{len(types)} types, {len(shapes)} shape spheres; packing ...")
    inst, stats = P.pack(types, manifest["cell"], seed=pk["seed"], dna_segments=n_dna,
                         dna_seg_len=seg_len, dna_type=dna["id"], log=log, envelope=env, skeleton=skel)
    for i in inst:
        types[int(i[7])]["placed"] += 1
    dna["copies"] = n_dna

    out_dir.mkdir(parents=True, exist_ok=True)
    a = array.array("f", [v for s in shapes for v in s])
    b = array.array("f", [v for i in inst for v in i])
    if sys.byteorder != "little":
        a.byteswap(); b.byteswap()
    (out_dir / "shapes.bin").write_bytes(a.tobytes())
    lods = []
    for name in ("residue", "atom"):
        arr = np.concatenate(LOD[name]).astype("<f4") if LOD[name] else np.zeros((0, 5), "<f4")
        fn = f"shapes_{name}.bin"
        arr.tofile(out_dir / fn)
        lods.append({"name": name, "file": fn, "stride": 5, "spheres": int(len(arr))})
        log(f"LOD {name}: {len(arr):,} spheres ({arr.nbytes / 1e6:.1f} MB)")
    (out_dir / "instances.bin").write_bytes(b.tobytes())
    c = manifest["cell"]
    R, L = c["radius"], c["length"]
    scene = {
        "format": "holocyte-scene", "version": 1, "scene_version": SCENE_VERSION,
        "organism": {"name": manifest["organism"]["name"], "taxid": manifest["organism"]["taxid"]},
        "units": "nm",
        "cell": {"shape": "capsule", "radius": R, "length": L,
                 "membrane_thickness": c["membrane_thickness"], "axis": c.get("axis", [1, 0, 0])},
        "bounds": [[-L / 2 - R, -R, -R], [L / 2 + R, R, R]],
        "files": {"shapes": "shapes.bin", "instances": "instances.bin"},
        "lods": lods,
        "counts": {"types": len(types), "instances": len(inst), "shape_spheres": len(shapes),
                   "expanded_spheres": sum(types[int(i[7])]["sphere_count"] for i in inst)},
        "packing": stats, "built": manifest["built"],
        "sources": {k: (v if isinstance(v, str) else {kk: vv for kk, vv in v.items()
                                                       if isinstance(vv, (str, int, float))})
                    for k, v in manifest["sources"].items()},
        "types": types,
    }
    if skel:
        scene["skeleton"] = skel.record
    if env:
        env.describe(scene, types, inst)
    (out_dir / "scene.json").write_text(json.dumps(scene, separators=(",", ":")))
    return scene
