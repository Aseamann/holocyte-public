"""Check camera motion, loading feedback, lazy geometry and Assembly in Chromium."""
from check_scene_review import VIEWER_URL, INIT, DRAW, Path, sys, sync_playwright


def load(browser, cell, public=False):
    page = browser.new_page(viewport={'width': 630, 'height': 410} if cell=='lung' else {'width': 850, 'height': 540})
    page.add_init_script(INIT + ('window.HOLOCYTE_EDITION="public";' if public else ''))
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('!!window.cellviewer?.scene?.destinations?.size && !!window.reviewFrame', timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');void 0")
    assert page.evaluate('statsOn.checked===!stats.hidden && statsOn.checked') == (not public)
    return page


def transition(browser):
    page = load(browser, 'ecoli')
    assert page.evaluate("""()=> {
      const s=c.scene;
      return Array.from(landmarks.children).every((b,i)=>
        b===s.featureButtons[s.featureOrder[i]] && Number(b.dataset.view)===s.featureOrder[i]+1);
    }""")
    page.evaluate("document.querySelector('[data-go-key=nucleoid]').click()")
    assert page.evaluate("streamBar.classList.contains('on')")
    page.evaluate(DRAW)
    assert page.evaluate('c.scene.n>c.scene.base.n+10000 && !c.scene.resTex && !c.scene.resLoading')
    assert page.evaluate("!performance.getEntriesByType('resource').some(e=>e.name.includes('shapes_residue'))")
    page.evaluate("c.scene.featureButtons[2].click()")
    page.evaluate(DRAW)
    page.wait_for_function('!!c.scene.resTex')
    page.evaluate(DRAW)
    assert page.evaluate("""()=>{
      const t=c.scene.types.findIndex(t=>t.name==='Messenger RNA');
      return t>=0 && c.scene.nearResidues && c.scene.listCount[t]>0;
    }""")
    for distance in (500,1800):
        page.evaluate("d=>{c.cam.dist=d}",distance)
        page.evaluate(DRAW)
        assert page.evaluate("""()=>{
          const s=c.scene;
          return !s.crowd && !s.nearResidues && s.types.every(t=>
            (!t.crowd || (!t.placed && !s.fineCount[t.id])) &&
            (t.name!=='Messenger RNA' || !s.listCount[t.id]));
        }""")
    page.evaluate('c.scene.featureButtons[2].click()')
    page.evaluate(DRAW)
    page.evaluate("document.querySelector('[data-go-key=outer]').click()")
    assert page.evaluate('c.cam.anim.peak>Math.max(c.cam.anim.from.dist,c.cam.anim.to.dist)')
    page.evaluate('c.cam.anim.t=.46; reviewFrame(performance.now())')
    assert page.evaluate("""()=> {
      const s=c.scene, t=s.types.findIndex(t=>t.name==='Messenger RNA');
      return streamBar.classList.contains('on') && c.cam.dist>.95*c.cam.anim.peak &&
        !s.nearResidues && !s.crowd && !s.shaft && s.listCount[t]===0;
    }""")
    page.evaluate(DRAW)
    page.wait_for_function("!streamBar.classList.contains('on')", timeout=5000)
    assert page.evaluate('c.scene.nearResidues && !!c.scene.shaft')
    assert page.evaluate('c.scene.porinType>=0 && !c.scene.skipped[c.scene.porinType]')
    page.evaluate("c.scene.featureButtons[1].click()")
    page.evaluate(DRAW)
    assert page.evaluate("c.scene.loopView")
    page.mouse.move(420,270)
    page.mouse.wheel(0,60)
    page.wait_for_function("!c.scene.loopView")
    page.evaluate("document.querySelector('[data-preset=whole]').click()")
    page.evaluate(DRAW)
    assert page.evaluate("c.scene.skipped[c.scene.porinType] && !c.scene.shaft")
    page.set_input_files('#guestFile',dict(name='example.pdb',mimeType='text/plain',
        buffer=b'ATOM      1  CA  ALA A   1       0.100   0.200   0.300  1.00 20.00           C'))
    page.wait_for_function("!guestTools.hidden")
    assert page.evaluate("""()=>{
      const x=c.cam.anim.to.target[0];
      guestX.value=35; guestX.oninput(); guestYaw.value=45; guestYaw.oninput(); guestFind.click();
      const moved=c.cam.anim.to.target[0]===x+35;
      guestReset.click();guestFind.click();
      return moved && c.cam.anim.to.target[0]===x && +guestYaw.value===0;
    }""")
    page.evaluate('guestClear.click()')
    page.close()
    load(browser, 'ecoli', True).close()
    print('Passed navigation, progress, deferred detail and edition defaults', flush=True)


def assembly(browser, out):
    page = load(browser, 'lung')
    page.evaluate("c.scene.featureButtons[5].click(); c.STREAM.idle=1")
    page.evaluate(DRAW)
    page.wait_for_function('!c.STREAM.busy && !!c.STREAM.c', timeout=120000)
    page.evaluate(DRAW)
    page.evaluate("""()=>{
      window.capture=()=>{
        const {data}=c._dbg.ids();
        return data.map(id=>c.scene.typeOf[id-1]+1 || 0);
      };
      window.startIds=capture();
    }""")
    for i in range(4):
        page.evaluate('reviewFrame(performance.now())')
    # Check projected IDs of the secretory membrane and budding particle.
    changes = page.evaluate("""()=>{
      const after=capture();
      let anchors=0, moved=0, changed=0;
      for(let i=0;i<after.length;i++) {
        const t=c.scene.types[startIds[i]-1];
        if (startIds[i]!==after[i]) changed++;
        if (t && ['Secretory membrane (ERGIC)','Assembling particle'].includes(t.name)) {
          anchors++;
          if (startIds[i]!==after[i]) moved++;
        }
      }
      return [anchors,moved,changed];
    }""")
    print('Assembly anchor pixels, changed anchors and total changed pixels', changes, flush=True)
    page.screenshot(path=out/'assembly.jpg', quality=90, timeout=90000)
    assert changes[0]>100 and changes[1]<.05*changes[0] and changes[2]>0
    assert page.evaluate("c.S.motion && !errlog.textContent.includes('Error')")
    page.close()


if __name__ == '__main__':
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        transition(browser)
        assembly(browser, out)
        browser.close()
