"""Protein shapes and pictures: every shape draws, a molecule can stand alone, and a saved picture
matches the view, whatever its size."""
from base64 import b64decode
from io import BytesIO

import numpy as np
from PIL import Image

from check_scene_review import VIEWER_URL, INIT, DRAW, Path, sys, sync_playwright

PICK = """()=>{
  const s=c.scene, {w,h,data}=c._dbg.ids(), n=new Map();
  for (let i=0;i<data.length;i++) { const id=data[i], ty=s.types[s.typeOf[id-1]], x=i%w/w, y=Math.floor(i/w)/h;
    if (ty && x>.25 && x<.75 && y>.25 && y<.75 && s.back.index[ty.id ?? s.typeOf[id-1]]) n.set(id,(n.get(id)||0)+1); }
  return [...n].sort((a,b)=>b[1]-a[1])[0]?.[0];
}"""
PICTURE = """async([long,ratio])=>{
  const P=c.PIC; P.long=long; P.ratio=ratio; P.blob=null;
  document.getElementById('shotScale').checked=false;
  await c.takePicture();
  if (!P.blob) throw Error('no picture: '+document.getElementById('shotNote').textContent);
  document.getElementById('picView').hidden=true;
  return await new Promise(r=>{const f=new FileReader(); f.onload=()=>r(f.result.split(',')[1]); f.readAsDataURL(P.blob)});
}"""


def shot(page):   # a still scene is not redrawn, and an undrawn canvas reads back empty
    return Image.open(BytesIO(b64decode(page.evaluate(
        "(c.setDirty(),reviewFrame(performance.now()),document.getElementById('gl').toDataURL('image/png').split(',')[1])"))))


def picture(page, long, ratio):
    return Image.open(BytesIO(b64decode(page.evaluate(PICTURE, [long, ratio]))))


def likeness(a, b):
    a, b = (np.asarray(x.convert('L').resize((160, 100), Image.LANCZOS), float).ravel() for x in (a, b))
    return float(np.corrcoef(a, b)[0, 1])


def review(browser, out, cell):
    page = browser.new_page(viewport=dict(width=900, height=640))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&motion=0#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.json && !!window.reviewFrame', timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');c.setAllShapes('beads');void 0")
    page.evaluate("fetch(c.scene.home+'backbone.json').then(r=>r.json()).then(j=>{c.scene.back={index:j.types,tex:{},mesh:{},wait:{}};c.scene.bbIndex=Promise.resolve(j.types)})")
    names = page.evaluate("""()=>{const s=c.scene; return s.types.map((t,i)=>[i,t,s.typeCount[i],s.info[i].radius])
      .filter(([i,t,n,r])=>n>0 && r>2.5 && r<9 && ['protein','complex','membrane_protein'].includes(t.kind) && s.back.index[t.id??i]?.[3]>.98)
      .slice(0,1).map(([i,t])=>[i,t.name])[0]}""")
    print(cell, names, flush=True)
    page.evaluate("i=>{c.selectType(i);panel.classList.add('collapsed')}", names[0])   # the picture follows the free area
    page.evaluate(DRAW)
    seen = {}
    for shape in ('beads', 'cartoon', 'tube', 'surface'):
        page.evaluate("s=>c.setShape({shape:s})", shape)
        page.evaluate('reviewFrame(performance.now())')
        page.wait_for_function("!Object.keys(c.scene.back.wait).length", timeout=30000)
        page.evaluate(DRAW)
        count = page.evaluate("()=>c._dbg.ids().data.filter(x=>x===c.S.picked).length")
        page.screenshot(path=out / f'{cell}-{shape}.jpg', quality=90, timeout=90000)
        seen[shape] = count
        if shape != 'beads':
            groups = page.evaluate("c.scene.shapeGroups.map(g=>g.shape)")
            assert groups == [shape], (cell, shape, groups)
    print('   pixels', seen, flush=True)
    assert min(seen.values()) > 40, seen
    assert seen['tube'] < seen['surface'], seen       # a skin covers more than the thread inside it
    assert len(set(seen.values())) >= 3, seen

    # the picture and the screen agree, also when the picture needs several tiles
    # Let the surrounding molecules arrive first: a picture waits for them, a screenshot does not.
    page.evaluate('c.STREAM.idle=1')
    page.evaluate(DRAW)
    page.wait_for_function('!c.scene.ctx || (!!c.STREAM.c && !c.STREAM.busy)', polling=250, timeout=150000)
    for _ in range(3):
        page.evaluate(DRAW)
    view = shot(page)
    big = picture(page, 2560, 'view')
    page.evaluate(DRAW)
    assert max(big.size) == 2560
    same = likeness(view, big)
    big.convert('RGB').resize((1280, big.height * 1280 // big.width)).save(out / f'{cell}-picture.jpg')
    # An evenly colored scene never scores near 1, so compare with the same view turned by 1.7 degrees.
    page.evaluate('c.cam.yaw+=.03')
    turned = likeness(view, shot(page))
    page.evaluate('c.cam.yaw-=.03')
    page.evaluate(DRAW)
    print('   picture', big.size, f'likeness {same:.3f}, turned {turned:.3f}', flush=True)
    assert same > .88 and same > turned + .03, (same, turned)
    after = shot(page)
    after.convert('RGB').save(out / f'{cell}-after.jpg')
    view.convert('RGB').save(out / f'{cell}-before.jpg')
    assert likeness(view, after) > .98, f'the view changed after the picture: {likeness(view, after):.3f}'

    # alone, with nothing behind it
    page.evaluate("c.setShape({shape:'cartoon',tint:'fold'});c.startSolo();c.SHP.bg='clear'")
    page.evaluate(DRAW)
    alone = picture(page, 1920, 'square')
    assert alone.size == (1920, 1920) and alone.mode == 'RGBA'
    alpha = np.asarray(alone)[..., 3]
    share = float((alpha > 128).mean())
    print('   alone', f'{share:.2f} of the frame', flush=True)
    assert alpha[:20].max() == 0 and alpha[-20:].max() == 0 and .03 < share < .8, share
    alone.save(out / f'{cell}-alone.png')
    page.evaluate("c.endSolo();c.setAllShapes('cartoon')")
    page.evaluate(DRAW)
    page.wait_for_timeout(1500)
    page.evaluate(DRAW)
    kinds = page.evaluate("(c.scene.shapeGroups||[]).length")
    page.screenshot(path=out / f'{cell}-every.jpg', quality=90, timeout=90000)
    print('   every protein:', kinds, 'kinds as cartoons', flush=True)
    assert kinds >= (1 if cell == 'rbc' else 3), kinds   # a red cell is nearly all hemoglobin
    assert not errors and not page.locator('#errlog').inner_text(), errors or page.locator('#errlog').inner_text()
    page.close()


if __name__ == '__main__':
    out = Path(sys.argv[1] if len(sys.argv) > 1 else 'renders/check_shapes')
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=['--enable-unsafe-swiftshader', '--use-angle=swiftshader', '--ignore-gpu-blocklist'])
        for cell in sys.argv[2:] or ('rbc', 'tcell', 'ecoli', 'plant'):
            review(browser, out, cell)
        browser.close()
