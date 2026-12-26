#!/usr/bin/env python3
"""Checks a process (molecules that do their job) in a real browser: E. coli's flagellar motor.

Reads the poses the page draws, at chosen moments, and compares them with what was measured: which way the motor and
the filaments turn, how fast, that nothing comes apart, that the bearing stands still, and that a pause stops it.
Usage: python scripts/check_process.py [output folder for pictures]
Needs a real graphics card, or the speed check fails: HOLOCYTE_CDP=http://127.0.0.1:9222 uses a browser that is already open.
"""
import os
import sys
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright

PORT = os.environ.get("HOLOCYTE_PORT", "8765")
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else None
READY = "window.cellviewer?.scene && document.getElementById('loading').classList.contains('done')"
POSES = """t => { const c=cellviewer, s=c.scene; if (t!=null) { c.PROC.turns=t; c.stepProcess(0); }
  const of=i=>{ const a=s.typeStart[i]; return Array.from(s.inst.slice(8*a,8*(a+s.types[i].placed))); };
  return s.types.map((t,i)=>[t,i]).filter(([t])=>['Flagellar motor','Flagella'].includes(t.display_group))
    .map(([t,i])=>({name:t.name, type:i, rows:of(i)})); }"""
failures = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        failures.append(what)


def turn(a, b, axis):
    """Signed turn in degrees about axis that takes quaternion a to b."""
    x, y, z, w = b
    ax, ay, az, aw = -a[0], -a[1], -a[2], a[3]
    q = np.array([w * ax + x * aw + y * az - z * ay, w * ay - x * az + y * aw + z * ax, w * az + x * ay - y * ax + z * aw, w * aw - x * ax - y * ay - z * az])
    q = q if q[3] >= 0 else -q
    return np.degrees(2 * np.arctan2(q[:3] @ axis, q[3]))


def parts(page, t):
    out = {}
    for p in page.evaluate(POSES, t):
        out.setdefault(p["name"], []).append(np.array(p["rows"]).reshape(-1, 8))
    return out


with sync_playwright() as pw:
    cdp = os.environ.get("HOLOCYTE_CDP")
    browser = pw.chromium.connect_over_cdp(cdp) if cdp else pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
    for name, size, phone in [("desktop", (1400, 900), False), ("phone", (390, 844), True)]:
        ctx = browser.new_context(viewport=dict(width=size[0], height=size[1]), is_mobile=phone, has_touch=phone)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('holocyte-tour-v1','1')")
        page.goto(f"http://127.0.0.1:{PORT}/#ecoli")
        page.wait_for_function(READY, timeout=120000)
        proc = page.evaluate("()=>cellviewer.scene.json.process")
        at_rest = parts(page, None)
        print(f"== {name}")
        check(page.locator(".procList [data-proc]").count() >= 1, "the panel offers the process")
        page.evaluate("()=>document.querySelector('.procList [data-proc]').click()")
        page.wait_for_timeout(300)
        check(page.locator("#proc").is_visible(), "its card opens")
        check("times slower" in page.locator("#pcRate").inner_text(), "the card says how much it is slowed")
        plain = page.locator("#pcText").inner_text()
        page.evaluate("()=>cellviewer.setMode(false,false)")
        check(page.locator("#pcText").inner_text() != plain and "Slowed" in page.locator("#pcRate").inner_text(), "its words follow the Normal and Advanced switch")
        page.evaluate("()=>cellviewer.setMode(true,false)")
        page.wait_for_timeout(9000)      # detail streams in first, and a slow frame skips time rather than jump
        a = page.evaluate("()=>[cellviewer.PROC.turns,performance.now()]")
        page.wait_for_timeout(2500)
        b = page.evaluate("()=>[cellviewer.PROC.turns,performance.now()]")
        rate = ((b[0] - a[0]) % 1) / (b[1] - a[1]) * 1000 * proc["slow"]
        check(abs(rate / proc["rate"] - 1) < .12, f"it runs at {rate:.0f} turns a second once slowing is undone, {proc['rate']:.0f} measured")
        page.click("#pcPlay")
        a = page.evaluate("()=>cellviewer.PROC.turns")
        page.wait_for_timeout(700)
        check(a == page.evaluate("()=>cellviewer.PROC.turns"), "pause stops it")

        if not phone:
            out = np.array(proc["out"])
            p0, p1 = parts(page, .10), parts(page, .11)
            d = [turn(p0["Rotor ring"][0][i, 3:7], p1["Rotor ring"][0][i, 3:7], out[i]) for i in range(len(out))]
            check(np.allclose(d, 3.6, atol=.05), "the rotor turns counterclockwise seen from outside the cell")
            for part in ("Rotor base and export gate", "Drive rod"):
                e = [turn(p0[part][0][i, 3:7], p1[part][0][i, 3:7], out[i]) for i in range(len(out))]
                check(np.allclose(e, d, atol=.02), f"{part} turns with it")
            m0, m1 = p0["Drive unit, turning part (MotA)"][0], p1["Drive unit, turning part (MotA)"][0]
            n = len(m0) // len(out)
            e = [turn(m0[k, 3:7], m1[k, 3:7], out[k // n]) for k in range(len(m0))]
            check(np.allclose(e, -3.6 * 34 / 5, atol=.1), "the drive units turn the other way, one of five MotA for each of 34 FliG")
            check(np.allclose(m0[:, :3], m1[:, :3], atol=1e-3), "and stay where they are")
            for part in ("Bearing rings", "Drive unit, fixed part (MotB)"):
                check(np.allclose(p0[part][0], at_rest[part][0], atol=1e-4), f"{part}: stands still")

            for i, (f0, f1) in enumerate(zip(p0["Flagella"], p1["Flagella"])):
                x0, x1 = f0[:, :3], f1[:, :3]
                far = slice(len(x0) // 2, None)
                mid = x0[far, 1:].mean(0)
                # angle about the direction the filament runs in (-x): e1 = y, e2 = -z
                ang = np.unwrap(np.arctan2(-(x0[far, 2] - mid[1]), x0[far, 1] - mid[0]))
                slope = np.polyfit(-x0[far, 0], ang, 1)[0]
                pitch, wide = 2 * np.pi / abs(slope), 2 * np.hypot(*(x0[far, 1:] - mid).T).mean()
                length = np.linalg.norm(np.diff(x0, axis=0), axis=1).sum()
                if i == 0:
                    check(slope < 0, "filaments are left-handed")
                    check(abs(pitch - 2220) < 200 and abs(wide - 390) < 50 and abs(length - 7100) < 900,
                          f"corkscrew {pitch / 1000:.2f} µm per turn, {wide / 1000:.2f} µm wide, {length / 1000:.1f} µm long (2.22, 0.39, 7.1 measured)")
                    crest = lambda x: x[far][np.argmax(x[far, 1][:int(pitch / 10)]), 0]
                    check(crest(x1) < crest(x0), "waves run away from the cell")
            loose = []
            for t in np.linspace(0, .875, 8):
                p = parts(page, float(t))
                for hook, fil in zip(p["Hook"], p["Flagella"]):
                    line = np.concatenate([hook[:, :3], fil[:, :3]])
                    loose.append(np.linalg.norm(np.diff(line, axis=0), axis=1))
                ends = np.array([np.linalg.norm(h[0, :3] - a) for h, a in zip(p["Hook"], proc["anchors"])])
                loose[-1] = np.r_[loose[-1], ends if ends.max() > 13 else []]
            loose = np.concatenate([x.ravel() for x in loose])
            check(loose.max() < 11.8, f"hook and filament stay in one piece through the turn (largest step {loose.max():.1f} nm)")
            near = []
            f = [x[:, :3] for x in parts(page, .37)["Flagella"]]
            from itertools import combinations
            for a, b in combinations(f, 2):
                near.append(min(np.linalg.norm(b - q, axis=1).min() for q in a[::4]))
            check(min(near) > 27, f"filaments never run through each other ({min(near):.0f} nm between centers, 27 nm wide)")
            q0, q1 = parts(page, 0.0), parts(page, 1.0 - 1e-9)
            same = max(np.abs(x[:, :3] - y[:, :3]).max() for k in q0 for x, y in zip(q0[k], q1[k]))
            check(same < .01, "the end of a turn meets its start")
            m = parts(page, 1.0 - 1e-9)["Drive unit, turning part (MotA)"][0]
            e = turn(q0["Drive unit, turning part (MotA)"][0][0, 3:7], m[0, 3:7], out[0])
            check(min(e % 72, 72 - e % 72) < .1, "for the five-fold drive units too")

        for i in range(4):
            page.evaluate("i=>{cellviewer.processStop(i);cellviewer.playProcess(true)}", i)
            page.wait_for_timeout(5500)
            fps = page.evaluate("""()=>new Promise(r=>{let n=0;const t0=performance.now(),f=t=>{n++;t-t0>2000?r(n/2):requestAnimationFrame(f)};requestAnimationFrame(f)})""")
            box = page.locator("#proc").bounding_box()
            fits = box["x"] >= 0 and box["x"] + box["width"] <= size[0] + 1 and box["y"] + box["height"] <= size[1] + 1
            tags = page.evaluate("()=>[...document.querySelectorAll('#labels .tag3d')].filter(e=>e.style.opacity==='1').map(e=>e.textContent)")
            check(fits and box["height"] < size[1] * .5, f"step {i + 1}: the card fits and leaves half the view free")
            check(len(tags) >= (1 if phone else 2), f"step {i + 1}: names its parts ({', '.join(tags)})")
            check(fps > 20, f"step {i + 1}: {fps:.0f} frames a second while it runs")
            if OUT:
                OUT.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(OUT / f"motor_{name}_{i + 1}.png"))
        # the far view must move as well
        far = page.evaluate("()=>{const s=cellviewer.scene;return s.types.map((t,i)=>t.display_group==='Flagella'?s.listCount[i]:0).reduce((a,b)=>a+b)}")
        check(far > 1000, f"zoomed out, the filaments are drawn from the moving pieces ({far})")
        page.click("#pcExit")
        page.wait_for_timeout(400)
        end = parts(page, None)
        check(all(np.allclose(x, y, atol=1e-4) for k in at_rest for x, y in zip(at_rest[k], end[k])), "stopping puts every part back")
        check(not page.locator("#proc").is_visible(), "and closes the card")
        check(not errors, "no script errors" + "".join("\n      " + e for e in errors[:3]))
        ctx.close()
    quiet = browser.new_context(viewport=dict(width=1200, height=800), reduced_motion="reduce")
    page = quiet.new_page()
    page.add_init_script("localStorage.setItem('holocyte-tour-v1','1')")
    page.goto(f"http://127.0.0.1:{PORT}/#ecoli")
    page.wait_for_function(READY, timeout=120000)
    page.evaluate("()=>document.querySelector('.procList [data-proc]').click()")
    page.wait_for_timeout(600)
    check(page.evaluate("()=>!cellviewer.PROC.playing"), "it waits to be started for readers who asked for less motion")
    quiet.close()
    browser.close()
print(f"{len(failures)} failures")
sys.exit(bool(failures))
