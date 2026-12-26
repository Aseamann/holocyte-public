"""Use every cell as a visitor would, on a desktop and a phone, and check docs/QUALITY.md in the browser.

    python3 scripts/check_features.py OUT [cell ...]      needs Playwright Chromium and the local server
"""
import json
import os
from check_scene_review import VIEWER_URL, INIT, DRAW, Path, sys, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENS = [(820, 1180), (390, 844), (360, 740), (844, 390)]    # touch: tablet, phone, small phone, phone on its side

# Controls a visitor can see, with the part of each that is inside its scroller. A control passes when a
# pointer at its center reaches it and it shares no area with another control or a floating panel.
LAYOUT = """()=>{
  const out=[], boxes=[];
  const vis=e=>e.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && getComputedStyle(e).pointerEvents!=='none';
  const name=e=>e.id||e.dataset.state||e.dataset.preset||e.textContent.trim().slice(0,24)||e.tagName;
  for (const e of document.querySelectorAll('button,select,input,summary,a[href]')) {
    if (!vis(e) || e.closest('#panel') || e.closest('dialog:not([open])')) continue;
    const r=e.getBoundingClientRect();
    if (r.width<2 || r.height<2) continue;
    if (r.right<=0 || r.left>=innerWidth || r.bottom<=0 || r.top>=innerHeight) { out.push(name(e)+' is off the screen'); continue; }
    if (r.left<-1 || r.top<-1 || r.right>innerWidth+1 || r.bottom>innerHeight+1) out.push(name(e)+' runs off the screen');
    const hit=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
    if (!(hit && (hit===e || e.contains(hit) || hit.contains(e) && hit.tagName==='LABEL')))
      out.push(name(e)+' cannot be clicked, '+(hit ? '#'+(hit.id||hit.className||hit.tagName) : 'nothing')+' is there');
    boxes.push([name(e),r,e]);
  }
  for (const id of ['flegend','scaleBar','stateRow','qbar','zoomBar']) {
    const e=document.getElementById(id);
    if (e && !e.hidden && e.checkVisibility({checkOpacity:true})) boxes.push(['#'+id,e.getBoundingClientRect(),e]);
  }
  for (let i=0;i<boxes.length;i++) for (let j=0;j<i;j++) {
    const [n,a,e]=boxes[i],[m,b,f]=boxes[j];
    if (e.contains(f) || f.contains(e)) continue;
    const w=Math.min(a.right,b.right)-Math.max(a.left,b.left), h=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top);
    if (w>1.5 && h>1.5) out.push(`${m} and ${n} overlap by ${Math.round(w)} by ${Math.round(h)} px`);
  }
  return [...new Set(out)];
}"""

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X)"
ANDROID = "Mozilla/5.0 (Linux; Android 10; K)"
PHONES = [(IPHONE, "Apple GPU", 402, 874, None, "high"), (IPHONE, "Apple GPU", 440, 956, None, "high"), (IPHONE, "Apple GPU", 393, 852, None, "medium"),
          (IPHONE, "Apple GPU", 414, 896, None, "low"), (IPHONE, "Apple GPU", 375, 667, None, "low"),
          (ANDROID, "Adreno (TM) 830", 412, 915, 8, "high"), (ANDROID, "ANGLE (Samsung Xclipse 950) on Vulkan", 412, 915, 8, "high"),
          (ANDROID, "Immortalis-G925 MC12", 412, 915, 8, "high"), (ANDROID, "Mali-G715", 412, 915, 8, "medium"), (ANDROID, "PowerVR D-Series DXT-48-1536 MC1", 412, 915, 8, "medium"),
          (ANDROID, "Adreno (TM) 750", 412, 915, 4, "medium"), (ANDROID, "Adreno (TM) 619", 412, 915, 8, "low"), (ANDROID, "Mali-G57 MC2", 412, 915, 4, "low"),
          (ANDROID, "", 412, 915, None, "low")]


def phones(browser):
    """U10: the quality a phone starts with."""
    page = browser.new_page()
    page.goto(f"{VIEWER_URL}/?notour=1&q=low#rbc")
    page.wait_for_function("!!window.cellviewer?.phoneQuality")
    bad = []
    for ua, chip, w, h, memory, want in PHONES:
        for a, b in ((w, h), (h, w)):
            got = page.evaluate("a=>cellviewer.phoneQuality(a)", dict(ua=ua, chip=chip, width=a, height=b, memory=memory))
            if got != want:
                bad.append(("U10", f"{chip} {a}x{b} starts at {got}, not {want}"))
    page.evaluate("()=>{cellviewer.S.quality='high'; cellviewer.stepDown()}")
    if page.evaluate("cellviewer.S.quality") != "high":
        bad.append(("U10", "a computer was moved off the quality it had"))
    page.close()
    for b in bad:
        print("  FAIL", *b, flush=True)
    return bad


def addresses(browser):
    """S5: on the public site a chosen cell brings its address, title and text along. The pages are stood in for here."""
    page, bad = browser.new_page(), []
    cat = json.loads((ROOT / "viewer/scenes.json").read_text())
    for s in cat["scenes"]:
        s["slug"] = "page-of-" + s["id"].replace("_", "-")
    stand_in = lambda r: r.fulfill(content_type="text/html", body=(                                  # noqa: E731
        f"<title>Title of {r.request.url.rsplit('/', 1)[1]}</title><details id='aboutCell'><summary>About this cell</summary>"
        f"<div id='aboutCellText'><h1>{r.request.url.rsplit('/', 1)[1]}</h1></div></details>"))
    page.route("**/scenes.json*", lambda r: r.fulfill(json=cat))
    page.route("**/cell/*", stand_in)
    # the gate serves every page with this, so files still load from an address like /cell/platelet
    page.add_init_script("new MutationObserver((m,o)=>{if(document.head&&!document.querySelector('base')){const b=document.createElement('base');b.href='/';document.head.prepend(b);o.disconnect()}}).observe(document,{childList:true,subtree:true})")
    page.goto(f"{VIEWER_URL}/?notour=1&q=low#rbc")
    page.wait_for_function("!!window.cellviewer?.sceneObj", timeout=120000)
    for cell in ("ecoli", "mpneumoniae"):
        page.evaluate("id=>{sceneSel.value=id;sceneSel.dispatchEvent(new Event('change'))}", cell)
        page.wait_for_timeout(1500)
        page.wait_for_function("!!window.cellviewer?.sceneObj", timeout=120000)
        page.wait_for_timeout(1500)
        want = f"page-of-{cell}"
        got = page.evaluate("()=>({at:location.pathname,title:document.title,h1:[...document.querySelectorAll('h1')].map(x=>x.textContent),shown:!aboutCell.hidden,broken:!errlog.hidden&&!errlog.dataset.notice})")
        if got != dict(at=f"/cell/{want}", title=f"Title of {want}", h1=[want], shown=True, broken=False):
            bad.append(("S5", f"after choosing {cell} the page is {got}"))
    page.close()
    for b in bad:
        print("  FAIL", *b, flush=True)
    return bad


# With the panel open, each of its controls is brought into view and must be reachable.
PANEL = """()=>{
  const out=[], pane=document.getElementById('panel');
  for (const tab of document.querySelectorAll('button[aria-controls^=pane]')) {
    tab.click();
    for (const e of pane.querySelectorAll('button,select,input:not([type=file]),summary')) {
      if (!e.checkVisibility({checkOpacity:true}) || e.disabled) continue;
      e.scrollIntoView({block:'center'});
      const r=e.getBoundingClientRect();
      if (r.width<2 || r.height<2) continue;
      const hit=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);
      const ok=hit && (hit===e || e.contains(hit) || hit.closest('label')?.contains(e));
      if (!ok) out.push((e.id||e.textContent.trim().slice(0,24))+' in the panel cannot be clicked, '+(hit?'#'+(hit.id||hit.className||hit.tagName):'nothing')+' is there');
    }
  }
  document.querySelector('button[aria-controls=paneViews]').click();
  return out;
}"""


class Visit:
    def __init__(self, browser, out, cell, touch):
        self.cell, self.out, self.found = cell, out, []
        size = SCREENS[0] if touch else (1280, 800)
        self.ctx = browser.new_context(viewport=dict(width=size[0], height=size[1]), is_mobile=touch, has_touch=touch)
        self.page = p = self.ctx.new_page()
        p.on("pageerror", lambda e: self.bad("U8", str(e)))
        p.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and self.bad("U8", m.text[:300]))
        p.add_init_script(INIT)
        p.goto(f"{VIEWER_URL}/?notour=1&q=low&ui=normal#{cell}")
        self.ready()

    def ready(self, state=None):
        self.page.wait_for_function("s=>window.cellviewer?.sceneObj && !!window.reviewFrame && (!s || cellviewer.scene.json.state===s)", arg=state, timeout=120000)
        # the public site adds this line (deploy/site/gate.py), so every layout is checked with it
        self.page.evaluate("()=>{window.c=cellviewer;aboutCell.hidden=false;aboutCellText.innerHTML='<p>'+'Words about this cell. '.repeat(60)+'<a href=\"#\">Its data</a></p>'}")
        self.draw()

    def draw(self):
        self.page.evaluate(DRAW)

    def bad(self, rule, what):
        self.found.append((rule, what))
        print(f"  FAIL {rule} {self.cell}: {what}", flush=True)

    def want(self, rule, expression, what):
        got = self.page.evaluate(expression)
        if not got:
            self.bad(rule, what)
        return got

    def shot(self, name):
        self.draw()
        self.page.screenshot(path=self.out / f"{self.cell}-{name}.jpg", quality=85, timeout=90000)


def surroundings(v, state=""):
    """Every kind of surroundings: drawn, not sliced, and out of the way up close."""
    p = v.page
    names = p.evaluate("[...surroundings.options].map(o=>o.value).filter(x=>x!=='none')")
    if not names:
        v.bad("F6", "no surroundings to choose")
    for env in names:
        p.evaluate("e=>{surroundings.value=e;surroundings.dispatchEvent(new Event('change'))}", env)
        v.draw()
        v.draw()    # the first frame builds it, the second is what a visitor sees
        # Points of the surroundings that fall in the picture, and how many the camera leaves out.
        got = p.evaluate("""()=>{ const s=c.scene,F=c.F,n=s.neighbors; if (!n) return {count:0};
          const gl=document.getElementById('gl').getContext('webgl2');
          gl.bindBuffer(gl.ARRAY_BUFFER,n.vbo);
          const v=new Float32Array(gl.getBufferParameter(gl.ARRAY_BUFFER,gl.BUFFER_SIZE)/4);
          gl.getBufferSubData(gl.ARRAY_BUFFER,0,v);
          const t=Math.tan(c.cam.fov/2); let seen=0,near=0,far=0;
          for (let i=0;i<v.length;i+=9*3) {
            const d=[v[i]-F.eye[0],v[i+1]-F.eye[1],v[i+2]-F.eye[2]], dot=a=>a[0]*d[0]+a[1]*d[1]+a[2]*d[2];
            const z=dot(F.fwd); if (z<=0 || Math.abs(dot(F.up))>z*t || Math.abs(dot(F.right))>z*t*F.aspect) continue;
            seen++; near+=z<F.near; far+=z>F.far;
          }
          return {count:n.count,seen,near,far}; }""")
        if not got["count"]:
            v.bad("F6", f"{env} draws nothing")
        elif got["count"] > 3.3e6:
            v.bad("U7", f"{env} has {got['count'] // 3} triangles")
        elif max(got["near"], got["far"]) > .002 * got["seen"]:
            v.bad("V1", f"{env} is sliced by the camera: of {got['seen']} points in the picture, {got['near']} are too near and {got['far']} too far")
        v.shot(f"{state}around-{env}")
        if p.evaluate("c._dbg.tissueShown()"):     # zooming in must not make the neighbors vanish at once
            keep = p.evaluate("""()=>{ c.cam.anim=null; const d=c.cam.dist, out=[];
              for (let k=1;k>.02;k*=.94) { c.cam.dist=d*k; out.push(c._dbg.tissueKeep()); } c.cam.dist=d; return out; }""")
            if keep[11] < 1:
                v.bad("V2", f"{env} is gone when zoomed in to half the distance")
            if keep[-1] > 0:
                v.bad("V2", f"{env} is still drawn inside the cell")
            if max(a - b for a, b in zip(keep, keep[1:])) > .6:
                v.bad("V2", f"{env} vanishes at once instead of fading")
    if p.evaluate("!!c.scene.json.state"):
        for name in ("whole", "split"):
            p.evaluate("n=>c.preset(n,true)", name)
            v.draw()
            if p.evaluate("c._dbg.tissueShown()"):
                v.bad("V2", f"the tissue is still drawn in the {name} view")
    p.evaluate("()=>{surroundings.value='none';surroundings.dispatchEvent(new Event('change'))}")
    v.draw()


# Deepest reach of the Golgi stack and the mitochondria into the nucleus, in nm. Below zero is outside.
INSIDE = """()=>{ const g=c.scene.ctx?.geo, SH=g?.SH; if (!SH?.hasNuc || !SH.nucDepth) return null;
  const at=(p,a,x,b,y)=>[0,1,2].map(j=>p[j]+a[j]*x+b[j]*y), cr=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  const deep={golgi:-1e9,mitochondrion:-1e9}, see=(k,p)=>{deep[k]=Math.max(deep[k],SH.nucDepth(p))};
  for (const z of g.golgi||[]) for (const r of [0,z.R/2,z.R]) for (let a=0;a<24;a++) for (const e of [-1,1])
    see('golgi',at(at(z.c,z.b1,r*Math.cos(a*.2618),z.b2,r*Math.sin(a*.2618)),z.n,e*z.w-r*r/(2*z.Rc),z.n,0));
  for (const m of g.mito||[]) {
    if (!m.d || !(m.L>0)) continue;
    let u=cr(m.d,Math.abs(m.d[0])<.9?[1,0,0]:[0,1,0]); const l=Math.hypot(...u); u=u.map(x=>x/l); const w=cr(m.d,u), h=Math.max(0,m.L/2-m.r);
    for (let i=0;i<=8;i++) for (let a=0;a<8;a++) see('mitochondrion',at(at(m.p,m.d,-h+h*i/4,u,m.r*Math.cos(a*.7854)),w,m.r*Math.sin(a*.7854),w,0));
  }
  return deep; }"""

# Drag the phone sheet by its handle and read what it covers.
SHEET = """()=>{ const pn=document.getElementById('panel'), r=pn.getBoundingClientRect(), q=document.getElementById('qbar').getBoundingClientRect();
  return {shut:pn.classList.contains('collapsed'),height:r.height,over:q.height ? q.bottom-r.top : 0,shift:c.F.shiftY*innerHeight,tabs:document.getElementById('panelNav').getBoundingClientRect().bottom<=innerHeight+1}; }"""


def sheet(v):
    """The phone panel takes the height it is dragged to, never covers the buttons on top, and leaves the cell in view."""
    p = v.page
    p.evaluate("()=>{if(document.getElementById('panel').classList.contains('collapsed'))panelToggle.click()}")
    H = p.viewport_size["height"]

    def drag(to):
        b = p.locator("#panelGrip").bounding_box()
        p.mouse.move(b["x"] + b["width"] / 2, b["y"] + 12)
        p.mouse.down()
        p.mouse.move(b["x"] + b["width"] / 2, (b["y"] + to) / 2)
        p.mouse.move(b["x"] + b["width"] / 2, to + 12)
        p.mouse.up()
        v.draw()
        return p.evaluate(SHEET)
    for share in (.3, .5):
        got = drag(H * (1 - share))
        if abs(got["height"] - share * H) > 6:
            v.bad("U9", f"dragged to {share:.0%} of the screen, the panel is {got['height'] / H:.0%}")
        if got["shift"] > got["height"]:
            v.bad("U9", "the cell moves up by more than the panel's height")
    if drag(20)["over"] > 0:
        v.bad("U9", "at its tallest the panel covers the buttons on top")
    got = drag(H - 80)
    if got["shut"] or got["height"] > 110 or not got["tabs"]:
        v.bad("U9", f"at its smallest the panel is {got['height']:.0f} px and does not show its tabs alone")
    v.shot("sheet-small")
    p.click("#panelNav button")
    v.draw()
    if p.evaluate(SHEET)["height"] < .3 * H:
        v.bad("U9", "a tab does not open the panel")
    if not drag(H + 60)["shut"]:
        v.bad("U9", "pulling the panel off the bottom does not close it")


def pressed_view(v, where):
    v.want("U3", """()=>{ const b=[...document.querySelectorAll('.viewGroup button[aria-pressed=true]')];
      if (b.length!==1) return false;
      const k=b[0].dataset.preset; return !k || k==='region' || k==='membrane' || (k==='whole')===!c.S.clip; }""",
           f"{where}: the highlighted view button does not match the view")


def blood(v):
    """F15: each blood type shows its own sugars, on the cell itself."""
    p = v.page
    v.want("F15", "stateRow.hidden", "the blood types are offered before their view is open")
    p.evaluate("document.querySelector('#landmarks [data-stop=blood]').click()")
    v.draw()
    v.want("F15", "!stateRow.hidden && stateRow.querySelectorAll('[data-blood]').length===5 && c.S.blood==='all'", "the blood type view does not bring up the types")
    p.wait_for_timeout(600)
    ends = dict(O=set(), A={"A"}, B={"B"}, AB={"A", "B"}, all={"A", "B"})
    for mode, want in ends.items():
        before = p.evaluate("[...c.cam.target,c.cam.dist,c.cam.yaw,c.cam.pitch]")
        p.click(f'#stateRow [data-blood="{mode}"]')
        p.evaluate("c.cam.anim && (c.cam.anim.dur=.01)")
        for _ in range(12):   # land, load the neighborhood, then place the labels
            v.draw()
            if not p.evaluate("!!c.cam.anim") and p.evaluate("[...document.querySelectorAll('#labels .tag3d')].filter(e=>e.style.opacity==='1').length") > 3:
                break
            p.wait_for_timeout(400)
        else:
            v.bad("F15", f"type {mode} never settled into a labeled view")
        got = p.evaluate("""()=>{const s=c.scene, h=s.hiddenTypes, on=s.types.map((t,i)=>[t,i]).filter(([t,i])=>t.bloodtype&&!h[4*i]);
          const parts=new Set(on.map(([t])=>t.bloodtype.part));
          return {ends:[...parts].filter(x=>x==='A'||x==='B'), base:parts.has('chain')&&parts.has('H'),
            strips:on.filter(([t])=>'strip' in t.bloodtype).map(([t])=>t.bloodtype.part+t.bloodtype.strip).filter((x,i,a)=>a.indexOf(x)===i).sort().join(),
            legend:['A','B'].filter(x=>flegend.innerText.includes('('+x+' sugar)')), pressed:[...document.querySelectorAll('#stateRow [aria-pressed=true]')].map(b=>b.dataset.blood).join(),
            tags:[...document.querySelectorAll('#labels .tag3d')].filter(e=>e.style.opacity==='1').map(e=>e.textContent)}}""")
        if set(got["ends"]) != want or not got["base"]:
            v.bad("F15", f"type {mode} shows the ends {got['ends']}")
        if mode == "all" and got["strips"] != "A1,A3,B2,B3":
            v.bad("F15", f"the four strips hold {got['strips']}")
        if set(got["legend"]) != want:
            v.bad("F15", f"the legend for type {mode} lists {got['legend']}")
        if got["pressed"] != mode:
            v.bad("F15", f"type {mode} is chosen but the button for {got['pressed']!r} is lit")
        if mode == "all" and sum(t.startswith("Type ") for t in got["tags"]) < 4:
            v.bad("F15", f"the four strips are labeled {got['tags']}")
        if mode in ("A", "B", "AB") and p.evaluate("[...c.cam.target,c.cam.dist,c.cam.yaw,c.cam.pitch]") != before:
            v.bad("F15", f"the camera moved on the way to type {mode}")
        v.shot("blood-" + mode)
    p.click('#stateRow [data-blood="O"]')
    if p.evaluate("c.scene.types.some((t,i)=>['A','B'].includes(t.bloodtype?.part)&&!c.scene.hiddenTypes[4*i])"):
        v.bad("F15", "type O keeps an A or B end after the comparison")
    p.evaluate("document.querySelector('#landmarks [data-stop=bloodends]').click()")
    v.draw()
    p.evaluate("c.preset('whole')")
    v.draw()
    v.want("F15", "stateRow.hidden && c.S.blood!=='all'", "the blood types stay up after leaving their view")


def zoom_bar(v, where):
    """U11: the bar goes from molecules to everything, by dragging, keys and buttons, along the line of sight."""
    p = v.page
    r = p.evaluate("()=>{const b=zoomBar,r=zoomTrack.getBoundingClientRect();return b.hidden?null:[r.left+r.width/2,r.top,r.height]}")
    if not r:
        v.bad("U11", f"{where}: no zoom bar")
        return

    def rest():
        last = 0
        for _ in range(60):
            v.draw()
            now = p.evaluate("c.cam.dist")
            if abs(now / (last or 1) - 1) < .003:
                break
            last = now
            p.wait_for_timeout(30)
        return now
    far = p.evaluate("c._dbg.zoomMax()")
    p.mouse.move(r[0], r[1] + r[2] / 2)
    p.mouse.down()
    p.mouse.move(r[0], r[1] + r[2] - .5, steps=4)
    out = rest()
    p.mouse.move(r[0], r[1] + .5, steps=6)
    near = rest()
    p.mouse.up()
    if out < far * .85 or near > 16:
        v.bad("U11", f"{where}: dragging the zoom bar goes from {out:.0f} to {near:.0f} nm, not {far:.0f} to 14")
    p.focus("#zoomTrack")
    p.keyboard.press("PageDown")
    keyed = rest()
    p.click("#zoomOut")
    if not near * 2 < keyed < rest():
        v.bad("U11", f"{where}: the keys or the buttons of the zoom bar do not zoom out")
    p.evaluate("c.preset('whole')")
    v.draw()


def picture(v):
    """F17: what comes out of Take a picture, decoded."""
    p = v.page

    def take(name, **want):
        want = dict(dict(bg="scene", type="png", full=False), **want)
        p.evaluate("w=>{shot.querySelector(`[data-bg=${w.bg}]`).click();shot.querySelector(`[data-type=${w.type}]`).click();c.PIC.long=480;shotFull.checked=w.full}", want)
        p.evaluate("()=>c.takePicture()")
        return p.evaluate("""async()=>{ if (picView.hidden) return null; const i=await createImageBitmap(await (await fetch(picImg.src)).blob());
          const k=document.createElement('canvas'); k.width=i.width; k.height=i.height; const x=k.getContext('2d'); x.drawImage(i,0,0);
          const d=x.getImageData(0,0,i.width,i.height).data; let clear=0,solid=0,white=0;
          for(let q=0;q<d.length;q+=4){clear+=d[q+3]===0;solid+=d[q+3]===255;white+=d[q]>250&&d[q+1]>250&&d[q+2]>250&&d[q+3]===255}
          const n=d.length/4, o={clear:clear/n,solid:solid/n,white:white/n,type:c.PIC.blob.type,info:picInfo.textContent}; picClose.click(); return o; }""") or v.bad("F17", f"no {name} picture")
    p.evaluate("c.preset('whole')")
    v.draw()
    p.evaluate("c.cam.anim=null;c.cam.dist=c._dbg.zoomMax()*.5")       # far enough that tissue does not fill the frame
    v.draw()
    if p.evaluate("Math.abs(c.cam.dist/(c._dbg.zoomMax()*.5)-1)>.02"):      # a late camera move: tissue would fill the picture
        p.evaluate("c.cam.anim=null;c.cam.dist=c._dbg.zoomMax()*.5")
        v.draw()
    p.click("#qPhoto")
    p.evaluate("()=>{shotLabels.checked=shotScale.checked=false}")
    got = take("see-through", bg="clear")
    if got and (got["type"] != "image/png" or got["clear"] < .03 or got["solid"] < .003):
        v.bad("F17", f"the see-through picture is {got}, camera at {p.evaluate('c.cam.dist/c._dbg.zoomMax()'):.2f} of the way out")
    got = take("white", bg="white", type="jpeg")
    if got and (got["type"] != "image/jpeg" or got["solid"] < 1 or got["white"] < .03):
        v.bad("F17", f"the white picture is {got}")
    if v.cell == "tcell":          # these two load residue detail, which is slow without a graphics card
        p.evaluate("c.preset('membrane')")
        v.draw()
        got = take("full protein", full=True)
        if got and "in full" not in got["info"]:
            v.bad("F17", f"a picture with full proteins says {got['info']!r}")
        p.evaluate("()=>{shotFull.checked=false;c.selectType(c.scene.types.findIndex(t=>t.gene==='CD8A'))}")
        v.draw()
        p.wait_for_timeout(400)
        p.evaluate("shotOnly.click()")
        v.draw()
        got = take("single molecule", bg="clear")
        if got and not (got["clear"] > .2 and got["solid"] > .01):
            v.bad("F17", f"the picture of one molecule is {got}")
        p.evaluate("c.endSolo()")
    p.evaluate("()=>{c.PIC.bg='scene';c.PIC.type='png';shotFull.checked=false;shotScale.checked=true;shotClose.click();c.preset('whole')}")
    v.draw()


def aims(v, state):
    """F16: each view about one molecule ends on a real copy, selected, near the middle and named in the caption."""
    p = v.page
    stops = p.evaluate("()=>{c.ctStart();const x=c.CT.stops.map((s,i)=>[i,s.id,s.sight,s.tag]).filter(s=>s[2]);ctExit.click();return x}")
    for _, key, sight, tag in stops:
        if not p.evaluate("k=>{const b=document.querySelector(`#landmarks [data-stop=\"${k}\"]`);if(!b||b.hidden)return false;b.click();return true}", key):
            v.bad("F16", f"{state}: no Featured View for {key}")
            continue
        for _ in range(120):
            v.draw()
            if p.evaluate("c._dbg.SUBJECT.ready && !c.cam.anim"):
                break
            p.wait_for_timeout(150)
        got = p.evaluate("""()=>{ const q=c._dbg.SUBJECT, t=q.t, F=c.F; if (!q.ready) return {why:'it never found '+q.st?.sight};
          const d=c.S.selAt.map((x,i)=>x-c.cam.target[i]);
          return { type:c.S.selType===t&&c.S.selIdx!=null, off:Math.hypot(...d), r:c.scene.info[t].radius, dist:c.cam.dist, placed:q.placed,
            text:landmarkNote.textContent+' '+landmarkFact.textContent }; }""")
        name = tag or sight.split("@")[0]
        if got.get("why") or not got["type"] or got["off"] > got["r"] + 1:
            v.bad("F16", f"{state}, {key}: {got.get('why') or 'the view is not on the molecule it is about'}")
        elif name.lower() not in got["text"].lower():
            v.bad("F16", f"{state}, {key}: the caption does not name {name}")
        elif got["placed"] != ("one copy was placed" in got["text"]):
            v.bad("F16", f"{state}, {key}: the caption does not say whether the copy was placed")
        v.shot(f"{state}-{key}")
    p.evaluate("c.preset('whole')")
    v.draw()


def ramp(v):
    """U12: distance from gray, in OKLab, rises with every step of the change coloring, on both sides."""
    got = v.page.evaluate("""()=>{ const lin=x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4;
      const lab=q=>{const [r,g,b]=q.map(lin),l=Math.cbrt(.4122*r+.5363*g+.0515*b),m=Math.cbrt(.2119*r+.6807*g+.1074*b),s=Math.cbrt(.0883*r+.2817*g+.63*b);
        return [.2105*l+.7936*m-.0041*s,1.978*l-2.4286*m+.4506*s,.0259*l+.7828*m-.8087*s]};
      const d=c._dbg, o=lab(d.CHANGE_FLAT), far=f=>Math.hypot(...lab(d.rampColor(f)).map((x,i)=>x-o[i]));
      return [1,-1].map(k=>[1.55,2,3,5,7,10].map(f=>far(f**k))); }""")
    for side, d in zip(("more", "less"), got):
        if d[0] < .08 or any(b <= a for a, b in zip(d, d[1:])):
            v.bad("U12", f"the colors for {side} are not steadily further from gray: {[round(x, 3) for x in d]}")


def droplet(v):
    """V17: the cut droplet is full of fat molecules, flat, from the rim to the middle of the picture."""
    p = v.page
    for key in ("fatmol", "fat"):
        p.evaluate("k=>document.querySelector(`#landmarks [data-stop=${k}]`).click()", key)
        for _ in range(20):
            v.draw()
            p.wait_for_timeout(200)
        got = p.evaluate("""()=>{ const q=c._dbg.ids(), b=0xFFFE0000, m=0xFFFF0000; let fat=0, body=0; const kinds=new Set();
          for (const x of q.data) { if (x>=b&&x<m) { fat++; kinds.add(x); } else if (x===m+12) body++; }
          return {fat:fat/q.data.length, body:body/q.data.length, kinds:kinds.size}; }""")
        if got["fat"] < .15 or got["kinds"] < 20 or got["body"] > got["fat"] * .4:
            v.bad("V17", f"{key}: {got['fat']:.0%} of the view is fat molecules, {got['body']:.0%} smooth body, {got['kinds']} molecules")
        v.shot("droplet-" + key)
    p.evaluate("c.preset('whole')")
    v.draw()


def desktop(browser, out, entry):
    cell = entry["id"]
    v = Visit(browser, out, cell, False)
    p = v.page
    pressed_view(v, "on opening")
    if entry.get("states"):
        v.want("F12", "c.S.colorMode==='change' && /More in cancer/.test(flegend.innerText)", "does not open colored by change")
    v.want("U1", "[...document.querySelectorAll('#cellBtn *')].every(e=>e.scrollWidth<=e.clientWidth+1||!e.clientWidth)", "the cell name is cut off in the Change cell button")
    for x in p.evaluate(LAYOUT):
        v.bad("U1/U2", "1280x800: " + x)
    for x in p.evaluate(PANEL):
        v.bad("U1", "1280x800: " + x)
    v.shot("open")
    # Its page of real data opens in a new tab
    with v.ctx.expect_page(timeout=60000) as tab:
        p.click("#qData")
    tab = tab.value
    tab.wait_for_load_state()
    if not tab.url.endswith(f"/evidence/{cell}.html") or not tab.query_selector("h1") or "data behind" not in tab.inner_text("h1"):
        v.bad("F14", f"Real data opens {tab.url}")
    tab.close()
    # Change cell
    p.click("#cellBtn")
    here = p.evaluate("[...document.querySelectorAll('.cellcard')].filter(b=>b.getAttribute('aria-current')==='true' && /You are here/.test(getComputedStyle(b.querySelector('b'),'::after').content)).map(b=>b.dataset.cell)")
    if here != [cell]:
        v.bad("U4", f"You are here is on {here}")
    p.evaluate("document.getElementById('cells').close()")
    beads = p.evaluate("c.scene.ctx?.count||0")
    if beads > 1.6e6:
        v.bad("U7", f"{beads} cell-scale beads")
    for what, deep in (p.evaluate(INSIDE) or {}).items():
        if deep > -20:
            v.bad("V15", f"a {what} reaches the nucleus ({deep:.0f} nm)")
    # Views and animations
    n = p.evaluate("[...landmarks.children].length")
    places = p.evaluate("()=>{c.ctStart();const n=c.CT.stops.length;ctExit.click();return n}")
    if n < max(2, min(3, places - 2)):
        v.bad("F4", f"{n} Featured Views for a tour of {places} stops")
    groups = p.evaluate("[...moviePreset.querySelectorAll('optgroup')].map(g=>[g.label,g.children.length])")
    if not any("ourney" in g[0] and g[1] for g in groups) or not any("close-up" in g[0] and g[1] for g in groups):
        v.bad("F5", f"animations offered: {groups}")
    # Tour captions in Normal mode
    missing = p.evaluate("""()=>{ c.setMode('normal'); c.ctStart(); const x=c.CT.stops.filter(s=>!s.key).map(s=>s.title); ctExit.click(); return x; }""")
    if missing:
        v.bad("F2", f"no everyday caption for {missing}")
    # A molecule is cut away whole, so a plane a hair below its center removes the thing the stop is about
    # Packed cells aim at the subject itself. Hand-built cells aim at a point that frames it, so this skips them.
    lost = p.evaluate("""()=>{ c.ctStart(); const i={x:0,y:1,z:2};
      const x=c.CT.stops.filter(s=>!c.scene.authored && s.v.clip && s.v.dist<1000 && s.v.target[i[s.v.clip.axis]]>s.v.clip.pos).map(s=>s.title);
      const h=c.CT.stops.findIndex(s=>s.hide); if (h>=0) c.ctGo(h);
      const hid=h<0 || !!c.scene.stopHide; ctExit.click();
      return [...x.map(t=>'the cut removes the subject of '+t), ...(hid?[]:['a stop does not hide what it says']), ...(c.scene.stopHide?['parts hidden by a stop stay hidden after the tour']:[])]; }""")
    for x in lost:
        v.bad("V13", x)
    # A tour belongs to the cell it started in
    other = "rbc" if cell != "rbc" else "platelet"
    p.evaluate("()=>{c.ctStart()}")
    p.evaluate("o=>{window.was=c.scene;sceneSel.value=o;sceneSel.dispatchEvent(new Event('change'))}", other)
    p.wait_for_function("c.scene && c.scene!==window.was", timeout=120000)
    v.draw()
    if p.evaluate("c.CT.on"):
        v.bad("F3", "a tour carries on after changing cell")
    p.evaluate("o=>{window.was=c.scene;sceneSel.value=o;sceneSel.dispatchEvent(new Event('change'))}", cell)
    p.wait_for_function("c.scene && c.scene!==window.was", timeout=120000)
    v.draw()
    # Legend follows the coloring
    v.draw()
    for mode in p.evaluate("[...colorMode.options].filter(o=>!o.disabled&&!o.hidden).map(o=>o.value)"):
        p.evaluate("m=>{colorMode.value=m;colorMode.dispatchEvent(new Event('change'))}", mode)
        v.draw()
        t = p.evaluate("flegend.innerText")
        key = dict(change="More in cancer", compartment="By compartment", confidence="confidence", category="Function").get(mode)
        if key and key.lower() not in t.lower():
            v.bad("U5", f"coloring by {mode} shows the legend {t[:40]!r}")
    p.evaluate("()=>{colorMode.selectedIndex=0;colorMode.dispatchEvent(new Event('change'))}")
    surroundings(v)
    if p.evaluate("!!c.scene.json.bloodtypes"):
        blood(v)
    zoom_bar(v, "1280x800")
    picture(v)
    if p.evaluate("!!c.scene.ctx?.geo?.drops?.length"):
        droplet(v)
    if entry.get("states"):
        ramp(v)
    aims(v, p.evaluate("c.scene.json.state||'only'"))
    # States, both ways, with a real click on the button
    for st in (entry.get("states") or [])[1:] + (entry.get("states") or [])[:1]:
        before = p.evaluate("[c.cam.dist,c.cam.yaw]")
        p.click(f'#stateRow [data-state="{st["id"]}"]', timeout=60000)
        v.ready(st["id"])
        after = p.evaluate("[c.cam.dist,c.cam.yaw]")
        if max(abs(a - b) / max(abs(b), .1) for a, b in zip(after, before)) > .02:
            v.bad("F13", f"the camera moved on the way to {st['id']}")
        surroundings(v, st["id"] + "-")
        if st is entry["states"][1]:
            aims(v, st["id"])
    v.ctx.close()
    return v.found


def touch(browser, out, entry):
    v = Visit(browser, out, entry["id"], True)
    p = v.page
    for w, h in SCREENS:
        p.set_viewport_size(dict(width=w, height=h))
        for panel in (False, True):
            p.evaluate("open=>{const p=document.getElementById('panel');if(p.classList.contains('collapsed')===open)panelToggle.click()}", panel)
            v.draw()
            p.wait_for_timeout(350)       # the zoom bar finds its place three times a second
            if panel:
                for x in p.evaluate(PANEL):
                    v.bad("U1", f"{w}x{h}: {x}")
                v.want("U1", "()=>{const r=panelToggle.getBoundingClientRect(),h=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);return panelToggle.contains(h)}",
                       f"{w}x{h}: the open panel cannot be closed")
            if not panel or w > 700:          # on a phone the open panel covers the rest on purpose
                for x in p.evaluate(LAYOUT):
                    v.bad("U1/U2", f"{w}x{h}{' with the panel open' if panel else ''}: {x}")
                if p.evaluate("!!c.scene.json.bloodtypes"):       # the row of blood types comes up here
                    p.evaluate("document.querySelector('#landmarks [data-stop=blood]').click()")
                    v.draw()
                    p.wait_for_timeout(700)
                    for x in p.evaluate(LAYOUT):
                        v.bad("U1/U2", f"{w}x{h}{' with the panel open' if panel else ''}, blood types: {x}")
                    v.shot(f"{w}x{h}-blood{'-panel' if panel else ''}")
                    p.evaluate("c.preset('whole')")
                    v.draw()
                    p.wait_for_timeout(350)
            if not panel:
                v.want("U5", "flegend.hidden || !flegend.checkVisibility() || flegend.scrollWidth<=flegend.clientWidth+1", f"{w}x{h}: the legend is cut off at the side")
                v.shot(f"{w}x{h}")
        p.evaluate("()=>{if(!document.getElementById('panel').classList.contains('collapsed'))panelToggle.click()}")
        p.evaluate("aboutCell.open=true")
        v.want("U13", """()=>{const r=aboutCell.getBoundingClientRect(),s=aboutCell.querySelector('summary').getBoundingClientRect();
          const at=(x,y)=>aboutCell.contains(document.elementFromPoint(x,y));
          return r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight&&at(s.left+20,(s.top+s.bottom)/2)&&at((r.left+r.right)/2,r.bottom-12)&&at(r.right-20,(r.top+r.bottom)/2)}""",
               f"{w}x{h}: the text about the cell runs off the screen or is covered")
        v.shot(f"{w}x{h}-about")
        p.evaluate("aboutCell.open=false")
        p.evaluate("c.ctStart()")
        v.draw()
        for x in p.evaluate(LAYOUT):
            v.bad("U1/U2", f"{w}x{h} on the tour: {x}")
        p.evaluate("ctExit.click()")
    p.set_viewport_size(dict(width=390, height=844))
    v.draw()
    sheet(v)
    p.evaluate("()=>{if(!document.getElementById('panel').classList.contains('collapsed'))panelToggle.click()}")
    v.draw()
    p.wait_for_timeout(400)
    zoom_bar(v, "390x844")
    v.ctx.close()
    return v.found


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    cells = [e for e in json.loads((ROOT / "viewer/scenes.json").read_text())["scenes"] if not sys.argv[2:] or e["id"] in sys.argv[2:]]
    found = []
    with sync_playwright() as pw:
        # HOLOCYTE_CDP=http://127.0.0.1:9222 uses a browser that is already open, with a real graphics card
        cdp = os.environ.get("HOLOCYTE_CDP")
        browser = pw.chromium.connect_over_cdp(cdp) if cdp else pw.chromium.launch(args=["--enable-unsafe-swiftshader"])
        found += phones(browser)
        found += addresses(browser)
        for e in cells:
            print(e["id"], flush=True)
            for part in (desktop, touch):
                try:
                    found += part(browser, out, e)
                except Exception as err:
                    found.append(("U8", str(err)))
                    print(f"  FAIL U8 {e['id']} {part.__name__}: {str(err)[:300]}", flush=True)
        browser.close()
    print(f"{len(cells)} cells, {len(found)} failures")
    sys.exit(bool(found))
