"""Exercise real off-center double-clicks. Require visible proteins in the picking buffer."""
from check_scene_review import VIEWER_URL, INIT, DRAW, Path, sys, sync_playwright


PIXELS = """(names)=>{
  const s=c.scene, {w,h,data,lipid}=c._dbg.ids(), positions=[], seen=new Set(), roles={}, fine=new Set();
  const margin=document.getElementById('panel').getBoundingClientRect().left||innerWidth;
  for (let i=0;i<data.length;i++){
    const id=data[i],t=s.typeOf[id-1],ty=s.types[t];
    const x=(i%w+.5)*innerWidth/w,y=(h-Math.floor(i/w)-.5)*innerHeight/h;
    if (x>margin-8 || y<90 || y>innerHeight-76) continue;
    if (ty && ty.kind!=='polymer' && !s.info[t].fixedLayer) {
      seen.add(id);
      if (ty.localRole) roles[ty.localRole]=(roles[ty.localRole]||0)+1;
      if (s.list.subarray(s.listStart[t],s.listStart[t]+s.fineCount[t]).includes(id-1)) fine.add(id);
    }
    if (names.includes(id===lipid?'lipid':ty?.name) && document.elementFromPoint(x,y).id==='gl') positions.push([x,y]);
  }
  const models=[...new Set([...fine].map(id=>s.types[s.typeOf[id-1]])
    .filter(t=>t.localRole && t.kind==='membrane_protein').map(t=>t.structure?.id).filter(Boolean))];
  return {point:positions[Math.floor(positions.length*.36)], visible:seen.size,roles,fine:fine.size,models};
}"""


def review(browser,out,cell,size):
    page=browser.new_page(viewport=dict(width=size[0],height=size[1]),has_touch=size[0]<600)
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.json && !!window.reviewFrame',timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');void 0")

    def capture(name,role):
        page.evaluate(DRAW)
        if page.evaluate('!!c.scene.resLoading'):
            page.wait_for_function('!!c.scene.resTex')
            page.evaluate(DRAW)
        result=page.evaluate(PIXELS,[])
        print(cell,size,name,result,page.evaluate('[c.cam.dist,c.cam.target]'),flush=True)
        page.screenshot(path=out/f'{cell}-{size[0]}-{name}.jpg',quality=92,timeout=90000)
        # A phone shows little more than half the area, so fewer proteins fit in it.
        # Most of a neuron's membrane protein is the sodium pump, which is large, so fewer still fit there.
        assert result['visible']>=((7 if cell=='neuron' else 10) if size[0]<600 else (12 if cell=='neuron' else 15)) and result['fine']>=5, result
        assert not role or result['roles'].get(role,0)>0,result
        if name=='mito_matrix':
            assert all(result['roles'].get(k) for k in ('mito','innerMito','matrix')),result
        if role=='thylakoid':
            assert result['roles'].get('lumen',0)>0,result
        if cell=='plant' and name in ('surface','plasma_membrane','tonoplast','envelope','grana'):
            expected={'tonoplast':{'4A01','5I32','5E1J'},'grana':{'3JCU','1RWT','6RQF'},
                      'envelope':{'7XZI','7BGH','5Y78'}}.get(name,{'1Z98','5KSD','7AAQ','5A2N'})
            assert expected.issubset(result['models']),(name,result)
        if role in ('er','golgi'):
            assert result['roles'].get(role+'Fluid',0)>0,result

    def hit(names):
        point=page.evaluate(PIXELS,names).get('point')
        assert point,(names,page.evaluate('c.cam.target'))
        if size[0]<600:
            page.touchscreen.tap(*point)
            page.touchscreen.tap(*point)
        else:
            page.mouse.dblclick(*point)
        page.evaluate(DRAW)
        assert page.evaluate('c.cam.anim?.to.dist<=110'),names

    surfaces={'ecoli':['Outer membrane'],'plant':['Cell wall'],'neuron':['Sending neuron','Receiving neuron'],
              }
    page.evaluate("c.preset('whole',true)")
    page.evaluate(DRAW)
    if cell in surfaces:   # a named outer surface: packed cells have none
        hit(surfaces[cell])
    if cell=='plant':
        page.evaluate('c.cam.anim.t=.77;reviewFrame(performance.now())')
        assert page.evaluate('!!c.cam.anim && !!c.scene.shaft && !!c.scene.crowd')
        page.screenshot(path=out/f'plant-{size[0]}-approach.jpg',quality=92,timeout=90000)
    capture('surface','outer' if cell=='ecoli' else 'surface')
    hit(['lipid'])
    capture('leaflet',None)
    if size[0]>600:
        page.evaluate("c.preset('split',true)")
        page.evaluate(DRAW)
        hit(['Soma cytoplasm' if cell=='neuron' else 'Cytoplasm'])
        capture('split',None)
    views=[('outer','outer'),('inner','inner')] if cell=='ecoli' else [('er_membrane','er'),('golgi','golgi')]
    if size[0]>600:
        if cell!='ecoli':
            views.extend([('mito_matrix','matrix'),('cristae','innerMito')])
        else:
            views.append(('chromosome',None))
        if cell=='plant':
            views.extend([('plasma_membrane','surface'),('envelope','chlOuter'),('tonoplast','tonoplast'),('grana','thylakoid')])
        elif cell=='neuron':
            views.extend([('plasma_membrane','surface'),('axon',None),('dendrite',None)])
    for key,role in views:
        page.evaluate("key=>document.querySelector('[data-go-key='+key+']').click()",key)
        capture(key,role)
    assert not errors,errors
    page.close()


PACKED=['tcell','fibroblast','rbc','platelet','colon','cardiomyocyte','beta_cell']


def packed(browser,out,cell,size):
    """A packed cell fills with molecules wherever the camera goes. Double-click it away from the middle,
    whole and cut open. Molecules have to be on screen where the flight ends, and at residue detail
    after a second double-click."""
    page=browser.new_page(viewport=dict(width=size[0],height=size[1]),has_touch=size[0]<600)
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
    page.wait_for_function('window.cellviewer?.scene?.json && !!window.reviewFrame',timeout=120000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');void 0")
    for view in ('whole','split'):
        for end in (-1,1):
            page.evaluate("v=>c.preset(v,true)",view)
            page.evaluate(DRAW)
            # The spot farthest toward one end of the cell that is on it and clear of the controls.
            spot=page.evaluate('''end=>{ const o=c.rayCellHit, hits=[];
              for (let y=100;y<innerHeight-60;y+=12) for (let x=20;x<innerWidth-20;x+=12)
                if (document.elementFromPoint(x,y)?.id==='gl' && o(x,y) && o(x-6,y) && o(x+6,y) && o(x,y-6) && o(x,y+6)) hits.push([x,y]);
              if (hits.length<4) return null;
              hits.sort((a,b)=>end*((a[0]+a[1])-(b[0]+b[1])));
              return hits[Math.floor(hits.length*.12)]; }''',end)
            assert spot,(cell,size,view,'no part of the cell can be clicked')
            # The first double-click lands among molecules. A second one brings residue detail.
            for step,fine in enumerate((0,5)):
                # Off center again, on open canvas: a floating label takes its own clicks.
                point=spot if not step else page.evaluate('''()=>{ for (let r=40;r<200;r+=12) for (let a=0;a<6.2;a+=.5) {
                    const x=innerWidth/2+r*Math.cos(a),y=innerHeight/2+r*Math.sin(a);
                    if (document.elementFromPoint(x,y)?.id==='gl') return [x,y]; } }''')
                before=page.evaluate('c.cam.dist')
                if size[0]<600:
                    page.touchscreen.tap(*point); page.touchscreen.tap(*point)
                else:
                    page.mouse.dblclick(*point)
                page.evaluate(DRAW)
                page.evaluate(DRAW)
                after=page.evaluate('c.cam.dist')
                assert after<before*.6,(cell,size,view,'double-click did not fly in',before,after)
                for _ in range(60):          # molecules arrive from the workers
                    page.wait_for_timeout(1000)
                    page.evaluate(DRAW)
                    got=page.evaluate(PIXELS,[])
                    # Packed cells keep the molecules drawn at residue detail in their own list.
                    got['fine']=page.evaluate('''()=>{ const s=c.scene,on=new Set(c._dbg.ids().data); let n=0;
                        for (let t=0;t<s.nt;t++) for (let k=0;k<s.listCount[t];k++) if (on.has(s.list[s.listStart[t]+k]+1)) n++;
                        return n; }''')
                    # The first patch shows before the rest of the neighborhood has loaded. Judge the loaded one.
                    if got['visible']>=15 and got['fine']>=fine and page.evaluate('''()=>!c.STREAM.busy && c.STREAM.c &&
                        Math.hypot(...c.STREAM.c.map((x,i)=>x-c.cam.target[i]))<c.STREAM.R*.3'''): break
                name=f'{view}-{"first" if end<0 else "far"}-{step+1}'
                page.screenshot(path=out/f'{cell}-{size[0]}-click-{name}.jpg',quality=90,timeout=90000)
                print(cell,size,name,[round(x) for x in point],round(after),got['visible'],got['fine'],flush=True)
                assert got['visible']>=15 and got['fine']>=fine,(cell,size,name,got)
                # A coarse cytoplasm bead (id 0xFFFF0000) in the middle hides the molecules behind it. Small filler
                # beads in the narrow gaps between organelles have the same id, and in the beta cell take up a tenth.
                ball=page.evaluate('''()=>{ const {w,h,data}=c._dbg.ids(); let n=0,all=0;
                  const R=h*.15, cx=w/2, cy=h/2;
                  for (let y=Math.ceil(cy-R);y<cy+R;y++) for (let x=Math.ceil(cx-R);x<cx+R;x++)
                    if (Math.hypot(x-cx,y-cy)<R) { all++; n+=data[y*w+x]===4294901760; }
                  return n/all; }''')
                assert ball<.15,(cell,size,name,'coarse beads cover the molecules',ball)
    assert not errors,errors
    page.close()


if __name__=='__main__':
    output=Path(sys.argv[1])
    output.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for name in sys.argv[2:] or ['ecoli','plant','neuron',*PACKED]:
            for size in [(920,560),(390,740)]:
                (packed if name in PACKED else review)(browser,output,name,size)
        browser.close()
