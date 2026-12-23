"""Walk all tours in both directions with the local Chromium viewer, including interrupted flights."""
from check_scene_review import INIT, sync_playwright


def walk(browser, cell):
    page = browser.new_page(viewport=dict(width=860, height=510))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'http://127.0.0.1:8765/?notour=1&ui=advanced&q=low#{cell}')
    page.wait_for_function('!!window.cellviewer?.scene?.destinations?.size', timeout=90000)
    result = page.evaluate("""()=>{
      const c=cellviewer, s=c.scene, ct=c.CT;
      const ids=Array.from(landmarks.children,b=>Number(b.dataset.view)-1);
      if (new Set(ids).size!==s.featureButtons.length || ids.some((id,i)=>s.featureButtons[id]!==landmarks.children[i]))
        throw Error('Numbered links changed');
      if (qbar.getBoundingClientRect().bottom>panel.getBoundingClientRect().top && panel.offsetHeight)
        throw Error('Panel obscured by toolbar');
      c.ctStart();
      const visit=i=>{
        const {target,dist}=ct.legs.at(-1).to;
        if (ct.i!==i || c.cam.anim || ![...target,dist].every(Number.isFinite) || !ctTitle.textContent)
          throw Error('Bad or interrupted stop '+i);
        if (s.authored && ct.stops[i].title!==s.json.views[ids[i]].title)
          throw Error('Tour and buttons disagree');
        c.cam.anim={};
      };
      visit(0);
      for(let i=1;i<ct.stops.length;i++) {ctNext.click(); visit(i);}
      for(let i=ct.stops.length-2;i>=0;i--) {ctPrev.click(); visit(i);}
      c.cam.anim=null; ctExit.click();
      return [ct.stops.length, ct.on, !!s.loopView];
    }""")
    print(cell, result, errors, flush=True)
    assert result[0] > 1 and not any(result[1:]) and not errors
    page.close()


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for key in ('ecoli','neuron','plant','lung','tcell','fibroblast','rbc','mpneumoniae'):
            walk(browser, key)
        browser.close()
