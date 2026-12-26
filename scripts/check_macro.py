#!/usr/bin/env python3
"""Rule V19: the large structures lie where they can. Reads the layout the viewer drew, in a real page.

    HOLOCYTE_PORT=8766 python3 scripts/check_macro.py [cell ...]

Tracks, sacs, joints and calcium stores are laid out once, in viewer.js (layMacro), and both the whole-cell
picture and the molecules are made from that layout. So checking the layout checks both.
"""
import json
import os
import sys
from pathlib import Path

from check_scene_review import INIT, VIEWER_URL, sync_playwright

VIEWER = Path(__file__).resolve().parents[1] / "viewer"

MEASURE = """() => {
  const s = cellviewer.scene, g = s.ctx.geo, m = g.macro, M = s.json.context.macro, SH = g.SH, bad = [];
  const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k], len = (v) => Math.hypot(...v);
  const lo = s.ctx.boxLo, hi = s.ctx.boxHi, boxed = (p, e) => p.every((v, i) => v > lo[i] - e && v < hi[i] + e);
  const rod = (p, c, d, h) => { const v = add(p, c, -1), t = Math.max(-h, Math.min(h, v[0] * d[0] + v[1] * d[1] + v[2] * d[2])); return len(add(v, d, -t)); };
  const mito = g.rod ? [] : g.mito;
  // 1. tracks
  const mt = m.lines.filter((l) => l.k === 'mt'); let n = 0, um = 0;
  const hit = { 'the nucleus': 0, 'the cell surface': 0, 'a mitochondrion': 0, 'a small body': 0 };
  for (const l of mt) l.P.forEach((p, j) => {
    um += .025; if (j % 4) return; n++;
    if (SH.nucDepth(p) > -12) hit['the nucleus']++;
    if (SH.cellDepth(p) < 12 && !boxed(p, 5)) hit['the cell surface']++;
    if (mito.some((q) => !q.region && rod(p, q.p, q.d, Math.max(0, q.L / 2 - q.r)) < q.r + 8)) hit['a mitochondrion']++;
    if (m.bods.some((b) => Math.abs(b.p[0] - p[0]) < 400 && len(add(b.p, p, -1)) < b.r + 8)) hit['a small body']++;
  });
  for (const [k, v] of Object.entries(hit)) if (v > n * .001) bad.push(`tracks run into ${k} at ${v} of ${n} points`);
  const T = M.microtubules;
  if (T) {
    if (mt.length < 20) bad.push(`only ${mt.length} microtubules`);
    if (T.total_um && Math.abs(um / T.total_um - 1) > .1) bad.push(`${um.toFixed(0)} um of microtubules, ${T.total_um} asked for`);
    if (T.um_per_um3) { const v = um / T.um_per_um3, all = s.json.context.shape ? 4.19 * g.R[0] * g.R[1] * g.R[2] / 1e9 : 0; if (v < 20 || (all && v > all * 1.6)) bad.push(`microtubules for ${v.toFixed(0)} um3 of cytoplasm in a cell of about ${all.toFixed(0)}`); }
    if (M.region_mt && !mt.some((l) => l.region)) bad.push('the microtubule in the detailed region does not go on outside it');
  }
  // 2. small bodies
  let out = 0, touch = 0;
  m.bods.forEach((b, i) => {
    if (SH.nucDepth(b.p) > -b.r || SH.cellDepth(b.p) < b.r * .9) out++;
    if (m.bods.some((c, j) => j > i && Math.abs(c.p[0] - b.p[0]) < 900 && len(add(c.p, b.p, -1)) < b.r + c.r)) touch++;
  });
  if (out) bad.push(`${out} of ${m.bods.length} small bodies reach into the nucleus or out of the cell`);
  if (touch) bad.push(`${touch} small bodies overlap`);
  for (const B of M.bodies || []) if (!m.bods.some((b) => b.kind === B.kind)) bad.push(`no ${B.kind} was placed`);
  if (M.centrosome && !m.cent) bad.push('no room was found for the centrosome');
  // 3. joints face a neighbor
  const belts = (M.joints || []).filter((j) => j.belt_nm).map((j) => j.belt_nm[1]);
  if (belts.length) {
    const top = g.cc[1] + g.R[1] - Math.max(...belts), k = m.plaques.filter((q) => q.kind === 'desmosome' && (q.p[1] > top || Math.abs(q.n[1]) > .6)).length;
    if (k) bad.push(`${k} desmosomes on the top or the foot of a standing cell`);
  }
  for (const J of M.joints || []) if (!m.plaques.some((q) => q.kind === J.kind)) bad.push(`no ${J.kind} was placed`);
  const off = m.plaques.filter((q) => Math.abs(SH.cellDepth(q.p)) > 6).length;
  if (off) bad.push(`${off} joints float off the membrane`);
  // 4. calcium stores keep the measured gap
  if (M.dyads) {
    const w = m.sacs.map((q) => g.tt.near(q.p) - M.dyads.half_thickness_nm - M.dyads.gap_nm), far = w.filter((d) => d < -2 || d > 8).length;
    if (!w.length) bad.push('no calcium store was placed');
    if (far > w.length * .02) bad.push(`${far} of ${w.length} calcium stores miss the ${M.dyads.gap_nm} nm gap`);
  }
  // 5. a button for everything that was laid out
  const D = s.destinations, need = [];
  if (mt.length) need.push('microtubule'); if (m.cent) need.push('centrosome'); if (M.yarn) need.push('filament'); if (M.lamina) need.push('lamina');
  if (m.sacs.length) need.push('store'); if (m.lines.some((l) => l.k === 'actin' && !l.core)) need.push('bundle'); if (m.lines.some((l) => l.core)) need.push('core');
  for (const q of new Set(m.plaques.map((q) => 'joint:' + q.kind))) need.push(q);
  for (const b of new Set(m.bods.map((b) => b.kind))) need.push(b);
  if (M.pits?.caveola) need.push('caveola');
  const lost = need.filter((k) => !D.has(k));
  if (lost.length) bad.push(`no button for ${lost.join(', ')}`);
  return { bad, note: `${mt.length} microtubules, ${um.toFixed(0)} um, ${m.bods.length} small bodies, ${m.plaques.length} joints, ${m.sacs.length} stores, ${need.length} buttons` };
}"""

# Hand-built and bacterial cells keep theirs in the scene. A button or a stop has to lead there.
OTHER = dict(neuron=["axon", "coated_vesicle"], plant=["peroxisome"], ecoli=[], tmaritima=["cytoskeleton"], mpneumoniae=[])
STOPS = dict(neuron=["Along the axon"], plant=["A peroxisome"], ecoli=["The frame under the skin", "The ring that splits the cell"],
             tmaritima=["The frame under the skin", "Two rows of MreB"], mpneumoniae=["The rod in the tip"])


def main():
    entries = [e for e in json.loads((VIEWER / "scenes.json").read_text())["scenes"] if (VIEWER / e["path"] / "scene.json").is_file()]
    if sys.argv[1:]:
        entries = [e for e in entries if e["id"] in sys.argv[1:]]
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp) if (cdp := os.environ.get("HOLOCYTE_CDP")) else p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        for e in entries:
            for path in [s["path"] for s in e.get("states", [])] or [e["path"]]:
                name = f"{e['id']} {Path(path).name}" if e.get("states") else e["id"]
                scene = json.loads((VIEWER / path / "scene.json").read_text())
                if not (scene.get("context") or {}).get("macro") and e["id"] not in OTHER:
                    print(f"{name}: no large structures laid out, see V18")
                    continue
                page = browser.new_page(viewport=dict(width=700, height=460))
                errors = []
                page.on("pageerror", lambda x: errors.append(str(x)))
                page.add_init_script(INIT)
                page.goto(f"{VIEWER_URL}/?notour=1&ui=advanced&q=low&scene={path.rstrip('/')}/#{e['id']}")
                page.wait_for_function("window.cellviewer?.scene?.destinations?.size>0", timeout=180000)
                if (scene.get("context") or {}).get("macro"):
                    page.wait_for_function("!!cellviewer.scene.ctx?.geo?.macro", timeout=120000)
                    r = page.evaluate(MEASURE)
                else:
                    r = page.evaluate("""([keys, stops]) => { const c = cellviewer, bad = keys.filter((k) => !c.scene.destinations.has(k)).map((k) => 'no button for ' + k);
                      c.ctStart(); const t = c.CT.stops.map((s) => s.title); ctExit.click();
                      return { bad: [...bad, ...stops.filter((s) => !t.includes(s)).map((s) => 'no tour stop ' + s)], note: t.length + ' tour stops' }; }""", [OTHER[e["id"]], STOPS[e["id"]]])
                for x in r["bad"] + [f"page error: {x}" for x in errors]:
                    failed += 1
                    print(f"  FAIL V19 {name}: {x}")
                print(f"{name}: {r['note']}", flush=True)
                page.close()
        if not cdp:
            browser.close()
    print("large structures: " + (f"{failed} failures" if failed else "all pass"))
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
