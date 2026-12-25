"""Preview each preset and intercept PC movie submissions without queuing jobs."""
import json
from unittest.mock import patch
from check_scene_review import VIEWER_URL, DRAW, INIT, Path, sys, sync_playwright
import render_server


def check_red_cell_opening(page,out):
    """Use the cell alone as the visible silhouette, including partway through the zoom."""
    for width,height in [(640,360),(320,640)]:
        page.set_viewport_size(dict(width=width,height=height))
        visible={}
        for env in ('none','venule','artery','capillary'):
            page.evaluate("""env=>{
              surroundings.value=env; surroundings.dispatchEvent(new Event('change'));
              document.querySelector('[data-preset=whole]').click();
              const pose=k=>[...k.target,k.dist,k.pitch,k.yaw].join();
              const expected=pose(c.cam.anim.to);
              keyList.children[0].click();
              if (c.scene.environment!==env || c.S.clip || pose(c.cam)!==expected)
                throw Error('Red cell opening differs from Whole cell in '+env);
            }""",env)
            for position in (0,100):
                page.evaluate("""t=>{
                  movieSeek.value=t; movieSeek.dispatchEvent(new Event('input'));
                }""",position)
                page.evaluate(DRAW)
                # The surroundings shader writes ID zero for all neighboring cells.
                pixels=page.evaluate("c._dbg.ids().data.filter(id=>id!==0).length")
                if env=='none':
                    assert pixels>100
                    visible[position]=pixels
                else:
                    assert pixels>=visible[position]*.99,(width,env,position,pixels,visible)
                if env=='venule':
                    page.screenshot(path=out/f'rbc-{env}-{width}-{position}.jpg',quality=91)
        print('Red cell clear in all vessels',width,visible,flush=True)
    page.evaluate("surroundings.value='none';surroundings.dispatchEvent(new Event('change'))")
    page.set_viewport_size(dict(width=476,height=302))


def check(browser,out,cell):
    page=browser.new_page(viewport=dict(width=476,height=302))
    errors=[]
    next_payload=[]
    page.on('request',lambda r:next_payload.append(r.post_data_json) if r.url.endswith('/api/render') else None)
    page.on("pageerror",lambda exc: errors.append(str(exc)))
    page.add_init_script(INIT)
    page.route("**/api/ping",lambda r:r.fulfill(json=dict(ok=True,blender=True,movies=True,snapshot=True)))
    page.route("**/api/render",lambda r:r.fulfill(json=dict(job='test')))
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function("window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame",timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');document.body.classList.add('noui');void 0")
    page.wait_for_function("!renderSec.hidden")
    assert page.evaluate("""()=>{
        if (!motion.checked || !c.S.motion || moviePreset.value!=='route-0' ||
            moviePreset.options.length!==7 || !moviePC.hidden) return false;
        for (const b of panelNav.children) {
            b.click();
            if (document.getElementById(b.getAttribute('aria-controls')).hidden ||
                panelNav.querySelectorAll('[aria-pressed=true]').length!==1) return false;
        }
        motion.click(); if (c.S.motion) return false;
        motion.click(); return c.S.motion;
    }"""), (cell,errors)
    if cell=='rbc':
        check_red_cell_opening(page,out)
    page.evaluate("btnKey.click();keyDur.value=.5")
    for i in range(3):
        points=page.evaluate("""i=>{
          moviePreset.value='route-'+i; moviePreset.dispatchEvent(new Event('change'));
          const stops=Array.from(keyList.children,b=>{
            b.click(); return {target:c.cam.target.slice(),dist:c.cam.dist};
          });
          if(!moviePC.hidden || stops.length<3) throw Error('Missing journey');
          for (let s=0;s<=100;s++) {
            movieSeek.value=10*s; movieSeek.dispatchEvent(new Event('input'));
            const k=c.cam;
            if (![...k.target,k.dist,k.yaw,k.pitch,c.S.clipPos].every(Number.isFinite) || k.dist<=0)
                throw Error('Bad flight at '+s);
            const u=s*(stops.length-1)/100, a=stops[Math.round(u)];
            if (Math.abs(u-Math.round(u))<.1 && (k.dist!==a.dist ||
                k.target.some((v,j)=>v!==a.target[j]))) throw Error('Missed stop '+u);
          }
          btnPlay.click();
          if(btnPlay.textContent!=='Stop' || c.cam.dist!==stops[0].dist) throw Error('Playback');
          btnPlay.click();
          return stops;
        }""",i)
        assert len({tuple(k['target']) for k in points})>=2
        print(cell,i,'journey',len(points),'stops',flush=True)
    if cell=='neuron':
        # The third journey lasts one second here. Match a point before
        # the turn to the same point on the return trip.
        page.evaluate("keyLoop.click();btnPlay.click();window.clock0=performance.now()")
        samples=page.evaluate("""()=>{
          const samples=[];
          for(let i=1;i<=14;++i){
            reviewFrame(clock0+105*i);
            if(i===6 || i===14)samples.push([...c.cam.target,c.cam.dist,Number(movieSeek.value)]);
          }
          if(btnPlay.textContent!=='Stop')throw Error('Stopped during loop');
          btnPlay.click();keyLoop.click();
          return samples;
        }""")
        assert all(abs(a-b)<.01 for a,b in zip(*samples)),samples
    if cell=='ecoli':
        page.evaluate("""moviePreset.value='route-0';moviePreset.dispatchEvent(new Event('change'));
            movieHD.click();btnRecord.click()""")
        assert page.evaluate("gl.width===952 && gl.height===604 && endRecording.offsetWidth>0")
        for _ in range(18):
            page.wait_for_timeout(104)
            page.evaluate(DRAW)
        page.wait_for_function('!videoView.hidden && vidOut.videoWidth>0',timeout=30000)
        assert page.evaluate("vidOut.videoWidth===952 && vidOut.videoHeight===604 && gl.width===476 && !endRecording.offsetWidth")
        assert page.evaluate("async()=> (await (await fetch(vidLink.href)).blob()).size>1024")
        page.evaluate("vidClose.click();movieHD.click()")
    for i in range(3):
        page.evaluate("i=>{moviePreset.value=i;moviePreset.dispatchEvent(new Event('change'))}",str(i))
        page.evaluate('c.STREAM.idle=1')
        page.evaluate(DRAW)
        if page.evaluate("!!c.scene.resLoading"):
            page.wait_for_function('!!c.scene.resTex',timeout=90000)
        page.wait_for_function('!c.STREAM.busy',timeout=150000,polling=300)
        page.evaluate(DRAW)
        page.screenshot(path=out/f'{cell}-{i}.jpg',quality=91,timeout=120000)
        assert page.evaluate('!moviePC.hidden && !btnPlay.disabled && keyList.children.length===3'),errors
        if i==0:
            page.evaluate("document.body.classList.remove('noui');panelToggle.click()")
            page.evaluate(DRAW)
            assert page.evaluate('c.F.shiftY>0')
        page.evaluate("movieRender.click()")
        page.wait_for_function('!movieRender.disabled',timeout=30000)
        status=page.evaluate('movieStatus.textContent')
        assert status.startswith("Queued"),(status,errors)
        payload=next_payload.pop()
        assert payload['camera']['shift_x']==payload['camera']['shift_y']==0
        assert page.evaluate("panel.classList.contains('collapsed')")
        if i==0:
            page.evaluate("document.body.classList.add('noui')")
        with patch.object(render_server,'winpath',str):
            job=render_server.validate(payload)
        assert len(job['frames'])==24 and job['frames'][0]!=job['frames'][-1]
        assert len(json.dumps(payload))<12*1024**2
        print(cell,i,"validated",len(job['frames']),"frames",flush=True)
        if cell=='ecoli' and i==0:
            (out/'sample.json').write_text(json.dumps(job))
            page.evaluate('btnRecord.click()')
            for _ in range(13):
                page.wait_for_timeout(102)
                page.evaluate(DRAW)
            page.wait_for_function('!videoView.hidden',timeout=30000)
            assert page.evaluate("async()=> (await (await fetch(vidLink.href)).blob()).size>1024")
            page.evaluate("vidClose.click()")
        assert page.evaluate("""()=>{
            const before=c.cam.dist;
            movieSeek.value=500; movieSeek.dispatchEvent(new Event('input'));
            if(c.cam.dist===before)return false;
            btnPlay.click();const ok=btnPlay.textContent==='Stop';
            btnPlay.click();return ok && btnPlay.textContent==='Play';
        }""")
    page.evaluate("moviePreset.value='';moviePreset.dispatchEvent(new Event('change'))")
    assert page.evaluate("keyList.children.length===1") and not errors,errors
    page.close()


if __name__=='__main__':
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for cell in sys.argv[2:] or ['ecoli','plant','neuron','lung','mpneumoniae','tmaritima','rbc','fibroblast','tcell']:
            check(browser,out,cell)
        browser.close()
