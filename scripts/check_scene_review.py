"""Save visual review frames against a running local viewer. Requires Playwright Chromium."""
from pathlib import Path
import json
import os
import sys
from playwright.sync_api import sync_playwright

# Step WebGL explicitly to capture settled views without waiting for animated flights.
# The viewer under test. HOLOCYTE_PORT lets a second working copy be checked on its own port,
# against its own files: start that copy's server with PORT=<n> python3 scripts/render_server.py.
VIEWER_URL = f"http://127.0.0.1:{os.environ.get('HOLOCYTE_PORT', '8765')}"

INIT = """const raf = window.requestAnimationFrame.bind(window);
window.requestAnimationFrame = f => {
  if (f.name !== 'frame') return raf(f);
  window.reviewFrame = f;
  return 1;
};"""
DRAW = """() => {
  const c=cellviewer;
  c.EASE.steps=[1]; c.EASE.level=0; // the software renderer would lower the resolution
  if (c.cam.anim) Object.assign(c.cam,c.cam.anim.to,{anim:null});
  c.setDirty();
  reviewFrame(performance.now());
  const gl=document.querySelector('canvas').getContext('webgl2');
  if (gl.getError()) throw Error('WebGL error');
  if (errlog.textContent.includes('Error')) throw Error(errlog.textContent);
}"""


def all_cells():
    """Every cell that is built, so a new one is checked without editing each script."""
    viewer = Path(__file__).resolve().parents[1] / 'viewer'
    return [s['id'] for s in json.loads((viewer / 'scenes.json').read_text())['scenes'] if (viewer / s['path'] / 'scene.json').is_file()]


def review(browser, out, cell, size):
    width, height = size
    page = browser.new_page(viewport=dict(width=width, height=height))
    errors = []
    page.on('pageerror', lambda e: (print(e,flush=True), errors.append(str(e))))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('!!window.cellviewer?.sceneObj && !!window.reviewFrame', timeout=90000)
    page.evaluate('window.c=cellviewer; void 0')

    if cell in ('lung','neuron','plant','ecoli'):
        assert page.evaluate("""()=>{
          const types=c.scene.json.types, comps=c.scene.json.compartments;
          const names=[...document.querySelectorAll('.comprow .nm')].map(x=>x.textContent);
          return types.every(t=>t.display_group && comps.some(k=>k.id===t.compartment)) &&
            comps.every(k=>names.includes(k.name) && k.color.length===3);
        }"""), (cell,'missing compartment or panel row')
        f=page.evaluate("c.scene.json.fidelity")
        assert f['level'] in ('illustration','mixed','measured')
        if f['level']=='measured':
            assert (Path(__file__).resolve().parents[1]/'config'/f'{cell}.toml').is_file()
        assert all(f.get(k) for k in ('summary','measured','illustrative','inputs'))
        assert page.evaluate("""()=>{
            const s=c.scene.json, drawn=s.types.filter(t=>!t.structure.source.match(/^(PDB|AlphaFold DB)/));
            return drawn.length===s.fidelity.coverage.illustrative_types &&
              drawn.every(t=>t.provenance?.representation && t.provenance?.basis) &&
              coverageList.textContent.includes(s.fidelity.summary) &&
              coverageList.querySelector('a')?.href.startsWith('https://pax-db.org/');
        }"""), (cell,'missing provenance or visible coverage')
        print(cell,'0 orphan types',f['level'],f['coverage'],flush=True)

    def capture(name):
        page.evaluate(DRAW)
        if page.evaluate('!!c.scene.resLoading'):
            page.wait_for_function('!!c.scene.resTex')
            page.evaluate(DRAW)
        page.screenshot(path=out/f'{cell}-{width}-{name}.jpg', quality=90, timeout=90000)

    if '--compartments' in sys.argv:
        page.evaluate("colorMode.value='compartment';colorMode.dispatchEvent(new Event('change'))")
        page.evaluate("c.preset('split',true)")
        if cell=='neuron':
            page.evaluate('c.scene.featureButtons[8].click()')
            capture('release')
            assert page.evaluate('''()=>{
              const s=c.scene,t=s.types.findIndex(x=>x.structure?.id==='3KG2');
              return s.listCount[t]>0 && s.listCount[t]===s.typeCount[t];
            }'''), 'Release view collapsed receptor clusters to proxies'
        page.evaluate('coverage.open=true')
        capture('compartments')
        assert not errors and page.evaluate("c.S.colorMode==='compartment'"),errors
        page.close()
        return
    # An authored scene names the surroundings it was drawn in. A cell packed from measurements
    # (the T cell, the colon cell) has a whole-cell context instead and may have no neighbors drawn.
    authored = page.evaluate('!c.scene.ctx')
    if cell != 'tcell':
        assert page.evaluate('!c.scene.resTex && !btnFocusBox.disabled')
        if authored:
            assert page.evaluate('!!c.scene.json.environment && surroundings.options.length>1')
        page.evaluate("c.preset('whole',true)")
    capture('whole' if cell != 'tcell' else 'split')
    assert page.evaluate("""()=>{
        const a=flegend.getBoundingClientRect(),b=scaleBar.getBoundingClientRect();
        if (!a.width || !b.width) return false;
        return a.bottom<=b.top || b.bottom<=a.top || a.right<=b.left || b.right<=a.left;
    }"""), (cell, size, 'legend and scale')
    if cell=='tcell':
        page.evaluate("c.scene.featureButtons[0].click()")
        capture('receptor')
        page.evaluate("c.scene.featureButtons[6].click()")
        capture('immune')
        assert page.evaluate("c.scene.environment==='synapse' && c.scene.neighbors.count>0")
        page.evaluate("c.preset('split',true)")
        capture('pair')
        for i in [7,8,9]:
            page.evaluate("i=>c.scene.featureButtons[i].click()",i)
            capture('contact-'+str(i))
            assert page.evaluate("c.scene.environment==='synapse' && c.scene.targetInterior.count>0")
        assert page.evaluate("c.scene.types.filter(t=>t.compartment==='Target cell').length>20")
        assert page.evaluate("c.scene.json.membranes.some(m=>m.targetAnchor)")
    else:
        # A cell that offers surroundings must build them. An authored scene opens on its own; a
        # packed cell opens alone, so the first real choice is asked for here.
        if page.evaluate('surroundings.options.length>1'):
            page.evaluate('''()=>{ if (surroundings.value === 'none') {
              surroundings.selectedIndex = 1; surroundings.dispatchEvent(new Event('change')); } }''')
            page.evaluate(DRAW)
            assert page.evaluate('c.scene.neighbors?.count>0'), (cell, 'no neighbors drawn')
            page.evaluate('''()=>{ surroundings.value='none'; surroundings.dispatchEvent(new Event('change')); }''')
        assert page.evaluate('!c.S.clip')
        # Check actual branch and filament extents, including lens shift.
        assert page.evaluate("""()=>{
            const {F,cam,scene:s}=c, ty=Math.tan(cam.fov/2)*(1-Math.abs(F.shiftY));
            const tx=Math.tan(cam.fov/2)*F.aspect*(1-Math.abs(F.shift));
            for (let t=0;t<s.nt;t++) {
              const inf=s.info[t], k=s.typeStart[t]*8;
              if (!inf.fixedLayer) continue;
              for (let i=inf.off*5;i<(inf.off+inf.count)*5;i+=5) {
                const dot=axis=>axis.reduce((v,a,j)=>v+a*(s.inst[k+j]+s.shapes[i+j]-F.eye[j]),0);
                const d=dot(F.fwd), r=s.shapes[i+3];
                if (Math.abs(dot(F.right))+r>d*tx || Math.abs(dot(F.up))+r>d*ty) return false;
              }
            }
            return true;
        }"""), (cell, size, 'cropped whole view')
        page.evaluate("""()=>{
          surroundings.value='none';
          surroundings.dispatchEvent(new Event('change'));
          c.preset('split',true);
        }""")
        capture('split')
        assert page.evaluate('!c.scene.neighbors && c.S.clip')
        if cell=='ecoli':
            page.evaluate("c.preset('section',true)")
            capture('section')
            assert page.evaluate('''()=>{
              const s=c.scene,types=s.types.filter(t=>t.attachment);
              return types.length===16 && types.every(t=>!!s.listCount[t.id]===(Math.abs(t.attachment[2])<=c.S.slabTh/2));
            }''')
        page.evaluate("""()=>{
          surroundings.selectedIndex=1;
          surroundings.dispatchEvent(new Event('change'));
          c.ctStart();c.CT.paused=true;
        }""")
        n=page.evaluate('c.CT.stops.length')
        # An authored scene lists its stops in the file. A packed cell builds them from its own
        # geometry, so there is nothing to compare against; the cameras below are still checked.
        if page.evaluate('!!c.scene.json.views'):
            assert n==page.evaluate('c.scene.json.views.length')
        else:
            assert n>2, n
        for i in range(n):
            page.evaluate("""i=>{
              c.ctGo(i);
              const target=c.CT.legs.at(-1).to, cut=c.CT.stops[i].v.clip;
              if (!Number.isFinite(target.dist+target.target.reduce((a,b)=>a+b))) throw Error('camera');
              Object.assign(c.cam,target,{anim:null});
              // Mirror ctApplyClip even when this test skips the flight from Section.
              Object.assign(c.S,{clip:!!cut,slab:false,clipAxis:cut?.axis||'z',clipPos:cut?.pos||0,focus:c.CT.stops[i].focus?[...target.target,c.CT.stops[i].focus]:null});
              if (ctour.scrollWidth>ctour.clientWidth+1 || ctour.scrollHeight>ctour.clientHeight+1)
                throw Error('tour overflow');
            }""", i)
            capture(f'tour-{i+1}')
            if cell=='ecoli' and page.evaluate("c.CT.stops[c.CT.i].title==='Which molecule would you keep?'"):
                assert page.evaluate('''()=>{
                  const s=c.scene;
                  return c._dbg.ids().data.some(id=>s.types[s.typeOf[id-1]]?.structure?.id==='1EMA');
                }'''), 'Tour hid the fluorescent protein'
        page.evaluate("ctExit.click(); c.preset('region',true)")
        capture('region')
        page.evaluate("""async()=>{
          const x=innerWidth*(1-c.F.shift)/2,y=innerHeight*(1-c.F.shiftY)/2;
          await c.makeFocusBox(x-46,y-46,x+46,y+46);
        }""")
        capture('focus')
        assert page.evaluate('c.FB.ready && c.FB.spheres>0'), (cell, size, 'empty focus')
        # The cytosol tile and its assembly controls belong to the authored cells. A packed cell
        # carries its own molecules everywhere, so there is no tile to filter.
        target={'ecoli':[185,158,0],'neuron':[-14500,14500,0],'plant':[12720,-4300,0]}.get(cell)
        if target is None:
            assert not errors, errors
            print(cell, width, 'passed', flush=True)
            page.close()
            return
        page.evaluate('p=>{c.clearFocusBox();Object.assign(c.cam,{target:p,dist:165,anim:null});}',target)
        capture('cytoplasm')
        assert page.evaluate('c.scene.n > c.scene.json.counts.instances + 500'), (cell, 'no local detail')
        assert page.evaluate('''()=>{
          const s=c.scene, view=s.json.views[s.json.cytosolView], t=s.types[view.assembly];
          if (packingNote.hidden || complexFilter.options.length<3 || !t.tileCopies) return false;
          complexBtn.click();
          for (const option of complexFilter.options) {
            complexFilter.value=option.value;
            complexFilter.dispatchEvent(new Event('change'));
            if (!complexBtn.textContent.startsWith('Clear')) return false;
          }
          complexBtn.click();
          c.selectType(t.id);
          return infoList.textContent.includes('ppm') && infoList.textContent.includes('chains') ||
            infoList.textContent.includes('ppm') && infoList.textContent.includes('ipTM');
        }'''), (cell, 'assembly controls')
    assert not errors, errors
    print(cell, width, 'passed', flush=True)
    page.close()


if __name__ == '__main__':
    output = Path(sys.argv[1])
    output.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        if '--compartments' in sys.argv:
            for name in ['lung','neuron','plant','ecoli']:
                review(browser,output,name,(860,520))
            sys.exit()
        for name in sys.argv[2:] or ['ecoli','neuron','plant','tcell']:
            for viewport in [(390,740),(1100,680)]:
                review(browser,output,name,viewport)
        browser.close()
