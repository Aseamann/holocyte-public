"""Exercise the PC snapshot path locally without putting a job in the render queue."""
import base64
import json
import struct
from unittest.mock import patch

from check_scene_review import VIEWER_URL, DRAW, INIT, sync_playwright
import render_server


def check(browser, cell, key, device=None):
    page = browser.new_page(**(device or dict(viewport=dict(width=960, height=560), device_scale_factor=2)))
    page.set_default_timeout(90000)
    # The stepped viewer normally holds its frame callback. Schedule one
    # before the button handler runs, just like the live animation loop.
    page.add_init_script(INIT + """
      document.addEventListener('click', event => {
        if (event.target.id === 'btnRender') raf(window.reviewFrame);
      }, true);
      const originalFetch = window.fetch;
      window.fetch = (url, opts) => {
        if (url === '/api/render') window.shiftAtSubmit = [c.F.shift, c.F.shiftY];
        return originalFetch(url, opts);
      };
    """)
    page.route('**/api/ping', lambda route: route.fulfill(
        json=dict(ok=True, blender=True, snapshot=True, edition='full')))
    page.route('**/api/jobs', lambda route: route.fulfill(json=[]))
    page.route('**/api/render', lambda route: route.fulfill(json=dict(job='test')))
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('!!window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame', timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');void 0")
    page.evaluate("k=>document.querySelector('[data-go-key='+k+']').click()", key)
    page.evaluate('c.STREAM.idle=1')
    page.evaluate(DRAW)
    if cell == 'lung':
        page.wait_for_function('!!c.STREAM.c && !c.STREAM.busy && !!c.scene.mem2.stream?.length',
                               timeout=150000, polling=250)
    if page.evaluate('!!c.scene.resLoading'):
        page.wait_for_function('!!c.scene.resTex', timeout=90000)
    page.evaluate(DRAW)
    page.wait_for_function('!renderSec.hidden')
    page.locator('#panelToggle').click()
    page.locator('[aria-controls=paneAnimate]').click()
    page.evaluate(DRAW)
    assert page.evaluate('c.F.shiftY>0' if device else 'c.F.shift>0')
    target = page.evaluate('c.cam.target')
    with page.expect_request('**/api/render') as req:
        if device:
            page.locator('#btnRender').tap()
        else:
            page.locator('#btnRender').click()
    payload = req.value.post_data_json
    page.wait_for_function('!btnRender.disabled')
    assert page.evaluate("panel.classList.contains('collapsed') && rStatus.textContent.startsWith('Queued')")
    assert page.evaluate('window.shiftAtSubmit') == [0, 0]
    assert payload['camera']['shift_x'] == payload['camera']['shift_y'] == 0
    assert payload['camera']['target'] == payload['focus_box']['center'] == target
    assert [payload['width'], payload['height']] == page.evaluate('[gl.clientWidth*2, gl.clientHeight*2]')
    assert len(json.dumps(payload)) < 12 * 1024 * 1024
    with patch.object(render_server, 'winpath', str):
        job = render_server.validate(payload)
        snap = job['snapshot']
        models = list(struct.iter_unpack('<8f', base64.b64decode(snap['instances'])))
        heads = list(struct.iter_unpack('<4f', base64.b64decode(snap['heads'])))
        assert len(models) > 200 and len(heads) > 1000
        types = page.evaluate('c.scene.types.map(t=>t.localRole)')
        roles = {types[int(m[-1])] for m in models}
        assert ({'er', 'erFluid', 'roughER'} if cell == 'lung' else {'outer', 'periplasm'}) <= roles
        print(cell, len(models), 'instances and', len(heads), 'lipid heads', flush=True)
        for bad in [(0, 0, 0, 1, 0, 0, 1, 0), (0, 0, 0, 0, 0, 0, 1, len(types))]:
            payload['snapshot']['instances'] = base64.b64encode(struct.pack('<8f', *bad)).decode()
            try:
                render_server.validate(payload)
            except ValueError:
                continue
            raise AssertionError('invalid transform accepted')
        payload.pop('snapshot')
        assert 'snapshot' not in render_server.validate(payload)
    # A manual region stays in world space even when the panel moves.
    # A rejected request restores the controls and error message.
    if not device:
        page.locator('#panelToggle').click()
        page.route('**/api/render', lambda route: route.fulfill(status=400, json=dict(error='Test rejection')))
        box = page.evaluate('''()=>{
          const box={c:c.cam.target.slice(), ax:[c.F.right,c.F.up,c.F.fwd], h:[12,14,16]};
          box.c[0]+=5;
          c.FB.box=box;
          return box;
        }''')
        with page.expect_request('**/api/render') as req:
            page.locator('#btnRender').click()
        sent = req.value.post_data_json['focus_box']
        assert [sent['center'], sent['axes'], sent['half']] == [box['c'], box['ax'], box['h']]
        page.wait_for_function("!btnRender.disabled && rStatus.textContent.includes('Test rejection')")
        assert page.locator('#rStatus').is_visible()
    page.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        check(browser, 'ecoli', 'outer')
        check(browser, 'lung', 'er_membrane', pw.devices['iPhone 13'])
        browser.close()
