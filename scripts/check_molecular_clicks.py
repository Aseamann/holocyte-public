"""Exercise real off-center double-clicks. Require visible proteins in the picking buffer."""
from check_scene_review import INIT, DRAW, Path, sys, sync_playwright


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
    page.goto(f'http://127.0.0.1:8765/?notour=1&ui=advanced&q=low&style=realistic#{cell}')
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
        assert result['visible']>=15 and result['fine']>=5, result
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

    surfaces={'ecoli':['Outer membrane'],'plant':['Cell wall'],'neuron':['Sending neuron','Receiving neuron']}
    page.evaluate("c.preset('whole',true)")
    page.evaluate(DRAW)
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


if __name__=='__main__':
    output=Path(sys.argv[1])
    output.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for name in sys.argv[2:] or ['ecoli','plant','neuron']:
            for size in [(920,560),(390,740)]:
                review(browser,output,name,size)
        browser.close()
