"""Check real ER and Golgi buttons and membrane picks against the local viewer.

Run with Playwright, NumPy and SciPy. Optional arguments after the output folder
select cells, e.g. python scripts/check_membrane_seams.py /tmp/seams tcell lung
"""
from pathlib import Path
import sys

import numpy as np
from playwright.sync_api import sync_playwright
from scipy.spatial import cKDTree

from check_molecular_clicks import PIXELS
from check_scene_review import VIEWER_URL, all_cells, INIT, DRAW


# Test the patches returned by the workers, before carving around proteins.
# A global head count cannot detect two neighbors rejecting the same strip.
# Sample both leaflets on a 1 nm grid well inside the stream's edge fade.
ER = """side => {
    const add=(a,b)=>a.map((v,i)=>v+b[i]), sub=(a,b)=>a.map((v,i)=>v-b[i]);
    const scl=(a,s)=>a.map(v=>v*s), nrm=a=>scl(a,1/Math.hypot(...a));
    const s=c.scene, {SH,erSheets}=s.ctx.geo, sh=erSheets[1], U=sh.u0;
    const off=sh.d+side*sh.w, center=add(SH.nucSurf(U),scl(U,off));
    const X=nrm([-U[2],0,U[0]]), Y=nrm(sub([0,1,0],scl(U,U[1])));
    const ms=s.streamMembranes.filter(m=>m.cap && m.conformDepth===off);
    if (ms.length<2) throw Error('Missing neighboring ER patches');
    // Keep the lipid jitter repeatable regardless of worker completion order.
    ms.sort((a,b)=>a.center[0]-b.center[0] || a.center[1]-b.center[1] || a.center[2]-b.center[2]);
    const {out}=c._dbg.lipidPoints(ms,1,()=>false,s.json.region.box,11,0.65,c._dbg.conformer(SH));
    const heads=[], probes=[];
    for (let i=0;i<out.length;i+=7) heads.push(out[i],out[i+1],out[i+2]);
    for (let i=-65;i<=65;i++) for (let j=-65;j<=65;j++) {
        const u=nrm(sub(add(center,add(scl(X,i),scl(Y,j))),SH.N.center));
        const p=add(SH.nucSurf(u),scl(u,off)), n=SH.nucNormal(p);
        for (const sg of [-1,1]) probes.push(...add(p,scl(n,sg*ms[0].thickness/2)));
    }
    return [heads.join(' '), probes.join(' ')];
}"""

# At the ER pose we also receive nearby nuclear envelope patches. Every
# adjacent pair on the same layer must use the other's exact center.
ENVELOPE = """() => {
    const ms=c.scene.streamMembranes.filter(m=>m.conform==='nuc' && !m.cap);
    let pairs=0;
    for (const a of ms) for (const b of ms) {
        if (a===b || a.conformDepth!==b.conformDepth) continue;
        if (Math.hypot(...a.center.map((v,i)=>v-b.center[i])) >= a.size[0]*0.8) continue;
        if (!a.cells.some(q=>q.every((v,i)=>v===b.center[i]))) return false;
        pairs++;
    }
    return pairs>0;
}"""

# Isolate the central portion of both Golgi faces. Each normal should point
# from its own midplane to its head, regardless of the face's signed offset.
GOLGI = """() => {
    const faces=c.scene.streamMembranes.filter(m=>m.shape==='disc');
    return [-1,1].map(side=>{
        const face=faces.find(m=>m.offset*side>0);
        if (!face) throw Error('Missing Golgi face');
        const m={shape:'disc',offset:face.offset,thickness:face.thickness,radius:10};
        const {out}=c._dbg.lipidPoints([m],1,()=>false,null,11,0.65);
        let wrong=0;
        for (let i=0;i<out.length;i+=7) if ((out[i+2]-m.offset)*out[i+5]<=0) wrong++;
        return [out.length/7,wrong];
    });
}"""


def check(browser, out, cell):
    page = browser.new_page(viewport={'width': 960, 'height': 560})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=high&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame', timeout=90000)
    page.evaluate("window.c=cellviewer; panel.classList.add('collapsed')")
    # Packed cells only. A red cell or a platelet has neither, and a heart muscle cell has a Golgi but
    # tubes of reticulum in place of ER sheets.
    keys = page.evaluate('''()=>!c.scene.ctx || c.scene.authored ? [] : [['er_membrane',c.scene.ctx.geo.erSheets],['golgi',c.scene.ctx.geo.golgi]]
        .filter(([k,made])=>made?.length && document.querySelector(`[data-go-key="${k}"]`)).map(([k])=>k)''')
    if not keys:
        print(cell, 'has no packed ER sheets or Golgi to measure', flush=True)
        page.close()
        return

    def capture(name):
        page.evaluate('c.STREAM.idle=1')
        page.evaluate(DRAW)
        page.wait_for_function('!!c.STREAM.c && !c.STREAM.busy && !!c.scene.mem2.stream?.length',
                               polling=250, timeout=150000)
        # Protein detail loads on its own; the counts below mean nothing until it is in.
        page.wait_for_function('!c.scene.resLoading', polling=250, timeout=90000)
        page.evaluate(DRAW)
        result = page.evaluate(PIXELS, ['lipid'])
        print(cell, name, result, flush=True)
        page.screenshot(path=out/f'{cell}-{name}.png', timeout=90000)
        assert result.get('point') and result['fine'] >= 5, result
        return result['point']

    for key in keys:
        page.locator(f'[data-go-key="{key}"]').evaluate('b=>b.click()')
        point = capture(key)
        if key == 'er_membrane':
            for side in (-1, 1):
                heads, probes = (np.fromstring(s, sep=' ').reshape(-1, 3) for s in page.evaluate(ER, side))
                gaps = cKDTree(heads).query(probes)[0]
                worst = gaps.max()
                print(cell, side, 'max distance to ER head (nm)', round(worst, 3), flush=True)
                # Lipid jitter can leave a lone sample just over the line. A missing strip is hundreds.
                assert worst < 2 and (gaps > 1.5).sum() <= 3, (cell, side, worst)
            assert page.evaluate(ENVELOPE), (cell, 'inconsistent nuclear envelope neighbors')
        else:
            counts = page.evaluate(GOLGI)
            print(cell, 'Golgi heads and reversed normals', counts, flush=True)
            assert all(total > 0 and wrong == 0 for total, wrong in counts), counts
        page.mouse.dblclick(*point)
        page.evaluate(DRAW)
        assert page.evaluate('c.cam.anim?.to.dist < c.cam.dist'), (key, point)
        capture(key+'-pick')
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for name in sys.argv[2:] or all_cells():
            check(browser, output, name)
        browser.close()
