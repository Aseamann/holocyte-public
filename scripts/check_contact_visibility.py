"""Check the CD8 synapse, an ordinary camera journey and whole ribosome framing."""
from check_scene_review import VIEWER_URL, DRAW, INIT, Path, sys, sync_playwright

# Record actual draw counts. The lipid cache can contain both bilayers even
# when only the host is present. Checking the dropdown alone misses this.
DRAWS = """
window.draws=[];
const draw=WebGL2RenderingContext.prototype.drawArraysInstanced;
WebGL2RenderingContext.prototype.drawArraysInstanced=function(mode,start,n,count) {
  if (count>10000) draws.push(count);
  return draw.call(this,mode,start,n,count);
};
"""
CHECK = """paired=>{
  const s=c.scene;
  if ((s.environment==='synapse')!==paired) throw Error('Wrong environment '+s.environment);
  const types=s.types.filter(t=>['Target cell','pMHC','Immune synapse'].includes(t.compartment) && !t.comparison);
  if (types.length<100 || types.some(t=>!!s.hiddenTypes[4*t.id]===paired))
    throw Error('Wrong visibility mask for target, pMHC or contact');
}"""


def review(browser,out,url):
    page=browser.new_page(viewport=dict(width=520,height=340))
    page.set_default_timeout(150000)
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.add_init_script(INIT+DRAWS)
    page.goto(url+'?notour=1&ui=advanced&q=low&style=realistic#tcell')
    page.wait_for_function('window.cellviewer?.scene?.json.contact && !!window.reviewFrame')
    page.evaluate("""()=>{
        window.c=cellviewer;
        c.S.lipidDensity='0.075';
        document.body.classList.add('noui');
        panel.classList.add('collapsed');
        window.change=(el,id)=>{el.value=id;el.dispatchEvent(new Event('change'))};
        window.shot=i=>change(moviePreset,'route-'+i);
        window.feature=i=>c.scene.featureButtons[i].click();
    }""")
    assert page.evaluate('[c.scene.n,c.scene.nt]')==[210224,1710]
    page.evaluate(CHECK,False)

    def capture(name,paired):
        page.evaluate(CHECK,paired)
        page.evaluate(DRAW)
        page.wait_for_function('!c.scene.resLoading && !c.scene.mem2.pendingKey && c.scene.mem2.cache.size>0')
        # A stream completion can replace all instance indices between
        # evaluate calls. Read the fine-detail list in the frame we draw.
        result=page.evaluate("paired=>{ draws.length=0; ("+DRAW+")();"+"""
            const s=c.scene, lip=[...s.mem2.cache.values()][0];
            const {data}=c._dbg.ids();
            let ribosome=0,target=0;
            for (const id of data) {
                const t=s.types[s.typeOf[id-1]];
                if (t?.pairedOnly) target++;
                if (t?.structure?.id==='6QZP') ribosome++;
            }
            if (!(lip.targetStart>0 && lip.targetStart<lip.count &&
                draws.includes(paired?lip.count:lip.targetStart) &&
                (paired || !draws.includes(lip.count)))) throw Error('Lipid draw mismatch '+[lip.count,lip.targetStart,draws]);
            if (paired!==!!target) throw Error('Target pixels '+target);
            const t=s.types.findIndex(t=>t.structure?.id==='6QZP');
            const fine=s.list.subarray(s.listStart[t],s.listStart[t]+s.fineCount[t]);
            const distance=Math.min(...Array.from(fine,i=>Math.hypot(...c.cam.target.map((v,j)=>v-s.inst[i*8+j]))));
            return {ribosome,target,environment:s.environment,whole:c.S.whole,cut:c.S.clip,
                extended:s.info[t].extended,radius:s.info[t].radius,distance};
        }""",paired)
        print(name,result,flush=True)
        page.screenshot(path=out/(name+'.jpg'),quality=92)
        return result

    page.evaluate("change(surroundings,'node');feature(8)")
    capture('target',True)
    page.evaluate("shot(1)")
    assert page.evaluate("moviePreset.selectedOptions[0].textContent.includes('Through the cell surface')")
    for i in range(4):
        page.evaluate('i=>keyList.children[i].click()',i)
        page.evaluate(CHECK,False)
        assert page.evaluate("surroundings.value==='node'")
    frame=capture('ribosome',False)
    assert frame['ribosome']>50 and frame['whole'] and frame['cut'],frame
    assert not frame['extended'] and frame['radius']>15 and frame['distance']<1,frame
    # Both receptor views reuse one lipid cache. Scrubbing restores the host route.
    page.evaluate('feature(0)')
    capture('bound',True)
    page.evaluate("change(movieSeek,440);movieSeek.dispatchEvent(new Event('input'))")
    page.evaluate(CHECK,False)
    page.evaluate('feature(4)')
    page.evaluate(CHECK,True)
    page.evaluate('feature(1)')
    capture('unbound',False)
    page.evaluate("shot(0);keyList.children[1].click()")
    page.evaluate(CHECK,True)
    page.evaluate("document.querySelector('[data-go-key=golgi]').click()")
    page.evaluate(CHECK,False)
    assert not errors,errors
    page.close()


if __name__=='__main__':
    output=Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        review(browser,output,sys.argv[2] if len(sys.argv)>2 else f'{VIEWER_URL}/')
        browser.close()
