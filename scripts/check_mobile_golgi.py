"""Exercise the local lung Golgi with mobile UA, DPR, touch and repeated navigation.

Run with the PC viewer on port 8765. Chromium emulation checks the mobile code
path and rendered IDs. It cannot establish the memory limit of physical iOS.
"""
import json
import sys
from pathlib import Path

from build_mobile_detail import LUNG, STRIDE
from check_molecular_clicks import PIXELS
from check_scene_review import VIEWER_URL, DRAW, INIT, sync_playwright


def verify_models():
    scene = json.loads((LUNG / 'scene.json').read_text())
    full = (LUNG / 'shapes_residue.bin').read_bytes()
    compact = (LUNG / 'shapes_mobile.bin').read_bytes()
    # The assemblies added in viewer 4.23 took this from 1.4 to 2.2 MB. The junctions, lysosomes, coated
    # vesicles and other large structures of 5.3 added 74 kinds of protein, which makes 3.2 MB.
    assert 0 < len(compact) < 4e6, len(compact)
    offset = 0
    for t in scene['types']:
        lod = t.get('lod', {})
        if 'residue' not in lod or t['structure']['source'] == 'Schematic':
            assert 'mobile_residue' not in lod
            continue
        start, count = lod['residue']
        assert lod['mobile_residue'] == [offset, count], t['name']
        assert (full[start*STRIDE:(start+count)*STRIDE] ==
                compact[offset*STRIDE:(offset+count)*STRIDE]), t['name']
        offset += count
    assert offset * STRIDE == len(compact)
    print(f'{offset} identical molecular spheres, {len(compact)} / {len(full)} bytes', flush=True)


def review(pw, out):
    browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader', '--enable-precise-memory-info'])
    page = browser.new_page(**pw.devices['iPhone 13'])
    page.set_default_timeout(120000)
    errors, assets = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda req: assets.append(req.url.split('?')[0].split('/')[-1]))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced#lung')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame')
    page.evaluate('window.c=cellviewer; void 0')
    page.evaluate(DRAW)
    # Newer phones start above low quality since viewer 5.2 (phoneQuality). This one starts at medium.
    assert page.evaluate("c.S.quality==='medium' && navigator.maxTouchPoints>0")
    assert page.evaluate("coverageList.textContent.includes('Mobile detail')")
    for step, key in enumerate(('golgi', 'er_membrane', 'golgi')):
        page.locator('#panelToggle').tap()
        page.locator(f'[data-go-key="{key}"]').tap()
        assert page.evaluate('!!c.cam.anim')
        page.evaluate('c.cam.anim.t=.75; reviewFrame(performance.now())')
        page.locator('#panelToggle').tap()
        page.evaluate('c.STREAM.idle=1')
        page.evaluate(DRAW)
        page.wait_for_function("""!!c.STREAM.c && !c.STREAM.busy && !!c.scene.resTex &&
            c.STREAM.c.every((x,i)=>Math.abs(x-c.cam.target[i])<1) &&
            !!c.scene.mem2.stream?.length""", polling=250)
        page.evaluate(DRAW)
        result = page.evaluate(PIXELS, ['lipid'])
        role = 'golgi' if key == 'golgi' else 'er'
        assert all(result['roles'].get(r) for r in (role, role+'Fluid')), result
        assert result['fine'] and result['models'], result
        info = page.evaluate("""()=>({
          radius:c.STREAM.R, heapMB:performance.memory.usedJSHeapSize/1e6,
          lost:document.querySelector('#gl').getContext('webgl2').isContextLost()
        })""")
        print(key, info, result['fine'], 'fine IDs', len(result['models']), 'models', flush=True)
        assert 0 < info['radius'] < 160 and not info['lost'], info
        page.screenshot(path=out/f'{step}-{key}.jpg', quality=88, scale='css')
    assert assets.count('shapes_mobile.bin') == 1 and 'shapes_residue.bin' not in assets, assets
    point = result['point']
    assert point
    page.touchscreen.tap(*point)
    page.touchscreen.tap(*point)
    page.evaluate(DRAW)
    assert page.evaluate('c.cam.anim?.to.dist < c.cam.dist')
    page.evaluate('c.STREAM.idle=1')
    page.evaluate(DRAW)
    page.wait_for_function('!c.STREAM.busy && !c.scene.resLoading', polling=250)
    page.evaluate(DRAW)
    zoom = page.evaluate(PIXELS, [])
    print('Double tap', point, page.evaluate('[c.cam.target,c.cam.dist,c.STREAM.c]'), zoom, flush=True)
    page.screenshot(path=out/'zoom.jpg', quality=88, scale='css')
    assert page.evaluate('''Math.hypot(...c.cam.target.map((x,i)=>x-c.STREAM.c[i])) < c.STREAM.R*.3''')
    assert zoom['fine'] and zoom['roles'].get('golgi') and zoom['roles'].get('golgiFluid'), zoom
    assert not errors, errors
    browser.close()


if __name__ == '__main__':
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    verify_models()
    with sync_playwright() as playwright:
        review(playwright, output)
