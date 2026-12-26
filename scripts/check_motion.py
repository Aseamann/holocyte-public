"""Probe Brownian motion using the viewer's GLSL and live GPU instance textures.

Run with the local viewer on port 8765 and Playwright Chromium installed.
"""
from check_scene_review import VIEWER_URL, DRAW, INIT, sync_playwright

# Retain the actual vertex sources in this test page only.
CAPTURE = """
window.motionShaders=[];
const source=WebGL2RenderingContext.prototype.shaderSource;
WebGL2RenderingContext.prototype.shaderSource=function(shader,src){
  if (src.includes('void jitter(') && src.includes('jitter(p.w, t1.x, pos, q)')) motionShaders.push(src);
  return source.call(this,shader,src);
};
"""

PROBE = """()=>{
 const s=cellviewer.scene, gl=document.querySelector('canvas').getContext('webgl2');
 const check=(v,msg)=>{if (!v) throw Error(msg)};
 check(motionShaders.length===3,'proxy, detail and focus passes must use shared motion');
 const prog=gl.createProgram();
 function attach(kind,src){
   const sh=gl.createShader(kind);
   gl.shaderSource(sh,src);gl.compileShader(sh);
   check(gl.getShaderParameter(sh,gl.COMPILE_STATUS),gl.getShaderInfoLog(sh));
   gl.attachShader(prog,sh);gl.deleteShader(sh);
 }
 // Capture model displacement before perspective, LOD and occlusion affect the image.
 attach(gl.VERTEX_SHADER,motionShaders[0].split('void main()')[0]+`
 out vec4 delta;
 void main(){
   vec4 p=fetch2048(uInst,gl_VertexID*2), q=fetch2048(uInst,gl_VertexID*2+1);
   vec3 pos=p.xyz;
   vec4 q0=q;
   jitter(p.w,typeTex(int(p.w),1).x,pos,q);
   delta=vec4(pos-p.xyz,length(q-q0));
   gl_Position=vec4(0.,0.,0.,1.);
 }`);
 attach(gl.FRAGMENT_SHADER,'#version 300 es\\nprecision highp float;out vec4 color;void main(){color=vec4(1.);}');
 gl.transformFeedbackVaryings(prog,['delta'],gl.INTERLEAVED_ATTRIBS);
 gl.linkProgram(prog);check(gl.getProgramParameter(prog,gl.LINK_STATUS),gl.getProgramInfoLog(prog));
 gl.useProgram(prog);
 const loc=name=>gl.getUniformLocation(prog,name);
 for(const [unit,name,tex] of [[0,'uInst',s.instTex],[1,'uType',s.typeTex]]){
   gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,tex);gl.uniform1i(loc(name),unit);
 }
 gl.uniform4fv(loc('uAssembly'),s.json.assembly_center?[...s.json.assembly_center,450]:[0,0,0,0]);
 const buf=gl.createBuffer(),fb=gl.createTransformFeedback(),T=gl.TRANSFORM_FEEDBACK_BUFFER;
 gl.bindVertexArray(null);gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK,fb);
 gl.bindBuffer(T,buf);gl.bufferData(T,s.n*16,gl.STREAM_READ);gl.bindBufferBase(T,0,buf);
 gl.enable(gl.RASTERIZER_DISCARD);
 const data=new Float32Array(s.n*4);
 let fixed=0, mobile=0, linked=0, streamed=0, free70=0, linkedRibo=0;
 for (const [time,amp] of [[0,0],[.17,1],[3.6,1],[28,1]]) {
   gl.uniform1f(loc('uTime'),time);gl.uniform1f(loc('uJitter'),amp);
   gl.beginTransformFeedback(gl.POINTS);gl.drawArrays(gl.POINTS,0,s.n);gl.endTransformFeedback();
   gl.getBufferSubData(T,0,data);
   check(gl.getError()===gl.NO_ERROR,'pose readback failed');
   if (!amp) {check(data.every(x=>x===0),'motion off moved geometry');continue;}
   const groups=new Map();
   fixed=mobile=linked=streamed=free70=linkedRibo=0;
   for (let i=0;i<s.n;i++){
     const t=s.types[s.typeOf[i]], mode=s.motionTag[i]&15, j=4*i;
     const shift=Math.abs(data[j])+Math.abs(data[j+1])+Math.abs(data[j+2]), turn=data[j+3];
     if (!Number.isFinite(shift+turn)) throw Error('non-finite '+t.name);
     if (s.motionTag[i]&16) streamed++;
     if (mode>=4){
       linked++;
       if (t.name.includes('ribosome')) linkedRibo++;
       if (!groups.has(mode)) groups.set(mode,data.slice(j,j+3));
       const ref=groups.get(mode);
       check(shift>.001 && turn===0,'linked member rotated or froze');
       check(ref.every((v,k)=>Math.abs(v-data[j+k])<.00005),'assembly separated');
     } else if (mode===1){
       fixed++;
       if (shift || turn) throw Error('anchor moved '+t.name);
     } else {
       if (t.name==='70S ribosome' && shift) free70++;
       if (shift) mobile++;
       if (t.kind==='illustration' || t.kind==='dna' || t.kind==='filament' ||
           t.landmark || t.attachment || t.parentType!=null || t.hero || t.anchored ||
           ['1TUB','3KG2','3QR3','6WLB','2MWK','1KX5'].includes(t.structure?.id))
         throw Error('unprotected '+t.name);
     }
   }
   check(fixed>0 && mobile>0,'no fixed structures or no moving crowd');
 }
 gl.disable(gl.RASTERIZER_DISCARD);gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK,null);
 gl.deleteTransformFeedback(fb);gl.deleteBuffer(buf);gl.useProgram(null);gl.deleteProgram(prog);
 return {fixed,mobile,linked,linkedRibo,free70,streamed};
}"""


def review(browser, name):
    page = browser.new_page(viewport=dict(width=620, height=400))
    page.add_init_script(INIT + CAPTURE)
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(f'{VIEWER_URL}/?notour=1&ui=advanced&q=low#{name}')
    page.wait_for_function('!!window.cellviewer?.scene?.destinations?.size', timeout=90000)
    page.evaluate("window.c=cellviewer;panel.classList.add('collapsed');void 0")
    if name in ('plant','neuron'):
        page.evaluate("c.scene.featureButtons[c.scene.json.cytosolView].click()")
    page.evaluate(DRAW)
    result = page.evaluate(PROBE)
    print(name, result, flush=True)
    if name in ('ecoli','lung'):
        assert result['linkedRibo']==3 and result['linked']==(8 if name=='ecoli' else 7)
        if name=='ecoli':
            # Every ribosome drifts, except the three held together on one message.
            placed=page.evaluate("c.scene.types.find(t=>t.name==='70S ribosome').placed")
            assert result['free70']==placed-3>3900, (result['free70'],placed)
        page.evaluate("i=>{c.scene.featureButtons[i].click(); c.STREAM.idle=1}", 2 if name=='ecoli' else 4)
        page.evaluate(DRAW)
        if name=='lung':
            page.wait_for_function('!!c.STREAM.c && !c.STREAM.busy', timeout=150000, polling=250)
        page.evaluate(DRAW)
        after = page.evaluate(PROBE)
        print(name, 'after streaming', after, flush=True)
        assert after['linked']==result['linked'] and after['linkedRibo']==3 and after['streamed']>0
    if name=='tcell':
        page.evaluate("document.querySelector('[data-go-key=er_membrane]').click(); c.STREAM.idle=1")
        page.evaluate(DRAW)
        page.wait_for_function('!!c.STREAM.c && !c.STREAM.busy', timeout=150000, polling=250)
        page.evaluate(DRAW)
        counts=page.evaluate("""()=>{
          const s=c.scene, t=s.types.findIndex(t=>/80S ribosome/i.test(t.name));
          const tags=s.motionTag.slice(s.typeStart[t],s.typeStart[t]+s.typeCount[t]);
          return {bound:tags.filter(x=>x===17).length,free:tags.filter(x=>(x&15)!==1).length};
        }""")
        print(name, 'rough ER', counts, flush=True)
        assert counts['bound'] and counts['free']
        page.evaluate(PROBE)
    assert not errors, errors
    page.close()


if __name__=='__main__':
    import sys
    with sync_playwright() as pw:
        browser=pw.chromium.launch(args=['--enable-unsafe-swiftshader'])
        for name in sys.argv[1:] or ['ecoli','neuron','plant','rbc','mpneumoniae','tmaritima','fibroblast','tcell','lung']:
            review(browser,name)
        browser.close()
