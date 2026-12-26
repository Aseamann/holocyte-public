"""Check compartment navigation and molecular refinement against the local WebGL viewer."""
from check_scene_review import VIEWER_URL, all_cells, INIT, DRAW, Path, sys, sync_playwright


def check(browser,cell,out):
    page=browser.new_page(viewport={'width':840,'height':480})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size>0',timeout=60000)
    page.evaluate('window.c=cellviewer;void 0')
    assert page.evaluate("coverageList.children.length>0 && !coverageList.innerText.includes('Experimental structures can have')")
    keys=page.evaluate('Array.from(c.scene.destinations.keys())')
    print(cell,keys,flush=True)
    # F19: every feature has a group of its own kind, each once, and no heading stands over nothing.
    groups=page.evaluate('''()=>{const g=[];for(const e of goRow.children) e.tagName==='H4'?g.push([e.textContent]):(g.length||g.push(['']),g.at(-1).push(e.dataset.goKey));return g}''')
    shown=[k for g in groups for k in g[1:]]
    assert sorted(shown)==sorted(keys) and all(len(g)>1 for g in groups), groups
    assert not any(g[0]=='More' for g in groups), ('no group in FEATURE_GROUPS for',[g[1:] for g in groups if g[0]=='More'])
    assert len(keys)<=6 or len(groups)>1, groups
    assert 'nucleus' in keys if cell in ('neuron','plant','tcell','lung','fibroblast','colon','cardiomyocyte','beta_cell') else 'nucleus' not in keys
    assert page.evaluate('''()=>{
      for (const b of goRow.querySelectorAll('button')) {
        if (b.scrollWidth>b.clientWidth+1 || b.scrollHeight>b.clientHeight+1) return false;
        b.click();
        const to=c.cam.anim?.to;
        if (!to || ![...to.target,to.dist,to.yaw,to.pitch].every(Number.isFinite)) return false;
      }
      return true;
    }''')
    if cell in ('tcell','lung','fibroblast'):
        for key in ('er_membrane','golgi','mito_matrix'):
            page.evaluate("k=>document.querySelector('[data-go-key='+k+']').click()",key)
            # The stepped test clock does not generate idle frames on its own.
            page.evaluate('c.STREAM.idle=1')
            page.evaluate(DRAW)
            page.wait_for_function("!!c.STREAM.c && !c.STREAM.busy && !!c.scene.mem2.stream?.length",polling=250,timeout=150000)
            if page.evaluate('!!c.scene.resLoading'):
                page.wait_for_function('!!c.scene.resTex')
            page.evaluate(DRAW)
            assert page.evaluate('''()=>{
              const a=c.scene.inst;
              for (let i=3;i<c.scene.n*8;i+=8)
                if (!(Math.abs(Math.hypot(a[i],a[i+1],a[i+2],a[i+3])-1)<.001)) return false;
              return true;
            }'''), (cell,key,'non-unit rotation')
            if key=='er_membrane':
                assert page.evaluate('''()=>{
                  const g=c.scene.ctx.geo;
                  return Math.abs(g.SH.nucDepth(c.cam.target)+g.erSheets[1].d)<1;
                }'''), (cell,'ER missed the sheet')
            if cell=='lung':
                from check_molecular_clicks import PIXELS
                result=page.evaluate(PIXELS,[])
                print(cell,key,result,flush=True)
                expected={'er_membrane':['er','erFluid'],'golgi':['golgi','golgiFluid'],'mito_matrix':['innerMito','mito']}
                assert all(result['roles'].get(role) for role in expected[key]),result
            page.screenshot(path=out/f'{cell}-{key}.jpg',quality=90,timeout=90000)
            if page.evaluate('c.cam.dist===137'):
                continue
            page.evaluate('c.cam.dist=137')
            page.evaluate(DRAW)
            page.screenshot(path=out/f'{cell}-{key}-137.jpg',quality=90,timeout=90000)
    if cell in ('plant','neuron','ecoli'):
        assert page.evaluate('!c.scene.resTex')
        def snap(key):
            page.evaluate("k=>document.querySelector('[data-go-key='+k+']').click()",key)
            page.evaluate(DRAW)
            if page.evaluate('!!c.scene.resLoading'):
                page.wait_for_function('!!c.scene.resTex')
                page.evaluate(DRAW)
            page.screenshot(path=out/f'{cell}-{key}.jpg',quality=90,timeout=60000)
            print(key,page.evaluate('c.scene.n-c.scene.json.counts.instances'),flush=True)
        if cell=='neuron':
            for key in ('axon','dendrite','chromatin','er_membrane','golgi','receiver_er_membrane','receiver_golgi'):
                snap(key)
                if key in ('axon','dendrite','chromatin'):
                    assert page.evaluate('c.scene.n>c.scene.json.counts.instances+50')
                else:
                    assert page.evaluate("c.scene.shaft?.count>1000 && c.scene.n>c.scene.json.counts.instances")
        elif cell=='plant':
            for key in ('cytosol','chloroplast','grana','sap','vacuole','nucleus','chromatin','mito_matrix','plasma_membrane'):
                snap(key)
            page.evaluate("Object.assign(c.cam,{target:[-5000,-1390,0],dist:95,anim:null});c.S.clipPos=0;void 0")
            page.evaluate(DRAW)
            assert page.evaluate('c.scene.n>c.scene.json.counts.instances+50')
        else:
            snap('outer')
            page.set_viewport_size({'width':1120,'height':360})
            page.evaluate("Object.assign(c.cam,{target:[185,158,0],dist:145,anim:null,yaw:0,pitch:.04}); c.S.clip=true;c.S.clipAxis='z';c.S.clipPos=2;void 0")
            page.evaluate(DRAW)
            before=page.evaluate('c.scene.n-c.scene.json.counts.instances')
            page.evaluate("c.S.quality='cinema'")
            page.evaluate(DRAW)
            page.evaluate(DRAW)
            after=page.evaluate('c.scene.n-c.scene.json.counts.instances')
            print('ultrawide',before,after,flush=True)
            assert after>before*2
            page.screenshot(path=out/'cinema.jpg',quality=90,timeout=90000)
    assert not errors,errors
    page.close()


if __name__=='__main__':
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for cell in sys.argv[2:] or all_cells():
            check(browser,cell,out)
        browser.close()
