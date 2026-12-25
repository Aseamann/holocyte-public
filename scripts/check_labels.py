"""One label for the selected molecule, and labels that hold still while the camera does.

Run against the local viewer. Pass a viewer.js path to test another build of it.
"""
import sys
from pathlib import Path

from check_scene_review import VIEWER_URL, INIT, sync_playwright

CELLS = ['rbc', 'ecoli']
# Step the clock so that several label readbacks (one every 0.4 s) happen with the camera at rest.
WATCH = """(n)=>{
  const c=cellviewer, out=[];
  window.clock=Math.max(window.clock||0,performance.now());
  c.EASE.steps=[1]; c.EASE.level=0; c.setDirty();
  for (let i=0;i<n;i++) {
    if (c.cam.anim) Object.assign(c.cam,c.cam.anim.to,{anim:null});
    clock+=50; reviewFrame(clock);
    const tags=[...document.querySelectorAll('#labels .tag3d')].filter(e=>e.style.opacity==='1');
    out.push({tags:tags.map(e=>[e.textContent,e.style.transform.match(/[-\\d.]+(?=px)/g).map(Number),e.classList.contains('sel')]),
      lines:document.querySelectorAll('#lblSvg line').length});
  }
  return out;
}"""


def review(browser, cell, build):
    page = browser.new_page(viewport=dict(width=900, height=640))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    if build:
        page.route('**/viewer.js*', lambda r: r.fulfill(path=build, content_type='text/javascript'))
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic&motion=0#{cell}')
    page.wait_for_function('!!window.cellviewer?.sceneObj && !!window.reviewFrame', timeout=90000)
    page.evaluate("labelMode.value='molecules'; labelMode.dispatchEvent(new Event('change'))")
    # Go close to a protein, then let go of it, so only the ordinary labels are left.
    page.evaluate("""()=>{const c=cellviewer, s=c.scene;
        c.selectType(s.types.findIndex((t,i)=>s.typeCount[i]>3 && s.info[i].radius>3 && !s.info[i].fixedLayer && /protein|complex/.test(t.kind)));}""")
    page.evaluate(WATCH, 4)
    page.evaluate("c=>{c=cellviewer; Object.assign(c.S,{picked:0,highlight:-1,focus:null,cut:null,selIdx:null,selType:null}); c.cam.dist*=1.3}")
    before = page.evaluate(WATCH, 24)[-1]['tags']
    assert before, (cell, 'no labels to test')
    bad = []
    for name in list(dict.fromkeys(t[0] for t in before))[:2]:
        # Choose the protein through its own label, so it has one before it is selected.
        if not page.evaluate("""n=>{const e=[...document.querySelectorAll('#labels .tag3d')]
            .find(e=>e.textContent===n && e.dataset.t!=null); e?.click(); return !!e;}""", name):
            continue
        page.evaluate(WATCH, 12)  # settle: panel, detail and first readbacks
        page.wait_for_timeout(600)
        frames = page.evaluate(WATCH, 24)
        mine = [[t for t in f['tags'] if t[0] == name] for f in frames]
        worst = max(len(m) for m in mine)
        extra = max(f['lines'] - len(f['tags']) for f in frames)
        spots = [m[0][1] for m in mine if m]
        jump = max((abs(a[0]-b[0]) + abs(a[1]-b[1]) for a, b in zip(spots, spots[1:])), default=0)
        marked = all(m and m[0][2] for m in mine)
        moved = set()
        for f, g in zip(frames, frames[1:]):
            was = {t[0]: t[1] for t in f['tags']}
            moved |= {t[0] for t in g['tags'] if t[0] in was and abs(t[1][0]-was[t[0]][0]) + abs(t[1][1]-was[t[0]][1]) > 12}
        print(cell, name, dict(labels=worst, extra_lines=extra, jump=round(jump, 1), marked=marked, others_moved=sorted(moved)), flush=True)
        if worst != 1 or extra or jump > 3 or not marked or moved:
            bad.append((cell, name))
    assert not errors, errors
    page.close()
    return bad


if __name__ == '__main__':
    build = next((a for a in sys.argv[1:] if Path(a).is_file()), None)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        bad = [b for cell in CELLS for b in review(browser, cell, build)]
        browser.close()
    assert not bad, bad
    print('one steady label for each selected molecule')
