"""Record matched scale evidence and check actual viewport IDs on both legs.

Run against the local PC viewer. Use --baseline against the previous build.
Inspect the resulting frames for silhouette, seam, crop and compartment fidelity.
"""
import base64
import json
import sys
from pathlib import Path

from check_molecular_clicks import PIXELS
from check_scene_review import VIEWER_URL, DRAW, INIT, sync_playwright

# Stable feature ID (zero based) and the middle of the zoom ramp in nm.
SITES = {'neuron': (2, 3200), 'plant': (1, 3200), 'ecoli': (6, 1350)}
MEASURED = {'tcell': 201119, 'rbc': 264365}      # molecules on loading. A rebuild may move this by a tenth.


def flight(page, out, cell):
    """Sample the real camera interpolation at fixed times, without skipping to the end."""
    page.evaluate("c.preset('split',true)")
    page.evaluate(DRAW)
    page.evaluate("""i=>{
        c.scene.featureButtons[i].click();
        window.a=c.cam.anim;
        a.dur=1e8; // negligible progress while the software renderer is busy
    }""", SITES[cell][0])
    states, images = [], []
    for t in [.12,.30,.39,.45,.5,.57,.62,.68,.74,.83,.95,1]:
        state=page.evaluate("""t=>{
            a.t=t; c.cam.anim=a; c.STREAM.idle=1; c.setDirty();
            reviewFrame(performance.now());
            return [t,c.cam.dist,c.cam.target,c.molScale(),c._dbg.ids().data.filter(x=>x).length];
        }""", t)
        assert state[-1]>0, (cell,state)
        assert not states or state[3]>=states[-1][3], (cell,state)
        states.append(state)
        img=base64.b64encode(page.screenshot(type='jpeg', quality=85)).decode()
        images.append(f'<div>{round(state[1])} nm<img src="data:image/jpeg;base64,{img}"></div>')
    assert states[0][3]==0 and states[-1][3]==1
    (out/f'{cell}.json').write_text(json.dumps(states)+'\n')
    sheet=page.context.browser.new_page()
    sheet.set_viewport_size(dict(width=840,height=416))
    sheet.set_content("""<style>
        body{margin:0;background:#222;color:white;font:11px sans-serif;display:grid;grid-template-columns:repeat(4,1fr)}
        img{width:210px;height:125px;display:block}
    </style>"""+''.join(images))
    sheet.screenshot(path=out/f'{cell}-flight.jpg')
    sheet.close()


def check(browser, out, cell, baseline=False, sample_flight=False):
    size=(430,284) if sample_flight else (800,510)
    page = browser.new_page(viewport=dict(width=size[0], height=size[1]))
    page.set_default_timeout(150000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame')
    page.evaluate("""window.c=cellviewer; panel.classList.add('collapsed');
        document.body.classList.add('noui'); c.S.motion=false; void 0""")
    if sample_flight:
        flight(page,out,cell)
        assert not errors, errors
        page.close()
        return
    info = page.evaluate("""()=>{
      const {json:j,ctx,n,nt}=c.scene;
      return {context:!!j.context, region:j.region?.box, blobs:ctx?.count||0,
        onLoad:c.molScale(), counts:[n,nt], plate:!!j.plate,
        fixed:j.types.reduce((n,t)=>n+(t.kind==='illustration' && !t.fine?t.placed*t.sphere_count:0),0),
        fine:j.types.reduce((n,t)=>n+(t.fine?t.placed*t.sphere_count:0),0)};
    }""")
    print(cell, info, flush=True)
    if cell in MEASURED:
        assert abs(info['counts'][0]-MEASURED[cell])<.1*MEASURED[cell], info
        page.evaluate(DRAW)
        page.screenshot(path=out/f'{cell}-reference.jpg', quality=87)
        page.close()
        return
    if not baseline:
        assert not info['plate'] and info['context'] and info['region']
        assert info['blobs']>0 and info['blobs']+info['fixed']<=1_000_000
        assert info['fine']<=450_000  # drawn only when close
        assert info['onLoad']==0
        assert page.evaluate('''()=>{
          const {json:j,ctx}=c.scene, [lo,hi]=j.region.box;
          return !btnRegion.hidden && lo.every((x,i)=>x<hi[i] && x===ctx.boxLo[i] && hi[i]===ctx.boxHi[i]);
        }''')
    v, mid = SITES[cell]
    def capture(name):
        page.evaluate('c.STREAM.idle=1')
        page.evaluate(DRAW)
        page.wait_for_function('!c.scene.resLoading && !c.STREAM.busy',polling=180)
        page.evaluate(DRAW)
        state = page.evaluate("""()=>{
          const {data}=c._dbg.ids(), hits=data.filter(x=>x!==0);
          return {nm:c.cam.dist, scale:c.molScale(), target:c.cam.target, visible:hits.length,
              layers:new Set(hits).size, streamed:c.scene.n-c.scene.json.counts.instances};
        }""")
        assert state['visible']>10 and state['layers']>1, (cell,name,state)
        page.screenshot(path=out/f'{cell}-{name}.jpg',quality=91)
        print(cell, name, state, flush=True)
        return state

    frames=info['frames']={}
    for name in ['far','mid','near','retreat','return']:
        page.evaluate("""([name,v,d])=>{
          if (name==='far' || name==='return') c.preset('split',true);
          else {
            c.scene.featureButtons[v].click();
            if (name!=='near') c.cam.anim.to.dist=d;
          }
        }""",[name,v,mid])
        frames[name]=capture(name)
        if name=='near':
            pixels=page.evaluate(PIXELS,[])
            assert pixels['fine'] and pixels['models'], pixels
            info['fine']=pixels['fine']
        if baseline and name=='near':
            break
    if not baseline:
        assert [k['scale'] for k in frames.values()]==[0,.5,1,.5,0]
        assert frames['near']['streamed']>0 and frames['return']['streamed']==0
        for start,end in [('far','return'),('mid','retreat')]:
            a,b=frames[start],frames[end]
            assert a['target']==b['target'] and a['nm']==b['nm']
            assert abs(a['visible']-b['visible'])<.03*a['visible'], (a,b)
        page.evaluate('btnRegion.click()')
        site=capture('region')
        lo,hi=info['region']
        assert all(a<=x<=b for a,x,b in zip(lo,site['target'],hi)), site
        assert site['scale']==1 and site['streamed']>0
        info['destinations']={}
        for key in page.evaluate('Array.from(c.scene.destinations.keys())'):
            page.evaluate("k=>document.querySelector('[data-go-key='+k+']').click()",key)
            assert page.evaluate('!!c.cam.anim'), key
            state=info['destinations'][key]=capture('view-'+key)
            if key=='flagella':
                # The exposed polymer is an anchored 8CXM model outside the cell.
                # Cytosol here would be a leak through the envelope.
                assert state['streamed']==0 and page.evaluate("""()=>{
                    const s=c.scene;
                    return c._dbg.ids().data.some(id=>id && s.types[s.typeOf[id-1]]?.structure?.id==='8CXM');
                }"""), state
            elif state['nm']<=160:
                assert state['streamed']>0, (key,state)
    assert not errors, errors
    (out/f'{cell}-scale.json').write_text(json.dumps(info, indent=2)+'\n')
    page.close()


if __name__=='__main__':
    folder=Path(sys.argv[1])
    folder.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        sample='--flight' in sys.argv
        keys=[k for k in sys.argv[2:] if k not in ('--baseline','--flight')]
        for key in keys or (list(SITES) if sample else [*SITES,*MEASURED]):
            check(browser,folder,key,'--baseline' in sys.argv,sample)
        browser.close()
