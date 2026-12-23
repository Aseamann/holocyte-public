"""Repeatable small-screen comparison. Includes GPU completion, not an estimate of phone hardware FPS."""
from check_scene_review import Path, sys, INIT, DRAW, sync_playwright
import json
import time


def measure(browser, out, cell):
    page=browser.new_page(viewport=dict(width=360,height=640),has_touch=True)
    errors=[]
    page.add_init_script(INIT)
    page.on('pageerror',lambda e:errors.append(str(e)))
    start=time.monotonic()
    page.goto(f'http://127.0.0.1:8765/?notour=1&ui=advanced&q=low&style=realistic&journey=1#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame',timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');document.body.classList.add('noui');keyList.children[0].click()")
    page.evaluate(DRAW)
    sync="()=>{const g=gl.getContext('webgl2');g.readPixels(1,1,1,1,g.RGBA,g.UNSIGNED_BYTE,new Uint8Array(4))}"
    page.evaluate(sync)
    load=time.monotonic()-start
    page.screenshot(path=out/f'{cell}-opening.jpg',quality=88,timeout=150000)
    # Use the same local cytosol site before and after repacking.
    page.evaluate("""cell=>{
      const v=c.scene.json.views[cell==='lung'?4:c.scene.json.cytosolView];
      c.scene.featureButtons[c.scene.json.views.indexOf(v)].click();
      c.STREAM.idle=1
    }""",cell)
    page.evaluate(DRAW)
    page.wait_for_function('!c.scene.resLoading && !c.STREAM.busy',timeout=180000,polling=300)
    page.evaluate(DRAW)
    page.evaluate(sync)
    page.screenshot(path=out/f'{cell}-detail.jpg',quality=90,timeout=150000)
    start=time.monotonic()
    for i in range(3):
        page.evaluate(DRAW)
        page.evaluate(sync)
    fps=3/(time.monotonic()-start)
    print(cell,round(load,2),round(fps,3),page.evaluate('[c.scene.n,c.scene.ctx?.count]'),flush=True)
    (out/f'{cell}.json').write_text(json.dumps(dict(load_seconds=round(load,2),fps=round(fps,3),
        viewport=[360,640],browser=browser.version,quality='low',renderer='SwiftShader',frames=3))+'\n')
    assert not errors,errors
    page.close()


def journeys(browser,out,cell):
    page=browser.new_page(viewport=dict(width=400,height=300))
    errors=[]
    page.add_init_script(INIT)
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(f'http://127.0.0.1:8765/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame',timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');document.body.classList.add('noui')")
    for route in range(3):
        n=page.evaluate("""route=>{
          moviePreset.value='route-'+route;
          moviePreset.dispatchEvent(new Event('change'));
          return keyList.children.length;
        }""",route)
        assert n>=3
        for i in range(n):
            page.evaluate("i=>{keyList.children[i].click();c.STREAM.idle=1}",i)
            page.evaluate(DRAW)
            page.wait_for_function('!c.scene.resLoading && !c.STREAM.busy',polling=300,timeout=180000)
            page.evaluate(DRAW)
            page.screenshot(path=out/f'{cell}-{route+1}-{i+1}.jpg',quality=86,timeout=150000)
            print(cell,route+1,i+1,page.evaluate('[c.cam.target,c.cam.dist]'),flush=True)
    assert not errors,errors
    page.close()


if __name__=='__main__':
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        b=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        routes='--journeys' in sys.argv
        for k in [k for k in sys.argv[2:] if k!='--journeys'] or ['lung','neuron','plant','ecoli']:
            (journeys if routes else measure)(b,out,k)
        b.close()
