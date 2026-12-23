// Viewer version: bump on every change that users should be able to see (tracker: First added / Last updated).
const VIEWER_VERSION = '5.0.0';
// A scene page is served with its own <title>. Keep it rather than resetting the tab name
// on every HUD update, which would undo it for readers and for crawlers that run scripts.
const PAGE_TITLE = document.title;
// Holocyte viewer: WebGL2 sphere-impostor renderer for Holocyte scenes (docs/SCENE_FORMAT.md v1).
// No dependencies. Pipeline per frame:
//   G-buffer (color, normal, instance id, depth)  <- far proxies, detail spheres, procedural lipids
//   -> multi-radius SSAO -> bilateral blur -> composite (lighting, outlines, fog, selection).
// Detail spheres are expanded in the vertex shader from a shape texture, an instance texture and a
// per-frame list of "near" instance indices, so GPU memory is ~32 B per instance + 32 B per shape sphere.
'use strict';
(() => {

const $ = (id) => document.getElementById(id);
const errlog = $('errlog');
function logError(msg) {
  if (errlog.dataset.notice) { delete errlog.dataset.notice; errlog.textContent = ''; }
  errlog.hidden = false;
  errlog.textContent += msg + '\n';
  console.error(msg);
}
let noticeTimer = 0;
function notice(msg) { // non-fatal data note: shown briefly
  console.warn(msg);
  if (!errlog.hidden && !errlog.dataset.notice) return;
  errlog.hidden = false; errlog.dataset.notice = '1';
  errlog.textContent = msg;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { if (errlog.dataset.notice) { errlog.hidden = true; errlog.textContent = ''; } }, 8000);
}
window.addEventListener('error', (e) => logError('Error: ' + e.message + (e.lineno ? ' (line ' + e.lineno + ')' : '')));
window.addEventListener('unhandledrejection', (e) => logError('Error: ' + (e.reason && e.reason.message || e.reason)));

// ------------------------------------------------------------------------------------------------
// Small math helpers (column-major 4x4 matrices, arrays for vectors)
// ------------------------------------------------------------------------------------------------
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const scl = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const len = (a) => Math.hypot(a[0], a[1], a[2]);
const nrm = (a) => { const l = len(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function lookAt(eye, target, up) {
  const z = nrm(sub(eye, target)), x = nrm(cross(up, z)), y = cross(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
    -dot(x, eye), -dot(y, eye), -dot(z, eye), 1]);
}
function qrot(q, v) { // rotate vector v by unit quaternion q = [x,y,z,w]
  const t = scl(cross(q, v), 2);
  return add(add(v, scl(t, q[3])), cross(q, t));
}
const fmt = (n) => n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : n >= 1e4 ? (n / 1e3).toFixed(1) + 'k' : String(Math.round(n));
const fmtBytes = (n) => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : (n / 1024).toFixed(0) + ' kB';
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// ------------------------------------------------------------------------------------------------
// Settings and quality presets
// ------------------------------------------------------------------------------------------------
const QUALITY = {
  low:    { budget: 150e3, lipid: 0.08, ao: 4, scale: 1.0, maxPx: 1.6e6 },
  medium: { budget: 600e3, lipid: 0.15, ao: 6, scale: 1.25, maxPx: 3.0e6 },
  high:   { budget: 1.6e6, lipid: 0.35, ao: 8, scale: 1.5, maxPx: 5.0e6 },
  cinema: { budget: 6e6, lipid: 1, ao: 18, scale: 2.5, maxPx: 12e6 },
  ultra:  { budget: 4.0e6, lipid: 1.0, ao: 10, scale: 2.0, maxPx: 9.0e6 },
};
const isMobile = /iPhone|iPad|iPod|Android|Mobile/i.test(navigator.userAgent) ||
  (navigator.maxTouchPoints > 1 && Math.min(screen.width, screen.height) < 820);
const SAFE_KEY = 'holocyte-safe-start';
let safeStart = false;
try { safeStart = localStorage.getItem(SAFE_KEY) === '1'; } catch (e) { /* storage blocked */ }
const S = {
  quality: isMobile || safeStart ? 'low' : 'high',
  colorMode: 'type', lipids: true, lipidDensity: 'auto',
  clip: false, slab: false, clipAxis: 'z', clipPos: 0, slabTh: 30, whole: true, labelMode: 'auto', glycans: true, style: 'goodsell',
  motion: true, turntable: false, rock:false, rockPhase:0,
  highlight: -1, picked: 0, focus: null,
};
const COMPARTMENT_COLORS = {
  cytoplasm: [0.45, 0.60, 0.86], membrane: [0.55, 0.78, 0.40], nucleoid: [0.96, 0.70, 0.34],
  surface: [0.38, 0.80, 0.74], other: [0.70, 0.70, 0.72],
};
const CATEGORY_PALETTE = [[0.42, 0.62, 0.90], [0.93, 0.56, 0.42], [0.54, 0.80, 0.46], [0.86, 0.48, 0.70],
  [0.95, 0.80, 0.40], [0.50, 0.82, 0.84], [0.70, 0.56, 0.88], [0.86, 0.68, 0.50], [0.66, 0.74, 0.54],
  [0.92, 0.62, 0.62], [0.55, 0.66, 0.74], [0.80, 0.80, 0.80]];
function confColor(c) { // AlphaFold pLDDT palette
  if (c >= 0.9) return [0.05, 0.33, 0.83];
  if (c >= 0.7) return [0.40, 0.80, 0.95];
  if (c >= 0.5) return [1.00, 0.86, 0.07];
  return [1.00, 0.49, 0.27];
}
const LIPID_HEAD = [0.95, 0.81, 0.48], LIPID_TAIL = [0.97, 0.91, 0.70];
const VIRAL_LIPID_ID = 0xFFFFFFFD;
const LIPID_ID = 0xFFFFFFFE;
const MESO_BASE = 0xFFFF0000; // cell-scale context blobs: id = MESO_BASE + context compartment index
const STYLES = ['goodsell', 'watercolor', 'cel', 'realistic', 'cryoet', 'blueprint', 'xray', 'porcelain', 'fluorescence', 'staining'];
const AREA_PER_LIPID = 0.65, HEAD_R = 0.45;

// ------------------------------------------------------------------------------------------------
// WebGL setup
// ------------------------------------------------------------------------------------------------
const canvas = $('gl');
const gl = canvas.getContext('webgl2', { antialias: false, alpha: false, depth: false, powerPreference: 'high-performance' });
// GPU memory safety: a lost context (usually memory pressure on phones and laptops) is reported in
// plain words, and the next load starts at low quality.
const CONTEXT_LOST_MSG = 'The graphics card dropped this page (usually it ran out of memory). Close this tab and open the page again; it will start at low quality. On a phone, keep Quality on Low.';
canvas.addEventListener('webglcontextlost', (e) => {
  e.preventDefault();
  try { localStorage.setItem(SAFE_KEY, '1'); } catch (err) { /* ignore */ }
  logError(CONTEXT_LOST_MSG);
});
if (!gl) {
  $('loadMsg').textContent = 'WebGL2 is not available in this browser.';
  throw new Error('WebGL2 not available');
}

const GLSL_COMMON = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D; precision highp usampler2D;
`;

// Shared vertex-stage code: data fetch, LOD weight, Brownian jitter, impostor quad emission.
const VS_COMMON = GLSL_COMMON + `
uniform int uStain;
// Subunits of one assembly share its hue and differ in tone, so a ring or a barrel
// reads as separate chains. Shades 30 and 31 mark the partners a tour points at.
vec3 chainTone(vec3 c, float k) {
  if (k>29.5) return k>30.5 ? vec3(1.,.72,.24) : mix(c,vec3(.24,.44,.96),.58);
  k=mod(k,5.);
  float tone = k<.5 ? 1. : k<1.5 ? .76 : k<2.5 ? 1.17 : k<3.5 ? .88 : 1.07;
  float warm = k<.5 ? 0. : mod(k,2.)<.5 ? .055 : -.055;
  return clamp(c*tone*vec3(1.+warm,1.,1.-warm),0.,1.);
}

uniform sampler2D uInst;   // 2 texels per instance: (x,y,z,type) (qx,qy,qz,qw); width 2048
uniform sampler2D uShape;  // 2 texels per sphere: (x,y,z,r) (flag,0,0,0); width 2048
uniform sampler2D uHide;   // compartment visibility: 1 texel per type, r = 1 hidden
uniform int uHideOn;
// Visibility in R, shared section anchor offset in GBA. Keep a chain's
// position and identity for shading and picking even when cut as a unit.
vec4 visibility(int type) {
  return uHideOn == 1 ? texelFetch(uHide, ivec2(type % 2048, type / 2048), 0) : vec4(0.);
}
uniform sampler2D uHLSet;  // pathway highlight: 1 texel per type, r = 1 in the set
uniform int uHLSetOn;
uniform sampler2D uType;   // 3 texels per type: (rgb,fade) (proxyR,off,count,inPlane + layer flag (2 extended, 4 fixed, 6 cytosol)) (proxyRgb,soft); width 3*1024
uniform mat4 uView, uProj;
uniform vec3 uCamPos;
uniform vec4 uFocus;        // xyz, radius (w < 0: none)
uniform float uLodD;        // LOD cutoff distance
uniform float uTime, uJitter;
uniform vec4 uAssembly;
uniform int uPorin;
uniform vec4 uCrowd;
uniform float uLocalWeight;
float patchScale(int type, vec4 p) {
  if (type!=uPorin && (fract(p.w)<.25 || uCrowd.w<=0.)) return 1.;
  if (uCrowd.w<=0.) return 0.;
  return uLocalWeight*(1.-smoothstep(.79,1.,length(p.xyz-uCrowd.xyz)/uCrowd.w));
}
uniform int uPlasmid;
// Temporary sightline for the highlighted DNA loop. Keep the interior
// and both sides crowded and restore all visibility on manual exploration.
bool hidesLoop(vec3 p, float r) {
  if (uPlasmid==0 || p.z < -18.-r || abs(p.x-370.)>155.+r) return false;
  vec2 d=p.xy-vec2(370.,0.);
  float a=atan(d.y,d.x);
  return abs(length(d)-(101.+14.*sin(3.*a))) < 11.+r;
}
uniform int uHighlight;     // type id or -1
uniform int uColorMode;     // 0 type, 1 compartment, 2 confidence, 3 category
uniform vec3 uClipN; uniform vec2 uClipR; uniform int uClipOn; // world plane: keep uClipR.x <= dot(n,p) <= uClipR.y
uniform int uGlycans;       // 0 hides glycan shells (flag-2 spheres)
uniform int uAnatomy;
// Looking up at the cytosolic face of the plant wall, section the foreground
// organelles smoothly. Keep the membrane, synthase and its local crowd intact.
uniform float uWallSection;
float wallWeight(vec3 p) {
  return mix(1.,smoothstep(-240.,-65.,p.y),uWallSection);
}
uniform float uMolScale;    // 1 near, 0 when zoomed out to the whole cell (molecules shrink as cell-scale blobs grow in)
uniform vec4 uSCull;        // streaming sphere (center, R): region molecules fade out at its edge like streamed ones; R = 0: off
uniform mat3 uSAxis;        // streaming region: camera axes divided by their multipliers
bool streamCull(vec3 p) {
  if (uSCull.w <= 0.0) return false;
  // Measured in the same shaped space streamFill used, so detail and stand-ins meet at one edge.
  float d = length(uSAxis * (p - uSCull.xyz)), R = uSCull.w;
  if (d > R) return true;
  if (d < 0.8 * R) return false;
  float h = fract(sin(dot(p + vec3(7.0, 3.0, 5.0), vec3(12.9898, 78.233, 37.719))) * 43758.5453);
  return h < smoothstep(0.8 * R, R, d);
}
uniform int uWhole;         // 1: cuts keep or drop whole molecules (pop-out sections) instead of slicing them
uniform int uFBOn;          // focus box: molecules inside are drawn by the residue-detail pass instead
uniform vec3 uFBc, uFBx, uFBy, uFBz;  // box center and axes divided by half extents
uniform sampler2D uTypeR;   // per type: (residue offset, residue count, has residue detail, 0)
uniform float uNear;
uniform int uFocusIdx;      // focused instance, never removed by the tunnel
uniform vec4 uCut;          // focus point xyz + tunnel radius: molecules between camera and focus are removed (w <= 0: off)

out vec3 vPos; flat out vec4 vCR; flat out vec4 vColor; flat out float vSoft; flat out uint vId;
flat out vec3 vSN;          // optional smooth surface normal (view space) blended into the sphere normal
vec3 gSN = vec3(0.0);
flat out float vWhole;      // 1: this sphere belongs to a molecule kept whole, so the fragment shader does not cap it
float gWhole = 0.0;

const vec2 CORNERS[6] = vec2[6](vec2(-1,-1), vec2(1,-1), vec2(1,1), vec2(-1,-1), vec2(1,1), vec2(-1,1));

vec4 fetch2048(sampler2D t, int i) { return texelFetch(t, ivec2(i & 2047, i >> 11), 0); }
vec4 typeTex(int type, int k) { int i = type * 3 + k; return texelFetch(uType, ivec2(i % 3072, i / 3072), 0); }

uint pcg(uint v) { uint s = v * 747796405u + 2891336453u; uint w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u; return (w >> 22u) ^ w; }
float h1(uint v) { return float(pcg(v)) * (1.0 / 4294967295.0); }

vec3 qrot(vec4 q, vec3 v) { vec3 t = 2.0 * cross(q.xyz, v); return v + q.w * t + cross(q.xyz, t); }
vec4 qmul(vec4 a, vec4 b) {
  return vec4(a.w * b.xyz + b.w * a.xyz + cross(a.xyz, b.xyz), a.w * b.w - dot(a.xyz, b.xyz));
}
vec4 qaxis(vec3 ax, float a) { return vec4(ax * sin(a * 0.5), cos(a * 0.5)); }

float lodWeight(vec3 p) {
  // Depth along the view direction, not distance from the eye. An eye-centred sphere projects as
  // a circle, so a molecule in the corner of a wide frame is farther than one at the centre at the
  // same depth and loses its detail first. Depth makes the detail region a slab: a rectangle.
  float m = -(uView * vec4(p, 1.0)).z;
  if (uFocus.w >= 0.0) m = min(m, max(0.0, distance(p, uFocus.xyz) - uFocus.w));
  return 1.0 - smoothstep(uLodD * 0.7, uLodD, m);
}

// The instance tag contains a stream bit and four motion bits. All three
// molecule passes use the same pose, including fine geometry in a focus box.
void jitter(float tag, float radius, inout vec3 pos, inout vec4 q) {
  if (uJitter<=0.) return;
  int mode = int(round(fract(tag)*64.)) & 15;
  if (mode==1) return; // structural anchor
  bool linked = mode>=4;
  bool assembly = uAssembly.w>0. && distance(pos,uAssembly.xyz)<uAssembly.w;
  // Position survives type sorting and tile replacement. Members of a
  // linked assembly instead share a seed regardless of their origins.
  uint s = linked ? pcg(uint(mode)) : floatBitsToUint(pos.x) ^ (floatBitsToUint(pos.y)*31u) ^ floatBitsToUint(pos.z);
  vec3 ph = vec3(h1(s), h1(s + 1u), h1(s + 2u)) * 6.2832;
  vec3 fr = vec3(h1(s + 3u), h1(s + 4u), h1(s + 5u)) * 1.6 + 0.9;
  float t = uTime * (linked || assembly || mode==3 ? .43 : 1.);
  vec3 d = vec3(sin(t * fr.x + ph.x) + 0.6 * sin(t * fr.y * 2.31 + ph.z),
                sin(t * fr.y + ph.y) + 0.6 * sin(t * fr.z * 1.73 + ph.x),
                sin(t * fr.z + ph.z) + 0.6 * sin(t * fr.x * 2.07 + ph.y));
  if (linked) {
    // One translation, no rotation about the individual chain origins.
    pos += d * .21 * uJitter;
    return;
  }
  if (mode==2) {
    vec3 n = qrot(q, vec3(0.,0.,1.));
    pos += (d - n*dot(d,n)) * .055 * uJitter;
    return;
  }
  if (assembly || mode==3) {
    pos += d * .105 * uJitter;
    return;
  }
  // Smaller excursions for large, freely suspended proteins. Limit the
  // sweep of outer residues rather than applying a common rotation angle.
  float scale = clamp(2.5/max(radius,.1),.23,1.);
  pos += d * (.32 * scale * uJitter);
  float ang = sin(t * fr.x * .9 + ph.y) + .5 * sin(t * fr.z * 1.9 + ph.x);
  vec3 ax = normalize(vec3(h1(s + 6u), h1(s + 7u), h1(s + 8u)) - .5 + 1e-3);
  q = qmul(qaxis(ax, ang * .055 * scale * uJitter), q);
}

bool clippedPlane(vec3 c, float r) {
  if (uClipOn == 0) return false;
  float s = dot(uClipN, c);
  return s - r > uClipR.y || s + r < uClipR.x;
}
// view tunnel: true if a molecule centered at c sits between the camera and the focused molecule
bool tunnel(vec3 c, float r) {
  if (uCut.w <= 0.0) return false;
  vec3 ax = uCut.xyz - uCamPos;
  float L = length(ax);
  float t = dot(c - uCamPos, ax) / (L * L);
  float rad = uCut.w * (0.35 + 0.65 * t);
  return t > 0.0 && t * L < L - uCut.w * 0.15 && length(c - uCamPos - ax * t) < rad + r;
}
// Cutaway test for one sphere at c (radius r) of a molecule centered at m. In whole-molecule mode a
// compact molecule is kept or dropped by its center and never sliced; extended ones (DNA, filaments,
// very large assemblies) are still cut with flat caps.
bool cutAway(vec3 m, vec3 c, float r, bool extended) {
  if (uClipOn == 0) return false;
  if (uWhole != 0 && !extended) {
    float sm = dot(uClipN, m);
    gWhole = 1.0;
    return sm > uClipR.y || sm < uClipR.x;
  }
  return clippedPlane(c, r);
}
bool clipped(vec3 c, float r) { return tunnel(c, r) || cutAway(c, c, r, false); }
vec4 typeR(int type) { return texelFetch(uTypeR, ivec2(type & 1023, type >> 10), 0); }
bool inFocusBox(vec3 m, float pad) {
  if (uFBOn == 0) return false;
  vec3 d = m - uFBc;
  return abs(dot(d,uFBx)) < 1.0+pad*length(uFBx) &&
         abs(dot(d,uFBy)) < 1.0+pad*length(uFBy) &&
         abs(dot(d,uFBz)) < 1.0+pad*length(uFBz);
}
bool handledByFocus(vec3 m, int type) { return uFBOn != 0 && typeR(type).z > 0.5 && inFocusBox(m,typeR(type).w); }

void cull() { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vPos = vec3(0); vCR = vec4(0); vColor = vec4(0); vSoft = 0.0; vId = 0u; vSN = vec3(0); vWhole = 0.0; }

// Camera-facing quad that exactly covers the sphere's perspective silhouette.
void emit(vec3 cw, float r, int corner) {
  vec3 c = (uView * vec4(cw, 1.0)).xyz;
  float d = length(c);
  if (d < r + uNear || r <= 0.0) { cull(); return; }
  vec3 dir = c / d;
  vec3 up = abs(dir.y) < 0.99 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0);
  vec3 u = normalize(cross(up, dir)), v = cross(dir, u);
  float s = r * d / sqrt(d * d - r * r) * 1.01;
  vec2 o = CORNERS[corner];
  vec3 p = c + (u * o.x + v * o.y) * s;
  vPos = p; vCR = vec4(c, r); vSN = gSN; vWhole = gWhole;
  gl_Position = uProj * vec4(p, 1.0);
}

vec3 hlTint(int type, vec3 col) { // pathway members glow warm gold so they stand out from the ghosted cell
  if (uHLSetOn == 1 && texelFetch(uHLSet, ivec2(type % 2048, type / 2048), 0).r > 0.5) return mix(col, vec3(1.0, 0.80, 0.28), 0.6);
  return col;
}
float fadeFor(int type, float baseFade) {
  if (uHLSetOn == 1) return texelFetch(uHLSet, ivec2(type % 2048, type / 2048), 0).r > 0.5 ? baseFade : 0.8;
  if (uHighlight >= 0 && type != uHighlight) return 0.78;
  return baseFade;
}
`;

// Far level of detail: one sphere per instance, shrinking away as the detail spheres grow in.
const VS_GUEST = VS_COMMON + `
layout(location=0) in vec4 bead;
uniform vec3 uOrigin;
uniform vec3 uAngles;
uniform vec3 uGuestColor;
void main() {
  vec3 p = bead.xyz;
  vec3 cs=cos(uAngles),sn=sin(uAngles);
  p.yz=mat2(cs.x,sn.x,-sn.x,cs.x)*p.yz;
  p.xz=mat2(cs.y,sn.y,-sn.y,cs.y)*p.xz;
  p.xy=mat2(cs.z,sn.z,-sn.z,cs.z)*p.xy;
  p += uOrigin;
  if (cutAway(uOrigin,p,bead.w,true)) { cull(); return; }
  vColor = vec4(uGuestColor,1.);
  vSoft = 0.;
  vId = 0xFFFFFFF2u;
  emit(p,bead.w,gl_VertexID);
}`;
const VS_PROXY = VS_COMMON + `
void main() {
  int idx = gl_InstanceID;
  vec4 p = fetch2048(uInst, idx * 2), q = fetch2048(uInst, idx * 2 + 1);
  int type = int(p.w + 0.5);
  vec4 t0 = typeTex(type, 0), t1 = typeTex(type, 1), t2 = typeTex(type, 2);
  if (uStain >= 0 && t0.r == 0.) { cull(); return; }
  vec4 mask = visibility(type);
  float w = t1.w >= 4.0 ? 1.0 : lodWeight(p.xyz);
  if (w >= 0.999 || hidesLoop(p.xyz,t1.x) || (fract(p.w) < 0.25 && streamCull(p.xyz + mask.gba)) || mask.r > .5) { cull(); return; }
  vec3 pos = p.xyz;
  jitter(p.w, t1.x, pos, q);
  float r = t1.x * (1.0 - w * w) * uMolScale * patchScale(type,p) * wallWeight(pos);
  if (r < 0.02) { cull(); return; }
  if ((idx != uFocusIdx && tunnel(pos, r * 0.5)) || cutAway(p.xyz + mask.gba, pos, r, t1.w > 1.5) || handledByFocus(p.xyz, type)) { cull(); return; }
  vColor = vec4(hlTint(type, t2.rgb), 1.0 - fadeFor(type, t0.a));
  vSoft = 0.0;
  vId = uint(idx + 1);
  emit(pos, r, gl_VertexID);
}`;

// Near level of detail: all shape spheres of the instances in the near list (one draw per type).
const VS_DETAIL = VS_COMMON + `
uniform int uResidues;
layout(location = 0) in uint aInst;
void main() {
  int idx = int(aInst);
  int sv = gl_VertexID / 6, corner = gl_VertexID - sv * 6;
  vec4 p = fetch2048(uInst, idx * 2), q = fetch2048(uInst, idx * 2 + 1);
  int type = int(p.w + 0.5);
  vec4 t0 = typeTex(type, 0), t1 = typeTex(type, 1), t2 = typeTex(type, 2);
  if (uStain >= 0 && t0.r == 0.) { cull(); return; }
  vec4 mask = visibility(type);
  float w = t1.w >= 4.0 ? 1.0 : lodWeight(p.xyz);
  if (w <= 0.001 || (fract(p.w) < 0.25 && streamCull(p.xyz + mask.gba)) || mask.r > .5) { cull(); return; }
  int si = int((uResidues==1 ? typeR(type).x : t1.y) + 0.5) + sv;
  vec4 s = fetch2048(uShape, si * 2);
  float flag = fetch2048(uShape, si * 2 + 1).x;
  vec3 pos = p.xyz;
  jitter(p.w, t1.x, pos, q);
  // Scaling the local coordinates of an extended layer would pull both
  // ends of a neurite toward its centroid as the camera backs away.
  float sc = uAnatomy==1 && t1.w>=4. ? 1. : mix(0.08, 1.0, sqrt(w)) * uMolScale * patchScale(type,p);
  if (sc < 0.02) { cull(); return; }
  vec3 c = pos + qrot(q, s.xyz * sc);
  float r = s.w * sc * wallWeight(c);
  if (r<.02) { cull(); return; }
  bool activeFace = t1.w>6.5 && length(c.xz)<177.;
  if (((t1.w>5.5 && t1.w<6.5) || activeFace) && uCrowd.w>0. && s.w>.5) {
    // A large proxy between the eye and a populated tile can otherwise
    // eclipse every molecule, even when the center of the tile is clear.
    vec3 dir = normalize(uCamPos-uCrowd.xyz);
    vec3 delta = c-uCrowd.xyz;
    float along = clamp(dot(delta,dir),0.,distance(uCamPos,uCrowd.xyz));
    r *= mix(1.,smoothstep(.77*uCrowd.w,1.04*uCrowd.w,length(delta-dir*along)-r),uLocalWeight);
    if (r<.05) { cull(); return; }
  }
  // Attached filaments are accepted or rejected at their wall anchor on the CPU.
  if (t1.w==5.) gWhole=1.;
  if ((t1.w<7.5 && hidesLoop(c,r)) || (idx != uFocusIdx && tunnel(pos, 0.0)) || (t1.w!=5. && cutAway(p.xyz + mask.gba, c, r, t1.w > 1.5)) || handledByFocus(p.xyz, type)) { cull(); return; }
  vec3 col = t0.rgb;
  // The high bits distinguish chains in residue models. The original
  // confidence and polymer flags stay in the low bits.
  if (flag>=8.) {
    if (uColorMode==0) col = chainTone(col,floor(flag/8.));
    flag=mod(flag,8.);
  }
  float soft = 0.0;
  if (flag > 0.5 && flag < 1.5) soft = t2.a;
  else if (flag > 1.5 && flag < 2.5) { if (uGlycans == 0) { cull(); return; } soft = 0.45; if (uColorMode != 2) col = mix(col, vec3(0.78, 0.93, 0.80), 0.7); }
  else if (flag > 2.5 && flag < 3.5 && uColorMode != 2) col = mix(col, vec3(0.90, 0.44, 0.58), 0.72);
  else if (flag > 3.5 && flag < 4.5 && uColorMode != 2) col = mix(col, vec3(0.99, 0.86, 0.42), 0.8);
  vColor = vec4(hlTint(type, col), 1.0 - fadeFor(type, t0.a));
  vSoft = soft;
  vId = uint(idx + 1);
  emit(c, r, corner);
}`;

// Focus box: molecules inside the box at residue detail (one sphere per residue or nucleotide).
const VS_FOCUS = VS_COMMON + `
layout(location = 0) in uint aInst;
uniform sampler2D uShapeR;
void main() {
  int idx = int(aInst);
  int sv = gl_VertexID / 6, corner = gl_VertexID - sv * 6;
  vec4 p = fetch2048(uInst, idx * 2), q = fetch2048(uInst, idx * 2 + 1);
  int type = int(p.w + 0.5);
  vec4 mask = visibility(type);
  if (mask.r > .5) { cull(); return; }
  vec4 t0 = typeTex(type, 0), t1 = typeTex(type, 1), t2 = typeTex(type, 2);
  if (uStain >= 0 && t0.r == 0.) { cull(); return; }
  int si = int(typeR(type).x + 0.5) + sv;
  vec4 s = fetch2048(uShapeR, si * 2);
  float flag = fetch2048(uShapeR, si * 2 + 1).x;
  vec3 pos = p.xyz;
  jitter(p.w, t1.x, pos, q);
  vec3 c = pos + qrot(q, s.xyz);
  float r = s.w;
  if (t1.w==5.) gWhole=1.;
  else if (cutAway(p.xyz + mask.gba, c, r, t1.w > 1.5)) { cull(); return; }
  vec3 col = t0.rgb;
  // The high bits distinguish chains in residue models. The original
  // confidence and polymer flags stay in the low bits.
  if (flag>=8.) {
    if (uColorMode==0) col = chainTone(col,floor(flag/8.));
    flag=mod(flag,8.);
  }
  float soft = 0.0;
  if (flag > 0.5 && flag < 1.5) soft = t2.a;
  else if (flag > 1.5 && flag < 2.5) { if (uGlycans == 0) { cull(); return; } soft = 0.45; if (uColorMode != 2) col = mix(col, vec3(0.78, 0.93, 0.80), 0.7); }
  else if (flag > 2.5 && flag < 3.5 && uColorMode != 2) col = mix(col, vec3(0.90, 0.44, 0.58), 0.72);
  else if (flag > 3.5 && flag < 4.5 && uColorMode != 2) col = mix(col, vec3(0.99, 0.86, 0.42), 0.8);
  vColor = vec4(hlTint(type, col), 1.0 - fadeFor(type, t0.a));
  vSoft = soft;
  vId = uint(idx + 1);
  emit(c, r, corner);
}`;

// Procedural lipid bilayer on the capsule: head (and tail, when a cut shows the interior) per lipid.
const VS_LIPID = VS_COMMON + `
uniform vec3 uAxis, uB1, uB2, uCenter;
uniform float uHalfL, uRad, uHeadR, uTailOff, uMidR;
uniform ivec3 uLipN;            // rings, per-ring count, per-cap count
uniform sampler2D uOcc;         // membrane protein footprints in (angle, meridian) space
uniform vec3 uHeadCol, uTailCol;
void main() {
  int id = gl_InstanceID;
  int sv = gl_VertexID / 6, corner = gl_VertexID - sv * 6;
  int nCyl = uLipN.x * uLipN.y;
  vec3 n; float x;
  uint hs = uint(id) * 3u + uint(uRad * 10.0);
  if (id < nCyl) {
    int ring = id / uLipN.y, k = id - ring * uLipN.y;
    x = -uHalfL + (float(ring) + 0.5 + (h1(hs) - 0.5) * 0.46) * (2.0 * uHalfL / float(uLipN.x));
    float th = (float(k) + h1(uint(ring) * 9u + 5u) + (h1(hs + 1u) - 0.5) * 0.48) * 6.2831853 / float(uLipN.y);
    n = cos(th) * uB1 + sin(th) * uB2;
  } else {
    int j = id - nCyl; float side = 1.0;
    if (j >= uLipN.z) { j -= uLipN.z; side = -1.0; }
    float z = 1.0 - (float(j) + 0.5 + (h1(hs + 3u) - 0.5) * 0.8) / float(uLipN.z);
    float rr = sqrt(max(0.0, 1.0 - z * z));
    float ph = float(j) * 2.39996323 + (h1(hs + 2u) - 0.5) * 0.3 / max(rr, 0.05) / sqrt(float(uLipN.z));
    n = side * z * uAxis + rr * (cos(ph) * uB1 + sin(ph) * uB2);
    x = side * uHalfL;
  }
  // footprint lookup on the bilayer midplane
  float ang = atan(dot(n, uB2), dot(n, uB1));
  float ax = dot(n, uAxis);
  float sMer = abs(x) < uHalfL - 1e-3 ? x : sign(x) * (uHalfL + uMidR * asin(clamp(abs(ax), 0.0, 1.0)));
  float capArc = 1.5707963 * uMidR;
  vec2 ouv = vec2(ang / 6.2831853 + 0.5, (sMer + uHalfL + capArc) / (2.0 * uHalfL + 2.0 * capArc));
  if (texture(uOcc, ouv).r > 0.5) { cull(); return; }
  float rad = uRad + (sv == 1 ? uTailOff : 0.0);
  vec3 c = uCenter + uAxis * x + n * rad;
  float r = sv == 1 ? uHeadR * 0.8 : uHeadR;
  if (clipped(c, r)) { cull(); return; }
  vColor = vec4(sv == 1 ? uTailCol : uHeadCol, uHighlight >= 0 ? 0.35 : 1.0);
  vSoft = 0.0;
  if (uStain >= 0 && (uStain & 1)!=0 && abs(dot(n,normalize(uCamPos-c)))>.24) { cull(); return; }
  vId = ${LIPID_ID}u;
  gSN = mat3(uView) * n * (uTailOff > 0.0 ? -1.0 : 1.0); // membrane reads as a smooth sheet with fine texture
  emit(c, r, corner);
}`;

// Lipids for scene-format v2 membranes (any shape): CPU-generated heads with their leaflet normal.
const VS_LIPID2 = VS_COMMON + `
layout(location = 0) in vec3 aP;
layout(location = 1) in vec4 aN;     // leaflet normal (away from the midplane), palette index
uniform float uHeadR, uTailOff;
uniform vec3 uLipPal[8];
uniform vec3 uTailCol;
uniform int uPOn; uniform vec3 uPC, uPB1, uPB2, uPN; uniform float uPH;  // dynamic patch: static lipids inside are hidden
uniform float uRaftLift;
uniform bool uEnvelope;
void main() {
  int sv = gl_VertexID / 6, corner = gl_VertexID - sv * 6;
  vec3 n = aN.xyz;
  if (uPOn == 1) {
    vec3 d = aP - uPC;
    if (abs(dot(d, uPB1)) < uPH && abs(dot(d, uPB2)) < uPH && abs(dot(d, uPN)) < 4.0) { cull(); return; }
  }
  vec3 c = aP - n * (float(sv)*uTailOff);
  if (aN.w > 6.5) c += n * uRaftLift;   // raft (ordered) lipids stand a little taller
  float r = (sv > 0 ? uHeadR * 0.8 : uHeadR) * uMolScale * uLocalWeight;
  if (r < 0.02 || streamCull(aP)) { cull(); return; }
  if (clipped(c, r)) { cull(); return; }
  vColor = vec4(sv > 0 ? uTailCol : uLipPal[int(aN.w + 0.5)], uHighlight >= 0 ? 0.35 : 1.0);
  vSoft = 0.0;
  if (uStain >= 0 && uEnvelope && aN.w > .5 && (uStain & 64)!=0 &&
      dot(normalize(aP-vec3(0.,78.,0.)),normalize(uCamPos-c))>.25) { cull(); return; }
  vId = uEnvelope && aN.w > .5 ? ${VIRAL_LIPID_ID}u : ${LIPID_ID}u;
  gSN = mat3(uView) * n;
  emit(c, r, corner);
}`;

// Whole-cell context: painterly blobs standing for chunks of cytoplasm, organelles and membranes.
// Hidden inside the molecular region and inside a hole around it that grows as the camera closes in.
const VS_MESO = VS_COMMON + `
layout(location = 0) in vec4 aPR;    // position, radius
layout(location = 1) in vec4 aCK;    // color, compartment index
uniform vec3 uBoxLo, uBoxHi, uRegC, uStreamC, uCellC, uCellR, uNucC, uNucR;
uniform float uHole, uStreamR, uStreamR2, uNucTpl, uGranTpl, uGolgiTpl, uPaint;
uniform int uCtxHide;    // bit k set: cell-scale compartment k hidden
void main() {
  vec3 c = aPR.xyz; float r = aPR.w;
  if (uAnatomy==1) {
    // Each volume points back to its own pickable layer. The same visibility,
    // stains and cutting planes apply to the paint and the anchored geometry.
    int type = int(aCK.y);
    vec4 col = typeTex(type,0);
    if (visibility(type).r>.5 || clipped(c,r) || hidesLoop(c,r) ||
        (uStain>=0 && col.r==0.)) { cull(); return; }
    float handoff = smoothstep(0.,1.,uMolScale);
    r *= uPaint * wallWeight(c) * (1. - handoff * (1.-smoothstep(260.,980.,distance(c,uCamPos))));
    if (uCrowd.w>0.) r *= mix(1.,smoothstep(.76,1.12,(distance(c,uCrowd.xyz)-r)/uCrowd.w),uLocalWeight);
    if (r<.1) { cull(); return; }
    vId=uint(aCK.w)+1u;
    vColor=vec4(hlTint(type,col.rgb*aCK.x),1.-fadeFor(type,col.a));
    vSoft=0.;
    emit(c,r,gl_VertexID);
    return;
  }
  int k = int(aCK.w + 0.5);
  bool fine = k >= 16; // transition shell: thinned, enlarged stand-ins for streamed molecules
  k = k % 16;
  vec3 signalColor = aCK.rgb;
  if (uStain >= 0) {
    int target = k == 2 && fract(aCK.w)<.1 ? 1 : k == 1 || k == 8 ? 2 : k == 4 ? 4 : k == 7 ? 8 : 0;
    if ((target & uStain)==0) { cull(); return; }
    if (target == 2 && (uStain & 5)!=0 &&
        dot(normalize((c-uCellC)/(uCellR*uCellR)),normalize(uCamPos-c)) > .2) { cull(); return; }
    vec3 dye = target==1 ? vec3(.21,.39,1.) : target==2 ? vec3(.15,1.,.63) :
               target==4 ? vec3(1.,.12,.16) : vec3(1.,.65,.14);
    signalColor = dye * clamp(.26+dot(aCK.rgb,vec3(.34)),.4,1.);
  }
  if ((uCtxHide & (1 << k)) != 0) { cull(); return; }
  bool streamable = k == 0 || k == 1 || k == 4 || k == 9 || (uNucTpl > 0.5 && (k == 2 || k == 3)) || (uGranTpl > 0.5 && k == 5) || (uGolgiTpl > 0.5 && k == 6);  // cytoplasm, cell membrane, nucleus, nuclear envelope, mitochondria have molecular tiles
  bool inRegion = all(greaterThan(c + r, uBoxLo)) && all(lessThan(c - r, uBoxHi)) && (uStreamR <= 0.0 || length(c - uStreamC) < uStreamR);
  if (fine) {
    r *= uMolScale;
    if (r < 0.5) { cull(); return; }
  } else {
    // where molecules are drawn, blobs give way: inside the transition shell they are gone; beyond it they
    // grow from small to full size, so the scale of detail grades from atoms to cell-scale blobs
    float d = length(c - uStreamC);
    bool inStream = streamable && uStreamR > 0.0 && d < mix(uStreamR, uStreamR2, 0.72);
    if (inRegion || inStream || length(c - uRegC) < uHole * uMolScale) {
      r *= 1.0 - uMolScale;
      if (r < 0.5) { cull(); return; }
    } else if (streamable && uStreamR > 0.0) {
      float t = smoothstep(mix(uStreamR, uStreamR2, 0.72), uStreamR2 * 2.0, d);
      r *= mix(k == 1 ? 0.92 : 0.3, 1.0, t);
    }
  }
  if (!fine && k == 1 && uMolScale > .6 && uStreamR > 0.) {
    // Keep distant surface proxies below the molecular bilayer silhouette.
    r *= mix(1.,.36,smoothstep(.6,1.,uMolScale));
  }
  // Preserve the matrix but taper bundles between the camera and the cell.
  if (k == 7 && uClipOn == 0) {
    vec3 eye = normalize(uCamPos-uCellC), v = c-uCellC;
    float front = smoothstep(0., .24, dot(v,eye)/uCellR.x);
    r *= 1.0 - .29*front*(1.0-smoothstep(.48,1.,length(cross(v,eye))/uCellR.x));
  }
  if (clipped(c, r)) { cull(); return; }
  vColor = vec4(signalColor, uHLSetOn == 1 || uHighlight >= 0 ? 0.2 : 1.0); // ghosted while a pathway or type is highlighted
  vSoft = 0.0;
  vId = ${MESO_BASE}u + uint(k);
  // membrane skins shade as one smooth surface (ellipsoid normal; length > 1 = stronger blend)
  if (k == 1 && !fine) gSN = mat3(uView) * normalize((c - uCellC) / (uCellR * uCellR)) * 1.5;
  else if (k == 3 && !fine) gSN = mat3(uView) * normalize((c - uNucC) / (uNucR * uNucR)) * 1.5;
  emit(c, r, gl_VertexID);
}`;

// Ray-cast sphere impostor with exact depth and a flat cap where the clip plane or slab cuts it.
const FS_SPHERE = GLSL_COMMON + `
uniform mat4 uProj;
uniform int uClipOn; uniform vec3 uClipNV; uniform vec2 uClipRV;  // view-space plane
in vec3 vPos; flat in vec4 vCR; flat in vec4 vColor; flat in float vSoft; flat in uint vId; flat in vec3 vSN; flat in float vWhole;
layout(location = 0) out vec4 oColor;
layout(location = 1) out vec4 oNormal;
layout(location = 2) out uint oId;
float bayer4(ivec2 p) {
  int i = (p.x & 3) + ((p.y & 3) << 2);
  int m[16] = int[16](0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5);
  return (float(m[i]) + 0.5) / 16.0;
}
void main() {
  vec3 rd = normalize(vPos);
  vec3 c = vCR.xyz; float r = vCR.w;
  float b = dot(rd, c);
  float h2 = b * b - dot(c, c) + r * r;
  if (h2 < 0.0) discard;
  float h = sqrt(h2);
  float t0 = b - h, t1 = b + h, t = t0;
  bool cap = false;
  if (uClipOn != 0 && vWhole < 0.5) {
    float dn = dot(uClipNV, rd);
    float ta = -1e30, tb = 1e30;
    if (abs(dn) > 1e-7) { float a = uClipRV.x / dn, bb = uClipRV.y / dn; ta = min(a, bb); tb = max(a, bb); }
    else if (0.0 < uClipRV.x || 0.0 > uClipRV.y) discard;
    float ts = max(t0, ta), te = min(t1, tb);
    if (ts > te) discard;
    // caps of interpenetrating molecules share one plane: a per-id depth offset keeps the
    // boundary between them clean instead of z-fighting
    if (ts > t0) { t = ts; cap = true; }
    // the cut rim of a sphere coincides with neighbouring caps; shade it as cap to avoid hairlines
    else if (min(t0 * dn - uClipRV.x, uClipRV.y - t0 * dn) < 0.06 * r) cap = true;
  }
  // soft, disordered spheres dissolve toward their rim (screen-door translucency)
  if (vSoft > 0.0 && !cap) {
    float e = h / r;
    if (bayer4(ivec2(gl_FragCoord.xy)) > smoothstep(0.0, 0.85 * vSoft + 0.05, e) + (1.0 - vSoft) * 0.6) discard;
  }
  vec3 P = rd * t;
  vec3 N = cap ? (dot(uClipNV, rd) > 0.0 ? -uClipNV : uClipNV) : (P - c) / r;
  if (!cap && dot(vSN, vSN) > 0.0) { float ks = length(vSN); N = normalize(mix(N, vSN / ks, min(0.9, 0.6 * ks))); }
  // tiny per-molecule depth offset: coincident spheres or shared cap planes of different molecules
  // resolve to one consistent winner instead of z-fighting speckle
  vec4 clip = uProj * vec4(P + rd * (fract(float(vId) * 0.6180339) * 0.08), 1.0);
  gl_FragDepth = clamp(clip.z / clip.w * 0.5 + 0.5, 0.0, 1.0);
  oColor = vColor;
  oNormal = vec4(N * 0.5 + 0.5, cap ? 1.0 : vSoft * 0.5);
  oId = vId;
}`;

const VS_FULL = GLSL_COMMON + `
out vec2 vUv;
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); vUv = p; gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0); }`;

const POST_COMMON = GLSL_COMMON + `
uniform sampler2D uDepth;
uniform vec2 uRes, uNF, uPXY;
uniform vec2 uShift;
in vec2 vUv;
out vec4 o;
float linZ(float d) { return uNF.x * uNF.y / (uNF.y - d * (uNF.y - uNF.x)); }
float depthAt(ivec2 p) { return texelFetch(uDepth, clamp(p, ivec2(0), ivec2(uRes) - 1), 0).r; }
vec3 viewPos(vec2 uv, float z) { return vec3((uv.x * 2.0 - 1.0 + uShift.x) * z / uPXY.x, (uv.y * 2.0 - 1.0 - uShift.y) * z / uPXY.y, -z); }
`;

// Multi-radius normal-oriented ambient occlusion: small radius for contact shadows, larger ones so
// crowding and depth between molecules reads.
const FS_SSAO = POST_COMMON + `
uniform sampler2D uNormal;
uniform vec3 uRadii;
uniform int uSamples;
void main() {
  ivec2 ip = ivec2(gl_FragCoord.xy);
  float d = depthAt(ip);
  if (d >= 1.0) { o = vec4(1.0); return; }
  float z = linZ(d);
  vec2 uv = (vec2(ip) + 0.5) / uRes;
  vec3 P = viewPos(uv, z);
  vec4 nn = texelFetch(uNormal, ip, 0);
  vec3 N = normalize(nn.xyz * 2.0 - 1.0);
  float noise = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) * 6.2831853;
  float pxPerUnit = uPXY.y * 0.5 * uRes.y / z;
  float total = 0.0;
  float wts[3] = float[3](0.42, 0.34, 0.24);
  for (int k = 0; k < 3; k++) {
    float R = uRadii[k];
    float rpx = min(R * pxPerUnit, 140.0);
    if (rpx < 0.8) continue;
    float occ = 0.0;
    for (int i = 0; i < uSamples; i++) {
      float a = noise + float(i) * 2.39996323 + float(k) * 1.1;
      float rr = sqrt((float(i) + 0.5) / float(uSamples)) * rpx + 0.75;
      vec2 sp = vec2(ip) + 0.5 + vec2(cos(a), sin(a)) * rr;
      float sd = depthAt(ivec2(sp));
      if (sd >= 1.0) continue;
      vec3 Q = viewPos(sp / uRes, linZ(sd));
      vec3 v = Q - P;
      float vl = length(v) + 1e-4;
      float c = max(0.0, dot(v / vl, N) - 0.12);
      occ += c * (1.0 - smoothstep(R * 0.6, R * 1.6, vl));
    }
    total += wts[k] * occ / float(uSamples);
  }
  o = vec4(clamp(1.0 - total * 2.6, 0.0, 1.0));
}`;

const FS_BLUR = POST_COMMON + `
uniform sampler2D uAO;
uniform vec2 uDir;
void main() {
  ivec2 ip = ivec2(gl_FragCoord.xy);
  float z0 = linZ(depthAt(ip));
  float sum = 0.0, wsum = 0.0;
  for (int i = -4; i <= 4; i++) {
    ivec2 q = ip + ivec2(uDir * float(i));
    float z = linZ(depthAt(q));
    float w = exp(-float(i * i) / 10.0) * exp(-abs(z - z0) / (0.01 * z0 + 0.4));
    sum += texelFetch(uAO, clamp(q, ivec2(0), ivec2(uRes) - 1), 0).r * w;
    wsum += w;
  }
  o = vec4(sum / wsum);
}`;

// Lighting, Goodsell-style outlines, depth fog and desaturation, selection glow.
const FS_COMPOSITE = POST_COMMON + `
uniform sampler2D uColor, uNormal, uAO;
uniform usampler2D uId;
uniform vec2 uFog;
uniform float uOutlinePx, uDpr;
uniform uint uPicked;
uniform vec3 uFogCol;
uniform int uDebug;
uniform int uStyle, uHLOn;
uniform float uExposure;
uniform vec4 uStudio; // angle, exposure gain, scattering, bounce
vec3 background(vec2 uv);
vec3 styleBg(vec2 uv, ivec2 ip) {
  if (uStyle == 8) return vec3(0.012, 0.018, 0.055);
  if (uStyle == 1) return vec3(0.95, 0.92, 0.86) * (0.97 + 0.03 * fract(sin(dot(vec2(ip / 3), vec2(12.9898, 78.233))) * 43758.5453));
  if (uStyle == 4) return vec3(0.6 + (fract(sin(dot(vec2(ip), vec2(12.9898, 78.233))) * 43758.5453) - 0.5) * 0.16);
  if (uStyle == 5) {
    vec2 g = mod(vec2(ip), 48.0);
    float line = (g.x < 1.0 || g.y < 1.0) ? 0.18 : 0.0;
    vec2 g2 = mod(vec2(ip), 12.0);
    line = max(line, (g2.x < 1.0 || g2.y < 1.0) ? 0.06 : 0.0);
    return mix(vec3(0.04, 0.14, 0.33), vec3(0.6, 0.75, 1.0), line);
  }
  return background(uv);
}
vec3 background(vec2 uv) {
  float r = length((uv - vec2(0.5, 0.55)) * vec2(uRes.x / uRes.y, 1.0));
  return mix(vec3(0.045, 0.07, 0.13), vec3(0.010, 0.015, 0.035), smoothstep(0.0, 0.9, r));
}
uint idAt(ivec2 p) { return texelFetch(uId, clamp(p, ivec2(0), ivec2(uRes) - 1), 0).r; }
void main() {
  ivec2 ip = ivec2(gl_FragCoord.xy);
  vec2 uv = (vec2(ip) + 0.5) / uRes;
  float d = depthAt(ip);
  uint id0 = idAt(ip);
  vec3 bg = styleBg(uv, ip);
  // selection ring (works over background too)
  float ring = 0.0;
  if (uPicked != 0u && id0 != uPicked) {
    float rp = 2.0 * uDpr;
    for (int k = 0; k < 8; k++) {
      float a = float(k) * 0.785398;
      if (idAt(ip + ivec2(round(vec2(cos(a), sin(a)) * rp))) == uPicked) ring = 1.0;
    }
  }
  vec3 ringCol = vec3(1.0, 0.86, 0.45);
  if (uStyle == 9) {
    // Sample neighboring emission to soften the pixel-scale molecular outlines.
    vec3 emission = vec3(0.);
    for (int i=0; i<17; i++) {
      float a = float(i)*2.4;
      vec2 offset = vec2(cos(a),sin(a)) * float(i)*.26*uDpr;
      ivec2 q = clamp(ip+ivec2(round(offset)),ivec2(0),ivec2(uRes)-1);
      uint id = idAt(q);
      vec3 dye = id >= 0xFFFFFFFDu ? vec3(.15,1.,.63) : texelFetch(uColor,q,0).rgb;
      float w = i==0 ? .29 : i<9 ? .064 : .025;
      if (id!=0u) emission += dye * w * (.49+.65*abs(2.*texelFetch(uNormal,q,0).z-1.));
    }
    vec3 light = 1.-exp(-1.42*uExposure*pow(emission,vec3(1.35)));
    o=vec4(mix(light+vec3(.007,.009,.023),ringCol,ring),1.);
    return;
  }
  if (d >= 1.0) { o = vec4(mix(bg, ringCol, ring), 1.0); return; }

  vec4 cA = texelFetch(uColor, ip, 0);
  vec4 nA = texelFetch(uNormal, ip, 0);
  bool cap = nA.a > 0.75;
  float soft = cap ? 0.0 : nA.a * 2.0;
  vec3 N = normalize(nA.xyz * 2.0 - 1.0);
  N = normalize(mix(N, vec3(0.0, 0.0, 1.0), soft * 0.55));
  // cell-scale blobs: one painted mass per compartment (flatter normals, gentler occlusion)
  bool meso = id0 >= 0xFFFF0000u && id0 < 0xFFFFFFF0u;
  if (meso && uStyle == 0) N = normalize(mix(N, vec3(0.0, 0.0, 1.0), 0.42));
  vec3 alb = cA.rgb;
  float z = linZ(d);
  float ao = texture(uAO, uv).r;
  if (uDebug == 1) { o = vec4(vec3(ao), 1.0); return; }
  if (uDebug == 2) { o = vec4(N * 0.5 + 0.5, 1.0); return; }
  if (uDebug == 3) { o = vec4(vec3(fract(z * 0.5)), 1.0); return; }

  vec3 L = normalize(vec3(-0.45, 0.62, 0.64));
  float ndl = dot(N, L);
  float wrap = clamp((ndl + 0.35) / 1.35, 0.0, 1.0);
  float hemi = N.y * 0.5 + 0.5;
  vec3 amb = mix(vec3(0.34, 0.30, 0.34), vec3(0.66, 0.72, 0.86), hemi);
  vec3 H = normalize(L + vec3(0.0, 0.0, 1.0));
  float spec = pow(max(dot(N, H), 0.0), 28.0) * 0.10 * (1.0 - soft);
  float grain = fract(sin(dot(vec2(ip), vec2(12.9898, 78.233))) * 43758.5453);
  float lum0 = dot(alb, vec3(0.3, 0.59, 0.11));
  vec3 col;
  if (uStyle == 1) {          // watercolor: soft wrap light, washed pigment
    alb = mix(alb, vec3(lum0), 0.15) * 1.08;
    col = alb * (0.62 + 0.38 * wrap) * mix(0.55, 1.0, ao);
  } else if (uStyle == 2) {   // cel: two light bands plus shadow
    float band = wrap > 0.62 ? 1.0 : wrap > 0.28 ? 0.72 : 0.45;
    col = alb * band * (ao > 0.55 ? 1.0 : 0.8);
  } else if (uStyle == 3) {   // realistic: key light, specular, strong occlusion
    vec3 key = normalize(vec3(cos(uStudio.x),sin(uStudio.x),.72));
    vec3 V = vec3(0,0,1);
    float diffuse = max(dot(N,key),0.);
    float sum = diffuse, weight = 1.;
    // Diffuse irradiance across nearby pixels of the same object. Depth
    // rejection keeps the back wall and foreground from leaking through.
    if (uStudio.z > 0. && !cap) {
      float radius = clamp(.65*uPXY.y*uRes.y/z,1.5,6.*uDpr);
      for (int i=0;i<8;i++) {
        float a = float(i)*2.399963;
        ivec2 q = ip + ivec2(round(vec2(cos(a),sin(a))*radius*sqrt((float(i)+.5)/8.)));
        if (any(lessThan(q,ivec2(0))) || any(greaterThanEqual(q,ivec2(uRes))) || idAt(q)!=id0) continue;
        float w = exp(-abs(linZ(depthAt(q))-z)/max(.35,3.*z/uRes.y));
        vec3 normal = texelFetch(uNormal,q,0).xyz*2.-1.;
        sum += w*max(0.,dot(normal,key));
        weight += w;
      }
    }
    vec3 scatter = mix(vec3(diffuse),vec3(sum/weight),uStudio.z*vec3(.96,.76,.54));
    float gloss = pow(max(dot(N,normalize(key+V)),0.),34.)*(1.-soft);
    float rim = pow(1.-clamp(N.z,0.,1.),2.)*max(dot(N,vec3(-key.xy,.2)),0.);
    vec3 fill = amb*.48 + uStudio.w*vec3(.36,.22,.17)*(1.-hemi);
    vec3 radiance = pow(alb,vec3(1.55))*(fill + vec3(1.1,1.02,.93)*scatter)*mix(.21,1.,ao)
                  + (.26*gloss + vec3(.34,.56,.76)*rim)*ao;
    col = radiance*uStudio.y*1.12;
  } else if (uStyle == 4) {   // cryo-ET: membranes darkest, proteins mid-gray blobs, crowding darker
    bool lipid = id0 == 0xFFFFFFFEu;
    float v = lipid ? 0.17 : 0.47 - 0.16 * (1.0 - ao) - 0.05 * (1.0 - wrap);
    col = vec3(v);
  } else if (uStyle == 5) {   // blueprint: flat ink fill
    col = mix(vec3(0.05, 0.16, 0.36), vec3(0.16, 0.34, 0.62), 0.35 + 0.65 * wrap * ao);
  } else if (uStyle == 6) {   // x-ray: rim glow
    float rim = pow(1.0 - clamp(abs(N.z), 0.0, 1.0), 1.6);
    col = mix(alb, vec3(0.55, 0.85, 1.0), 0.6) * (0.08 + 0.9 * rim);
  } else if (uStyle == 7) {
    col = mix(vec3(0.94,0.91,0.84), alb, 0.26) * (0.42 + 0.63 * wrap) * ao + spec * 1.4;
  } else if (uStyle == 8) {
    vec3 dye = max(vec3(0.0), alb - min(alb.r,min(alb.g,alb.b)) * 0.86);
    col = (dye * 1.45 + alb * 0.16) * (0.5 + 0.8 * abs(N.z)) * ao;
  } else if (cap) {
    col = alb * (0.86 + 0.14 * ao);           // flat, painted cross-section
  } else {
    col = alb * (amb * 0.62 + vec3(1.0, 0.95, 0.88) * wrap * 0.62);
    col *= meso ? mix(0.55, 1.0, ao) : mix(0.25, 1.0, ao);
    col += spec * ao;
    float rim = pow(1.0 - clamp(N.z, 0.0, 1.0), 3.0);
    col += alb * rim * 0.10 * ao;
  }
  if (cap && (uStyle == 1 || uStyle == 2 || uStyle == 3)) col = mix(col, alb * (0.86 + 0.14 * ao), 0.6);
  col = mix(col, mix(col, vec3(1.0), 0.25), soft * 0.5);

  // outlines: instance-id changes where the neighbor is closer (or background), plus depth creases
  float pxPerNm = uPXY.y * 0.5 * uRes.y / z;
  float ostr = meso ? 1.0 : smoothstep(0.25, 1.6, pxPerNm / uDpr);
  if (id0 == ${MESO_BASE}u + 7u) ostr *= .32;
  float edge = 0.0;
  ivec2 offs[4] = ivec2[4](ivec2(1, 0), ivec2(-1, 0), ivec2(0, 1), ivec2(0, -1));
  int op = max(1, int(uOutlinePx + 0.5)) * (uStyle == 2 ? 2 : 1);
  for (int k = 0; k < 4; k++) {
    ivec2 q = ip + offs[k] * op;
    uint idn = idAt(q);
    float dn = depthAt(q);
    float zn = dn >= 1.0 ? 1e9 : linZ(dn);
    if (idn != id0) {
      if (dn >= 1.0) edge = max(edge, 1.0);
      else if (zn < z - 0.05) edge = max(edge, 1.0);
      else if (abs(zn - z) < 0.05 && idn < id0) edge = max(edge, 0.8);
    } else if (z - zn > max(1.5, 0.004 * z)) {
      edge = max(edge, meso ? 0.22 : 0.45);
    }
  }
  if (soft > 0.3) edge *= 0.4;
  if (id0 == 0u) edge *= 0.18;
  if (id0 == 0xFFFFFFFEu && uStyle == 0) edge *= 0.54;
  if (uStyle == 1) col = mix(col, col * 0.55, edge * ostr * 0.7);                 // pigment pools at edges
  else if (uStyle == 2) col = mix(col, vec3(0.02), min(1.0, edge * 1.3) * ostr);  // ink
  else if (uStyle == 3) col = mix(col, col * 0.6, edge * ostr * 0.25);
  else if (uStyle == 4) col = mix(col, vec3(0.08), edge * ostr * 0.35);
  else if (uStyle == 5) col = mix(col, vec3(0.92, 0.96, 1.0), edge * ostr * 0.85);
  else if (uStyle == 6) col += vec3(0.4, 0.75, 1.0) * edge * ostr * 0.35;
  else col = mix(col, col * 0.12 + vec3(0.015, 0.02, 0.04), edge * ostr * 0.88);

  // depth fog and desaturation toward the back
  float ft = smoothstep(uFog.x, uFog.y, z);
  float lum = dot(col, vec3(0.3, 0.59, 0.11));
  vec3 fogC = uStyle == 8 ? vec3(0.012,0.018,0.055) : uStyle == 1 ? vec3(0.93, 0.90, 0.84) : uStyle == 4 ? vec3(0.6) : uStyle == 5 ? vec3(0.05, 0.16, 0.36) : uFogCol;
  col = mix(col, mix(vec3(lum), col, 0.45) * 0.5 + fogC * 0.5, ft * (uStyle == 3 ? 0.85 : 0.7));

  // fade: low confidence, or not the highlighted type
  float fade = 1.0 - cA.a;
  vec3 bgs = styleBg(uv, ip);
  if (uStyle == 6 && fade < 0.1 && uHLOn == 1) {   // x-ray: the highlighted type stays solid
    col = alb * (amb * 0.62 + vec3(1.0, 0.95, 0.88) * wrap * 0.62) * mix(0.3, 1.0, ao);
  } else {
    col = mix(col, bgs + vec3(lum) * 0.18, fade * 0.85);
  }
  if (uStyle == 1) {          // paper and bleeding pigment
    col = mix(col, vec3(0.95, 0.92, 0.86), 0.12) * (0.94 + 0.08 * grain);
  } else if (uStyle == 3) {   // filmic tone curve
    col = clamp((col * (2.51 * col + 0.03)) / (col * (2.43 * col + 0.59) + 0.14), 0.0, 1.0);
  } else if (uStyle == 4) {   // detector noise
    col += (grain - 0.5) * 0.12;
  }
  col = mix(col, ringCol, ring);
  col += (grain - 0.5) / 255.0;
  o = vec4(col, 1.0);
}`;

function compile(vsSrc, fsSrc, name) {
  const mk = (type, src) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (gl.isContextLost()) throw new Error(CONTEXT_LOST_MSG);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      const lines = src.split('\n').map((l, i) => (i + 1) + ': ' + l).join('\n');
      console.log(lines);
      throw new Error(name + ' shader: ' + gl.getShaderInfoLog(s));
    }
    return s;
  };
  const p = gl.createProgram();
  gl.attachShader(p, mk(gl.VERTEX_SHADER, vsSrc));
  gl.attachShader(p, mk(gl.FRAGMENT_SHADER, fsSrc));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(name + ' link: ' + gl.getProgramInfoLog(p));
  const loc = {};
  const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) {
    const info = gl.getActiveUniform(p, i);
    const nm = info.name.replace(/\[0\]$/, '');
    loc[nm] = gl.getUniformLocation(p, info.name);
  }
  return { p, loc, name };
}

// Static surfaces write depth and normals into the molecular G-buffer. ID zero keeps them
// out of molecule picking and labels. Keep their contrast lower than the specimen's.
const VS_SURROUNDINGS = GLSL_COMMON + `
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec3 color;
uniform mat4 uView, uProj;
out vec3 tint, norm, localP;
uniform vec4 uOrigin;
void main() {
  norm = mat3(uView) * normal;
  tint = color;
  localP = (position-uOrigin.xyz)/uOrigin.w;
  gl_Position = uProj * uView * vec4(position, 1.);
}`;
const FS_SURROUNDINGS = GLSL_COMMON + `
in vec3 tint, norm, localP;
uniform bool uSpecimen;
uniform float uGrain;
uniform vec4 uOrigin;
uniform vec3 uClipN;
uniform vec2 uClipR;
layout(location=0) out vec4 oColor;
layout(location=1) out vec4 oNormal;
layout(location=2) out uint oId;
void main() {
  float depth = dot(localP*uOrigin.w+uOrigin.xyz,uClipN);
  if (uSpecimen && (depth < uClipR.x || depth > uClipR.y)) discard;
  vec3 n = normalize(norm);
  // The winding tells which side is seen. Testing n.z instead leaves a ragged rim.
  if (!gl_FrontFacing) n = -n;
  n = normalize(vec3(n.xy,max(n.z,.03)));
  // Object-space texture follows the surface during orbit. Filter fine ripples at distance.
  vec3 p=localP;
  vec3 phase = p*18. + 1.8*sin(p.yzx*10.);
  float scale = max(length(dFdx(p)),length(dFdy(p)));
  vec3 folds=sin(phase)*cos(phase.zxy*.67);
  float detail = 1.-smoothstep(.008,.038,scale);
  vec3 fine = sin(p*94.+folds*3.)*cos(p.yzx*71.);
  float rim = pow(1.-abs(n.z),2.);
  float amp = uSpecimen ? .045 : uGrain;
  n=normalize(n+amp*(folds+.56*detail*fine));
  float shade = 1.+amp*(folds.x+.55*folds.z+.4*detail*fine.y);
  vec3 sheen = mix(vec3(.20,.34,.46),tint,.48)*rim*.29;
  oNormal = vec4(n * .5 + .5, 0.);
  oColor = vec4(tint*shade+sheen, uSpecimen ? 1.0 : .83);
  oId = uSpecimen ? ${MESO_BASE}u + 1u : 0u;
}`;

const prog = {
  surroundings: compile(VS_SURROUNDINGS, FS_SURROUNDINGS, 'surroundings'),
  guest: compile(VS_GUEST, FS_SPHERE, 'placed protein'),
  proxy: compile(VS_PROXY, FS_SPHERE, 'proxy'),
  detail: compile(VS_DETAIL, FS_SPHERE, 'detail'),
  focus: compile(VS_FOCUS, FS_SPHERE, 'focus'),
  lipid: compile(VS_LIPID, FS_SPHERE, 'lipid'),
  lipid2: compile(VS_LIPID2, FS_SPHERE, 'lipid2'),
  meso: compile(VS_MESO, FS_SPHERE, 'meso'),
  ssao: compile(VS_FULL, FS_SSAO, 'ssao'),
  blur: compile(VS_FULL, FS_BLUR, 'blur'),
  comp: compile(VS_FULL, FS_COMPOSITE, 'composite'),
};
const emptyVao = gl.createVertexArray();

function makeTex(internal, format, type, w, h, data, filter) {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter || gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter || gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, internal, w, h, 0, format, type, data || null);
  return t;
}
// Each sphere occupies two RGBA texels. Expand a strip at a time so the
// source, a full expanded copy and a padded copy never coexist on the heap.
function shapeTexture(spheres) {
  const width = 2048, height = Math.max(1, Math.ceil(spheres.length / 5 * 2 / width));
  const tex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT, width, height, null);
  const rows = Math.min(height, 32), strip = new Float32Array(rows * width * 4);
  for (let y = 0, src = 0; y < height; y += rows) {
    const h = Math.min(rows, height - y);
    for (let dst = 0; dst < h * width * 4 && src < spheres.length; dst += 8) {
      for (let k = 0; k < 5; k++) strip[dst+k] = spheres[src++];
    }
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, y, width, h, gl.RGBA, gl.FLOAT, strip);
  }
  return tex;
}
function floatTex(data, texels, width) { // RGBA32F data texture, padded to full rows
  const h = Math.max(1, Math.ceil(texels / width));
  const buf = new Float32Array(width * h * 4);
  buf.set(data.subarray(0, Math.min(data.length, buf.length)));
  return makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT, width, h, buf);
}

// ------------------------------------------------------------------------------------------------
// Render targets
// ------------------------------------------------------------------------------------------------
const RT = { w: 0, h: 0 };
function makeTargets(w, h) {
  for (const k of ['color', 'normal', 'id', 'depth', 'ao1', 'ao2']) if (RT[k]) gl.deleteTexture(RT[k]);
  for (const k of ['gfb', 'aofb1', 'aofb2']) if (RT[k]) gl.deleteFramebuffer(RT[k]);
  RT.w = w; RT.h = h;
  RT.color = makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, w, h);
  RT.normal = makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, w, h);
  RT.id = makeTex(gl.R32UI, gl.RED_INTEGER, gl.UNSIGNED_INT, w, h);
  RT.depth = makeTex(gl.DEPTH_COMPONENT32F, gl.DEPTH_COMPONENT, gl.FLOAT, w, h);
  RT.ao1 = makeTex(gl.R8, gl.RED, gl.UNSIGNED_BYTE, w, h, null, gl.LINEAR);
  RT.ao2 = makeTex(gl.R8, gl.RED, gl.UNSIGNED_BYTE, w, h, null, gl.LINEAR);
  RT.gfb = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.gfb);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, RT.color, 0);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, RT.normal, 0);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT2, gl.TEXTURE_2D, RT.id, 0);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, RT.depth, 0);
  gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1, gl.COLOR_ATTACHMENT2]);
  const st = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
  if (st !== gl.FRAMEBUFFER_COMPLETE) throw new Error('G-buffer incomplete: 0x' + st.toString(16));
  RT.aofb1 = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.aofb1);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, RT.ao1, 0);
  RT.aofb2 = gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.aofb2);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, RT.ao2, 0);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
}

let dpr = 1;
// A slow GPU draws fewer pixels while the view moves and all of them once it rests. The level
// that kept up is remembered, so the next movement starts smoothly.
const EASE = { level: 0, on: false, eye: '', frames: 0, slow: 0, fast: 0, rest: 0, steps: [1, .8, .64, .5] };
function easeResolution(now, gap) {
  const eye = F.eye.join() + cam.target.join(), moved = eye !== EASE.eye;
  EASE.eye = eye;
  if (moved) EASE.rest = now;
  const moving = now - EASE.rest < 260 && !ANIM.recording && !ANIM.hd;
  if (!moving) { EASE.on = false; EASE.frames = EASE.slow = EASE.fast = 0; return; }
  if (++EASE.frames < 4) return;      // the gap before a movement is idle time
  EASE.on = EASE.level > 0;
  EASE.slow = gap > .03 ? EASE.slow + 1 : Math.max(0, EASE.slow - .5);
  EASE.fast = gap < .018 ? EASE.fast + 1 : 0;
  if (EASE.slow > 5 && EASE.level < EASE.steps.length - 1) { EASE.level++; EASE.slow = 0; EASE.frames = 1; }
  else if (EASE.fast > 240 && EASE.level > 0) { EASE.level--; EASE.fast = 0; EASE.frames = 1; }
}
function resize() {
  const q = QUALITY[S.quality];
  const cw = Math.max(1, canvas.clientWidth), ch = Math.max(1, canvas.clientHeight);
  dpr = Math.min((window.devicePixelRatio || 1) * (S.quality === "cinema" ? 1.5 : 1), q.scale);
  if (cw * ch * dpr * dpr > q.maxPx) dpr = Math.sqrt(q.maxPx / (cw * ch));
  if (ANIM.hd) dpr=Math.min(dpr*2,3840/Math.max(cw,ch),Math.sqrt(8294400/(cw*ch)));
  RT.full = cw * ch * dpr * dpr;       // detail budgets follow the resting size
  if (EASE.on) dpr *= EASE.steps[EASE.level];
  const w = Math.round(cw * dpr), h = Math.round(ch * dpr);
  if (w !== RT.w || h !== RT.h) {
    canvas.width = w; canvas.height = h;
    makeTargets(w, h);
  }
}

// ------------------------------------------------------------------------------------------------
// Scene state
// ------------------------------------------------------------------------------------------------
let scene = null; // { json, types, n, inst, typeOf, typeStart, typeCount, center, bR, ... }

// GPU-only instance tags. Keep the type integral in CPU arrays and exported
// files. Bit 4 marks streamed copies, independently of their mobility.
const FREE=0, ANCHORED=1, PLANAR=2, SLOW=3, GROUP_BASE=4, STREAMED=16;
function motionMode(json,t,inPlane,extended) {
  if (t.anchored || t.attachment || t.landmark || json.receptor || t.hero || t.clipOffset ||
      t.parentType!=null || t.frame==='segment' || t.kind==='illustration' ||
      t.kind==='dna' || t.kind==='filament' || t.kind==='polymer' ||
      t.compartment==='chromatin' || t.compartment==='cortex' ||
      t.compartment?.startsWith('attachment_organelle') || t.localRole==='roughER') return ANCHORED;
  // Docked lectins are separate models. The receptor-glycan contacts are
  // absent from the compact stream tiles, so protect their shared layer.
  if (t.glycans && json.types.some(ty=>ty.hero)) return ANCHORED;
  if (inPlane || t.membrane || t.frame==='membrane' || t.frame==='anchor') return PLANAR;
  return extended ? SLOW : FREE;
}
function packedMotion(t,mode,ordinal) {
  if (t.motionGroup==null) return mode;
  const range=t.motionRange;
  if (range && (ordinal<range[0] || ordinal>=range[0]+range[1])) return mode;
  return Number.isInteger(t.motionGroup) && t.motionGroup>=1 && t.motionGroup<=12 ?
    GROUP_BASE+t.motionGroup-1 : ANCHORED;
}
function buildScene(json, shapesBuf, instBuf) {
  const types = json.types || [];
  const nt = types.length;
  if (!nt) throw new Error('scene.json has no types');
  const shapes = new Float32Array(shapesBuf, 0, Math.floor(shapesBuf.byteLength / 20) * 5);
  let inst = new Float32Array(instBuf, 0, Math.floor(instBuf.byteLength / 32) * 8);
  const nSph = shapes.length / 5;
  let n = inst.length / 8;
  const cnt = json.counts || {};
  if (cnt.instances && cnt.instances !== n) notice(`Note: scene.json says ${cnt.instances} instances, instances.bin has ${n}.`);
  if (cnt.shape_spheres && cnt.shape_spheres !== nSph) notice(`Note: scene.json says ${cnt.shape_spheres} shape spheres, shapes.bin has ${nSph}.`);

  // types indexed by id (ids should equal positions, but do not rely on it)
  const byId = new Map();
  types.forEach((t, i) => byId.set(t.id != null ? t.id : i, i));
  // drop instances with unknown types, map type ids to table positions, sort by type
  const typeOf = new Int32Array(n);
  let bad = 0;
  for (let i = 0; i < n; i++) {
    const ti = byId.get(Math.round(inst[i * 8 + 7]));
    if (ti === undefined || !(types[ti].sphere_count > 0)) { typeOf[i] = -1; bad++; } else typeOf[i] = ti;
  }
  let sorted = bad === 0;
  for (let i = 1; i < n && sorted; i++) if (typeOf[i] < typeOf[i - 1]) sorted = false;
  if (!sorted) {
    const order = [];
    for (let i = 0; i < n; i++) if (typeOf[i] >= 0) order.push(i);
    order.sort((a, b) => typeOf[a] - typeOf[b]);
    const ni = new Float32Array(order.length * 8), nto = new Int32Array(order.length);
    order.forEach((src, j) => { ni.set(inst.subarray(src * 8, src * 8 + 8), j * 8); nto[j] = typeOf[src]; });
    inst = ni; n = order.length;
    if (bad) notice(`Skipped ${bad} instances with unknown or empty types.`);
    return finishScene(json, types, shapes, inst, nto, n);
  }
  return finishScene(json, types, shapes, inst, typeOf, n);
}

// Older T-cell packs centered 6JXR on all eight chains. Rigid least-squares
// alignment of the 1,073 residue centers in pack 2.6 to OPM 6JXR, in nm.
// Apply before building lipid exclusions and again when loading residue detail.
function orientLegacyTCR(data, start, count) {
  for (let i=start*5; i<(start+count)*5; i+=5) {
    const x=data[i], y=data[i+1], z=data[i+2];
    data[i]   = -.27817528*x + .95812633*y - .06791499*z - .1907292;
    data[i+1] = -.94243117*x - .2585894*y + .21202596*z + .68850477;
    data[i+2] =  .18558556*x + .12298559*y + .9749013*z + 4.14101693;
  }
}

function finishScene(json, types, shapes, inst, typeOf, n) {
  // Irregular envelopes carry explicit connected surfaces and organelle poses.
  // Legacy illustrations can still use the same picking and bookmark paths.
  const authored = !!(json.context?.anatomy || json.plate);
  const nt = types.length, nSph = shapes.length / 5;
  for (let i = 0; i < n; i++) inst[i * 8 + 7] = typeOf[i];  // type column now holds table index
  const typeStart = new Int32Array(nt), typeCount = new Int32Array(nt);
  for (let i = n - 1; i >= 0; i--) { typeStart[typeOf[i]] = i; typeCount[typeOf[i]]++; }
  // per-type geometry: bounding radius, proxy (volume-equivalent) radius, membrane footprint
  const info = types.map((t) => {
    const off = t.sphere_offset | 0, c = Math.min(t.sphere_count | 0, Math.max(0, nSph - off));
    if (t.structure?.id === '6JXR' && t.orientation?.method === 'complex long axis + membrane chains' &&
        t.lod?.residue?.[1] === 1073 && json.scene_version === '2.6') {
      orientLegacyTCR(shapes,off,c);
      t.legacyTCR = true;
      t.orientation = {method:'OPM (6JXR)'};
      t.radius = 0;
    }
    let R = 0, v = 0, foot = 0;
    for (let k = 0; k < c; k++) {
      const j = (off + k) * 5, x = shapes[j], y = shapes[j + 1], z = shapes[j + 2], r = shapes[j + 3];
      R = Math.max(R, Math.hypot(x, y, z) + r);
      v += r * r * r;
      if (Math.abs(z) < 3.0) foot = Math.max(foot, Math.hypot(x, y) + r * 0.6);
    }
    const radius = t.radius > 0 ? t.radius : R;
    const inPlane = t.compartment === 'membrane' || t.compartment === 'surface' ||
      t.kind === 'membrane_protein' || t.kind === 'lipoprotein';
    // extended objects are still sliced by cutaways; compact molecules pop out whole
    // ERGIC layers are anchored surfaces and cargo clouds. A sphere
    // proxy for a whole layer would swell through the bud as LOD settles.
    const assemblyLayer = !!json.assembly_center && (t.display_group || t.compartment)==='ERGIC' && t.kind==='illustration';
    const fixedLayer = assemblyLayer || (authored && (t.kind === "illustration" || !!t.attachment));
    // A complete 80S exceeds the generic 15 nm cutoff. Keep both subunits
    // together at every LOD, including the anchored translation examples.
    // The same goes for every other resolved machine, however large. Only fibers get sliced.
    const compact = ['6QZP','4YBB','7P6Z','5GJR'].includes(t.structure?.id) ||
      ((t.kind === 'complex' || t.machine || t.localRole) && t.structure?.source === 'PDB' && t.compartment !== 'chromatin');
    const extended = fixedLayer || t.kind === 'dna' || t.kind === 'filament' || (radius > 15 && !compact);
    return { off, count: c, radius, proxyR: Math.min(radius, Math.cbrt(v) * 1.02) || radius,
      inPlane, compact, extended, fixedLayer, assemblyLayer, motion:motionMode(json,t,inPlane,extended || radius>15), foot: inPlane ? foot : 0 };
  });

  const b = json.bounds || [[-300, -200, -200], [300, 200, 200]];
  const center = [(b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2, (b[0][2] + b[1][2]) / 2];
  const bR = Math.max(50, len(sub(b[1], b[0])) / 2);

  // GPU data
  // instance texture texels: (x, y, z, typeIndex + motionTag/64) (qx, qy, qz, qw)
  const motionTag=new Uint8Array(n);
  const it = new Float32Array(n * 8);
  for (let i = 0; i < n; i++) {
    const j = i * 8;
    const t=typeOf[i];
    motionTag[i]=packedMotion(types[t],info[t].motion,i-typeStart[t]);
    it[j] = inst[j]; it[j + 1] = inst[j + 1]; it[j + 2] = inst[j + 2]; it[j + 3] = t+motionTag[i]/64;
    it[j + 4] = inst[j + 3]; it[j + 5] = inst[j + 4]; it[j + 6] = inst[j + 5]; it[j + 7] = inst[j + 6];
  }
  const s = {
    json, authored, types, info, n, nt, inst, typeOf, typeStart, typeCount, center, bR, shapes, motionTag,
    instTex: floatTex(it, n * 2, 2048),
    shapeTex: shapeTexture(shapes),
    typeTex: null,
    list: new Uint32Array(Math.max(1, n)),
    listBuf: gl.createBuffer(),
    listStart: new Int32Array(nt), listCount: new Int32Array(nt),
    mArr: new Float32Array(n),
    totalSpheres: 0,
  };
  for (let t = 0; t < nt; t++) s.totalSpheres += typeCount[t] * info[t].count;
  gl.bindBuffer(gl.ARRAY_BUFFER, s.listBuf);
  gl.bufferData(gl.ARRAY_BUFFER, s.list.byteLength, gl.DYNAMIC_DRAW);
  s.vao = gl.createVertexArray();
  gl.bindVertexArray(s.vao);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribIPointer(0, 1, gl.UNSIGNED_INT, 0, 0);
  gl.vertexAttribDivisor(0, 1);
  gl.bindVertexArray(null);
  s.categories = [...new Set(types.map((t) => t.category).filter(Boolean))].sort();
  setupMembrane(s);
  s.ctx = genContext(s);
  const br = document.getElementById('btnRegion'); if (br) br.hidden = !s.ctx;
  return s;
}

// Per-type colors for the current color mode, uploaded as a small texture.
// Visual target proxies. Channel availability follows the actual content of each scene.
const STAINS = [
  [1,'DAPI · DNA',[.21,.39,1], t => t.kind==='dna' || t.compartment==='chromatin'],
  [2,'Membrane dye · lipids',[.15,1,.63], () => false],
  [4,'MitoTracker Red · mitochondria',[1,.12,.16], t => t.compartment?.startsWith('mito')],
  [8,'Anti-collagen I',[1,.65,.14], t => /collagen.*alpha.*\(I\)/i.test(t.name)],
  [16,'Anti-CD3 · receptor complex',[1,.22,.84], t => t.compartment==='CD3' || (t.kind==='complex' && t.structure?.id==='6JXR')],
  [32,'Anti-spike',[1,.65,.14], t => /^(Bound spike|Spike )/.test(t.name)],
  [128,'Anti-ACE2 · receptor dimer',[.12,.83,1], t=>t.name==='ACE2 1' || t.name==='ACE2 2'],
  [64,'RNA probe · viral RNA',[1,.22,.84], t => /^(Viral|Genomic|Packaged) RNA|Released viral RNA/.test(t.name)]
];
function setupStains(s) {
  s.channels = STAINS.filter(([bit,,,matches]) => s.types.some(matches) ||
    (bit===1 && s.ctx?.geo.SH.hasNuc) || (bit===2 && (s.mem || s.mem2)) ||
    (bit===4 && s.ctx?.geo.mito.length) || (bit===8 && s.ctx?.matrix.count));
  S.stains = s.channels.reduce((mask,[bit]) => mask|bit,0);
  $('channels').replaceChildren(...s.channels.map(([bit,name,col]) => {
    const label=document.createElement('label'), input=document.createElement('input'), dot=document.createElement('i');
    input.type='checkbox'; input.value=bit; input.checked=true;
    input.onchange=()=>{ S.stains=input.checked ? S.stains|bit : S.stains&~bit; updateTypeColors(); dirty=true; };
    dot.style.background=css(col);
    label.append(input,dot,name);
    return label;
  }));
}
function setStyle(style) {
  S.style = $('styleSel').value = style;
  $('studio').hidden = style !== 'realistic';
  $('stainPanel').hidden = style !== 'staining';
  updateTypeColors();
  dirty = true;
}
for (const input of $('studio').querySelectorAll('input')) input.oninput = () => { dirty=true; };
$('exposure').oninput = () => { dirty=true; };
const REFINED_LAYERS=new Set(['Cytoplasm','Soma cytoplasm','Axoplasm','Axon','Dendrite','Chromatin',
  'Chloroplast stroma','Golgi apparatus','Endoplasmic reticulum','Sending neuron','Receiving neuron',
  'Cell sap','Cristae','Nucleolus','Bouton cytoplasm','Spine cytoplasm','Nucleus','Sending neuron nucleus','Receiving neuron nucleus','Inner membrane','Outer membrane',
  'Plasma membrane','Mitochondria','Grana','Vacuole','Chloroplast','Cell wall']);
function layerCode(ty) {
  if (ty.name==='Plasmid' || ty.name==='Plasmid insert') return 8;
  if (ty.name==='Sending terminal' || ty.name==='Receiving spine') return 7;
  return REFINED_LAYERS.has(ty.name)?6:4;
}
function updateTypeColors() {
  if (!scene) return;
  const { types, info, nt } = scene;
  const W = 3072, h = Math.ceil(nt * 3 / W);
  const d = new Float32Array(W * h * 4);
  const catIndex = new Map(scene.categories.map((c, i) => [c, i]));
  const conf = S.colorMode === 'confidence';
  for (let t = 0; t < nt; t++) {
    const ty = types[t], inf = info[t];
    let col;
    switch (S.colorMode) {
      case 'compartment': {
        const cc = (scene.json.compartments || []).find((x) => x.id === ty.compartment || x.id === ty.membrane);
        col = cc ? cc.color : (COMPARTMENT_COLORS[ty.compartment] || COMPARTMENT_COLORS.other); break;
      }
      case 'confidence': col = confColor(ty.confidence != null ? ty.confidence : 1); break;
      case 'category': col = ty.category ? CATEGORY_PALETTE[catIndex.get(ty.category) % CATEGORY_PALETTE.length] : [0.5, 0.5, 0.52]; break;
      default: col = ty.color || [0.7, 0.7, 0.7];
    }
    if (scene.receptorColors && S.colorMode === 'type') {
      if (ty.structure?.id === '6JXR') col = [1, 0.44, 0.16];
      if (ty.gene === 'CD8A') col = [0.13, 0.85, 0.92];
    }
    if (S.style==='staining') {
      col = scene.channels?.find(([bit,,,matches]) => (S.stains & bit) && matches(ty))?.[2] || [0,0,0];
    }
    const c = ty.confidence != null ? ty.confidence : 1;
    const fade = conf ? clamp((0.9 - c) / 0.5, 0, 1) * 0.55 : 0;
    // proxy color: average of what the detail spheres will show (RNA and glycan tints)
    let pr = 0, pg = 0, pb = 0;
    for (let k = 0; k < inf.count; k++) {
      const flag = scene.shapes[(inf.off + k) * 5 + 4];
      let cc = col;
      if (!conf && flag > 2.5 && flag < 3.5) cc = mixc(col, [0.90, 0.44, 0.58], 0.72);
      else if (!conf && flag > 1.5 && flag < 2.5) cc = mixc(col, [0.86, 0.93, 0.78], 0.55);
      pr += cc[0]; pg += cc[1]; pb += cc[2];
    }
    const k = Math.max(1, inf.count);
    d.set([col[0], col[1], col[2], fade, inf.proxyR, inf.off, inf.count, (inf.inPlane ? 1 : 0) + (ty.attachment ? 5 : inf.fixedLayer ? layerCode(ty) : inf.extended ? 2 : 0),
      pr / k, pg / k, pb / k, conf ? 1.0 : 0.65], t * 12);
  }
  if (scene.typeTex) gl.deleteTexture(scene.typeTex);
  scene.typeTex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT, W, h, d);
  updateLegend();
}
const mixc = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
const css = (c) => `rgb(${(c[0] * 255) | 0},${(c[1] * 255) | 0},${(c[2] * 255) | 0})`;

// ------------------------------------------------------------------------------------------------
// Procedural membrane: capsule frame, leaflet counts, footprint map of membrane proteins
// ------------------------------------------------------------------------------------------------
function setupMembrane(s) {
  const cell = s.json.cell;
  s.mem = null; s.mem2 = null;
  if (Array.isArray(s.json.membranes) && s.json.membranes.length && !cell) { s.mem2 = { cache: new Map() }; return; }
  if (!cell || !(cell.radius > 0) || (cell.shape && cell.shape !== 'capsule' && cell.shape !== 'sphere')) return;
  const axis = nrm(cell.axis || [1, 0, 0]);
  const b1 = nrm(cross(axis, Math.abs(axis[1]) < 0.9 ? [0, 1, 0] : [0, 0, 1]));
  const b2 = cross(axis, b1);
  const R = cell.radius, T = cell.membrane_thickness || 4, halfL = (cell.shape === 'sphere' ? 0 : (cell.length || 0)) / 2;
  const midR = R - T / 2, center = cell.center || [0, 0, 0];
  const m = { axis, b1, b2, R, T, halfL, midR, center };
  // footprint map: u = angle around the axis, v = meridian arc length (pole to pole)
  const W = 1024, H = 1024, occ = new Uint8Array(W * H);
  const capArc = Math.PI / 2 * midR, total = 2 * halfL + 2 * capArc;
  for (let i = 0; i < s.n; i++) {
    const inf = s.info[s.typeOf[i]];
    if (!inf.foot) continue;
    const p = sub([s.inst[i * 8], s.inst[i * 8 + 1], s.inst[i * 8 + 2]], center);
    const x = dot(p, axis);
    let n, sMer, rloc;
    if (Math.abs(x) <= halfL) {
      n = nrm(sub(p, scl(axis, x))); sMer = x; rloc = midR;
    } else {
      const sg = Math.sign(x);
      n = nrm(sub(p, scl(axis, sg * halfL)));
      const el = Math.asin(clamp(Math.abs(dot(n, axis)), 0, 1));
      sMer = sg * (halfL + midR * el); rloc = Math.max(1, midR * Math.cos(el));
    }
    const ang = Math.atan2(dot(n, b2), dot(n, b1));
    const cu = (ang / (2 * Math.PI) + 0.5) * W, cv = (sMer + halfL + capArc) / total * H;
    // Surface proteins sit above the sheet. Only their anchor occupies the bilayer.
    const cp = s.types[s.typeOf[i]].compartment;
    const f = (cp === 'surface' || cp === 'lipoprotein') ? 0.55 : Math.min(inf.foot, inf.proxyR);
    const ru = f / (2 * Math.PI * rloc) * W, rv = f / total * H;
    const ru2 = Math.min(ru, W / 2);
    for (let y = Math.floor(cv - rv); y <= Math.ceil(cv + rv); y++) {
      if (y < 0 || y >= H) continue;
      const dy = (y + 0.5 - cv) / rv;
      for (let xx = Math.floor(cu - ru2); xx <= Math.ceil(cu + ru2); xx++) {
        const dx = (xx + 0.5 - cu) / ru;
        if (dx * dx + dy * dy <= 1) occ[y * W + ((xx % W) + W) % W] = 255;
      }
    }
  }
  m.occTex = makeTex(gl.R8, gl.RED, gl.UNSIGNED_BYTE, W, H, occ, gl.NEAREST);
  gl.bindTexture(gl.TEXTURE_2D, m.occTex);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
  s.mem = m;
}
// ---- whole-cell context (scene.json "context"): generated once per scene, deterministic
const CTX_NAMES = ['Cytoplasm', 'Cell membrane', 'Nucleus', 'Nuclear envelope', 'Mitochondria', 'Granules', 'Golgi apparatus', 'Collagen fibrils', 'Microvilli', 'Endoplasmic reticulum', 'Nuclear pore'];
function ctxHole() { // hide context around the region as the camera closes in, so the molecules stay in view
  const cx = scene.ctx;
  // streamed molecules fill the view, so blobs give way only where molecules are; but a camera inside
  // the region has nothing to stream, and then the old distance hole is what keeps blobs out of the view
  if (atAssembly()) return 185;
  if (STREAM.c && !STREAM.empty) return 0;
  return cam.dist < cx.R * 0.45 ? Math.max(cx.regR * 1.1, cam.dist * 1.05) : cx.regR * 1.05;
}
// ---- cell shape: an ellipsoid roughened by low-frequency lobes (EM sections show no perfect spheres),
// flattened into the molecular region's membrane plane so the two meet without a step, plus microvilli
// and an irregular, optionally indented nucleus. One level function serves blobs, streaming and picking.
function mix3(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }
function lobeField(rnd, terms) {
  const T = [];
  let asum = 0;
  for (let k = 0; k < terms; k++) {
    const w = nrm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]), f = 2.2 + rnd() * 3.6, a = 0.5 + rnd();
    T.push([w, f, rnd() * 6.283, a]); asum += a;
  }
  return (u) => { let v = 0; for (const [w, f, ph, a] of T) v += a * Math.cos(f * (w[0] * u[0] + w[1] * u[1] + w[2] * u[2]) + ph); return v / asum * 1.6; };
}
// Distance from the center to a measured surface along a unit direction. The table comes from
// volume microscopy (scripts/measure_cell_shapes.py): rows of latitude about z, columns of
// longitude in the cut plane. A cubic B-spline keeps the surface and its normals smooth.
function radialMap(rows, u) {
  const nLat = rows.length, nLon = rows[0].length;
  const a = (Math.asin(clamp(u[2], -1, 1)) / Math.PI + .5) * nLat - .5, b = Math.atan2(u[1], u[0]) / (2 * Math.PI) * nLon;
  const i0 = Math.floor(a), j0 = Math.floor(b), s = a - i0, t = b - j0;
  const w = (x) => [(1 - x) ** 3 / 6, (3 * x ** 3 - 6 * x * x + 4) / 6, (-3 * x ** 3 + 3 * x * x + 3 * x + 1) / 6, x ** 3 / 6];
  const A = w(s), B = w(t);
  let r = 0;
  for (let i = 0; i < 4; i++) {
    // Past a pole the surface continues on the opposite meridian.
    let row = i0 - 1 + i, turn = 0;
    if (row < 0) { row = -1 - row; turn = nLon / 2; }
    else if (row >= nLat) { row = 2 * nLat - 1 - row; turn = nLon / 2; }
    for (let j = 0; j < 4; j++) r += A[i] * B[j] * rows[row][((j0 - 1 + j + turn) % nLon + nLon) % nLon];
  }
  return r;
}
function cellShape(C) {
  const sp = C.shape || {}, rnd = rng32((sp.seed || 3) * 7919 + 11);
  const cc = C.cell.center, R = C.cell.radii, N = C.nucleus;
  const lo = C.region.box[0], hi = C.region.box[1];
  const pmY = C.region.pm_y != null ? C.region.pm_y : hi[1];
  const rx = (hi[0] - lo[0]) / 2, rz = (hi[2] - lo[2]) / 2, rcx = (lo[0] + hi[0]) / 2, rcz = (lo[2] + hi[2]) / 2;
  const noise = sp.microvilli ? Math.min(.038,sp.noise || 0) : sp.noise || 0, lobes = lobeField(rnd, sp.terms || 7);
  const nNoise = sp.nucleus_noise || 0, nLobes = lobeField(rnd, 5), indent = sp.nucleus_indent || 0;
  const nInd = nrm([rnd() - 0.5, 0.6 + rnd(), rnd() - 0.5]); // indentation faces the cell's upper side (the region)
  // weight of the flat region membrane: 1 over the region footprint, fading out over about two box widths
  const flatW = (p) => {
    const dx = Math.max(0, Math.abs(p[0] - rcx) - rx), dz = Math.max(0, Math.abs(p[2] - rcz) - rz);
    const h = Math.hypot(dx, dz), fade = Math.max(rx, rz) * 3;
    const up = clamp(((p[1] - cc[1]) / (sp.surface ? pmY - cc[1] : R[1]) - 0.35) / 0.35, 0, 1);
    const t = clamp(1 - h / (sp.microvilli ? fade*.53 : fade), 0, 1);
    return t * t * (3 - 2 * t) * up;
  };
  // lobes fade out (quadratically, so the surface arrives level) around the region's direction
  const q0 = [(rcx - cc[0]) / R[0], (pmY - cc[1]) / R[1], (rcz - cc[2]) / R[2]], u0 = nrm(q0);
  const sig = Math.max(0.3, 2.5 * Math.max(rx, rz) / Math.min(R[0], R[1], R[2]));
  // a red cell is a biconcave disc: the rim stays full thickness and the middle is pressed in, so the
  // allowed half-thickness falls off with distance from the axis (Evans & Fung 1972 profile, simplified)
  const dimple = sp.kind === 'biconcave' ? (sp.dimple || 0.6) : 0;
  // Evans & Fung (1972) measured the thickness by interference microscopy:
  // T = sqrt(1-x^2) (C0 + C2 x^2 + C4 x^4), x = distance from the axis over the radius.
  const prof = sp.profile_um?.map(v => v * 500 / R[1]);
  const lvlCell = (p) => {
    if (sp.surface) {
      // A long cell is stored in a frame stretched to be roughly round (scale).
      const k = sp.scale || [1, 1, 1], d = [p[0] - cc[0], p[1] - cc[1], p[2] - cc[2]], w = flatW(p);
      const e = [d[0] / k[0], d[1] / k[1], d[2] / k[2]], l = Math.hypot(...e) || 1e-9;
      const lc = l / radialMap(sp.surface, [e[0] / l, e[1] / l, e[2] / l]);
      return w <= 0 ? lc : lc * (1 - w) + w * d[1] / (pmY - cc[1]);
    }
    const q = [(p[0] - cc[0]) / R[0], (p[1] - cc[1]) / R[1], (p[2] - cc[2]) / R[2]], l = Math.hypot(...q) || 1e-9;
    const u = [q[0] / l, q[1] / l, q[2] / l], ang = Math.acos(clamp(dot(u, u0), -1, 1));
    const relief = sp.microvilli ? 1.45*lobes(u) + .29*Math.sin(13*u[0]+7*u[1])*Math.sin(11*u[2]-5*u[1]) : lobes(u);
    const w = flatW(p), f = 1 + noise * (1 - Math.exp(-((ang / sig) ** 2))) * (1 - w) * relief;
    if (sp.kind === 'columnar') {
      // Ciliated cells are widest at the airway and narrow below the nucleus.
      const s = clamp((-q[1] - .5) / .5, 0, 1), k = 1 - (sp.taper || 0) * s * s * (3 - 2 * s);
      return ((q[0]/k)**6 + q[1]**6 + (q[2]/k)**6)**(1/6) / f;
    }
    if (dimple > 0) {
      const rho = Math.hypot(q[0], q[2]);                       // across the disc, 0 at the axis
      if (rho >= 1) return l / f;
      const x = rho * rho, t = prof ? prof[0] + prof[1] * x + prof[2] * x * x : 1 - dimple * (1 - x) * (1 - 0.45 * x); // half-thickness at this radius
      const lv = Math.hypot(rho, q[1] / Math.max(t, 0.06));
      return lv / f;
    }
    const lc = l / f;
    if (w <= 0) return lc;
    return lc * (1 - w) + w * (p[1] - cc[1]) / (pmY - cc[1]);
  };
  const hasNuc = N && N.radii && N.radii[0] > 0 && N.radii[1] > 0 && N.radii[2] > 0; // a red cell has none
  const lvlNuc = (p) => {
    if (!hasNuc) return 1e9;
    if (N.surface) {
      const d = [p[0] - N.center[0], p[1] - N.center[1], p[2] - N.center[2]], l = Math.hypot(...d) || 1e-9;
      return l / radialMap(N.surface, [d[0] / l, d[1] / l, d[2] / l]);
    }
    const q = [(p[0] - N.center[0]) / N.radii[0], (p[1] - N.center[1]) / N.radii[1], (p[2] - N.center[2]) / N.radii[2]], l = Math.hypot(...q) || 1e-9;
    const u = [q[0] / l, q[1] / l, q[2] / l];
    const f = 1 + nNoise * nLobes(u) - indent * Math.exp(-(1 - dot(u, nInd)) * 5);
    return l / f;
  };
  // radial depth below the surface (nm, positive inside)
  const depth = (lvl, c) => (p) => { const L = lvl(p); return Math.hypot(p[0] - c[0], p[1] - c[1], p[2] - c[2]) * (1 / Math.max(L, 1e-6) - 1); };
  const cellDepth = depth(lvlCell, cc), nucDepth = depth(lvlNuc, N.center);
  const surfAlong = (lvl, c, dir) => { // surface point from center c along dir (bisection on the level)
    let a = 0, b = 1;
    const at = (t) => [c[0] + dir[0] * t, c[1] + dir[1] * t, c[2] + dir[2] * t];
    while (lvl(at(b)) < 1 && b < 1e6) b *= 2;
    for (let i = 0; i < 26; i++) { const m = (a + b) / 2; if (lvl(at(m)) < 1) a = m; else b = m; }
    return at((a + b) / 2);
  };
  const normal = (lvl, p) => {
    const e = 2, g = [lvl([p[0] + e, p[1], p[2]]) - lvl([p[0] - e, p[1], p[2]]), lvl([p[0], p[1] + e, p[2]]) - lvl([p[0], p[1] - e, p[2]]), lvl([p[0], p[1], p[2] + e]) - lvl([p[0], p[1], p[2] - e])];
    return nrm(g);
  };
  // microvilli: finger-like tubes along the surface normal, away from the region and the cell's underside
  const mv = [];
  const nMv = sp.microvilli || 0, mvL = sp.microvillus_length || [250, 700], mvR = sp.microvillus_radius || 45;
  for (let i = 0, tries = 0; i < nMv && tries < nMv * 20; tries++) {
    const y = 2*rnd()-1, a = rnd()*Math.PI*2, r = Math.sqrt(1-y*y);
    const u = [r*Math.cos(a),y,r*Math.sin(a)];
    const b = surfAlong(lvlCell, cc, nrm([u[0] * R[0], u[1] * R[1], u[2] * R[2]]));
    if (flatW(b) > .78 || mv.some(m => len(sub(b,m.p)) < 2.4*mvR)) continue;
    const n = normal(lvlCell, b), L = mvL[0] + rnd() * (mvL[1] - mvL[0]);
    const bend = nrm(add(n, scl(nrm([rnd() - 0.5, rnd() - 0.5, rnd() - 0.5]), 0.35)));
    mv.push({ p: add(b, scl(n, -mvR)), d: bend, L: L + mvR, r: mvR });
    i++;
  }
  const inMv = (p, pad = 0) => mv.some((m) => { const v = sub(p, m.p), t = clamp(dot(v, m.d), 0, m.L); return len(sub(v, scl(m.d, t))) < m.r + pad; });
  return {
    cc, R, N, pmY, hasNuc, lvlCell, lvlNuc, cellDepth, nucDepth, mv, inMv, flatW,
    cellSurf: (dir) => surfAlong(lvlCell, cc, dir), nucSurf: (dir) => surfAlong(lvlNuc, N.center, dir),
    cellNormal: (p) => normal(lvlCell, p), nucNormal: (p) => normal(lvlNuc, p),
  };
}
// Additional cell-scale volume samples. Keep the authored walls, tubes and
// organelle outlines at their measured world coordinates. The samples are
// rendering proxies, never protein counts or additional packed instances.
function inNucleolus(s,body,x,y,z,pad=0) {
  const plant=s.json.environment==='plant';
  return Math.hypot(x-body.center[0]-(plant?-200:750),y-body.center[1],z+(plant?430:0))<950+pad;
}
// Grana stack along y by default. The last entry of a disk marks stacks
// along x (1) or z (2) in chloroplasts that lie flat against another wall.
const stackFrame=(axis,[x,y,z])=>axis===1?[y,x,z]:axis===2?[x,z,y]:[x,y,z];
function inGranum(disk,X,Y,Z,pad=0) {
  const [,A,B,D,w,tilt,axis]=disk;
  const [x,y,z]=stackFrame(axis,[X,Y,Z]), [a,b,d]=stackFrame(axis,[A,B,D]);
  return Math.abs(y-b-tilt*(x-a))<26+pad &&
    ((x-a)/(w+10+pad))**2+((z-d)/(193+pad))**2<1;
}
// Distance inside the two synaptic membranes, matching terminal_depth() in
// build_illustrations.py. The bouton lies at y > 0 and the spine at y < 0.
function terminalDepth(x,y,z) {
  const s=y>0?1:-1, [sx,sz,lift,rise]=s>0?[1.16,.91,90,412]:[.91,.85,115,282];
  const h=s*(y-3.8*Math.sin(x/70+z/60)-2*Math.cos(z/38)+.00013*x*x), rim=15.25+lift;
  const lobe=a=>1+.036*Math.sin(3*a+.6*s)+.022*Math.cos(5*a+1);
  if (h>rim) {
    const t=Math.min(1,(h-rim)/rise), u=(x-s*84*t*t)/sx, v=z/sz, a=Math.atan2(v,u);
    const scale=Math.max(0,1-t*t)**.46*(1+.058*Math.sin(5*t+3*a)*Math.sin(Math.PI*t));
    return Math.min((300*scale*lobe(a)-Math.hypot(u,v))*Math.min(sx,sz),(1-t)*rise);
  }
  let r=Math.hypot(x,z), a=Math.atan2(z,x);
  for (let i=0;i<7;i++) {
    const t=clamp((r-177)/123,0,1), w=lobe(a);
    const u=x/(1+t*(sx*w-1)), v=z/(1+t*(sz*w-1));
    r=Math.hypot(u,v); a=Math.atan2(v,u);
  }
  if (r>=300) return 300-r;
  const t=Math.max(0,(r-177)/123), root=Math.sqrt(1-t*t);
  return (h-13-.000025*r*r-(1-root)*lift)/Math.hypot(1,.00005*r+(t?lift*t/(root*123):0));
}
function paintAnatomy(s,push,rnd) {
  const C=s.json.context, {cell,nucleus:N,anatomy}=C;
  const bodies=s.json.bodies || [], vesicles=s.json.vesicles || [];
  // Reserve the same DNA paths as the baked cytosol. These coarse
  // particles need a wider exclusion grid than molecular probes.
  let dna;
  if (C.shape.kind==='capsule') {
    const points=[];
    for (const t of s.types.filter(t=>t.name==='Chromosome' || t.name==='Plasmid')) {
      const {off,count}=s.info[t.id], j=8*s.typeStart[t.id];
      for (let i=5*off;i<5*(off+count);i+=5)
        points.push(s.inst[j]+s.shapes[i],s.inst[j+1]+s.shapes[i+1],s.inst[j+2]+s.shapes[i+2],s.shapes[i+3]);
    }
    dna=sphereHash(points,24);
  }
  const colorScale=[1,0,0];
  const volumes=[];
  for (const spec of anatomy.volumes) {
    const t=s.types.findIndex(ty=>ty.name===spec.layer && ty.placed);
    if (t<0) throw Error('Unknown context volume '+spec.layer);
    const hosts=spec.body ? bodies.filter(b=>b.name.toLowerCase().includes(spec.body)) :
      (spec.centers || [spec.center || cell.center]).map(center=>({center,axes:spec.axes || cell.radii}));
    // Hosts of different sizes share one sampling step.
    const boxVolume=h=>8*(h.axes||h.half).reduce((a,b)=>a*b,1);
    const total=hosts.reduce((a,h)=>a+boxVolume(h),0);
    for (const host of hosts) {
      const {center}=host, axes=host.axes || host.half;
      const disks=spec.body==='chloroplast' ? s.json.grana.filter(g=>g[0]===center[0]) : null;
      const grains=spec.body==='chloroplast' ? (s.json.starch||[]).filter(g=>host.half.every((h,i)=>Math.abs(g[i]-center[i])<h)) : null;
      const sac=host.drape && drapedSurface(host,bodies);
      const volume=boxVolume(host);
      const budget=Math.floor(anatomy.blob_budget*spec.share*volume/total);
      // A thin layer names its own step. Most of its box is empty.
      const step=spec.step || Math.cbrt(volume/budget);
      const [nx,ny,nz]=axes.map(x=>Math.max(1,Math.floor(2*x/step)));
      // Only reserve bodies inside this host. The lumen of a body can
      // have its own mixture independent of the surrounding cytoplasm.
      const inner=spec.body ? [] : bodies.filter(b=>b.center.every((v,i)=>Math.abs(v-center[i])<axes[i]+b.half[i]));
      const obstacles=inner.filter(b=>!b.drape), drape=inner.find(b=>b.drape);
      const basin=drape && drapedSurface(drape,bodies);
      const door=!spec.body && s.json.doorways;
      const terminal=spec.layer==='Bouton cytoplasm' || spec.layer==='Spine cytoplasm';
      const power=spec.power || 2;
      const capsule=C.shape.kind==='capsule';
      const jitter=(i,n)=>(2*(i+.06+.88*rnd())/n-1);
      colorScale[1]=t;
      for (let i=0;i<nx;i++) for (let j=0;j<ny;j++) for (let k=0;k<nz;k++) {
        const u=jitter(i,nx),v=jitter(j,ny),w=jitter(k,nz);
        const x=center[0]+axes[0]*u,y=center[1]+axes[1]*v,z=center[2]+axes[2]*w;
        const r=step*(.51+.24*rnd());
        if (drape && Math.min(axes[0]*(1-Math.abs(u)),axes[1]*(1-Math.abs(v)),axes[2]*(1-Math.abs(w)))>3300) continue;
        if (capsule) {
          if (bacterialRadius(s,x,y,z)>axes[1]-r || (Math.abs(z)<185 && dna(x,y,z,r+2))) continue;
        } else if (terminal) {
          if (terminalDepth(x,y,z)<r+4) continue;
        } else if (sac) {
          if (sac.depth([x,y,z])<r+20) continue;
        } else if (u**power+v**power+w**power > (1-r/Math.min(...axes))**power) continue;
        // The builder fills the space under the doorways with a finer sample.
        if (door && y>-255-r && x>door.clear[0][0]-r && x<door.clear[1][0]+r && z>door.clear[0][1]-r && z<door.clear[1][1]+r) continue;
        if (basin && basin.depth([x,y,z])>-r*.6-60) continue;
        if (terminal && (Math.abs(y)<42+r || (y>0 && vesicles.some(([a,b,d,h])=>
            (a-x)**2+(b-y)**2+(d-z)**2<(h+r)**2)))) continue;
        if (obstacles.some(b=>bodyContains(b,x,y,z,drape?r*.5:r))) continue;
        if (spec.body==='nucleus' && inNucleolus(s,host,x,y,z,r)) continue;
        if (disks?.some(g=>inGranum(g,x,y,z,r+36))) continue;
        if (grains?.some(g=>inGrain(g,x,y,z,r))) continue;
        colorScale[0]=.77+.38*rnd();
        push([x,y,z],r,colorScale,s.typeStart[t]);
      }
      volumes.push({center,axes,layer:spec.layer});
    }
  }
  // Wall patches, membrane proteins and off-center picks share this surface.
  const surface=C.shape.kind==='superellipsoid'
    ? ellipsoidSurface(cell.center,cell.radii,anatomy.volumes.find(v=>v.layer==='Cytoplasm').power) : null;
  return {cc:cell.center,R:cell.radii,N,volumes,surface,
    SH:{hasNuc:bodies.some(b=>/nucleus/i.test(b.name))},
    mito:bodies.filter(b=>b.name==='Mitochondria'),
    er:bodies.filter(b=>b.name==='ER'),golgi:bodies.filter(b=>b.name==='Golgi')};
}

function genContext(s) {
  const C = s.json.context;
  if (!C) return null;
  const rnd = rng32(C.seed || 7);
  const lo = C.region.box[0], hi = C.region.box[1];
  const cell = C.cell, cc = cell.center, R = cell.radii;

  const BUD = {}; let budN = 0, total = 0;
  const bud = k => { BUD[k] = total - budN; budN = total; };
  const jit = (c, k, spread = 0.24) => c.map((v) => clamp(v * (1 - spread / 2 + rnd() * spread) * k, 0, 1));
  // Bucket directly into typed pages. A million context spheres otherwise
  // leave a growing JS number array and a second sorted buffer until GC.
  const pageSize = 2048;
  const bands = Array.from({length:129}, () => ({lo:Infinity, hi:-Infinity, count:0, pages:[]}));
  const matrix = bands[128], bandDepth = C.anatomy ? (s.json.bounds[1][2]-s.json.bounds[0][2])/2 : R[2];
  const push = (p, r, col, k) => {
    const z = p[2], band = k === 7 && !C.anatomy ? matrix :
      bands[clamp(Math.floor(64 + 56*(z-cc[2])/bandDepth), 0, 127)];
    band.lo = Math.min(band.lo,z-r);
    band.hi = Math.max(band.hi,z+r);
    const i = (band.count % pageSize) * 8;
    if (!i) band.pages.push(new Float32Array(pageSize * 8));
    const a = band.pages[band.pages.length - 1];
    a[i]=p[0]; a[i+1]=p[1]; a[i+2]=z; a[i+3]=r;
    a[i+4]=col[0]; a[i+5]=col[1]; a[i+6]=col[2]; a[i+7]=k;
    band.count++; total++;
  };
  if (C.anatomy) {
    const geo=paintAnatomy(s, push, rnd);
    // Camera and Z range include the second soma or flagellar bundle.
    return upload(geo,s.center,s.bR);
  }
  const SH = cellShape(C), cellD = SH.cellDepth, nucD = SH.nucDepth;
  const inBoxP = (p, pad) => p[0] > lo[0] - pad && p[0] < hi[0] + pad && p[1] > lo[1] - pad && p[1] < hi[1] + pad && p[2] > lo[2] - pad && p[2] < hi[2] + pad;
  const N = C.nucleus, mito = [], gran = [], er = [], pores = [];
  // cell-scale colors come from the molecules themselves (abundance-weighted), so zooming in keeps the palette
  const palette = (comps, fallback, keep = 0.5) => {
    const ts = s.types.filter((t) => comps.includes(t.compartment) && t.color && (t.copies || 0) > 0);
    const w = ts.map((t) => Math.sqrt(t.copies * Math.max(1, t.radius || 3) ** 2)), W = w.reduce((a, b) => a + b, 0);
    if (!ts.length || !W) return () => fallback;
    const avg = [0, 1, 2].map((i) => ts.reduce((a, t, j) => a + t.color[i] * w[j], 0) / W);
    return () => { let r = rnd() * W, k = 0; while (r > w[k] && k < w.length - 1) r -= w[k++]; return avg.map((v, i) => v * (1 - keep) + ts[k].color[i] * keep); };
  };
  const cytoCol = palette(['cytosol', 'cortex'], C.cytoplasm_color, 0.22), nucProtCol = palette(['nucleus'], N.color, 0.25);
  const nucT = s.types.find((t) => t.compartment === 'chromatin' && t.kind === 'complex');
  const granCol = palette(['granule'], C.granules.color, 0.35);
  const chromCol = mix3(nucT ? nucT.color : [0.92, 0.70, 0.42], [0.99, 0.86, 0.42], 0.45), matrixCol = palette(['mito_matrix'], C.mitochondria.color, 0.3);
  // nucleoli: dense bodies inside the nucleus; heterochromatin lines the envelope in clumps
  const nucleoli = [];
  for (let i = 0; i < (C.nucleoli != null ? C.nucleoli : 2); i++) {
    const u = nrm([rnd() - 0.5, rnd() - 0.5, (rnd() - 0.5) * 0.3]);
    nucleoli.push({ p: add(N.center, [u[0] * N.radii[0] * 0.35, u[1] * N.radii[1] * 0.35, u[2] * N.radii[2] * 0.35]), r: Math.min(...N.radii) * (0.16 + rnd() * 0.08) });
  }
  // Separate coincident nucleoli without changing the organelle random sequence.
  if (nucleoli.length===2) {
    const [a,b]=nucleoli;
    if (len(sub(a.p,b.p)) < a.r+b.r+120) b.p=sub(scl(N.center,2),a.p);
  }
  const hetLobes = lobeField(rnd, 9);
  // the region's own organelles continue past its box
  const RO = C.region_organelles || {};
  if (RO.mito) { const m = RO.mito; mito.push({ p: m.center.slice(), d: nrm(m.axis), L: 2 * m.radii[0], r: Math.max(m.radii[1], m.radii[2]), ims: m.ims || 9, region: true }); }
  for (const e of RO.er || []) er.push({ c: e.center.slice(), a: nrm(e.axis), r: e.radius, L: 2 * (e.extend || 2000) });
  // Test the full capsule axis. Sampling at most 64 nm apart with 48 nm
  // clearance leaves at least 16 nm between the ideal surfaces, even at a tip.
  function axisDistance(p, origin, axis, half) {
    const v = sub(p,origin);
    return len(sub(v,scl(axis,clamp(dot(v,axis),-half,half))));
  }
  const shaft = m => m.region ? m.L/2 : Math.max(0,m.L/2-m.r);
  function occupied(p, radius) {
    const pad = radius+48;
    return mito.some(m => axisDistance(p,m.p,m.d,shaft(m)) < m.r+pad) ||
      gran.some(g => len(sub(p,g.p)) < g.r+pad);
  }
  function blocked(p, radius) {
    return cellD(p) < radius+48 || nucD(p) > -radius-48 || inBoxP(p,radius+48) ||
      occupied(p,radius) || er.some(e => axisDistance(p,e.c,e.a,e.L/2) < e.r+radius+48);
  }
  function along(p, d, half, test) {
    const n = Math.max(1,Math.ceil(2*half/64));
    for (let i=0;i<=n;i++) if (test(add(p,scl(d,half*(2*i/n-1))))) return true;
    return false;
  }
  // Organelles placed where the microscope found them, relative to the cell's center. The
  // surfaces were smoothed, so shrink an organelle until its whole outline fits between them.
  const DIRS = Array.from({ length: 26 }, (_, i) => { const y = 1 - (2 * i + 1) / 26, q = Math.sqrt(1 - y * y), a = i * 2.39996323; return [q * Math.cos(a), y, q * Math.sin(a)]; });
  const fits = (p, r) => DIRS.every(d => { const v = add(p, scl(d, r + 45)); return cellD(v) > 0 && nucD(v) < 0; });
  for (const m of C.mitochondria.items || []) {
    const p = add(cc, m.p), q = { p, d: nrm(m.d), L: Math.max(m.L, 2 * m.r), r: Math.max(80, m.r), measured: true };
    if (inBoxP(p, q.L / 2 + 60)) continue;
    const ends = () => [p, add(p, scl(q.d, shaft(q))), add(p, scl(q.d, -shaft(q)))];
    for (let k = 0; k < 7 && !ends().every(v => fits(v, q.r)); k++) { q.L *= .84; q.r = Math.max(80, q.r * .93); q.L = Math.max(q.L, 2 * q.r); }
    if (!ends().every(v => fits(v, q.r))) continue;
    // Pieces of one branched network touch. Trim them so each closes its own membrane.
    q.L = Math.max(2 * q.r, q.L - 60);
    if (mito.some(o => along(p, q.d, shaft(q), v => axisDistance(v, o.p, o.d, shaft(o)) < o.r + q.r - 30))) { q.r *= .8; q.L = Math.max(2 * q.r, q.L * .8); }
    if (!mito.some(o => axisDistance(p, o.p, o.d, shaft(o)) < o.r + q.r * .5)) mito.push(q);
  }
  for (const g of C.granules.items || []) {
    const p = add(cc, g.p);
    let r = g.r;
    while (r > 90 && !fits(p, r)) r *= .92;
    if (r > 90 && !inBoxP(p, r + 40) && !gran.some(o => len(sub(p, o.p)) < o.r + r) && !along(p, [1, 0, 0], 0, v => mito.some(m => axisDistance(v, m.p, m.d, shaft(m)) < m.r + r))) gran.push({ p, r });
  }
  // organelles first (cytoplasm fill avoids them)
  for (let i = 0; i < (C.mitochondria.items ? 0 : C.mitochondria.count || 0); i++) {
    for (let t = 0; t < 160; t++) {
      const p = [cc[0] + (rnd() * 2 - 1) * R[0] * 0.8, cc[1] + (rnd() * 2 - 1) * R[1] * 0.8, cc[2] + (rnd() * 2 - 1) * R[2] * 0.8];
      // Mitochondria crowd the zone under the cilia they power (dense apical clusters in EM).
      const top = C.mitochondria.apical && i < C.mitochondria.count * C.mitochondria.apical;
      if (top) p[1] = cc[1] + R[1] - 700 - 4300 * Math.sqrt(rnd());
      if (cellD(p) < 300 || nucD(p) > -250 || inBoxP(p, 400)) continue;
      const d = nrm(top ? [rnd() - 0.5, 1.2 * (rnd() - 0.5), rnd() - 0.5] : [rnd() - 0.5, (rnd() - 0.5) * 0.4, rnd() - 0.5]);
      const L = C.mitochondria.length[0] + rnd() * (C.mitochondria.length[1] - C.mitochondria.length[0]);
      const m = { p, d, L, r: C.mitochondria.radius };
      if (along(p,d,shaft(m),q => blocked(q,m.r))) continue;
      mito.push(m);
      break;
    }
  }
  for (let i = 0; i < (C.granules.items ? 0 : C.granules.count || 0); i++) {
    for (let t = 0; t < 160; t++) {
      const p = [cc[0] + (rnd() * 2 - 1) * R[0] * 0.8, cc[1] + (rnd() * 2 - 1) * R[1] * 0.8, cc[2] + (rnd() * 2 - 1) * R[2] * 0.8];
      if (cellD(p) < 350 || nucD(p) > -150 || inBoxP(p, 300)) continue;
      const r = C.granules.radius[0] + rnd() * (C.granules.radius[1] - C.granules.radius[0]);
      if (blocked(p,r)) continue;
      gran.push({p,r});
      break;
    }
  }
  const inMito = (p) => mito.some((m) => { const v = sub(p, m.p), t = clamp(dot(v, m.d), -m.L / 2, m.L / 2); return len(sub(v, scl(m.d, t))) < m.r + 20; });
  const inGran = (p) => gran.some((g) => len(sub(p, g.p)) < g.r + 20);
  // Golgi: a stack of six curved cisternae (lumen ~22 nm, 55 nm apart) lying parallel to the nucleus on the
  // side facing the cell's center, cis face toward the nucleus, with transport vesicles at the rims
  const golgi = [], gves = [];
  let dirG = nrm(add(sub(cc, N.center), [0, R[1] * 0.25, 0]));
  if (!isFinite(dirG[0])) dirG = [0, 1, 0];
  const seen = C.golgi?.position && add(cc, C.golgi.position);
  if (seen) dirG = nrm(sub(seen, N.center));
  if (C.golgi && C.golgi.on) {
    const base = seen ? sub(seen, scl(dirG, 140)) : add(SH.nucSurf(dirG), scl(dirG, 320)), [g1, g2] = basis(dirG);
    for (let k = 0; k < 6; k++) {
      const Rk = 560 - Math.abs(k - 2.5) * 55 + rnd() * 40;
      golgi.push({ c: add(base, scl(dirG, k * 55)), n: dirG, b1: g1, b2: g2, R: Rk, Rc: 1700, w: 11, k });
      for (let v = 0; v < 10; v++) { const a = rnd() * 6.283, rr = Rk * (0.92 + rnd() * 0.25); gves.push({ p: add(add(base, scl(dirG, k * 55 + (rnd() - 0.5) * 40)), add(scl(g1, Math.cos(a) * rr), scl(g2, Math.sin(a) * rr))), r: 26 + rnd() * 8 }); }
    }
    // keep other organelles out of the stack
    const clear = (p, pad) => len(sub(p, add(base, scl(dirG, 150)))) > 700 + pad;
    for (let i = mito.length - 1; i >= 0; i--) if (!mito[i].region && along(mito[i].p,mito[i].d,shaft(mito[i]),p => !clear(p,mito[i].r+48))) mito.splice(i, 1);
    for (let i = gran.length - 1; i >= 0; i--) if (!clear(gran[i].p, gran[i].r)) gran.splice(i, 1);
  }
  const golgiLocal = (gz, p) => { const v = sub(p, gz.c), u = dot(v, gz.b1), w = dot(v, gz.b2), rho2 = u * u + w * w; return { u, w, rho: Math.sqrt(rho2), h: dot(v, gz.n) + rho2 / (2 * gz.Rc) }; };
  const inGolgi = (p) => golgi.some((gz) => { const L = golgiLocal(gz, p); return L.rho < gz.R + 30 && Math.abs(L.h) < 40; });
  // ER: rough sheets stacked parallel to the nucleus (opposite the Golgi), and a tubular network reaching out
  const erSheets = [];
  if (C.er_sheets !== 0) {
    const u0 = nrm(add(scl(dirG, -0.6), cross(dirG, [0, 0, 1]))), cosA = Math.cos(0.55);
    for (let k = 0; k < 3; k++) erSheets.push({ u0, cosA: cosA + k * 0.02, d: 90 + k * 105, w: 24 });
  }
  const nNet = C.er_tubules != null ? C.er_tubules : 70;
  for (let i = 0; i < nNet; i++) {
    let dir = nrm([rnd() - 0.5, rnd() - 0.5, rnd() - 0.5]), p = add(SH.nucSurf(dir), scl(dir, 60 + rnd() * 160));
    for (let sgm = 0; sgm < 4 + Math.floor(rnd() * 4); sgm++) {
      const L = 250 + rnd() * 380;
      dir = nrm(add(dir, scl(nrm([rnd() - 0.5, rnd() - 0.5, rnd() - 0.5]), 0.9)));
      const q = add(p, scl(dir, L)), mid = add(p, scl(dir, L / 2));
      if (cellD(q) < 180 || nucD(q) > -50 || inBoxP(mid, 120) || inGolgi(mid) || along(mid,dir,L/2+13,v => occupied(v,26))) break;
      er.push({ c: mid, a: dir, r: 26, L: L + 26, net: true });
      p = q;
    }
  }
  // Overviews cut the cell here. The nucleus carries its finest chromatin along this plane. In a
  // measured cell, stay within the region's depth and cross as many organelles as possible.
  let planeZ = N.center[2];
  if (C.shape?.surface) {
    const crossed = z => mito.reduce((n,m) => n + (Math.abs(m.p[2]-z) < m.r + Math.abs(m.d[2])*m.L/2 ? 1 : 0),0) +
      gran.reduce((n,q) => n + (Math.abs(q.p[2]-z) < q.r*.8 ? 1.5 : 0),0) + (golgi.length && Math.abs(golgi[2].c[2]-z) < 330 ? 3 : 0);
    planeZ = 0;
    for (let z = -220; z <= 220; z += 20) if (crossed(z) > crossed(planeZ)) planeZ = z;
  }
  // cytoplasm and nucleoplasm fill on a jittered grid
  const h = Math.max(70, Math.cbrt((4 / 3) * Math.PI * R[0] * R[1] * R[2] / (isMobile ? 110000 : 330000)));
  const gx = 1 + (C.shape ? C.shape.noise || 0 : 0) * 1.7;
  for (let x = cc[0] - R[0] * gx; x < cc[0] + R[0] * gx; x += h) for (let y = cc[1] - R[1] * gx; y < cc[1] + R[1] * gx; y += h) for (let z = cc[2] - R[2] * gx; z < cc[2] + R[2] * gx; z += h) {
    const p = [x + (rnd() - 0.5) * h * 0.7, y + (rnd() - 0.5) * h * 0.7, z + (rnd() - 0.5) * h * 0.7];
    const deep = cellD(p);
    if (deep < h * 0.95) continue; // stay under the membrane skin, even where the cell is thin
    // cellD runs along the ray from the center. On a long cell the skin slopes away from that ray.
    if ((C.shape?.scale || C.shape?.profile_um) && deep < h * 9) {
      const L = SH.lvlCell(p), e = 12, g = [0,1,2].map(i => { const q = p.slice(); q[i] += e; return (SH.lvlCell(q) - L) / e; });
      if ((1 - L) / (len(g) || 1e-9) < h * 0.95) continue;
    }
    const nd = nucD(p);
    if (nd > 0) {
      // Reserve the central cut for finer chromatin and nucleolar domains.
      if (nd <= h * 0.7 || Math.abs(p[2]-planeZ) < h*.8+68) continue;
      const nl = nucleoli.find((q) => len(sub(p, q.p)) < q.r);
      if (nl) { push(p, h * (0.55 + rnd() * 0.25), jit([0.66, 0.38, 0.50], 0.9 + rnd() * 0.2, 0.12), 2.25); // exclude nucleoli from DNA channel
        continue; }
      // chromatin share: high along the envelope (heterochromatin, in clumps) and around nucleoli
      const u = nrm(sub(p, N.center)), rim = Math.exp(-nd / 260) * (0.55 + 0.45 * hetLobes(u));
      const peri = nucleoli.reduce((a, q) => Math.max(a, Math.exp(-Math.max(0, len(sub(p, q.p)) - q.r) / 150) * 0.7), 0);
      const f = clamp(0.38 + rim * 0.9 + peri, 0, 1) * (0.75 + rnd() * 0.4);
      const col = mix3(nucProtCol(), chromCol, clamp(f, 0, 1)).map((v) => v * (1 - 0.18 * clamp(f - 0.6, 0, 1)));
      push(p, h * (0.5 + rnd() * 0.22), jit(col, 0.92 + rnd() * 0.14, 0.1), 2);
      continue;
    }
    if (inMito(p) || inGran(p) || inGolgi(p)) continue;
    const big = rnd() < 0.12; // a few larger clusters (polysomes, condensates) break the even pebble texture
    push(p, h * (big ? 0.68 + rnd() * 0.12 : 0.42 + rnd() * 0.2), jit(cytoCol(), 0.88 + rnd() * 0.22, 0.12), 0);
  }
  bud('fill');
  if (SH.hasNuc) {
    // A 3D band around the overview plane. Size by projected area so a large
    // fibroblast costs about as much as a lymphocyte. Use an independent seed.
    const random = rng32(C.seed+619), [rx,ry] = N.radii;
    const step = Math.max(23,Math.sqrt(Math.PI*rx*ry/(isMobile?16500:23500)),
      Math.cbrt(Math.PI*rx*ry*2*(h*.8+72)/(isMobile?110000:210000)));
    const n = Math.ceil((h*.8+72)/step);
    const fields = Array.from({length:9},(_,i)=>{
      const angle=random()*Math.PI*2, scale=65+random()*200;
      return [Math.cos(angle)/scale,Math.sin(angle)/scale,random()/120,random()*6.28];
    });
    const tone = (c,w) => scl(c,w*(.9+.19*random()));
    for(let i=-Math.ceil(rx*1.2/step);i<=rx*1.2/step;i++)
      for(let j=-Math.ceil(ry*1.2/step);j<=ry*1.2/step;j++)
        for(let k=-n;k<=n;k++) {
          const p = add([N.center[0],N.center[1],planeZ],[i,j,k].map(x => (x+random()*.74-.37)*step));
          const nd=nucD(p);
          if(nd<step*.68+22) continue;
          const gap=Math.min(...nucleoli.map(q=>len(sub(p,q.p))-q.r));
          const [x,y,z]=p;
          let domain=0;
          for(const f of fields) domain+=.59*Math.sin(f[0]*x+f[1]*y+f[2]*z+f[3]);
          const dense=domain+Math.exp(-nd/220)*3+Math.exp(-gap/135)*2.7;
          if (gap<0) {
            const core=.5+.5*Math.cos(x/44+y/89)*Math.sin(y/56+z/47);
            push(p,step*(.5+.26*random()),tone(mix3([.53,.2,.34],[.98,.62,.59],core),1),2.25);
          } else {
            const color=mix3(N.color,chromCol,clamp(.28+.19*dense,0,1));
            push(p,step*(.43+.24*random()),tone(color,.86),2);
          }
        }
    // Wind short chromatin paths through the section and accent the lamina.
    for (let i=0;i<Math.ceil(rx*ry/11000);i++) {
      let p=add(N.center,[(2*random()-1)*rx,(2*random()-1)*ry,random()*100-70]);
      let a=random()*Math.PI*2;
      for (let j=0;j<58;j++) {
        if (nucD(p)<43 || nucleoli.some(q=>len(sub(p,q.p))<q.r+10)) break;
        a+=(random()-.5)*.98+.12*Math.sin(j*.31);
        p=add(p,[13*Math.cos(a),13*Math.sin(a),6*Math.cos(j*.23+i)]);
        push(p,10+4*random(),tone(chromCol,1.04),2);
      }
    }
    for (let i=0;i<1100;i++) {
      const a=i*Math.PI/550;
      const p=SH.nucSurf(nrm([rx*Math.cos(a),ry*Math.sin(a),0])), normal=SH.nucNormal(p);
      for(const sign of [-1,1]) push(add(p,scl(normal,sign*NE_SEP)),12,
        sign>0 ? [.75,.78,.99] : [.97,.79,.63],3);
    }
    bud('nuclear detail');
  }
  // shells: cell membrane, nuclear envelope (with pores), organelles
  const shell = (c, r, sp, rad, col, k, skipFn, proj) => {
    const area = 4 * Math.PI * Math.pow((Math.pow(r[0] * r[1], 1.6) + Math.pow(r[0] * r[2], 1.6) + Math.pow(r[1] * r[2], 1.6)) / 3, 1 / 1.6);
    const n = Math.round(area / (sp * sp)), wmax = Math.max(r[1] * r[2], r[0] * r[2], r[0] * r[1]);
    for (let got = 0, tries = 0; got < n && tries < n * 6; tries++) {
      let u = [rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]; const l = Math.hypot(...u);
      if (l > 1 || l < 1e-3) continue; u = scl(u, 1 / l);
      if (rnd() * wmax > Math.hypot(u[0] * r[1] * r[2], u[1] * r[0] * r[2], u[2] * r[0] * r[1])) continue;
      got++;
      let p = [c[0] + u[0] * r[0], c[1] + u[1] * r[1], c[2] + u[2] * r[2]];
      if (proj) p = proj(nrm(sub(p, c)));
      if (skipFn && skipFn(p)) continue;
      push(p, rad, jit(col, 1, k === 1 ? 0.06 : 0.24), k);
    }
  };
  const rs = 1 + (C.shape ? C.shape.noise || 0 : 0) * 0.5; // lobes add area
  { // spacing from a budget, so a big spread cell costs no more than a small round one
    const Rr = R.map((v) => v * rs), area = 4 * Math.PI * Math.pow((Math.pow(Rr[0] * Rr[1], 1.6) + Math.pow(Rr[0] * Rr[2], 1.6) + Math.pow(Rr[1] * Rr[2], 1.6)) / 3, 1 / 1.6);
    const sp = Math.max(42, Math.sqrt(area / (isMobile ? 50000 : 140000)));
    const disc = C.shape?.kind === 'biconcave';
    if (C.shape?.surface || C.shape?.profile_um) {
      // Even directions leave gaps on slopes and far lobes. Size each bead by the patch it covers.
      const n = isMobile ? 52000 : 135000;
      for (let i = 0; i < n; i++) {
        const y = 1 - (2 * i + 1) / n, q = Math.sqrt(1 - y * y), a = i * 2.39996323, k = C.shape.scale || (disc ? [1, .33, 1] : [1, 1, 1]);
        const e = [q * Math.cos(a), y, q * Math.sin(a)], u = [e[0] * k[0], e[1] * k[1], e[2] * k[2]], g = len(u);
        const p = SH.cellSurf(scl(u, 1 / g)), m = SH.cellNormal(p), r = len(sub(p, cc)) / g;
        // Solid angle in the stretched frame times the area it covers after stretching back.
        const cos = Math.max(.12, Math.abs(m[0] * e[0] * k[0] + m[1] * e[1] * k[1] + m[2] * e[2] * k[2]));
        const patch = 4 * Math.PI / n * r * r * k[0] * k[1] * k[2] / cos;
        // Slopes shear the sampling, so cover the long way across each patch.
        push(p, clamp(Math.sqrt(patch) * 1.12, 40, 900), jit(disc ? [.91,.29,.32] : cell.color, 1, 0.06), 1);
      }
    } else
    shell(cc, Rr, sp, sp * (disc ? 1.2 : .93), disc ? [.91,.29,.32] : cell.color, 1, null, SH.cellSurf);
  } // over the region the shader hides them
  if (SH.hasNuc) shell(N.center, N.radii, 70, 44, [0.80, 0.74, 0.92], 3, p=>Math.abs(p[2]-planeZ)<38, SH.nucSurf);
  bud('shells');
  // microvilli: membrane tubes with an actin core
  for (const m of SH.mv) {
    const [e1] = basis(m.d);
    // Match the curve on the intact surface.
    for (let t = 0; t <= m.L; t += 11) {
      const tip = t > m.L - m.r ? Math.sqrt(Math.max(0.05, 1 - ((t - (m.L - m.r)) / m.r) ** 2)) : 1;
      const bend = scl(e1,m.L*.085*Math.sin(t/m.L*Math.PI));
      push(add(m.p, add(scl(m.d, t), bend)), (m.r - 4) * tip, jit(cell.color, 1, 0.04), 8);
    }
  }
  bud('microvilli');
  // endoplasmic reticulum tubules that leave the region
  for (const e of er) {
    const [e1, e2] = basis(e.a);
    for (let t = -e.L / 2; t <= e.L / 2; t += 30) {
      const c0 = add(e.c, scl(e.a, t));
      if (cellD(c0) < 80 || nucD(c0) > -60) continue;
      for (let k = 0; k < 6; k++) { const a = k * 1.0472 + t * 0.02; push(add(c0, add(scl(e1, Math.cos(a) * e.r), scl(e2, Math.sin(a) * e.r))), 15, jit([0.62, 0.80, 0.62], 1, 0.1), 9); }
    }
  }
  // nuclear pores: rings on the envelope
  const area = 4 * Math.PI * Math.pow((Math.pow(N.radii[0] * N.radii[1], 1.6) + Math.pow(N.radii[0] * N.radii[2], 1.6) + Math.pow(N.radii[1] * N.radii[2], 1.6)) / 3, 1 / 1.6);
  for (let i = 0, np = SH.hasNuc ? Math.round(area / 1e6 * (N.pores_per_um2 || 10)) : 0; i < np; i++) {
    let u = nrm([rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]);
    const p = SH.nucSurf(nrm([u[0] * N.radii[0], u[1] * N.radii[1], u[2] * N.radii[2]]));
    const nn = SH.nucNormal(p), [e1, e2] = basis(nn);
    pores.push(p);
    // Thousands of pores cover a large nucleus. Resolve the rings near the overview plane only.
    if (np > 4000 && Math.abs(p[2] - planeZ) > 1800) { push(p, 46, [0.95, 0.70, 0.36], 10); continue; }
    // nuclear pore complex: eight-fold ring spanning both membranes, ~110 nm across, with a central plug
    for (const h of [-NE_SEP, 0, NE_SEP]) for (let k = 0; k < 8; k++) {
      const a = k * Math.PI / 4 + 0.39;
      push(add(p, add(scl(nn, h), add(scl(e1, Math.cos(a) * 48), scl(e2, Math.sin(a) * 48)))), h ? 15 : 19, h ? [0.98, 0.84, 0.50] : [0.95, 0.70, 0.36], 10);
    }
    push(p, 14, [0.90, 0.62, 0.36], 10);
  }
  bud('er+pores');
  for (const m of mito) {
    // A large cell holds hundreds. Draw the ones far from the region at a third of the detail.
    const f = mito.length > 120 && !m.region && len(sub(m.p, [0, C.region.pm_y || 0, 0])) > 5200 ? 2.2 : 1;
    // rounded tube (ellipsoidal ends), smooth outer and inner membranes, cristae plates, dense matrix
    const [e1, e2] = basis(m.d), half = m.L / 2;
    const rad = (t) => m.region ? m.r * Math.sqrt(Math.max(0, 1 - (t / half) ** 2)) : (Math.abs(t) > half - m.r ? m.r * Math.sqrt(Math.max(0, 1 - ((Math.abs(t) - (half - m.r)) / m.r) ** 2)) : m.r);
    const ring = (t, rr, n, br, col) => { for (let k = 0; k < n; k++) { const a = k * 6.2832 / n + t * 0.02; push(add(m.p, add(scl(m.d, t), add(scl(e1, Math.cos(a) * rr), scl(e2, Math.sin(a) * rr)))), br * f, col, 4); } };
    for (let t = -half; t <= half; t += 22 * f) {
      const rr = rad(t);
      if (rr < 6) continue;
      ring(t, rr, Math.max(6, Math.round(rr * 6.28 / 27 / f)), 17, jit([0.96, 0.66, 0.58], 1, 0.05));          // outer membrane
      if (rr > 30) ring(t, rr - 18, Math.max(6, Math.round((rr - 18) * 6.28 / 30 / f)), 14, jit([0.88, 0.48, 0.46], 1, 0.06)); // inner membrane
    }
    for (let t = -half + 40; t <= half - 40; t += 34 * f) { // cristae: folds of the inner membrane across the matrix
      const rr = rad(t) - 18;
      if (rr < 30) continue;
      const a0 = rnd() * 6.28, dirc = add(scl(e1, Math.cos(a0)), scl(e2, Math.sin(a0)));
      for (let x = -rr * 0.85; x <= rr * 0.85; x += 19 * f) if (Math.abs(x) < rr * (0.55 + 0.3 * rnd())) push(add(m.p, add(scl(m.d, t), scl(dirc, x))), 11 * f, jit([0.86, 0.46, 0.46], 1, 0.06), 4);
    }
    for (let t = -half + 20; t <= half - 20; t += 30 * f) { // matrix
      const rr = rad(t) - 28;
      for (let k = 0; rr > 10 && k < Math.max(1, Math.round(rr * rr / 1700 / f / f)); k++) {
        const a = rnd() * 6.28, q = Math.sqrt(rnd()) * rr;
        push(add(m.p, add(scl(m.d, t + (rnd() - 0.5) * 20), add(scl(e1, Math.cos(a) * q), scl(e2, Math.sin(a) * q)))), (15 + rnd() * 7) * f, jit(matrixCol(), 0.85 + rnd() * 0.2, 0.1), 4);
      }
    }
  }
  bud('mito');
  for (const g of gran) { // membrane shell and a dense cargo core of several lumps
    shell(g.p, [g.r, g.r, g.r], 30, 16, [0.88, 0.58, 0.66], 5, null);
    // Lytic granules in the scanned cell reach a micrometer across, so their cores need finer grain.
    const big = g.r > 240, lumps = big ? Math.round(700 * Math.min(1, (g.r / 600) ** 2)) + 90 : 7;
    for (let k = 0; k < lumps; k++) { const u = nrm([rnd() - 0.5, rnd() - 0.5, rnd() - 0.5]); push(add(g.p, scl(u, big ? (g.r - 70) * Math.cbrt(rnd()) : g.r * 0.35 * rnd())), big ? 46 + rnd() * 24 : g.r * (0.42 + rnd() * 0.2), jit(granCol(), 0.95, 0.12), 5); }
  }
  for (const gz of golgi) { // two membranes per cisterna, curved like a shallow bowl, fenestrated toward the rim
    for (let u = -gz.R; u <= gz.R; u += 24) for (let w = -gz.R; w <= gz.R; w += 24) {
      const rho2 = u * u + w * w;
      if (rho2 > gz.R * gz.R || (rho2 > (gz.R * 0.7) ** 2 && rnd() < 0.25)) continue;
      const foot = add(gz.c, add(scl(gz.b1, u), add(scl(gz.b2, w), scl(gz.n, -rho2 / (2 * gz.Rc)))));
      for (const sg of [-1, 1]) push(add(foot, scl(gz.n, sg * gz.w)), 12, jit(C.golgi.color, 0.9 + gz.k * 0.04, 0.08), 6);
    }
  }
  for (const v of gves) push(v.p, v.r, jit(C.golgi.color, 1.05, 0.1), 6);
  // rough ER sheets: paired membranes with ribosomes studding both cytosolic faces
  const riboCol = (s.types.find((t) => /ribosome/i.test(t.name || '')) || {}).color || [0.88, 0.45, 0.62];
  for (const sh of erSheets) {
    const area = 2 * Math.PI * Math.min(...N.radii) ** 2 * (1 - sh.cosA), n = Math.round(area / 900);
    const [e1, e2] = basis(sh.u0);
    for (let i = 0; i < n; i++) {
      const z = sh.cosA + rnd() * (1 - sh.cosA), a = rnd() * 6.283, sz = Math.sqrt(1 - z * z);
      const u = add(scl(sh.u0, z), add(scl(e1, Math.cos(a) * sz), scl(e2, Math.sin(a) * sz)));
      const sp = SH.nucSurf(u), nn = SH.nucNormal(sp);
      for (const sg of [-1, 1]) {
        const pm = add(sp, scl(u, sh.d + sg * sh.w));
        push(pm, 15, jit([0.66, 0.82, 0.64], 1, 0.08), 9);
        if (rnd() < 0.22) push(add(pm, scl(nn, sg * 18)), 12, jit(riboCol, 1, 0.1), 9);
      }
    }
  }
  bud('gran+golgi+sheets');
  // collagen fibril bundles in the dermis around the cell
  // dermal collagen: crimped fiber bundles in stacked layers, each layer with its own dominant direction
  // (the "basket weave" of the reticular dermis), denser and thicker close to the cell
  const nF = (C.ecm_fibrils && C.ecm_fibrils.count) || 0, a0 = rnd() * Math.PI;
  for (let i = 0; i < nF; i++) {
    const layer = Math.floor(rnd() * 6) - 3 + 0.5, side = layer > 0 ? 1 : -1;
    const ang = a0 + (Math.abs(Math.floor(layer)) % 2 ? Math.PI * 0.42 : 0) + (rnd() - 0.5) * 0.3;
    const d = nrm([Math.cos(ang), (rnd() - 0.5) * 0.06, Math.sin(ang)]), side2 = nrm(cross(d, [0, 1, 0]));
    const yOff = cc[1] + side * R[1] * (1.25 + Math.abs(layer) * 0.75 + rnd() * 0.5) ;
    const p0 = [cc[0] + (rnd() * 2 - 1) * R[0] * 1.2, yOff, cc[2] + (rnd() * 2 - 1) * R[2] * 1.2];
    const near = Math.abs(layer) < 1.5;
    const br = C.ecm_fibrils.radius * (near ? 3.2 : 2.4) * (0.75 + rnd() * 0.5);
    const crimpA = br * (1.2 + rnd() * 1.4), crimpL = 5200 + rnd() * 3800, ph = rnd() * 6.28, span = Math.min(R[0] * (0.7 + rnd() * 0.8), 30000 + rnd() * 26000);
    const col = jit(C.ecm_fibrils.color, 0.92 + rnd() * 0.12, 0.08);
    // Around a cell this long, far fibrils are single strands. Bundles are resolved near the region.
    const long = R[0] > 40000;
    for (let t = -span; t < span; ) {
      const fine = !long || len(sub(add(p0, scl(d, t)), [0, cc[1], 0])) < 11000;
      t += br * (fine ? .86 : 1.5);
      const w = Math.sin(t / crimpL * 6.2832 + ph) * crimpA;
      const p = add(add(p0, scl(d, t)), add(scl(side2, w), [0, Math.sin(t / (crimpL * 1.7) + ph) * crimpA * 0.4, 0]));
      if (cellD(p) > -br * 2) continue;
      // a bundle: a core plus a few strands, so it reads as fibrous rather than a rod
      push(p, br * (fine ? 0.85 : 1.25), col, 7);
      if (!fine) continue;
      const a = t * 0.004; push(add(p, add(scl(side2, Math.cos(a) * br * 0.5), [0, Math.sin(a) * br * 0.5, 0])), br * 0.5, jit(col, 1.04, 0.05), 7);
    }
  }
  bud('ecm'); console.log('context blobs ' + JSON.stringify(BUD));
  return upload({cc,R,N,BUD,planeZ,mito,gran,er,SH,pores,golgi,gves,erSheets,assembly:s.json.assembly_center},cc,Math.max(...R));

  function upload(geo,center,radius) {
    // Keep depth bands contiguous for Z cuts and drop CPU pages after upload.
    const vbo = gl.createBuffer(), vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, total * 32, gl.STATIC_DRAW);
    let offset = 0;
    for (const band of bands) {
      band.start = offset;
      for (const page of band.pages) {
        const n = Math.min(pageSize, band.start + band.count - offset);
        gl.bufferSubData(gl.ARRAY_BUFFER, offset * 32, page, 0, n * 8);
        offset += n;
      }
      band.pages = null;
    }
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 32, 0); gl.vertexAttribDivisor(0, 1);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 32, 16); gl.vertexAttribDivisor(1, 1);
    gl.bindVertexArray(null);
    const regC = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
    return { vao, vbo, bands, matrix, first:0, count: total, boxLo: lo, boxHi: hi, regC, regR: len(sub(hi, lo)) / 2,
      geo, center, R:radius, names:CTX_NAMES.map((n,i)=>i===5 ? C.granules.name || n : n) };
  }
}
// ---- scene-format v2 membranes: lipid heads generated once per density, carved around proteins
function rng32(seed) { return () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function basis(a) { const b1 = nrm(cross(a, Math.abs(a[1]) < 0.9 ? [0, 1, 0] : [0, 0, 1])); return [b1, cross(a, b1)]; }
function membraneArea2(j) { // rough bilayer area inside the region (nm^2), for the lipid budget
  let A = 0;
  const box = j.region && j.region.box, vol = box ? (box[1][0] - box[0][0]) * (box[1][1] - box[0][1]) * (box[1][2] - box[0][2]) : Infinity;
  for (const m of j.membranes || []) {
    if (m.shape === 'plane') A += (m.size || [500, 500])[0] * (m.size || [500, 500])[1];
    else if (m.shape === 'cylinder') A += 2 * Math.PI * (m.radius || 25) * (m.length || 100);
    else { const R = m.shape === 'sphere' ? [m.radius, m.radius, m.radius] : m.radii; A += 4 * Math.PI * Math.pow((Math.pow(R[0] * R[1], 1.6) + Math.pow(R[0] * R[2], 1.6) + Math.pow(R[1] * R[2], 1.6)) / 3, 1 / 1.6); }
  }
  return Math.min(A, isFinite(vol) ? vol / 2 : A);
}
// Drape a point of a flat surface patch onto the curved cell (or nucleus) surface: move it radially by the
// depth of its in-plane foot point, so neighboring patches meet without steps. m.conform: 'cell' | 'nuc'.
function conformer(SH) {
  return (m, p, foot) => {
    if (!m.conform || !SH) return p;
    const c0 = m.conform === 'nuc' ? SH.N.center : SH.cc, f = foot || p;
    const d = (m.conform === 'nuc' ? SH.nucDepth(f) : SH.cellDepth(f)) + (m.conformDepth || 0), u = nrm(sub(f, c0));
    return [p[0] + u[0] * d, p[1] + u[1] * d, p[2] + u[2] * d];
  };
}
// Lipid heads for a list of membranes, carved around protein spheres. Pure (no GL): the stream worker runs it too.
function lipidPoints(ms, f, carved, box, seed, areaPerLipid, conform) {
  const a = areaPerLipid / f, sp = Math.sqrt(a);
  const inBox = (x, y, z) => !box || (x >= box[0][0] && x <= box[1][0] && y >= box[0][1] && y <= box[1][1] && z >= box[0][2] && z <= box[1][2]);
  const pal = [], keyOf = new Map();
  const colIdx = (c) => { const k = c.join(); if (!keyOf.has(k)) { if (pal.length >= 8) return 0; keyOf.set(k, pal.length); pal.push(c); } return keyOf.get(k); };
  const rnd = rng32(seed), out = [];
  const j = 0.33;
  // targetPatch appends the opposing membrane last. Keep its range in the
  // same cache so changing poses never requires rebuilding the two bilayers.
  let targetStart=null;
  for (const m of ms) {
    if (m.targetAnchor) targetStart=out.length/7;
    const t = m.thickness || 4, c = m.center || [0, 0, 0], ax = nrm(m.axis || [0, 0, 1]), [b1, b2] = m.basis || basis(ax);
    const boxOK = m.ignoreBox ? () => true : inBox;
    const cols = (m.lipid_colors || [[0.93, 0.87, 0.74]]).map(colIdx), w = m.lipid_weights || cols.map(() => 1);
    const wsum = w.reduce((x, y) => x + y, 0);
    const pick = () => { let r = rnd() * wsum; for (let i = 0; i < cols.length; i++) { r -= w[i]; if (r <= 0) return cols[i]; } return cols[0]; };
    // a membrane wholly outside its clip sphere contributes nothing
    if (m.clipC) {
      const ext = m.shape === 'plane' ? Math.hypot(...(m.size || [500, 500])) / 2 : m.shape === 'cylinder' ? (m.length || 100) / 2 + (m.radius || 25)
        : m.shape === 'capsule' ? (m.length || 100) / 2 + (m.radius || 50) : m.shape === 'disc' ? m.radius + 60 : Math.max(...(m.radii || [m.radius || 100]));
      if (len(sub(c, m.clipC)) > m.clipR + ext + t) continue;
    }
    const push = (p, n) => { // cheapest tests first
      if (m.clipC) { // dithered edge, matched by the stand-in shell (streamFill)
        const d = Math.hypot(p[0] - m.clipC[0], p[1] - m.clipC[1], p[2] - m.clipC[2]);
        if (d > m.clipR) return;
        if (d > m.clipR * 0.8) { const h = Math.sin(p[0] * 12.9898 + 7 * 12.9898 + (p[1] + 3) * 78.233 + (p[2] + 5) * 37.719) * 43758.5453; if (h - Math.floor(h) < (d - m.clipR * 0.8) / (m.clipR * 0.2)) return; }
      }
      if (m.outsideBox ? inBox(p[0], p[1], p[2]) : !(m.ignoreBox || inBox(p[0], p[1], p[2]))) return;
      if (m.holes && m.holes.some(([q, r]) => (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 < r * r)) return;
      if (m.cap) { const vx = p[0] - m.cap.c0[0], vy = p[1] - m.cap.c0[1], vz = p[2] - m.cap.c0[2], l = Math.hypot(vx, vy, vz) || 1; if ((vx * m.cap.u0[0] + vy * m.cap.u0[1] + vz * m.cap.u0[2]) / l < m.cap.cosA) return; }
      if (m.cells) { // nearest-center ownership between overlapping surface patches
        const d0 = (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2;
        for (const q of m.cells) if ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 < d0) return;
      }
      if (carved(p[0], p[1], p[2], 0.16)) return;
      out.push(p[0], p[1], p[2], n[0], n[1], n[2], pick());
    };
    for (const sg of [1, -1]) {
      if (m.shape === 'plane') {
        const [sx, sy] = m.size || [500, 500], nu = Math.round(sx / sp), nv = Math.round(sy / sp);
        const n = scl(ax, sg);
        let i0 = 0, i1 = nu, k0 = 0, k1 = nv;
        if (m.clipC) { // only rows and columns that can meet the clip sphere
          const v = sub(m.clipC, c), h = dot(v, ax), rd = Math.sqrt(Math.max(0, m.clipR * m.clipR - h * h)), uc = dot(v, b1), vc = dot(v, b2);
          i0 = Math.max(0, Math.floor((uc - rd + sx / 2) / sp) - 1); i1 = Math.min(nu, Math.ceil((uc + rd + sx / 2) / sp) + 1);
          k0 = Math.max(0, Math.floor((vc - rd + sy / 2) / sp) - 1); k1 = Math.min(nv, Math.ceil((vc + rd + sy / 2) / sp) + 1);
        }
        for (let i = i0; i < i1; i++) for (let k = k0; k < k1; k++) {
          const u = -sx / 2 + (i + 0.5 + (rnd() - 0.5) * j * 2 + (k & 1) * 0.5) * sp, v = -sy / 2 + (k + 0.5 + (rnd() - 0.5) * j * 2) * sp;
          const fx = c[0] + b1[0] * u + b2[0] * v, fy = c[1] + b1[1] * u + b2[1] * v, fz = c[2] + b1[2] * u + b2[2] * v, h = sg * t / 2;
          if (m.clipC && (fx - m.clipC[0]) ** 2 + (fy - m.clipC[1]) ** 2 + (fz - m.clipC[2]) ** 2 > (m.clipR + 12) ** 2) continue; // cheap reject
          const pp = [fx + ax[0] * h, fy + ax[1] * h, fz + ax[2] * h];
          if (m.targetAnchor) {
            const x=fx-m.targetAnchor[0], z=fz-m.targetAnchor[2];
            const slope=nrm([targetHeight(x-.5,z)-targetHeight(x+.5,z),1,targetHeight(x,z-.5)-targetHeight(x,z+.5)]);
            push(add([fx,fy+targetHeight(x,z),fz],scl(slope,h)),scl(slope,sg));
          } else push(conform && m.conform ? conform(m, pp, [fx, fy, fz]) : pp, n);
        }
      } else if (m.shape === 'disc') { // curved Golgi cisterna face: grid in the tangent plane, sagging with curvature
        const Rd = m.radius, Rc = m.curvature || 1e9, nu = Math.ceil(2 * Rd / sp);
        for (let i = 0; i < nu; i++) for (let k = 0; k < nu; k++) {
          const u = -Rd + (i + 0.5 + (rnd() - 0.5) * j * 2 + (k & 1) * 0.5) * sp, v = -Rd + (k + 0.5 + (rnd() - 0.5) * j * 2) * sp, rho2 = u * u + v * v;
          if (rho2 > Rd * Rd) continue;
          if (rho2 > (Rd * 0.7) ** 2 && Math.sin(u * 0.05) * Math.sin(v * 0.05) > 0.6) continue; // fenestrations toward the rim
          const nl = nrm(add(ax, scl(add(scl(b1, u), scl(b2, v)), 1 / Rc)));
          const foot = add(c, add(scl(b1, u), add(scl(b2, v), scl(ax, -rho2 / (2 * Rc)))));
          // The offset locates the bilayer. On either face, tails point back toward its own midplane.
          push(add(foot, scl(nl, (m.offset || 0) + sg * t / 2)), scl(nl, sg));
        }
      } else if (m.shape === 'capsule') { // tube with hemispherical caps (mitochondria outside the region)
        const rr = (m.radius || 50) + sg * t / 2, L = m.length || 100;
        const nl = Math.max(1, Math.round(L / sp)), nt = Math.max(6, Math.round(2 * Math.PI * rr / sp));
        for (let i = 0; i < nl; i++) for (let k = 0; k < nt; k++) {
          const x = -L / 2 + (i + 0.5 + (rnd() - 0.5) * j * 2) * L / nl, th = (k + 0.5 + (i & 1) * 0.5) * 2 * Math.PI / nt;
          const rad = add(scl(b1, Math.cos(th)), scl(b2, Math.sin(th)));
          push(add(add(c, scl(ax, x)), scl(rad, rr)), scl(rad, sg));
        }
        const nc = Math.round(2 * Math.PI * rr * rr / a);
        for (let e = 0; e < 2; e++) for (let got = 0; got < nc;) {
          const u = [rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1], l = Math.hypot(...u);
          if (l > 1 || l < 1e-3) continue; got++;
          const v = scl(u, 1 / l), along = Math.abs(v[0]) * (e ? -1 : 1);
          const n = add(scl(ax, along), add(scl(b1, v[1]), scl(b2, v[2])));
          push(add(add(c, scl(ax, (e ? -1 : 1) * L / 2)), scl(n, rr)), scl(n, sg));
        }
      } else if (m.shape === 'cylinder') {
        const rr = (m.radius || 25) + sg * t / 2, L = m.length || 100;
        const nl = Math.round(L / sp), nt = Math.max(6, Math.round(2 * Math.PI * rr / sp));
        for (let i = 0; i < nl; i++) for (let k = 0; k < nt; k++) {
          const x = -L / 2 + (i + 0.5 + (rnd() - 0.5) * j * 2) * sp;
          const th = (k + 0.5 + (i & 1) * 0.5 + (rnd() - 0.5) * j * 2) * 2 * Math.PI / nt;
          const rad = add(scl(b1, Math.cos(th)), scl(b2, Math.sin(th)));
          push(add(add(c, scl(ax, x)), scl(rad, rr)), scl(rad, sg));
        }
      } else if (m.shape === 'ellipsoid' || m.shape === 'sphere') {
        const R0 = m.shape === 'sphere' ? [m.radius, m.radius, m.radius] : (m.radii || [100, 100, 100]);
        const R = R0.map((r) => r + sg * t / 2), pp = 1.6075;
        const area = 4 * Math.PI * Math.pow((Math.pow(R[0] * R[1], pp) + Math.pow(R[0] * R[2], pp) + Math.pow(R[1] * R[2], pp)) / 3, 1 / pp);
        const N = Math.round(area / a), wmax = Math.max(R[1] * R[2], R[0] * R[2], R[0] * R[1]);
        for (let got = 0, tries = 0; got < N && tries < N * 8; tries++) {
          let u = [rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]; const l = Math.hypot(...u);
          if (l > 1 || l < 1e-3) continue; u = scl(u, 1 / l);
          const wv = Math.hypot(u[0] * R[1] * R[2], u[1] * R[0] * R[2], u[2] * R[0] * R[1]);
          if (rnd() * wmax > wv) continue;
          got++;
          const L3 = [u[0] * R[0], u[1] * R[1], u[2] * R[2]];
          const g = nrm([L3[0] / (R[0] * R[0]), L3[1] / (R[1] * R[1]), L3[2] / (R[2] * R[2])]);
          const p = add(c, add(scl(ax, L3[0]), add(scl(b1, L3[1]), scl(b2, L3[2]))));
          const n = add(scl(ax, g[0]), add(scl(b1, g[1]), scl(b2, g[2])));
          push(p, scl(n, sg));
        }
      }
    }
  }
  return { out, pal, targetStart };
}
// world spheres of membrane-embedded molecules (stride 4), from an instance array (stride 8, type at 7)
function membraneSpheres(P, n, carveType, info, shapes) {
  const out = [];
  for (let i = 0; i < n; i++) {
    const t = P[i * 8 + 7];
    if (!carveType[t]) continue;
    const q = [P[i * 8 + 3], P[i * 8 + 4], P[i * 8 + 5], P[i * 8 + 6]], inf = info[t];
    for (let k = 0; k < inf.count; k++) {
      const j = (inf.off + k) * 5, v = qrot(q, [shapes[j], shapes[j + 1], shapes[j + 2]]);
      out.push(P[i * 8] + v[0], P[i * 8 + 1] + v[1], P[i * 8 + 2] + v[2], shapes[j + 3]);
    }
  }
  return out;
}
function sphereHash(pts, C=4) { // cell width covers the probe plus the obstacle radius
  const H = new Map(), key = (i, j, k) => ((i + 8192) * 16384 + (j + 8192)) * 16384 + (k + 8192);
  for (let m = 0; m < pts.length; m += 4) {
    const kk = key(Math.floor(pts[m] / C), Math.floor(pts[m + 1] / C), Math.floor(pts[m + 2] / C));
    let a = H.get(kk); if (!a) H.set(kk, a = []);
    a.push(pts[m], pts[m + 1], pts[m + 2], pts[m + 3]);
  }
  return (x, y, z, pad) => {
    const cx = Math.floor(x / C), cy = Math.floor(y / C), cz = Math.floor(z / C);
    for (let i = cx - 1; i <= cx + 1; i++) for (let j = cy - 1; j <= cy + 1; j++) for (let k = cz - 1; k <= cz + 1; k++) {
      const a = H.get(key(i, j, k)); if (!a) continue;
      for (let m = 0; m < a.length; m += 4) {
        const dx = x - a[m], dy = y - a[m + 1], dz = z - a[m + 2], rr = a[m + 3] + pad;
        if (dx * dx + dy * dy + dz * dz < rr * rr) return true;
      }
    }
    return false;
  };
}
function carveTypes(s) {
  return Uint8Array.from(s.types.map((ty, t) => (s.info[t].foot > 0 || ty.membrane || ty.kind === 'membrane_protein' || ty.kind === 'lipoprotein') ? 1 : 0));
}
function visibleLipidCount(ls) {
  return ls.targetStart!=null && (scene.environment!=='synapse' || COMP.hidden.has('Target cell'))
    ? ls.targetStart : ls.count;
}
function uploadLipids(out, pal, f, targetStart=null) {
  const data = out instanceof Float32Array ? out : new Float32Array(out);
  const vbo = gl.createBuffer(), vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
  gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.vertexAttribDivisor(0, 1);
  gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12); gl.vertexAttribDivisor(1, 1);
  gl.bindVertexArray(null);
  const palF = new Float32Array(24); pal.forEach((c, i) => palF.set(c, i * 3));
  return { vao, vbo, targetStart, count: data.length / 7, pal: palF, headR: HEAD_R / Math.sqrt(Math.min(1, f * 1.15)) };
}
// the region's own membranes: generated once per density (streamed membranes get theirs from the stream worker)
function genLipids2(s, f) {
  if (!s.mem2.carve) { const B = s.base || s; s.mem2.carve = sphereHash(membraneSpheres(B.inst, B.n, carveTypes(s), s.info, s.shapes)); }
  const box = s.json.region && s.json.region.box;
  const r = lipidPoints(s.json.membranes || [], f, s.mem2.carve, box, 7, AREA_PER_LIPID);
  return uploadLipids(r.out, r.pal, f, r.targetStart);
}
const LIPID_CAP = isMobile ? 600e3 : 3.0e6; // heads (x2 with tails in a cut); keeps GPU memory in check
function lipidF() {
  const m = scene.mem2;
  const density = QUALITY[S.quality].lipid;
  const auto = (FB.box && scene.json.illustration) || scene.json.receptor || (scene.json.receptorSites && cam.dist<(scene.environment==='synapse'?260:80)) ? 1 : inIllustration() ? Math.max(.48,density) : density;
  const f = S.lipidDensity === 'auto' ? auto : parseFloat(S.lipidDensity);
  if (!m.area) m.area = membraneArea2(scene.json);
  return Math.min(f, LIPID_CAP * AREA_PER_LIPID / Math.max(1, 2 * m.area));
}
function lipidSet2() {
  const m = scene && scene.mem2;
  if (!m || !S.lipids) return null;
  const f = lipidF();
  const k = f.toFixed(3);
  if (!m.cache.has(k) && scene.ctx && !scene.json.illustration && !SWORK.failed) { // big cells: built in a worker, shown when ready
    if (m.pendingKey !== k) requestBaseLipids(scene, f, k);
    return m.cache.size ? m.cache.values().next().value : null;
  }
  if (!m.cache.has(k)) {
    for (const v of m.cache.values()) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); }
    m.cache.clear();
    const t0 = performance.now();
    m.cache.set(k, genLipids2(scene, f));
    STREAM.tLip = performance.now() - t0; console.log(`lipids: ${fmt(m.cache.get(k).count)} heads in ${STREAM.tLip.toFixed(0)} ms`);
  }
  return m.cache.get(k);
}
function leaflets() {
  const m = scene && scene.mem;
  if (!m || !S.lipids) return [];
  const f = S.lipidDensity === 'auto' ? QUALITY[S.quality].lipid : parseFloat(S.lipidDensity);
  const a = AREA_PER_LIPID / f, sp = Math.sqrt(a), headR = sp * 0.62;
  return [[m.R, -1.25], [m.R - m.T, 1.25]].map(([rad, tail]) => {
    const rings = m.halfL > 0 ? Math.max(1, Math.round(2 * m.halfL / sp)) : 0;
    const per = rings ? Math.max(3, Math.round(2 * Math.PI * rad / sp)) : 1;
    const cap = Math.max(8, Math.round(2 * Math.PI * rad * rad / a));
    return { rad, tail: tail * Math.min(1, headR / 0.9 + 0.5), headR, rings, per: rings ? per : 0, cap, count: rings * per + 2 * cap };
  });
}

// ------------------------------------------------------------------------------------------------
// Camera
// ------------------------------------------------------------------------------------------------
const cam = { target: [0, 0, 0], dist: 900, yaw: 0.45, pitch: 0.32, fov: 38 * Math.PI / 180, anim: null };
const F = {}; // per-frame camera data
function camEye(c = cam) {
  const cp = Math.cos(c.pitch);
  return [c.target[0] + c.dist * cp * Math.sin(c.yaw), c.target[1] + c.dist * Math.sin(c.pitch), c.target[2] + c.dist * cp * Math.cos(c.yaw)];
}
function flightPose(a) {
  let dist;
  const ease=x=>{const u=clamp(x,0,1);return u*u*u*(10-15*u+6*u*u);};
  const e=ease(a.t);
  let move=e;
  if (a.peak) {
    // Travel between sites during the wide part of the flight. Blend
    // the legs to keep velocity continuous, including on interruption.
    const rise=ease(a.t/.45), fall=ease((a.t-.55)/.45);
    dist=Math.exp(lerp(lerp(Math.log(a.from.dist),Math.log(a.peak),rise),Math.log(a.to.dist),fall));
    move=ease((a.t-.22)/.56);
  } else {
    dist=Math.exp(lerp(Math.log(a.from.dist),Math.log(a.to.dist),e));
    if (Math.abs(a.to.dist-a.from.dist)>1)
      move=(dist-a.from.dist)/(a.to.dist-a.from.dist);
  }
  // Aim at a surface landmark before descending through the last few
  // scales. Otherwise a cell-sized foreground can still obscure the site.
  if ((a.journey || scene?.authored) && !a.peak) {
    if (a.from.dist > a.to.dist*6) move=1-(1-move)**2;
    if (a.to.dist > a.from.dist*6) move=move**2;
  }
  const target = [0, 1, 2].map((i) => lerp(a.from.target[i], a.to.target[i], move));
  const yaw = lerp(a.from.yaw, a.to.yaw, move);
  const pitch = lerp(a.from.pitch, a.to.pitch, move);
  return {target,dist,yaw,pitch};
}
function updateCamera(dt) {
  if (cam.anim) {
    const a = cam.anim;
    a.t = Math.min(1, a.t + dt / a.dur);
    Object.assign(cam,flightPose(a));
    if (!CT.on) streamProgress(.05+.75*a.t);
    if (a.t >= 1) cam.anim = null;
    dirty = true;
  }
  if (S.rock && cam.anim) S.rockPhase=0;
  if (S.rock && !cam.anim && !CT.on && !ANIM.playing && !ptrs.size) {
    const prev = S.rockPhase;
    S.rockPhase = (prev + dt * .82) % (2*Math.PI);
    cam.yaw += .31*(Math.sin(S.rockPhase)-Math.sin(prev));
    dirty = true;
  }
  if (S.turntable && !cam.anim && !CT.on) { cam.yaw += dt * 0.22; dirty = true; }
  ctTick(dt);
  if (ANIM.playing) stepAnim(dt);
  if (DYN.on && DYN.ready) stepDynamics(dt);
  if (scene?.authored) {
    updateLocalRegion(scene);
    // Curved, already positioned envelopes use their own local tile builder.
    // Expose the same active neighborhood to rendering, picking and diagnostics.
    STREAM.c=scene.crowd || null;
    STREAM.R=STREAM.c ? scene.crowdRadius : 0;
    STREAM.R2=STREAM.R;
    STREAM.empty=!STREAM.c;
  }
  else if (scene?.ctx) updateStream(dt);
  const eye = camEye();
  const aspect = RT.w / RT.h;
  const big = scene && scene.ctx;
  const dC = len(sub(eye, big ? scene.ctx.center : scene ? scene.center : [0, 0, 0]));
  if (scene?.json.overview && scene.overview !== (cam.dist>=scene.json.overview.threshold)) {
    scene.overview = cam.dist>=scene.json.overview.threshold;
    applyCompartments();
    updateLegend();
  }
  const bR = big ? scene.ctx.R : scene?.overview ? scene.json.overview.radius : scene ? scene.bR : 400;
  // generous near plane keeps depth precision for the per-molecule depth offsets and cap planes
  const near = clamp(Math.max(dC - Math.max(scene?.environment==='synapse'?13800:bR*1.6,(scene?.vessel || 0)*3.5), cam.dist * 0.14)*.9, .5, 1e5);
  const far = dC + Math.max(bR * (scene?.environment && scene.environment !== 'none' ? 5 : 1.7), (scene?.vessel || 0)*4) + 10;
  F.eye = eye; F.near = near; F.far = far; F.aspect = aspect;
  F.view = lookAt(eye, cam.target, [0, 1, 0]);
  F.proj = perspective(cam.fov, aspect, near, far);
  F.shift = viewShift();
  F.shiftY = viewShiftY();
  F.proj[8] = F.shift;
  F.proj[9] = -F.shiftY;
  const v = F.view;
  F.right = [v[0], v[4], v[8]]; F.up = [v[1], v[5], v[9]]; F.fwd = [-v[2], -v[6], -v[10]];
}
// Horizontal lens shift (NDC units) that centers the view in the canvas area left of the open panel.
function viewShift() {
  if (ANIM.recording) return 0;
  const pn = $('panel');
  if (pn.classList.contains('collapsed') || document.body.classList.contains('noui') || window.innerWidth < 700) return 0;
  return (pn.offsetWidth + 12) / Math.max(1, canvas.clientWidth);
}
// On phones the panel is a bottom sheet: shift the image up so the subject sits above it.
function viewShiftY() {
  if (ANIM.recording) return 0;
  if (CT.on)
    return clamp(($('ctour').offsetHeight-28)/canvas.clientHeight,0,.38);
  const pn = $('panel');
  if (pn.classList.contains('collapsed') || document.body.classList.contains('noui') || window.innerWidth >= 700) return 0;
  return Math.min(0.75, pn.offsetHeight / Math.max(1, canvas.clientHeight));
}
function flyTo(to, dur = 1.2) {
  if (ANIM.playing) stopAnim();
  let yaw = to.yaw != null ? to.yaw : cam.yaw;
  while (yaw - cam.yaw > Math.PI) yaw -= 2 * Math.PI;
  while (yaw - cam.yaw < -Math.PI) yaw += 2 * Math.PI;
  const travel=len(sub(to.target||cam.target,cam.target));
  const far=Math.max(cam.dist,to.dist||cam.dist);
  if (travel>far*.25) invalidateLabels();
  const peak=!CT.on && travel>Math.max(82,far*.72) ? Math.max(far*1.16,travel*1.6) : 0;
  if (peak) dur=Math.max(dur,clamp(1.4+.17*Math.log(peak/Math.min(cam.dist,to.dist||cam.dist)),1.55,2.5));
  if (!CT.on) {
    navigating=true;
    streamProgress(.05);
  }
  cam.anim = { t: 0, dur, peak, from: { target: cam.target.slice(), dist: cam.dist, yaw: cam.yaw, pitch: cam.pitch },
    to: { target: to.target || cam.target, dist: to.dist || cam.dist, yaw, pitch: to.pitch != null ? to.pitch : cam.pitch } };
}
function clipNormal() { return S.clipAxis === 'x' ? [1, 0, 0] : S.clipAxis === 'y' ? [0, 1, 0] : [0, 0, 1]; }
function clipRange() {
  if (!S.clip) return [-1e9, 1e9];
  return S.slab ? [S.clipPos - S.slabTh / 2, S.clipPos + S.slabTh / 2] : [-1e9, S.clipPos];
}
function clipExtent() {
  if (!scene) return 300;
  if (scene.ctx && cam.dist > S_FAR) {
    const i = {x:0,y:1,z:2}[S.clipAxis];
    return Math.abs(scene.ctx.center[i])+scene.ctx.R*1.2;
  }
  const b = scene.json.bounds || [[-300, -300, -300], [300, 300, 300]];
  const i = { x: 0, y: 1, z: 2 }[S.clipAxis];
  return Math.max(Math.abs(b[0][i]), Math.abs(b[1][i]));
}

// ------------------------------------------------------------------------------------------------
// Level of detail: choose the near set under the sphere budget (CPU, only when the view changes)
// ------------------------------------------------------------------------------------------------
let dirty = true, lodD = 1e9, lodTarget = 1e9, lodStats = { inst: 0, spheres: 0 };
const NB = 1024, hist = new Float64Array(NB);
// A portrait camera backs away to fit a landscape feature. Use the shorter
// screen dimension for the handoff so it still resolves on a phone.
function localScale(dist=cam.dist) {
  return dist*Math.min(1,Math.max(.45,RT.w/RT.h));
}
// A cut keeps whole molecules, except where the point is to look inside one:
// the plane that opens the Cel7A tunnel along its bound chain.
function keepWhole() {
  const t=scene?.json.tunnel;
  return S.whole && !(t && S.clip && S.clipAxis==='z' && Math.abs(S.clipPos-t[2])<2 && len(sub(cam.target,t))<30);
}
function detailFocus() {
  // Resolve the clustered receptors in the en face cut. This stop spans
  // the release site and sits just outside the soluble streaming radius.
  if (scene?.json.environment==='neuron' && S.clip && S.clipAxis==='y' && S.focus && !scene.wide)
    return S.focus;
  if (scene?.authored && (!scene.crowd || localScale()>360)) return null;
  return S.focus || (scene?.crowd ? [...cam.target,0] : null);
}
// Fine inserts share the parent coordinate system. At survey scale, omit
// their draw calls and the corresponding far proxies. Keep bulk ribosomes,
// envelopes and cytosol for spatial context.
const FEATURE_LAYERS=new Set(['Messenger RNA','Nascent chain','Green fluorescent protein',
  'Wall microfibrils','Exposed cellulose','Lignin','Hemicellulose','Cellulose','Rubisco',
  'Cel5A catalytic domain','Cellulose-binding module · CBM1','Flexible linker','Released sugars',
  'Surface sugars','Lipid tails','Vesicle tethers','Vesicle connectors',
  'Active zone','Postsynaptic density','Cleft bridges','Glutamate']);
function updateFeatureLOD(s) {
  const wide=localScale()>(s.json.doorways?2400:720) || !!(cam.anim || ANIM.flight) && localScale()>360;
  const sap=localScale()<300 && s.json.environment==='plant';
  const readers=!!s.crowd && Math.hypot(Math.max(0,Math.abs(s.crowd[0]+316)-98),
    Math.max(0,Math.abs(s.crowd[1]-87)-27),s.crowd[2])<s.crowdRadius;
  if (s.wide===wide && s.hideSap===sap && s.hasPatch===!!s.crowd && s.readers===readers) return;
  s.readers=readers;
  s.porinType ??= s.types.findIndex(t=>t.structure?.id==='2OMF');
  s.hasPatch=!!s.crowd;
  s.wide=wide; s.hideSap=sap;
  s.skipped=s.types.map(t=>t.structure?.id==='2OMF' && !s.crowd ||
    t.motionGroup && !t.motionRange && !readers || wide && (t.fine || FEATURE_LAYERS.has(t.name) ||
    t.crowd && s.json.environment!=='ecoli') || sap && t.name==='Cell sap' ||
    !!s.crowd && /cytoplasm$/.test(t.name) && t.fine);
  applyCompartments(true);
}
function buildLOD(dt) {
  const s = scene, P = s.inst, info = s.info;
  if (s.authored) updateFeatureLOD(s);
  const close=s.authored ? localScale()<225 || (s.crowd && S.focus && localScale()<320) :
    cam.dist<(S.quality==='cinema'?220:150) || (S.focus && s.info[S.selType]?.compact && cam.dist<240);
  const flight=cam.anim || ANIM.flight;
  const approaching=s.authored && flight && flight.t>.5 && localScale(flight.to.dist)<225;
  if ((close && !flight || approaching) && !s.resTex && !s.autoRequested && s.json.lods?.some(l=>l.name==='residue')) {
    s.autoRequested=true;
    ensureResidueDetail(true).then(()=>{dirty=true;}).catch(e=>console.warn('Residue detail',e));
  }
  s.nearResidues=close && !!s.resTex && (!s.authored || !!s.crowd);
  const qBudget=QUALITY[S.quality].budget;
  // Spread the same geometry over four times the pixels and every proxy ball reads as chunky, so
  // scale with the frame actually rendered. RT is the render target, not the window: resize()
  // already caps it with maxPx, and detail for pixels that are never drawn is wasted.
  const pxScale=clamp(RT.full/1.8e6,0.7,2);
  const budget=(S.quality==='cinema' ? qBudget*clamp(F.aspect/1.65,1.22,2) :
    s.authored && s.crowd ? Math.max(440000,qBudget) : s.json.illustration ? Math.max(300000,qBudget*2.5) : qBudget)*pxScale;
  const [ex, ey, ez] = F.eye, fw = F.fwd, rt = F.right, up = F.up;
  const ty = Math.tan(cam.fov / 2) * (1 + Math.abs(F.shiftY || 0)), tx = Math.tan(cam.fov / 2) * F.aspect * (1 + Math.abs(F.shift));
  const kx = Math.sqrt(1 + tx * tx), ky = Math.sqrt(1 + ty * ty);
  const cn = clipNormal(), [clo, chi] = clipRange();
  const fo = detailFocus(), whole = keepWhole();
  // Static shells cover many microns. Collapsing one to a molecular
  // proxy would turn an entire neurite or membrane into a single ball.
  const mMax = s.authored ? 380 : len(sub(F.eye, s.center)) + s.bR + 1;
  const binW = mMax / NB;
  hist.fill(0);
  const m = s.mArr;
  const layered=s.nearResidues && s.crowd;
  if (!s.fineCount) s.fineCount=new Int32Array(s.nt);
  for (let t = 0; t < s.nt; t++) {
    const R = info[t].radius + 2, cnt = (s.nearResidues && s.resCount?.[t]) || info[t].count;
    const offset = s.types[t].clipOffset;
    const shift = offset ? dot(cn,offset) : 0;
    if (s.hiddenTypes?.[4*t] || (info[t].assemblyLayer && cam.dist>=1000) || s.skipped?.[t] || (s.json.overview && !!s.types[t].overview !== s.overview) || (s.json.illustration && (s.types[t].reference || false) !== (s.reference || false))) {
      m.fill(-1,s.typeStart[t],s.typeStart[t]+s.typeCount[t]);
      continue;
    }
    const end = s.typeStart[t] + s.typeCount[t];
    for (let i = s.typeStart[t]; i < end; i++) {
      const j = i * 8, x = P[j], y = P[j + 1], z = P[j + 2];
      if (t===s.porinType && (!s.crowd || Math.hypot(x-s.crowd[0],y-s.crowd[1],z-s.crowd[2])>=s.crowdRadius)) { m[i]=-1; continue; }
      const vx = x - ex, vy = y - ey, vz = z - ez;
      const zc = vx * fw[0] + vy * fw[1] + vz * fw[2];
      m[i] = -1;
      if (zc < -R) continue;
      const xs = vx * rt[0] + vy * rt[1] + vz * rt[2];
      if (Math.abs(xs) > zc * tx + R * kx) continue;
      const ys = vx * up[0] + vy * up[1] + vz * up[2];
      if (Math.abs(ys) > zc * ty + R * ky) continue;
      if (S.clip && s.types[t].attachment) {
        const base=dot(cn,s.types[t].attachment);
        if (base<clo || base>chi) continue;
      } else if (S.clip) {
        const sd = x * cn[0] + y * cn[1] + z * cn[2];
        if (whole && !info[t].extended) { if (sd+shift > chi+1e-5 || sd+shift < clo-1e-5) continue; }
        else if (sd - R > chi || sd + R < clo) continue;
      }
      if (info[t].fixedLayer) { m[i] = 0; continue; }
      let d = Math.max(zc, 0);   // view depth, matching lodWeight in the shader
      if (fo) d = Math.min(d, Math.max(0, Math.hypot(x - fo[0], y - fo[1], z - fo[2]) - fo[3]));
      m[i] = d;
      hist[Math.min(NB - 1, (d / binW) | 0)] += cnt;
    }
  }
  let D = mMax / 0.7 + 10, cum = 0;
  for (let b = 0; b < NB; b++) {
    if (cum + hist[b] > budget) { D = (b + (budget - cum) / hist[b]) * binW; break; }
    cum += hist[b];
  }
  // Wide cutaways need silhouettes, not full assemblies at the previous landmark.
  if (s.authored && (localScale()>360 || flight && !s.crowd)) D=Math.min(D,flight?26:135);
  lodTarget = Math.max(D, 1);
  // Keep a coarse molecular silhouette beyond the residue budget in
  // the local neighborhood. Never replace nearby folds with a single ball.
  const residueLimit=lodTarget;
  if (layered) lodTarget=Math.max(lodTarget,s.crowdRadius*1.39);
  if (s.authored) lodD = lodTarget; // prevent an initial full-detail draw of every ribosome
  // ease the cutoff so budget changes never pop
  const k = lodD > 1e8 ? 1 : 1 - Math.exp(-dt * 5);
  lodD = Math.exp(lerp(Math.log(Math.max(lodD > 1e8 ? lodTarget : lodD, 1)), Math.log(lodTarget), k));
  let n = 0, sph = 0;
  for (let t = 0; t < s.nt; t++) {
    s.listStart[t] = n;
    const end = s.typeStart[t] + s.typeCount[t];
    const cutoff=layered?residueLimit:lodD;
    for (let i=s.typeStart[t];i<end;i++) if (m[i]>=0 && m[i]<cutoff) s.list[n++]=i;
    const fine=s.fineCount[t]=s.nearResidues && s.resCount?.[t] ? n-s.listStart[t]:0;
    if (layered) for (let i=s.typeStart[t];i<end;i++) if (m[i]>=cutoff && m[i]<lodD) s.list[n++]=i;
    s.listCount[t]=n-s.listStart[t];
    sph+=(s.listCount[t]-fine)*info[t].count + (fine?fine*s.resCount[t]:0);
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, s.listBuf);
  gl.bufferSubData(gl.ARRAY_BUFFER, 0, s.list, 0, Math.max(1, n));
  lodStats = { inst: n, spheres: sph };
}

// ------------------------------------------------------------------------------------------------
// Rendering
// ------------------------------------------------------------------------------------------------
let time = 0, jitterAmp = 0, pickReq = null;
function bindTex(p, name, unit, tex) {
  gl.activeTexture(gl.TEXTURE0 + unit);
  gl.bindTexture(gl.TEXTURE_2D, tex);
  if (p.loc[name]) gl.uniform1i(p.loc[name], unit);
}
const DEBUG_VIEW = { ao: 1, normal: 2, depth: 3 }[new URLSearchParams(location.search).get('debug')] || 0;
const COLOR_MODE_INDEX = { type: 0, compartment: 1, confidence: 2, category: 3 };
function setSphereUniforms(p) {
  const L = p.loc;
  gl.useProgram(p.p);
  gl.uniformMatrix4fv(L.uView, false, F.view);
  gl.uniformMatrix4fv(L.uProj, false, F.proj);
  gl.uniform3fv(L.uCamPos, F.eye);
  gl.uniform4fv(L.uFocus, detailFocus() || [0, 0, 0, -1]);
  // A stream centered on the previous landmark must not clip the new one
  // during a camera flight or while the new worker results are pending.
  const currentStream = !scene.authored && STREAM.c && !STREAM.empty && scene?.ctx &&
    (FB.box || len(sub(cam.target,STREAM.c)) < STREAM.R);
  if (L.uSCull) gl.uniform4fv(L.uSCull, currentStream ? [STREAM.c[0], STREAM.c[1], STREAM.c[2], STREAM.R] : [0, 0, 0, 0]);
  if (L.uSAxis) {
    const sh = STREAM.shape;
    // Column-major for WebGL: column j holds the contribution of world axis j, so m[j*3+i] is
    // axis i of the shaped offset. Identity when the region is still a sphere.
    const m = new Float32Array(9);
    if (sh) { const A = [sh.rt, sh.up, sh.fw];
      for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) m[j * 3 + i] = A[i][j] / sh.k[i]; }
    else { m[0] = m[4] = m[8] = 1; }
    gl.uniformMatrix3fv(L.uSAxis, false, m);
  }
  gl.uniform1f(L.uLodD, lodD);
  if (L.uLocalWeight) {
    let t=scene.crowd ? clamp((localLimit()-localScale())/80,0,1) : 1;
    // On a face-on approach the destination can be much smaller than
    // the current viewport. Keep the shell until detail covers the frame.
    if (scene.crowd && scene.shaft && !S.clip && scene.authored) {
      const halfDiagonal=cam.dist*Math.tan(cam.fov/2)*Math.hypot(1,RT.w/RT.h);
      // Ultrawide and portrait screens must still resolve the center
      // even when the diagonal exceeds the device's tile budget.
      const coverage=(1.24-halfDiagonal/scene.crowdRadius)/.43;
      t=Math.min(t,clamp(Math.max(coverage,(175-localScale())/55),0,1));
    }
    gl.uniform1f(L.uLocalWeight,t*t*(3-2*t));
  }
  if (L.uPorin) gl.uniform1i(L.uPorin,scene.porinType ?? -1);
  if (L.uCrowd) gl.uniform4fv(L.uCrowd,scene.crowd && (scene.shaft || scene.n>scene.base?.n) ? [...scene.crowd,scene.crowdRadius] : [0,0,0,0]);
  if (L.uPlasmid) gl.uniform1i(L.uPlasmid,scene.loopView && !cam.anim ? 1 : 0);
  gl.uniform1f(L.uTime, time);
  gl.uniform1f(L.uJitter, jitterAmp);
  if (L.uAssembly) gl.uniform4fv(L.uAssembly,scene.json.assembly_center ? [...scene.json.assembly_center,450] : [0,0,0,0]);
  gl.uniform1i(L.uHighlight, PW.tex ? 1 << 30 : S.highlight); // a pathway set ghosts lipids and others too
  gl.uniform1i(L.uColorMode, S.style==='staining' ? 2 : COLOR_MODE_INDEX[S.colorMode]);
  if (L.uStain) gl.uniform1i(L.uStain,S.style==='staining' ? S.stains : -1);
  gl.uniform1f(L.uNear, F.near);
  gl.uniform4fv(L.uCut, S.cut || [0, 0, 0, 0]);
  gl.uniform1i(L.uFocusIdx, S.cut && S.selIdx != null ? S.selIdx : -1);
  const n = clipNormal(), [lo, hi] = clipRange();
  gl.uniform1i(L.uClipOn, S.clip ? 1 : 0);
  if (L.uWhole) gl.uniform1i(L.uWhole, keepWhole() ? 1 : 0);
  if (L.uGlycans) gl.uniform1i(L.uGlycans, S.glycans ? 1 : 0);
  if (L.uWallSection) {
    const approach = scene.json.environment==='plant' && scene.ctx && !S.clip
      ? clamp((F.fwd[1]-.4)*3,0,1) * clamp((cam.target[1]+380)/300,0,1) : 0;
    gl.uniform1f(L.uWallSection,approach*approach*(3-2*approach));
  }
  if (L.uAnatomy) gl.uniform1i(L.uAnatomy,scene.authored ? 1 : 0);
  if (L.uMolScale) gl.uniform1f(L.uMolScale, molScale());
  const fbOn = !!(FB.box && scene.typeRTex && FB.ready);
  if (L.uFBOn) {
    gl.uniform1i(L.uFBOn, fbOn ? 1 : 0);
    if (fbOn) {
      const b = FB.box;
      gl.uniform3fv(L.uFBc, b.c);
      gl.uniform3fv(L.uFBx, b.ax[0].map((v) => v / b.h[0]));
      gl.uniform3fv(L.uFBy, b.ax[1].map((v) => v / b.h[1]));
      gl.uniform3fv(L.uFBz, b.ax[2].map((v) => v / b.h[2]));
    }
  }
  if (L.uTypeR) bindTex(p, 'uTypeR', 5, scene.typeRTex || dummyTex);
  gl.uniform3fv(L.uClipN, n);
  gl.uniform2f(L.uClipR, lo, hi);
  // view-space plane: n_v = R n, offset shifts by dot(n_v, t)
  const v = F.view;
  const nv = [v[0] * n[0] + v[4] * n[1] + v[8] * n[2], v[1] * n[0] + v[5] * n[1] + v[9] * n[2], v[2] * n[0] + v[6] * n[1] + v[10] * n[2]];
  const c = nv[0] * v[12] + nv[1] * v[13] + nv[2] * v[14];
  gl.uniform3fv(L.uClipNV, nv);
  gl.uniform2f(L.uClipRV, lo + c, hi + c);
  bindTex(p, 'uInst', 0, scene.instTex);
  bindTex(p, 'uShape', 1, scene.shapeTex);
  bindTex(p, 'uType', 2, scene.typeTex);
  if (L.uHLSet) { bindTex(p, 'uHLSet', 6, PW.tex || dummyTex); gl.uniform1i(L.uHLSetOn, PW.tex ? 1 : 0); }
  if (L.uHide) { bindTex(p, 'uHide', 7, COMP.tex || dummyTex); gl.uniform1i(L.uHideOn, COMP.tex ? 1 : 0); }
}

function drawGBuffer() {
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.gfb);
  gl.viewport(0, 0, RT.w, RT.h);
  gl.clearBufferfv(gl.COLOR, 0, [0, 0, 0, 0]);
  gl.clearBufferfv(gl.COLOR, 1, [0.5, 0.5, 1, 0]);
  gl.clearBufferuiv(gl.COLOR, 2, [0, 0, 0, 0]);
  gl.clearBufferfv(gl.DEPTH, 0, [1]);
  gl.enable(gl.DEPTH_TEST);
  gl.depthFunc(gl.LESS);
  gl.disable(gl.BLEND);
  let drawn = 0;
  const molOn = molScale() > 0.01;
  // far proxies (all instances; vertex shader drops fully detailed ones)
  setSphereUniforms(prog.proxy);
  if (molOn) {
  gl.bindVertexArray(emptyVao);
  gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, scene.n);
  drawn += scene.n - lodStats.inst;
  }
  // Authored walls, connected processes and organelle membranes are also
  // the cell-scale surfaces. Draw these once at every scale, in world space.
  if (molOn || scene.authored) {
  // near detail, one instanced draw per type, offset into the near list
  setSphereUniforms(prog.detail);
  gl.bindVertexArray(scene.vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, scene.listBuf);
  for (let t = 0; t < scene.nt; t++) {
    const c = scene.listCount[t];
    if (!c || (!molOn && !scene.info[t].fixedLayer)) continue;
    const fine=scene.fineCount[t];
    for (const residue of [true,false]) {
      const count=residue?fine:c-fine;
      if (!count) continue;
      const offset=scene.listStart[t]+(residue?0:fine);
      gl.vertexAttribIPointer(0,1,gl.UNSIGNED_INT,0,offset*4);
      if (scene.nearResidues) {
        gl.uniform1i(prog.detail.loc.uResidues,residue?1:0);
        bindTex(prog.detail,'uShape',1,residue?scene.resTex:scene.shapeTex);
      }
      gl.drawArraysInstanced(gl.TRIANGLES,0,6*(residue?scene.resCount[t]:scene.info[t].count),count);
    }
  }
  if (scene.nearResidues) gl.uniform1i(prog.detail.loc.uResidues,0);
  drawn += lodStats.spheres;
  }
  // Opaque whole cells only need their outside surface. Keep the detailed layers for cuts.
  const exterior = scene.ctx && !scene.authored && S.style !== 'staining' && !S.clip &&
    !molOn && !S.cut && !FB.box && !COMP.ctxMask && S.highlight < 0 && !PW.tex;
  const fringe = scene.json.illustration === 'lung' && S.clip && !molOn &&
    !(COMP.ctxMask & (1<<1)) && !S.cut;
  if (S.style !== 'staining' && (scene.environment !== 'none' || exterior || fringe)) {
    const p = prog.surroundings;
    gl.useProgram(p.p);
    gl.uniformMatrix4fv(p.loc.uView, false, F.view);
    gl.uniformMatrix4fv(p.loc.uProj, false, F.proj);
    gl.uniform3fv(p.loc.uClipN,clipNormal());
    gl.uniform2fv(p.loc.uClipR,clipRange());
    for (const key of ['surface', 'neighbors']) {
      if (key==='neighbors' && scene.environment==='synapse' && !exterior) continue;
      if (key === 'surface' ? !exterior && !fringe : scene.environment === 'none') continue;
      if (!scene[key]) scene[key] = makeSurroundings(scene, key === 'surface');
      gl.uniform4f(p.loc.uOrigin,...(scene.ctx?.center || scene.center),
        (key === 'neighbors' && scene.vessel) || scene.ctx?.R || scene.bR);
      gl.uniform1i(p.loc.uSpecimen, key === 'surface' ? 1 : 0);
      // Neighbors with their own drawn detail need little surface texture.
      gl.uniform1f(p.loc.uGrain, {airway:.022,epithelium:.034,node:.05,colony:.05,dermis:.07}[scene.environment] ?? .115);
      gl.bindVertexArray(scene[key].vao);
      const cut=scene[key].cutCount, open=S.clip && S.clipAxis==='z' && Math.abs(S.clipPos)<2500;
      const first = key === 'surface' && fringe ? scene[key].ciliaFirst : cut && !open ? cut : 0;
      gl.drawElements(gl.TRIANGLES, (cut && open ? scene[key].sharedEnd || cut : scene[key].count)-first, gl.UNSIGNED_INT, first*4);
    }
  }
  // Authored shells already carry the far background behind molecular
  // close-ups. Fade the extra volume pass out before dropping its draw call.
  const paintT=scene.authored ? clamp((cam.dist-240)/240,0,1) : 1;
  if (paintT>0 && scene.ctx && (!exterior || scene.ctx.matrix.count) && scene.ctx.count) {
    const pm = prog.meso, L = pm.loc, cx = scene.ctx;
    setSphereUniforms(pm);
    gl.uniform1f(L.uPaint,paintT*paintT*(3-2*paintT));
    gl.uniform3fv(L.uBoxLo, cx.boxLo); gl.uniform3fv(L.uBoxHi, cx.boxHi); gl.uniform3fv(L.uRegC, atAssembly() ? scene.json.assembly_center : cx.regC);
    gl.uniform1f(L.uHole, ctxHole());
    gl.uniform3fv(L.uStreamC, STREAM.c || [0, 0, 0]); gl.uniform1f(L.uStreamR, STREAM.c && !STREAM.empty ? STREAM.R : 0);
    gl.uniform1f(L.uStreamR2, STREAM.c ? STREAM.R2 : 0);
    gl.uniform1f(L.uNucTpl, scene.tpl && scene.tpl.nuc ? 1 : 0);
    gl.uniform1f(L.uGranTpl, scene.tpl && scene.tpl.gran ? 1 : 0);
    gl.uniform1f(L.uGolgiTpl, scene.tpl && scene.tpl.memLib && scene.tpl.memLib.golgi ? 1 : 0);
    if (L.uHLSetOn) gl.uniform1i(L.uHLSetOn, PW.tex ? 1 : 0);
    gl.uniform1i(L.uCtxHide, COMP.ctxMask);
    const gg = cx.geo; gl.uniform3fv(L.uCellC, gg.cc); gl.uniform3fv(L.uCellR, gg.R); gl.uniform3fv(L.uNucC, gg.N.center); gl.uniform3fv(L.uNucR, gg.N.radii);
    gl.bindVertexArray(cx.vao);
    let first = exterior ? cx.matrix.start : 0, end = cx.count;
    if (S.clip && S.clipAxis === 'z') {
      const [lo,hi] = clipRange();
      first = cx.count; end = 0;
      for (const b of cx.bands) {
        if (b.hi < lo-.01 || b.lo > hi+.01) continue;
        first = Math.min(first,b.start);
        end = b.start+b.count;
      }
    }
    if (end > first) {
      if (cx.first !== first) {
        gl.bindBuffer(gl.ARRAY_BUFFER,cx.vbo);
        for (let i=0; i<2; i++) gl.vertexAttribPointer(i,4,gl.FLOAT,false,32,first*32+16*i);
        cx.first = first;
      }
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, end-first);
      drawn += end-first;
    }
    if (scene.environment==='synapse' && !exterior) {
      const target=scene.targetInterior ||= targetInterior(scene);
      gl.uniform3fv(L.uCellC,target.center); gl.uniform3fv(L.uCellR,target.radii);
      gl.uniform3fv(L.uNucC,target.nuc); gl.uniform3fv(L.uNucR,target.nucRadii);
      gl.uniform1f(L.uStreamR,0);
      gl.uniform1f(L.uHole,cam.dist<1200?Math.min(620,cam.dist*.83+120):200);
      gl.bindVertexArray(target.vao);
      gl.drawArraysInstanced(gl.TRIANGLES,0,6,target.count);
      drawn+=target.count;
      gl.uniform3fv(L.uCellC,gg.cc); gl.uniform3fv(L.uCellR,gg.R);
      gl.uniform3fv(L.uNucC,gg.N.center); gl.uniform3fv(L.uNucR,gg.N.radii);
    }
    if (STREAM.c && scene.fine && scene.fine.count) {
      gl.bindVertexArray(scene.fine.vao);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, scene.fine.count);
      drawn += scene.fine.count;
    }
  }
  // focus box at residue detail
  if (FB.box && FB.ready && scene.resTex) {
    const pf = prog.focus;
    setSphereUniforms(pf);
    bindTex(pf, 'uShapeR', 4, scene.resTex);
    gl.bindVertexArray(FB.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, FB.buf);
    for (let t = 0; t < scene.nt; t++) {
      const c = FB.count[t];
      if (!c) continue;
      gl.vertexAttribIPointer(0, 1, gl.UNSIGNED_INT, 0, FB.start[t] * 4);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * scene.resCount[t], c);
    }
    drawn += FB.spheres;
  }
  // lipids
  const showLipids = S.style !== 'staining' || (S.stains & 2);
  const lf = showLipids ? leaflets() : [];
  // The inner leaflet is occluded in an intact, distant capsule.
  if (lf.length && !S.clip && !S.cut && cam.dist > scene.bR * 1.5) lf.pop();
  let lip = 0;
  // Away from the original box, skip its entire GPU draw. A complete
  // streamed bilayer must also work before any base lipids have loaded.
  const allowLipids=molOn && S.lipids && showLipids && scene.reference!=='fusion';
  const remote=scene.ctx && !scene.authored && STREAM.c && !STREAM.empty && !DYN.on && !FB.box &&
    len(sub(cam.target,STREAM.c))<STREAM.R && scene.ctx.boxLo.some((lo,i)=>
      STREAM.c[i]+STREAM.R<lo || STREAM.c[i]-STREAM.R>scene.ctx.boxHi[i]);
  const base=allowLipids && !remote ? scene.shaft || lipidSet2() : null;
  const l2=base || (allowLipids && STREAM.c && scene.mem2?.stream?.[0]);
  if (l2 && l2.count) {
    const p = prog.lipid2, L = p.loc;
    setSphereUniforms(p);
    gl.bindVertexArray(l2.vao);
    gl.uniform3fv(L.uLipPal, l2.pal); gl.uniform3fv(L.uTailCol, LIPID_TAIL);
    gl.uniform1f(L.uHeadR, l2.headR); gl.uniform1f(L.uTailOff, 1.25 * Math.min(1, l2.headR / 0.9 + 0.5));
    const close = scene.json.receptor || (scene.environment==='synapse' && cam.dist<260) || scene.json.receptorSites?.some(site=>cam.dist<75 && len(sub(cam.target,site.anchor))<20);
    const per = scene.shaft || close || (FB.box && scene.json.illustration) ? 4 : S.clip ? 2 : 1;
    if (per===4) gl.uniform1f(L.uTailOff,.61);
    const dy = DYN.on && DYN.ready;
    gl.uniform1i(L.uPOn, dy ? 1 : 0);
    gl.uniform1f(L.uRaftLift, 0.3);
    gl.uniform1i(L.uEnvelope, scene.json.illustration === 'lung' ? 1 : 0);
    if (dy) { gl.uniform3fv(L.uPC, DYN.c); gl.uniform3fv(L.uPB1, DYN.b1); gl.uniform3fv(L.uPB2, DYN.b2); gl.uniform3fv(L.uPN, DYN.n); gl.uniform1f(L.uPH, DYN.H); }
    if (base) {
      const count=visibleLipidCount(l2);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * per, count);
      lip += count * per;
    }
    if (scene.mem2?.stream?.length && STREAM.c) {
      gl.uniform1i(L.uEnvelope,0);
      if (L.uSCull) gl.uniform4fv(L.uSCull, [0, 0, 0, 0]); // streamed lipids are faded at their edge already
      for (const ls of scene.mem2.stream) {
        if (!ls.count) continue;
        gl.bindVertexArray(ls.vao);
        gl.uniform3fv(L.uLipPal, ls.pal);
        gl.uniform1f(L.uHeadR, ls.headR); gl.uniform1f(L.uTailOff, 1.25 * Math.min(1, ls.headR / 0.9 + 0.5));
        gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * per, ls.count);
        lip += ls.count * per;
      }
      gl.bindVertexArray(l2.vao); gl.uniform3fv(L.uLipPal, l2.pal); gl.uniform1f(L.uHeadR, l2.headR);
    }
    if (dy) {
      gl.uniform1i(L.uPOn, 0);
      gl.uniform1f(L.uHeadR, DYN.headR);
      gl.uniform3fv(L.uLipPal, DYN.pal);
      gl.bindVertexArray(DYN.vao);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * per, DYN.nl);
      lip += DYN.nl * per;
    }
  }
  if (lf.length) {
    const p = prog.lipid, L = p.loc, m = scene.mem;
    setSphereUniforms(p);
    gl.bindVertexArray(emptyVao);
    gl.uniform3fv(L.uAxis, m.axis); gl.uniform3fv(L.uB1, m.b1); gl.uniform3fv(L.uB2, m.b2);
    gl.uniform3fv(L.uCenter, m.center);
    gl.uniform1f(L.uHalfL, m.halfL); gl.uniform1f(L.uMidR, m.midR);
    gl.uniform3fv(L.uHeadCol, LIPID_HEAD); gl.uniform3fv(L.uTailCol, LIPID_TAIL);
    bindTex(p, 'uOcc', 3, m.occTex);
    const spheresPer = S.clip ? 2 : 1; // tails only show in a cut
    for (const l of lf) {
      gl.uniform1f(L.uRad, l.rad); gl.uniform1f(L.uHeadR, l.headR); gl.uniform1f(L.uTailOff, l.tail);
      gl.uniform3i(L.uLipN, l.rings, l.per, l.cap);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * spheresPer, l.count);
      lip += l.count * spheresPer;
    }
  }
  if (guest && S.style !== 'staining') {
    const p = prog.guest;
    setSphereUniforms(p);
    gl.uniform3fv(p.loc.uOrigin,guest.center);
    gl.uniform3fv(p.loc.uAngles,guestAngles.map(id=>+$(id).value*Math.PI/180));
    gl.uniform3fv(p.loc.uGuestColor,$('guestColor').value.slice(1).match(/../g).map(v=>parseInt(v,16)/255));
    gl.bindVertexArray(guest.vao);
    gl.drawArraysInstanced(gl.TRIANGLES,0,6,guest.count);
  }
  gl.bindVertexArray(null);
  if (pickReq) {
    const px = new Uint32Array(4);
    gl.readBuffer(gl.COLOR_ATTACHMENT2);
    const x = clamp(Math.round(pickReq.x * dpr), 0, RT.w - 1), y = clamp(RT.h - 1 - Math.round(pickReq.y * dpr), 0, RT.h - 1);
    gl.readPixels(x, y, 1, 1, gl.RGBA_INTEGER, gl.UNSIGNED_INT, px);
    if (pickReq.fly) {
      const id = px[0];
      const p = scene.authored && id===LIPID_ID ? lipidHit(pickReq.x,pickReq.y)
        : scene.authored && id && id<=scene.n ? anatomyHit(id,pickReq.x,pickReq.y)
        : id && id !== LIPID_ID && id < MESO_BASE && id - 1 < scene.n ? instPos(id - 1) : rayCellHit(pickReq.x, pickReq.y) || (id === LIPID_ID ? null : null);
      if (p) flyToPoint(p,scene.types[scene.typeOf[id-1]]?.attachment);
    } else onPick(px[0]);
    pickReq = null;
  }
  if (infectionOverlay() && !document.body.classList.contains('noui')) {
    if (cam.anim || ptrs.size) LB.want = [];
    else if (LB.timer > .12 || dirty || !LB.want?.length) {
      readLabelIds();
      LB.want = chooseLabels();
      LB.timer = 0;
    }
  } else if (scene.authored && !cam.anim && !CT.on && !ptrs.size && !document.body.classList.contains('noui') &&
      (LB.due || scene.legendView!==lastView.key)) {
    scene.legendView=lastView.key;
    readLabelIds();
    LB.want=chooseLabels();
  } else if (LB.due && !cam.anim && !ptrs.size) { readLabelIds(); LB.want=chooseLabels(); }
  return { drawn, lip };
}

function setPostUniforms(p) {
  const L = p.loc;
  gl.useProgram(p.p);
  gl.uniform2f(L.uRes, RT.w, RT.h);
  gl.uniform2f(L.uNF, F.near, F.far);
  gl.uniform2f(L.uPXY, F.proj[0], F.proj[5]);
  if (L.uShift) gl.uniform2f(L.uShift, F.shift, F.shiftY);
  bindTex(p, 'uDepth', 0, RT.depth);
}
function drawPost() {
  gl.disable(gl.DEPTH_TEST);
  gl.bindVertexArray(emptyVao);
  const q = QUALITY[S.quality];
  // SSAO
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.aofb1);
  setPostUniforms(prog.ssao);
  bindTex(prog.ssao, 'uNormal', 1, RT.normal);
  gl.uniform3f(prog.ssao.loc.uRadii, 1.6, 5.0, 14.0);
  gl.uniform1i(prog.ssao.loc.uSamples, q.ao);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  // bilateral blur H then V
  setPostUniforms(prog.blur);
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.aofb2);
  bindTex(prog.blur, 'uAO', 1, RT.ao1);
  gl.uniform2f(prog.blur.loc.uDir, 1, 0);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.aofb1);
  bindTex(prog.blur, 'uAO', 1, RT.ao2);
  gl.uniform2f(prog.blur.loc.uDir, 0, 1);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  // composite
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  const p = prog.comp, L = p.loc;
  setPostUniforms(p);
  bindTex(p, 'uColor', 1, RT.color);
  bindTex(p, 'uNormal', 2, RT.normal);
  bindTex(p, 'uAO', 3, RT.ao1);
  gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, RT.id); gl.uniform1i(L.uId, 4);
  const dT = len(sub(F.eye, cam.target));
  // fog spans whatever is in view: the region up close, the whole cell when zoomed out
  const fc = scene.authored || scene.overview ? cam.target : scene.ctx && cam.dist > scene.ctx.regR * 3 ? scene.ctx.center : scene.center;
  const fR = scene.authored ? Math.min(scene.bR,cam.dist*.48) : scene.overview ? scene.json.overview.radius : scene.ctx && cam.dist > scene.ctx.regR * 3 ? scene.ctx.R : scene.bR;
  const dC = len(sub(F.eye, fc));
  const fogStart = Math.max(F.near, Math.min(dT, dC) - fR * 0.15);
  gl.uniform2f(L.uFog, fogStart, Math.max(dC, dT) + fR * 0.9);
  gl.uniform1f(L.uOutlinePx, Math.max(1, dpr * 0.9));
  gl.uniform1f(L.uDpr, dpr);
  gl.uniform1ui(L.uPicked, S.picked >>> 0);
  gl.uniform3f(L.uFogCol, 0.06, 0.09, 0.17);
  gl.uniform1i(L.uDebug, DEBUG_VIEW);
  gl.uniform1i(L.uStyle, STYLES.indexOf(S.style));
  gl.uniform4f(L.uStudio, $('keyAngle').value*Math.PI/180, 2**Number($('studioEV').value), $('scatter').value/100, $('bounce').value/100);
  gl.uniform1f(L.uExposure, +$('exposure').value/100);
  gl.uniform1i(L.uHLOn, S.highlight >= 0 || PW.tex ? 1 : 0);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  gl.bindVertexArray(null);
}

// ------------------------------------------------------------------------------------------------
// Main loop and HUD
// ------------------------------------------------------------------------------------------------
let lodMs = 0;
let last = performance.now(), fps = 60, frameCount = 0, hudTimer = 0;
const lastView = { key: '' };
function updateScaleBar() {
  const bar = $('scaleBar');
  const nmPerPx = 2*cam.dist*Math.tan(cam.fov/2)/Math.max(1,canvas.clientHeight);
  const unit = 10**Math.floor(Math.log10(nmPerPx*100));
  const nm = ([5,2,1].find(v=>v*unit<=nmPerPx*100) || 1)*unit;
  const label = nm>=1000 ? +(nm/1000).toPrecision(3)+' µm' : +nm.toPrecision(3)+' nm';
  if (bar.textContent!==label) bar.textContent=label;
  bar.style.width = (nm/nmPerPx).toFixed(1)+'px';
  bar.hidden = false;
}
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  if (!scene) return;
  try {
    resize();
    updateCamera(dt);
    jitterAmp = lerp(jitterAmp, S.motion ? 1 : 0, Math.min(1, dt * 3));
    if (jitterAmp < 0.002 && !S.motion) jitterAmp = 0;
    if (jitterAmp > 0) time += dt;
    const key = F.eye.join() + cam.target.join() + RT.w + 'x' + RT.h + S.quality + S.clip + S.slab + S.whole + S.clipAxis + S.clipPos + S.slabTh + (S.focus || '') + F.shift + ',' + F.shiftY;
    const rebuild = key !== lastView.key || dirty || Math.abs(lodD / lodTarget - 1) > 0.002;
    // Keep updating camera and streaming timers without resubmitting a static molecular scene.
    const appearance = [S.colorMode,S.lipids,S.lipidDensity,S.glycans,S.style,S.highlight,S.picked,
      S.cut,S.labelMode,FB.ready,FB.drawing,cam.fov,scene.environment].join('|');
    if (!rebuild && !EASE.on && !pickReq && !DYN.on && !jitterAmp && !ANIM.playing && !CT.on &&
        lastView.appearance === appearance && now - lastView.drawn < 500) {
      updateLabels(dt);
      return;
    }
    const drawInterval = (now - (lastView.drawn ?? now - 16)) / 1000;
    lastView.appearance = appearance;
    lastView.drawn = now;
    easeResolution(now, drawInterval);
    if (rebuild) {
      updateScaleBar();
      const t0 = performance.now();
      buildLOD(dt);
      lodMs = lerp(lodMs, performance.now() - t0, 0.2);
      lastView.key = key; dirty = false;
    }
    const st = drawGBuffer();
    drawPost();
    if (navigating && !cam.anim && !scene.resLoading && !STREAM.busy) {
      navigating=false;
      streamProgress(null);
    }
    drawFocusOverlay();
    updateLabels(dt);
    frameCount++;
    if (frameCount === 600 && safeStart) { try { localStorage.removeItem(SAFE_KEY); } catch (e) { /* ignore */ } }
    fps = lerp(fps, 1 / Math.max(drawInterval, 1e-3), 0.12);
    hudTimer += drawInterval;
    if (hudTimer > 0.25) {
      hudTimer = 0;
      $('stats').textContent = innerWidth<=700 ? `${fps.toFixed(0)} fps · ${RT.w}×${RT.h}` :
        `${fps.toFixed(0)} fps  ${RT.w}x${RT.h}  lod ${lodMs.toFixed(1)} ms\n` +
        `${fmt(scene.n)} molecules, ${scene.nt} types\n` +
        `detail ${fmt(molScale() > .01 ? lodStats.inst : 0)} mol, ${fmt(molScale() > .01 ? lodStats.spheres : 0)} spheres\n` +
        `proxies ${fmt(molScale() > .01 ? scene.n - lodStats.inst : 0)}` + (st.lip ? `, lipids ${fmt(st.lip)}` : '') +
        (FB.box ? `\nfocus box ${fmt(FB.inst)} mol, ${fmt(FB.spheres)} residue spheres` : '');
      document.title = PAGE_TITLE;
      canvas.dataset.frames = frameCount;
    }
  } catch (e) {
    logError(e.stack || String(e));
    scene = null;
  }
}

// ------------------------------------------------------------------------------------------------
// Loading: fetch with byte progress, or dropped / picked files
// ------------------------------------------------------------------------------------------------
function setProgress(msg, done, total) {
  $('loading').classList.remove('done');
  $('loadMsg').textContent = msg;
  $('loadBar').style.width = total ? (100 * done / total).toFixed(1) + '%' : '0%';
  $('loadBytes').textContent = total > 1 ? `${fmtBytes(done)} of ${fmtBytes(total)}` : done > 1 ? fmtBytes(done) : '';
}
async function fetchWithProgress(url, onBytes) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Could not load ${url} (HTTP ${res.status})`);
  const total = +res.headers.get('content-length') || 0;
  if (!res.body || !res.body.getReader) {
    const b = await res.arrayBuffer(); onBytes(b.byteLength, b.byteLength);
    return /\.b64\.txt$/.test(url) ? b64ToBuffer(new Uint8Array(b)) : b;
  }
  const reader = res.body.getReader();
  const chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value); got += value.length;
    onBytes(got, total);
  }
  const out = new Uint8Array(got);
  let o = 0;
  for (const c of chunks) { out.set(c, o); o += c.length; }
  return /\.b64\.txt$/.test(url) ? b64ToBuffer(out) : out.buffer;
}
// Hosts that refuse .bin files get base64 text copies (name.b64.txt); decode them here.
function b64ToBuffer(bytes) {
  const s = atob(new TextDecoder().decode(bytes).replace(/\s+/g, ''));
  const b = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
  return b.buffer;
}
let sceneBase = null; // URL folder of the loaded scene (null for dropped files): detail levels load from it later
// Insert the resolved assemblies at two existing TCR sites before building
// instance IDs, membrane exclusions, picking textures and the compartment list.
// Smoothly widen the gap from the TCR cluster to the adhesion domains.
// This function is also serialized into the lipid worker.
function targetHeight(x,z) {
  const u=Math.max(0,Math.min(1,(Math.hypot(x,z)-63)/36));
  return 19+19*u*u*(3-2*u);
}
function targetPatch(json,points,anchor) {
  const pm=json.membranes.find(m=>m.id==='pm');
  if (!pm) return [];
  json.membranes=[...json.membranes,{...pm,id:'target',name:'Target cell membrane',
    center:[0,anchor[1],0],targetAnchor:anchor,ignoreBox:true,outer_sign:-1,
    lipid_colors:[[.54,.72,.95],[.56,.85,.89]]}];
  const rows=[], copies=new Map();
  // Rotate the packed cortex 180 degrees about X. The donor is a visual
  // proxy for the target. Keep its proteins separate for picking and counts.
  for (let i=0;i<points.length;i+=8) {
    const t=json.types[points[i+7]], x=points[i], z=-points[i+2];
    const dx=x-anchor[0], dz=z-anchor[2], d=anchor[1]-points[i+1];
    const height=targetHeight(dx,dz);
    if (t.compartment==='plasma_membrane') {
      if (t.radius>7 || Math.hypot(dx,dz)<66 || Math.hypot(Math.abs(dx)-108,dz+3)<10) continue;
    } else if (!['cytosol','cortex','pm_inner'].includes(t.compartment) ||
               d<4 || d>112 || t.radius>14 || (Math.abs(dx)<32 && Math.abs(dz)<7 && d<30)) continue;
    if (!copies.has(t.id)) {
      const other={...t,id:json.types.length,compartment:'Target cell',pairedOnly:true,placed:0,
        name:t.name+' · target proxy',membrane:t.membrane?'target':null,copies:null,
        color:mix3(t.color,[.27,.59,.91],.62),
        provenance:{Placement:'CD8 protein pack used as a visual proxy for the opposing cell.'}};
      copies.set(t.id,other);
      json.types.push(other);
    }
    const type=copies.get(t.id);
    type.placed++;
    // Leave room for the target's proteasome and substrate. Move nearby
    // proxy centers off its long axis without changing the donor pack.
    let y=anchor[1]+height+d;
    if (d>4 && Math.abs(dx+2)<44 && Math.abs(dz+2)<26) {
      const axis=clamp(dx+2,-15,17), dy=y-anchor[1]-36+.13*axis;
      const span=Math.hypot(dx+2-axis,dy,dz+2);
      const radius=10.8+t.radius;
      if (span<radius) y+=Math.sqrt(radius*radius-span*span+dy*dy)-dy;
    }
    rows.push(x,y,z,points[i+6],-points[i+5],points[i+4],-points[i+3],type.id);
  }
  return rows;
}

async function integrateReceptors(json, shapes, inst) {
  // Keep the original pack intact if a local add-on is unavailable.
  json={...json,types:json.types.map(t=>({...t})),counts:{...json.counts}};
  const host = json.types.find(t => t.kind==='complex' && t.structure?.id==='6JXR');
  if (!host || !json.context) return null;
  const points = new Float32Array(inst), sites = [];
  for (let i=0;i<points.length;i+=8) {
    if (points[i+7]===host.id) sites.push(Array.from(points.subarray(i,i+3)));
  }
  if (sites.length<2) return null;
  // Prefer the front half, away from the region edges. Work with rebuilt packs too.
  const anchors = [-1,1].map(side => {
    const score = p => Math.hypot(p[0]-(side<0 ? -12 : 182),p[2]);
    const p = sites.reduce((a,b) => score(a)<score(b) ? a : b);
    sites.splice(sites.indexOf(p),1);
    return p;
  });
  const packs = await Promise.all(['tcr','tcr6','contact'].map(async id => {
    const read = file => fetchWithProgress('./'+id+'/'+file,()=>{});
    const [metadata,geometry,instances] = await Promise.all(['scene.json','shapes.bin','instances.bin'].map(read));
    return {metadata:JSON.parse(new TextDecoder().decode(metadata)),geometry,instances:new Float32Array(instances)};
  }));
  // Share the 7PHR geometry across contacts. Keep the two original
  // landmarks and their indices stable for saved links and tours.
  const receptor = packs[0];
  const copies = packs[2].metadata.receptorOffsets || [[-51,0,0],[51,0,0],[-24,0,-41],[24,0,-41]];
  const rows = Array.from(receptor.instances);
  for (const delta of copies) for (let i=0;i<receptor.instances.length;i+=8) {
    const row = receptor.instances.slice(i,i+8);
    if (receptor.metadata.types[row[7]].compartment==='Neighbors') continue;
    for (let k=0;k<3;k++) row[k]+=delta[k];
    receptor.metadata.types[row[7]].placed++;
    rows.push(...row);
  }
  receptor.instances = new Float32Array(rows);
  const merged = new Uint8Array(shapes.byteLength+packs.reduce((n,p)=>n+p.geometry.byteLength,0));
  merged.set(new Uint8Array(shapes));
  // The PC renderer only knows type IDs in the original on-disk scene.
  // The opposing cell and contact overlays are appended in the browser.
  json.packedTypeCount=json.types.length;
  const target=targetPatch(json,points,anchors[0]);
  const placed = new Float32Array(points.length+target.length+packs.reduce((n,p)=>n+p.instances.length,0));
  let pos=0, offset=shapes.byteLength;
  // Reserve a small footprint around the receptor and its two neighbors.
  for (let i=0;i<points.length;i+=8) {
    const x=points[i],y=points[i+1],z=points[i+2];
    if (y>anchors[0][1]-6 && y<anchors[0][1]+92 &&
        anchors.some((a,k)=>Math.abs(x-a[0])<(k ? 12 : 132) && Math.abs(z-a[2]+(k ? 0 : 24))<(k ? 9 : 62))) {
      json.types[points[i+7]].placed--;
      continue;
    }
    placed.set(points.subarray(i,i+8),pos); pos+=8;
  }
  placed.set(target,pos); pos+=target.length;
  json.receptorSites = packs.map(({metadata,geometry,instances},k) => {
    const base = json.types.length, anchor = anchors[k] || anchors[0];
    merged.set(new Uint8Array(geometry),offset);
    for (const t of metadata.types) json.types.push({...t,id:base+t.id,
      pairedOnly:k===2 || t.compartment==='pMHC',
      sphere_offset:t.sphere_offset+offset/20, landmark:metadata.receptor_id});
    offset+=geometry.byteLength;
    for (let i=0;i<instances.length;i+=8) {
      placed.set(instances.subarray(i,i+8),pos);
      for(let j=0;j<3;j++) placed[pos+j]+=anchor[j];
      placed[pos+7]+=base; pos+=8;
    }
    return {id:metadata.receptor_id,anchor,views:metadata.views};
  });
  json.contact = json.receptorSites.pop();
  json.contact.alignment = packs[2].metadata.alignment;
  json.counts.instances=pos/8;
  json.counts.shape_spheres=offset/20;
  return {json,shapes:merged.buffer,inst:placed.buffer.slice(0,pos*4)};
}
// Visit tracking. One short POST per interaction: an event name, the scene, and an optional
// detail, all allowlisted by the gate. No cookies, no identifiers, and no reading of anything
// about the visitor. Silently does nothing where there is no gate, such as the artifact build
// or a scene opened from a local file.
const TRACK = { on: /^https?:$/.test(location.protocol) && !/claude\.ai$/.test(location.hostname) };
function track(event, detail) {
  if (!TRACK.on) return;
  try {
    const body = JSON.stringify({ event, scene: sceneBase ? sceneBase.replace(/^\.\//, '').replace(/\/$/, '') : '',
                                  detail: detail || '' });
    const blob = new Blob([body], { type: 'application/json' });
    if (!navigator.sendBeacon || !navigator.sendBeacon('/api/hit', blob)) {
      fetch('/api/hit', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                          body, keepalive: true }).catch(() => {});
    }
  } catch { /* tracking must never break the viewer */ }
}

async function loadFromUrl(base) {
  sceneBase = base;
  track('scene');
  setProgress('Loading scene description', 0, 0);
  const jbuf = await fetchWithProgress(base + 'scene.json', (g) => setProgress('Loading scene description', g, 0));
  const json = JSON.parse(new TextDecoder().decode(jbuf));
  const files = json.files || {};
  const c = json.counts || {};
  const k = /\.b64\.txt$/.test(files.instances || '') ? 4 / 3 : 1;
  const expect = [(c.shape_spheres || 0) * 20 * k, (c.instances || 0) * 32 * k];
  const got = [0, 0], tot = [0, 0];
  const upd = () => {
    const T = (tot[0] || expect[0]) + (tot[1] || expect[1]);
    setProgress('Loading molecules', got[0] + got[1], T);
  };
  const [shapes, inst] = await Promise.all([
    fetchWithProgress(base + (files.shapes || 'shapes.bin'), (g, t) => { got[0] = g; tot[0] = t; upd(); }),
    fetchWithProgress(base + (files.instances || 'instances.bin'), (g, t) => { got[1] = g; tot[1] = t; upd(); }),
  ]);
  // molecular template tiles for compartments outside the region (streamed later); optional
  json._tplBufs = {};
  await Promise.all(Object.entries(json.templates || {}).map(async ([key,tp])=>{
    if (!tp || !tp.file) return; // libraries (e.g. golgi) have no data file
    const f = k !== 1 ? tp.file.replace(/\.bin$/, '.b64.txt') : tp.file;
    try { json._tplBufs[key] = await fetchWithProgress(base + f, () => {}); } catch (e) { console.warn('template', key, e); }
  }));
  if (json.context && !json.illustration && json.types.some(t=>t.structure?.id==='6JXR')) {
    try {
      const combined = await integrateReceptors(json,shapes,inst);
      if (combined) return combined;
    } catch (error) {
      console.warn('Receptor assets unavailable. Keeping the packed T cell.',error);
    }
  }
  return { json, shapes, inst };
}
async function loadFromFiles(fileList) {
  sceneBase = null;
  const files = [...fileList];
  const byName = new Map(files.map((f) => [f.name, f]));
  const jf = byName.get('scene.json') || files.find((f) => /\.json$/i.test(f.name));
  if (!jf) throw new Error('Drop a folder containing scene.json, shapes.bin and instances.bin.');
  const json = JSON.parse(await jf.text());
  const fl = json.files || {};
  const sf = byName.get(fl.shapes || 'shapes.bin'), inf = byName.get(fl.instances || 'instances.bin');
  if (!sf || !inf) throw new Error(`Missing ${!sf ? fl.shapes || 'shapes.bin' : fl.instances || 'instances.bin'} next to scene.json.`);
  const total = jf.size + sf.size + inf.size;
  setProgress('Reading files', jf.size, total);
  const shapes = await sf.arrayBuffer();
  setProgress('Reading files', jf.size + sf.size, total);
  const inst = await inf.arrayBuffer();
  setProgress('Reading files', total, total);
  return { json, shapes, inst };
}
async function readEntries(entry, out) {
  if (entry.isFile) { out.push(await new Promise((res, rej) => entry.file(res, rej))); return; }
  if (entry.isDirectory) {
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
      if (!batch.length) break;
      for (const e of batch) await readEntries(e, out);
    }
  }
}
// User coordinates stay in memory and never enter render requests or saved views.
let guest = null, guestLoad = 0, guestCut = null;
function removeGuest() {
  guestLoad++;
  if (guest) { gl.deleteBuffer(guest.buffer); gl.deleteVertexArray(guest.vao); }
  guest = null;
  if (guestCut && S.cut===guestCut) S.cut=null;
  guestCut=null;
  $('guestTools').hidden = true;
  $('guestFile').value = '';
  $('guestNote').textContent = $('guestNote').defaultText || $('guestNote').textContent;
  dirty = true;
}
$('guestNote').defaultText = $('guestNote').textContent;
$('guestClear').onclick = removeGuest;
const guestAngles=['guestPitch','guestYaw','guestRoll'],guestOffsets=['guestX','guestY','guestZ'];
function updateGuest() {
  if (!guest) return;
  guest.center=add(guest.origin,guestOffsets.map(id=>clamp(+$(id).value||0,-10000,10000)));
  if (S.cut && S.cut===guestCut) S.cut=guestCut=[...guest.center,guest.radius*1.35];
  dirty=true;
}
for (const id of [...guestAngles,...guestOffsets,'guestColor']) $(id).oninput=updateGuest;
function resetGuestPose() {
  for (const id of [...guestAngles,...guestOffsets]) $(id).value=0;
  updateGuest();
}
$('guestReset').onclick=resetGuestPose;
$('guestMove').onclick=()=>{
  guest.origin=cam.target.slice();
  for (const id of guestOffsets) $(id).value=0;
  updateGuest();
};
$('guestFind').onclick = () => {
  const {center,radius} = guest;
  S.clip = S.slab = false;
  S.cut = guestCut = [...center,radius*1.35];
  updateClipUI();
  flyTo({target:center.slice(),dist:Math.max(5,fitFlat(radius,radius)+radius)});
};
$('guestFile').onchange = async e => {
  const file = e.target.files[0];
  if (!file || !scene) return;
  removeGuest();
  const token = guestLoad;
  try {
    if (file.size > 16*1024*1024) throw Error('Choose a PDB under 16 MB.');
    const data = await file.text();
    if (token !== guestLoad) return;
    const atoms = [], sum = [0,0,0];
    for (const line of data.split(/\r?\n/)) {
      if (line.startsWith('ENDMDL')) break;
      if (!line.startsWith('ATOM  ') || !' A1'.includes(line[16])) continue;
      const xyz = [30,38,46].map(i=>line.slice(i,i+8).trim());
      if (xyz.some(x=>!x || !Number.isFinite(+x) || Math.abs(+x)>100000)) throw Error('Invalid PDB coordinates.');
      const element = line.slice(76,78).trim() || line[13];
      if (element === 'H') continue;
      const pt = xyz.map((x,k)=>{ sum[k]+=x/10; return x/10; });
      atoms.push(...pt,({N:.155,O:.152,S:.18})[element] || .17);
      if (atoms.length>400000) throw Error('Limit of 100,000 heavy atoms per structure.');
    }
    const count = atoms.length/4;
    if (!count) throw Error('No protein ATOM records found.');
    let radius = 0;
    for (let i=0;i<atoms.length;i+=4) {
      for (let k=0;k<3;k++) atoms[i+k] -= sum[k]/count;
      radius = Math.max(radius,Math.hypot(atoms[i],atoms[i+1],atoms[i+2])+atoms[i+3]);
    }
    const vao = gl.createVertexArray(), buffer = gl.createBuffer();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(atoms),gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0,4,gl.FLOAT,false,0,0);
    gl.vertexAttribDivisor(0,1);
    gl.bindVertexArray(null);
    guest = {count,vao,buffer,center:cam.target.slice(),radius};
    $('guestNote').textContent = file.name+' · '+fmt(count)+' heavy atoms · browser only';
    $('guestTools').hidden = false;
    guest.origin=guest.center.slice();
    resetGuestPose();
    $('guestFind').click();
  } catch (err) { if (token === guestLoad) $('guestNote').textContent = err.message; }
};
function disposeScene() {
  removeGuest();
  if (!scene) return;
  if (ANIM.playing) stopAnim();
  DYN.on = DYN.ready = $('dynOn').checked = false;
  if (SWORK.pool) SWORK.pool.forEach(w => w.terminate());
  SWORK.pool = SWORK.scene = null;
  STREAM.busy = false;
  if (scene.neighbors) gl.deleteBuffer(scene.neighbors.ibo);
  if (scene.surface) gl.deleteBuffer(scene.surface.ibo);
  for (const v of [scene.ctx, scene.targetInterior, scene.shaft, scene.fine, scene.surface, scene.neighbors, ...(scene.mem2?.cache.values() || []), ...(scene.mem2?.stream || [])]) {
    if (v) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); }
  }
  for (const t of [scene.resTex, scene.typeRTex, scene.instTex, scene.shapeTex, scene.typeTex, scene.mem && scene.mem.occTex]) if (t) gl.deleteTexture(t);
  gl.deleteBuffer(scene.listBuf);
  gl.deleteVertexArray(scene.vao);
  scene = null;
}
async function openScene(loader) {
  try {
    const { json, shapes, inst } = await loader();
    if (json.format && !['holocyte-scene', 'cellviz-scene'].includes(json.format)) notice(`Unexpected format "${json.format}", trying anyway.`);
    setProgress('Preparing GPU buffers', 1, 1);
    await new Promise((r) => setTimeout(r, 30));
    disposeScene();
    navigating=false; cam.anim=null; streamProgress(null);
    scene = buildScene(json, shapes, inst);
    setupStains(scene);
    setupLandmarks(scene);
    orderLandmarks(scene);
    S.selIdx = S.selType = null;
    S.picked = 0; S.highlight = -1; S.focus = null; S.cut = null; lodD = 1e9;
    LB.due=!!scene.authored; LB.want = []; LB.infection = []; LB.anchors.clear(); LB.molIdx.clear(); LB.offs.clear(); LB.vis = null; LB.comp = null;
    STREAM.c = null; STREAM.R = 0; STREAM.idle = 0;
    FB.box = null; FB.ready = false; $('fbSvg').innerHTML = '';
    updateTypeColors();
    showCellName();
    $('ver').textContent = `Viewer v${VIEWER_VERSION} · scene ${json.scene_version ? 'v' + json.scene_version + ' · ' : ''}${(json.built || '').slice(0, 10) || 'unknown date'}`;
    $('info').hidden = true;
    $('colorMode').querySelector('[value=category]').disabled = !scene.categories.length;
    if (S.colorMode === 'category' && !scene.categories.length) { S.colorMode = 'type'; $('colorMode').value = 'type'; updateTypeColors(); }
    updateClipUI();
    homeView(true);
    renderResults();
    renderRoutes();
    loadPathways(sceneBase);
    buildCompartmentRows();
    setupAnimations();
    $('loading').classList.add('done');
    dirty = true;
  } catch (e) {
    setProgress('Could not load the scene: ' + e.message + '. Drop a scene folder onto the page to view it.', 0, 0);
    logError(e.stack || String(e));
  }
}

// ------------------------------------------------------------------------------------------------
// Presets, picking, selection
// ------------------------------------------------------------------------------------------------
// Tangent of the half field of view: vertical, and horizontal within the area left of the panel.
function halfFov() {
  const ty = Math.tan(cam.fov / 2);
  return [ty * Math.max(0.3, (F.aspect || 1.5) * (1 - (F.shift || 0))), ty];
}
function fitDist() { // distance that fits the bounding sphere
  const [tx, ty] = halfFov();
  return scene.bR / Math.sin(Math.atan(Math.min(tx, ty)));
}
function fitFlat(hw, hh) { // distance that fits a face-on rectangle of half sizes hw x hh
  const [tx, ty] = halfFov();
  return Math.max(hw / tx, hh / ty) * 1.08;
}
function pairDistance(width,height) {
  return Math.max(6100/width,8950/height)*1.08/Math.tan(cam.fov/2);
}
function contactMapStop() {
  return {id:'pair', title:'Immune synapse · both cells', map:true, quiet:true, wide:true,
    text:'The cream CD8 cell below presses against a larger blue tumor-like cell above. Their modeled contact spans about 5 µm. Follow Receptor contacts to see the two bilayers. The target uses the CD8 pack as a protein proxy.',
    v:{target:[0,960,0],dist:pairDistance(Math.max(.3,(F.aspect||1.5)*(1-(F.shift||0))),1),yaw:.21,pitch:.025,clip:null}};
}
function enablePair() {
  if (scene.environment!=='synapse') {
    $('surroundings').value='synapse'; changeSurroundings(false);
  }
}
function showContactMap() {
  const st=contactMapStop();
  enablePair();
  ctApplyClip(null);
  $('landmarkNote').hidden=false;
  setNote(st.title, st.text);
  flyTo(st.v);
}
function leaveContactMap() {
  if (scene?.environment==='synapse') {
    $('surroundings').value=scene.previousEnvironment || 'none'; changeSurroundings(false);
  }
}
function landmarkCamera(v) {
  return {target:v.target.slice(),dist:landmarkDistance(v),yaw:v.yaw??.12,pitch:v.pitch??.08};
}
function landmarkDistance(v) {
  if (v.molecular) return v.dist;
  const width = canvas.clientWidth*(1-viewShift());
  const aspect = width/canvas.clientHeight;
  return v.dist*Math.max(1/(1-viewShiftY()),(v.aspect || 1.18)/Math.max(.25,aspect));
}
function markView(button) {
  for (const b of document.querySelectorAll('.viewGroup button'))
    b.setAttribute('aria-pressed',String(b===button));
}
// Keep scope and source limitations visible beside the actual shortcuts.
const REFINEMENT = {
  ecoli:[
    ['Nucleoid and plasmid','DNA paths, HU binding sites and gene expression are illustrative. The cut samples a thin layer of cytosol.'],
    ['Cell envelope','Porin spacing and wall mesh are illustrative. Lipids represent gaps between proteins. LPS sugar chains are omitted.'],
    ['Flagella','Only the exposed filament core uses 8CXM. Motors and remaining lengths are schematic.']],
  plant:[
    ['Cell surface','Four transport proteins share the bilayer with the illustrated cellulose synthase sites. Protein frequencies and the layered wall fibers are illustrative.'],
    ['Chloroplast','TOC-TIC is a green algal model fitted across two locally parallel membranes. Grana repeat every 24.3 nm, as measured by cryo-electron tomography of spinach. Photosystem I and ATP synthase appear only where the membrane faces open stroma. Protein mixtures use selected examples from several species.'],
    ['Vacuole','The vacuole fills the space the organelles leave free, as in tomograms of leaf mesophyll. Cell sap shows a sparse sample of water and solutes. Dot counts do not measure concentration.'],
    ['Wall','Two cells share one wall. Crossed cellulose layers and a finer mesh near the membrane follow cryo-electron tomography of onion wall. Fiber spacing is opened up so the layers can be read.'],
    ['Doorways between cells','Plasmodesmata use widths measured in Arabidopsis: about 39 nm for the channel and 19 nm for the ER strand inside. Real pit fields are often larger and more branched.'],
    ['Wall enzymes','Cel7A uses 4C4C with its bound cellulose chain, Cel5A uses 3QR3 and beta-glucosidase uses 3ZYZ. Both binding modules use 2MWK. The crystal uses published cellulose spacings. Poses and linkers are illustrative.'],
    ['Nucleus, ER, Golgi and mitochondria','Shared human protein models stand in for these organelles. The cristae are simplified folds.']],
  neuron:[
    ['Cell body','Each Golgi stack faces a dendritic pole. The local geometry is illustrative. Cell bodies and dendrites are about half life size.'],
    ['Branches and synapse','Dendrites follow two traced human CA1 neurons. The axon and dendrite that meet at the synapse are drawn. Vesicle proteins, PSD-95 and CaMKII use measured copy numbers at illustrative positions.'],
    ['Cytosol and membranes','Cortex abundance weights combine several cell types. The protein selection uses a T-cell reference.'],
    ['Mitochondria','The two membranes and matrix contain proteins. Cristae are simplified and the small terminal mitochondrion has less detail.']],
  tcell:[
    ['Immune synapse','The opposing cell borrows the T-cell protein mixture. Receptor spacing and clustering are illustrative.'],
    ['Cell interior','Local molecular packing is repeated outside the reference region. The outline, nucleus, mitochondria, granules and Golgi position come from one mouse killer T cell imaged by FIB-SEM. ER is generated.']],
  lung:[
    ['Entry and assembly','Particle positions, fusion, ERGIC budding and RNA paths are illustrative. Motion is a visual effect.'],
    ['Host compartments','ER, Golgi and mitochondrial membrane models use a T-cell reference with whole-lung abundance weights. The density targets come from the T-cell model. The nucleus and its depth come from FIB-SEM of human airway. Side walls and individual positions are illustrative.']],
  fibroblast:[
    ['Extracellular matrix','Collagen arrangement is illustrative. The cell outline and nucleus are those of a real stromal cell on collagen. Confocal blur makes it look somewhat thick.'],
    ['Cell interior','Outside the reference region, local packing is repeated and organelle shapes are approximate.']],
  rbc:[['Membrane and cortex','The outline is the measured Evans and Fung profile. Lipid placement and spectrin geometry are representative. Neighbor cells and vessels are schematic.']],
  mpneumoniae:[['Nucleoid and surface','Chromosome folding, molecular positions and membrane packing are modeled.']]
};
function showRefinement(s) {
  // Internal QA notes: which parts of a scene are measured and which are illustrative. They are
  // for working on the model, so the public build leaves them out.
  if (window.HOLOCYTE_EDITION === 'public') { $('coverage').hidden = true; return; }
  $('coverage').hidden = false;
  const key=s.json.environment || s.json.illustration || $('sceneSel').value;
  const f=s.json.fidelity;
  const rows=REFINEMENT[key] || [['Coverage','Experimental structures can have illustrative positions and surrounding geometry.']];
  const list=$('coverageList'), level=f?.level==='illustration'?'Illustration':'Mixed';
  $('coverageCount').textContent=f ? level : rows.length+' partial';
  const facts=[];
  if (f?.coverage) {
    const {types,structured,measured,illustrative_types}=f.coverage;
    const percent=n=>(100*n/types).toFixed(1)+'%';
    facts.push(['About this model',f.summary],
      ['Evidence for '+types.toLocaleString()+' types',
        percent(structured)+' have a PDB or AlphaFold model. '+percent(measured)+' have measured abundance. '+illustrative_types+' use schematic or unresolved shapes.'],
      ['Local samples',f.measured.join(' ')+' Counts describe a sample before cropping around landmarks.'],
      ['Illustrative features',f.illustrative[0]]);
  }
  if (isMobile && s.json.lods?.some(l => l.name === 'mobile_residue')) {
    facts.push(['Mobile detail', 'Protein models retain residue detail. Drawn surfaces stay at their base resolution to save memory.']);
  }
  list.replaceChildren(...[...facts,...rows].map(([name,note])=>{
    const line=document.createElement('p'),title=document.createElement('strong');
    title.textContent=name; line.append(title,note); return line;
  }));
  if (f) {
    const src=f.inputs.find(x=>x.startsWith('https://pax-db.org/'));
    if (!src) return;
    const a=document.createElement('a');
    a.href=src; a.textContent='PaxDb · '+src.split('/').pop();
    a.target='_blank'; a.rel='noopener'; list.append(a);
  }
}
// Where the cell's outline comes from. Shown in every edition: the image data asks for credit.
function showShapeCredit() {
  const el = $('shapeCredit'), j = scene?.json || {}, sp = j.context?.shape || {};
  const src = sp.source || j.shapeSource?.source;
  el.hidden = !src;
  if (!src) return;
  const method = sp.method || j.shapeSource?.method || '';
  el.innerHTML = `<strong>This cell's shape.</strong> ${esc(src.title)} (${esc(src.species)}). ${esc(method)} ` +
    `<a href="${esc(src.url)}" target="_blank" rel="noopener">${esc(src.cite || src.dataset)}</a>${src.license ? ' · ' + esc(src.license) : ''}`;
}
// The permanent ID is the original scene index. Order the actual DOM
// so keyboard travel, screen readers and the visible rows agree.
function orderLandmarks(s) {
  const row=$('landmarks'), buttons=s.featureButtons=Array.from(row.children);
  const ids=buttons.map((b,i)=>{b.dataset.view=i+1;return i;});
  const sequence=s.json.receptorSites ? [6,7,9,0,2,4,8,1,3,5] :
    s.json.illustration==='lung' ? [2,0,1,3,4,5] : s.json.tour || ids;
  s.featureOrder=[...new Set([...sequence,...ids])].filter(i=>buttons[i]);
  for (const i of s.featureOrder) row.append(buttons[i]);
  labelLandmarks();
}
function setupLandmarks(s) {
  showRefinement(s);
  const row = $('landmarks'), note = $('landmarkNote');
  $('dynOn').disabled = !s.mem2 || s.json.illustration === 'lung';
  $('dynTime').textContent = $('dynOn').disabled ? 'Available on flat human membrane patches.' : 'Off.';
  row.replaceChildren();
  const receptor = !!s.json.receptor;
  document.querySelector('[data-preset="whole"]').textContent = receptor ? 'Full complex' : 'Whole cell';
  document.querySelector('[data-preset="split"]').hidden = receptor;
  $('dynOn').disabled ||= receptor;
  $('btnFocusBox').disabled = !!s.authored && !s.json.lods?.length;
  document.querySelector('[data-preset="membrane"]').hidden = !!s.authored;
  $('styleSel').querySelector('[value=staining]').disabled = !s.channels.length;
  if (!s.channels.length && S.style==='staining') setStyle('goodsell');
  if (receptor) $('dynTime').textContent = 'Static cryo-EM reference.';
  const intro = s.json.caption || '';
  setupSurroundings(s);
  setupBookmarks();
  const lung = s.json.illustration === 'lung';
  $('labelMode').querySelector('[value="infection"]').hidden = !lung;
  if (!lung && S.labelMode === 'infection') S.labelMode = $('labelMode').value = 'auto';
  if (!lung && lastLabelMode === 'infection') lastLabelMode = 'auto';
  $('compareRow').hidden = $('alignment').hidden = !s.json.contact;
  $('compare').checked = false;
  $('alignment').textContent = s.json.contact?.alignment || '';
  $('spikeRow').hidden = !lung;
  $('spikes').checked = true;
  setupComplexes(s);
  $('infectionLabels').hidden = !lung;
  $('btnFocusVirus').hidden = !lung;
  $('btnRegion').textContent = lung ? 'Infection site' : 'Molecular region';
  const first = s.authored && s.json.views[s.json.home ?? 0];
  note.hidden = !intro;
  setNote(first ? first.title : '', intro);
  function button(title, action, paired=false) {
    const b = document.createElement('button');
    b.dataset.title = title;
    b.onclick = () => {
      if (CT.on) ctEnd();
      clearFocusBox();
      s.loopView=false;
      S.clip = false; S.cut = null; S.focus = null;
      updateClipUI();
      if (paired) enablePair(); else leaveContactMap();
      action();
      markView(b);
      note.hidden = false;
    };
    row.append(b);
  }
  for (const v of Array.isArray(s.json.views) ? s.json.views : []) button(v.title, () => {
    s.loopView=!!v.loopView;
    s.reference = v.reference || false;
    if (s.json.illustration==='lung') {
      S.highlight=-1;
      if (v===s.json.views[0]) for (const t of s.types) {
        if ((t.display_group || t.compartment)==='Binding complex') COMP.hidden.delete(t.compartment);
      }
    }
    applyCompartments();
    S.clip = !!v.cut; S.slab = false; S.clipAxis = v.axis || 'z'; S.clipPos = v.plane || 0;
    updateClipUI();
    setNote(v.title, v.text);
    S.focus=v.focus?[...v.target,v.focus]:null;
    flyTo({target:v.target.slice(), dist:s.authored ? landmarkDistance(v) : v.dist, yaw:v.yaw??.12, pitch:v.pitch??.08});
  });
  if (s.json.receptorSites) {
    // Keep the two primary destinations first for existing view links.
    for (const level of [0,1,2]) for (const site of s.json.receptorSites) {
      const v = site.views[level];
      const title = level ? site.id+' · '+v.title :
        site.id==='7PHR' ? 'TCR–CD3 + peptide–MHC I' : '6JXR + CD8α';
      button(title, () => {
        setNote(title, v.text);
        S.clip=true; S.slab=false; S.clipAxis='z';
        S.clipPos=site.anchor[2]+(v.cut ? v.plane : 8);
        updateClipUI();
        const target=add(site.anchor,v.target);
        S.focus=[...target,15];
        flyTo({target,dist:v.dist,yaw:.12,pitch:.08});
      },site.id==='7PHR');
    }
    button(contactMapStop().title,showContactMap,true);
    for (const v of s.json.contact.views) button(v.title, () => {
      setNote(v.title, v.text);
      const anchor = s.json.contact.anchor;
      ctApplyClip({axis:'z',pos:anchor[2]+v.plane});
      const target=add(anchor,v.target);
      S.focus=[...target,22];
      flyTo({target,dist:v.dist*Math.max(1,.88/Math.max(.3,F.aspect)),yaw:.05,pitch:.03});
    },true);
    return;
  }
  const t = s.types.findIndex(x => x.structure?.id === '6JXR');
  const cd8 = s.types.findIndex(x => x.gene === 'CD8A');
  if (t >= 0 && cd8 >= 0 && s.typeCount[t] && s.typeCount[cd8]) {
    // Capture world coordinates before streaming can reorder instance indices.
    let best = Infinity, target, accessory;
    for (let i = s.typeStart[t]; i < s.typeStart[t]+s.typeCount[t]; i++) {
      for (let j = s.typeStart[cd8]; j < s.typeStart[cd8]+s.typeCount[cd8]; j++) {
        const d = len(sub(instPos(i),instPos(j)));
        if (d < best) { best = d; target = instPos(i); accessory = instPos(j); }
      }
    }
    button('6JXR in the cell', () => {
      s.receptorColors = true;
      updateTypeColors();
      note.textContent = 'In type colors, TCR–CD3 (6JXR) is orange and CD8α is cyan. Their proximity comes from scene packing. A joint interaction has not been modeled.';
      const c = add(mix3(target, accessory, 0.35), [0,4,0]);
      // Look across the pair, keeping both anchors behind the foreground cut.
      const delta = sub(accessory, target);
      S.clip = true; S.slab = false; S.clipAxis = 'z';
      S.clipPos = Math.max(target[2], accessory[2]) + 8;
      updateClipUI();
      flyTo({target:c, dist:39, yaw:-Math.atan2(delta[2],delta[0]), pitch:0.28}, 0.65);
      focusBoxAt(c, 15);
    });
  }
}

// The view a cell opens with. Tours and pathway walks return here when they finish.
function homeView(instant) {
  preset(scene.ctx ? 'split' : 'whole', instant);
  if (scene.authored) {
    const v = scene.json.views[scene.json.home ?? 0], to = landmarkCamera(v);
    if (instant) Object.assign(cam, to, {anim:null}); else flyTo(to);
    ctApplyClip(v.cut ? {axis:v.axis || 'z',pos:v.plane} : null);
    markView(document.querySelector(`[data-preset="${v.cut ? 'split' : 'whole'}"]`));
  }
  if (!instant && cam.anim) cam.anim.dur = Math.max(cam.anim.dur, 2.8);
}
const RED_CELL_ANGLE = {yaw:.18, pitch:.63};
const CLOSE_UP_ANGLE = {yaw:.12, pitch:.08};
function redCellOverview() {
  // Read the current viewport rather than the last rendered frame. Starting
  // a recording or opening the phone sheet changes the available space.
  const width=canvas.clientWidth/canvas.clientHeight*(1-viewShift());
  const fit=Math.min(width,1-viewShiftY());
  const dist=scene.ctx.R*1.16/Math.sin(Math.atan(Math.tan(cam.fov/2)*fit));
  return {target:scene.ctx.center.slice(),dist,...RED_CELL_ANGLE};
}
function preset(name, instant) {
  if (!scene) return;
  scene.loopView=false;
  markView(document.querySelector('[data-preset="'+name+'"]'));
  if (scene.environment==='synapse' && ['whole','split','section'].includes(name)) {
    if (CT.on) ctEnd();
    clearFocusBox(); S.focus=null; S.cut=null;
    S.clip=name!=='whole'; S.slab=name==='section'; S.clipAxis='z'; S.clipPos=0; S.slabTh=800; updateClipUI();
    const view=contactMapStop().v;
    if (instant) Object.assign(cam,view,{anim:null}); else flyTo(view);
    dirty=true; return;
  }
  if (name!=='whole') leaveContactMap();
  if (scene.reference) { scene.reference = false; applyCompartments(); }
  if (FB.box) clearFocusBox();
  if (scene.receptorColors) clearFocusBox();
  for (const item of $('landmarks').children) item.setAttribute('aria-pressed', 'false');
  if (scene.json.illustration === 'lung') $('landmarkNote').textContent = scene.json.caption;
  const c = scene.center, cell = scene.json.cell || {};
  let to;
  S.focus = null; S.cut = null;
  if (['whole','split','section'].includes(name)) {
    const cx = scene.ctx, sp = scene.json.context?.shape;
    let center = cx ? cx.center : c, reach = cx?.R;
    if (cx && sp?.surface) { // frame the outline itself, which is not centered on the point it is measured from
      const lo = [1e9,1e9,1e9], hi = [-1e9,-1e9,-1e9], pts = [];
      for (let i = 0; i < 400; i++) { const y = 1 - (2*i+1)/400, q = Math.sqrt(1-y*y), a = i*2.39996323, k = sp.scale || [1,1,1], p = cx.geo.SH.cellSurf(nrm([q*Math.cos(a)*k[0],y*k[1],q*Math.sin(a)*k[2]])); pts.push(p); p.forEach((v,j) => { lo[j] = Math.min(lo[j],v); hi[j] = Math.max(hi[j],v); }); }
      // The cut stays in the plane through the nucleus and the molecular region.
      center = [(lo[0]+hi[0])/2, (lo[1]+hi[1])/2, cx.geo.planeZ];
      // Project onto the default view (yaw and pitch .35) and fit both directions of the window.
      const [tx,ty] = halfFov(), cy = Math.cos(.35), sy = Math.sin(.35);
      let w = 0, h = 0;
      for (const p of pts) { const [x,y,z] = sub(p,center); w = Math.max(w, Math.abs(x*cy) + Math.abs(z*sy)); h = Math.max(h, Math.abs(y*cy) + .5*sy*(Math.abs(x*sy) + Math.abs(z*cy))); }
      reach = Math.max(w/tx, h/ty) * Math.sin(Math.atan(Math.min(tx,ty)));
    }
    const section = name === 'section';
    S.clip = name !== 'whole'; S.slab = section; S.clipAxis = 'z'; S.clipPos = center[2];
    if (section) S.slabTh = cx ? Math.round(Math.min(1200, cx.R * .16)) : 30;
    const [tx,ty] = halfFov();
    const kind = scene.json.context?.shape?.kind;
    const flat = cx && Math.min(...cx.geo.R) < .3*cx.R;
    const disc = kind === 'biconcave', column = kind === 'columnar';
    const dist = cx ? reach / Math.sin(Math.atan(Math.min(tx,ty))) * (column ? 1.42 : 1.14)
                    : fitDist() * .88;
    // Leave room for the cilia above the cell.
    to = disc ? redCellOverview() : {target:column && sp.cilia ? add(center,[0,sp.cilia.length[1]*.42,0]) : center.slice(),dist,yaw:.35,
      pitch:column ? .2 : flat ? .85 : .35};
    if (section) to.yaw=to.pitch=0;
  } else if (name === 'region') {
    S.clip = false; S.slab = false;
    if (scene.json.illustration) to = {target:scene.center.slice(),dist:fitFlat(250,171),yaw:.065,pitch:.055};
    else if (scene.ctx) {
      const pm = scene.json.context.region.pm_y ?? c[1];
      S.clip = S.slab = true; S.clipAxis = 'z'; S.clipPos = c[2]-48; S.slabTh = 96;
      to = {target:[c[0],pm-52,c[2]],dist:fitFlat(175,132),yaw:.19,pitch:.22};
    } else to = {target:c.slice(),dist:fitDist()*.68,yaw:.5,pitch:.35};
  } else if (name === 'membrane' && scene.json.illustration==='lung') {
    // The region spans both particles. Its geometric center misses the
    // receptor on a narrow screen, so frame the binding site itself.
    S.clip = true; S.slab = false; S.clipAxis = 'z'; S.clipPos = 0;
    to = {target:[0,11,0],dist:Math.max(138,fitFlat(18,24)),yaw:.19,pitch:.16};
  } else if (name === 'membrane' && scene.json.region) {
    const pm = (scene.json.membranes || []).find((m) => m.shape === 'plane') || { center: c };
    const tgt = [c[0], pm.center[1], c[2] * 0.5];
    S.clip = true; S.slab = false; S.clipAxis = 'z'; S.clipPos = 0;
    S.focus = [tgt[0], tgt[1], tgt[2], 40];
    to = { target: tgt, dist: 170, yaw: 0.5, pitch: 0.3 };
  } else if (name === 'membrane') {
    const R = cell.radius || scene.bR * 0.5;
    const tgt = [c[0] + 20, c[1] + R - 2, c[2]];
    S.clip = true; S.slab = false; S.clipAxis = 'z'; S.clipPos = 0;
    S.slab = true; S.slabTh = 28;
    S.focus = [tgt[0], tgt[1], tgt[2], 30];
    to = { target: tgt, dist: 109, yaw: 0.52, pitch: 0.32 };
  }
  if (scene.authored && scene.json.home != null) {
    const j = scene.json;
    const region = name==='region';
    const v = j.views[region ? j.regionView : j.home];
    if (region && v.focus) S.focus=[...v.target,v.focus];
    to = landmarkCamera(v);
    S.clip = region ? !!v.cut : name!=='whole';
    S.clipAxis = 'z'; S.clipPos = region ? v.plane : 0;
    S.slab = name==='section';
    if (S.slab) S.slabTh = j.environment==='ecoli' ? 128 : 1200;
    setNote(v.title, v.text);
  }
  if (scene.json.overview && ['whole','split','section'].includes(name)) {
    const v = scene.json.views.at(-1);
    to={target:v.target.slice(),dist:landmarkDistance(v),yaw:.12,pitch:.08};
    if (name==='section') S.slabTh=1200;
  }
  if (scene.json.receptor && name === 'whole')
    to = {target:scene.json.views[0].target.slice(),dist:Math.max(scene.json.views[0].dist,fitFlat(11,9)),yaw:.2,pitch:.08};
  updateClipUI();
  if (instant) { Object.assign(cam, to, { anim: null }); } else flyTo(to);
  dirty = true;
}
function onPick(id) {
  if (!id) { return; }
  if (id === LIPID_ID || id === VIRAL_LIPID_ID) { showLipidInfo(); return; }
  const idx = id - 1;
  if (idx < 0 || idx >= scene.n) return;
  S.picked = id;
  showInfo(scene.typeOf[idx], idx);
}
function instPos(idx) { const P = scene.inst; return [P[idx * 8], P[idx * 8 + 1], P[idx * 8 + 2]]; }
// Where a molecule's location came from, as a colored tag: database annotation (green), sequence
// prediction (amber) or a bare default (red), so weak calls stand out.
function locTag(ty) {
  const src = ((ty.provenance || {}).localization || ty.localization_method || '').toLowerCase();
  let label, cls;
  if (!src) return '';
  if (src.startsWith('predicted')) { label = 'predicted from sequence'; cls = 'pred'; }
  else if (src.startsWith('default')) { label = 'default'; cls = 'def'; }
  else if (src.includes('procedural') || src.includes('nucleoid, confined')) { label = 'modeled'; cls = 'db'; }
  else { label = src.includes('hpa') ? 'HPA' : src.includes('config') ? 'curated' : 'UniProt'; cls = 'db'; }
  return ` <span class="loctag ${cls}" title="${esc((ty.provenance || {}).localization || '')}">${label}</span>`;
}
// What each molecule does, in a sentence or two (scripts/build_protein_notes.py). One small
// file serves every scene. It loads with the first scene so a click never waits for it.
const FN = { data: null };
async function loadFunctions() {
  try {
    const r = await fetch('functions.json', { cache: 'no-cache' });
    if (r.ok) FN.data = await r.json();
  } catch (e) { return; }
  if (S.selType != null && !$('info').hidden) showFunction(scene.types[S.selType]);
}
function functionNote(ty) {
  const d = FN.data;
  if (!d) return null;
  const parts = ty.components || [], acc = ty.uniprot || (parts.length === 1 ? parts[0].accession : null);
  return d.names[ty.name] || (ty.kind === 'complex' || !acc ? d.models[(ty.structure || {}).id] : null) || d.proteins[acc] || null;
}
function showFunction(ty) {
  const el = $('infoFn'), n = functionNote(ty);
  el.hidden = !FN.data;
  if (el.hidden) return;
  const acc = ty.uniprot || ((ty.components || []).length === 1 ? ty.components[0].accession : '');
  const link = acc && n && n[1] !== 'Holocyte' ? `<a href="https://www.uniprot.org/uniprotkb/${encodeURIComponent(acc)}#function" target="_blank" rel="noopener">${esc(n[1])}</a>` : '';
  const text = n && n[0] ? n[0] : ty.uniprot || (ty.components || []).length ? 'UniProt has no function recorded for this protein yet.' : '';
  el.hidden = !text;
  el.innerHTML = esc(text) + (link ? ` <span class="src">${link}</span>` : '');
  if (S.simple) gloss(el, 6);
}
function showInfo(t, idx) {
  const ty = scene.types[t], inf = scene.info[t];
  $('info').hidden = false;
  showFunction(ty);
  $('infoName').textContent = ty.name || ('Type ' + t);
  const st = ty.structure || {};
  const conf = ty.confidence != null ? ty.confidence : null;
  const rows = [];
  if (ty.gene) rows.push(['Gene', esc(ty.gene)]);
  if (ty.uniprot) rows.push(['UniProt', `<a href="https://www.uniprot.org/uniprotkb/${encodeURIComponent(ty.uniprot)}" target="_blank" rel="noopener">${esc(ty.uniprot)}</a>`]);
  rows.push(['Kind', esc(ty.kind || '')]);
  rows.push(['Compartment', esc(compName(ty.compartment || '')) + locTag(ty)]);
  if (ty.category) rows.push(['Class', esc(ty.category)]);
  const amount=ty.abundance;
  if (amount?.ppm && !ty.tileCopies) {
    rows.push(['Protein abundance',esc(amount.ppm)+' ppm · '+esc(amount.source)]);
    if (amount.ppm_in_compartment!=null)
      rows.push(['Location weighted',esc(amount.ppm_in_compartment)+' ppm']);
  }
  if (amount?.copies_per_cell_range)
    rows.push(['Published range',amount.copies_per_cell_range.map(fmt).join(' to ')+' per cell · '+esc(amount.source)]);
  if (ty.budget && !ty.tileCopies) {
    const b=scene.json.budgets[ty.budget];
    rows.push(['Local target',ty.copies+' per '+b.tile_nm+' nm '+(b.area_nm2?'square':'cube')]);
    if (ty.regionCopies!=null) rows.push(['In host region',ty.regionCopies.toLocaleString()]);
  }
  if (ty.tileCopies) {
    const pack=scene.json.templates.cytosol;
    rows.push(['PaxDb sample',esc(pack.label)],['Per '+pack.tile_nm+' nm cube',ty.tileCopies.toLocaleString()+' particles'],
      ['Mass',(ty.massDa/1000).toFixed(1)+' kDa']);
    for (const part of ty.machine ? [] : ty.components) {
      const link='https://www.uniprot.org/uniprotkb/'+encodeURIComponent(part.accession);
      rows.push(['Subunit',part.n+' × <a target="_blank" rel="noopener" href="'+link+'">'+esc(part.gene)+'</a> · '+part.ppm+' ppm']);
    }
    if (ty.components.length>1 && !ty.machine) rows.push(['Binding','Illustrative allocation of 25% of the limiting subunit budget, rounded down.']);
  } else if (ty.localRole || ty.budget) rows.push(['Loaded instances',scene.typeCount[t].toLocaleString()]);
  else rows.push(['Copies', `${(ty.copies != null ? ty.copies : scene.typeCount[t]).toLocaleString()}` +
    (ty.copies != null && ty.copies !== scene.typeCount[t] ? ` (${scene.typeCount[t].toLocaleString()} placed)` : '')]);
  if (ty.uniprot && scene.json.context && !scene.authored && !scene.json.illustration) {
    rows.push(['Signaling',`<a href="https://alphafold.ebi.ac.uk/entry/${encodeURIComponent(ty.uniprot)}" target="_blank" rel="noopener">Check AlphaFold Kinome annotations ↗</a>`]);
  }
  if (ty.tissueAbundance) {
    const a=ty.tissueAbundance;
    rows.push(['Tissue proxy','<a target="_blank" rel="noopener" href="'+esc(a.url)+'">'+esc(a.tissue)+'</a> · '+esc(a.ppm)+' ppm']);
  }
  if (ty.orientation?.method) rows.push(['Membrane frame',esc(ty.orientation.method)]);
  rows.push(['Structure', esc([st.source, st.id, st.version].filter(Boolean).join(' '))]);
  if (st.oligomer) {
    if (ty.localRole && st.source==='PDB') rows.push(['Model chains',String(st.oligomer)]);
    else if (st.source==='PDB') rows.push(['Experimental model',st.oligomer+' chains'+(st.chain && st.chain!=='*'?' · extracted subcomplex':' · biological assembly')]);
    else rows.push(['Predicted assembly',esc(st.oligomeric_state || st.oligomer+' chains')+' · ipTM '+(st.iptm ?? 'unreported')]);
  }
  const natural = FN.data && ty.uniprot && FN.data.proteins[ty.uniprot];
  if (natural && natural[2]) rows.push(['Native state', esc(natural[2]) + ' · UniProt']);
  if (ty.components && (!ty.tileCopies || ty.machine)) {
    const list = ty.components.slice(0, 14).map((p) => `<a href="https://www.uniprot.org/uniprotkb/${encodeURIComponent(p.accession)}" target="_blank" rel="noopener">${esc(p.gene || p.accession)}</a>${p.n > 1 ? ' ×' + p.n : ''}`);
    rows.push(['Subunits', list.join(', ') + (ty.components.length > 14 ? ` and ${ty.components.length - 14} more` : '')]);
    // Close relatives can fill the same position, so the genes may outnumber the chains.
    const sites = ty.components.reduce((n, c) => n + (c.n || 1), 0), chains = ty.structure?.oligomer_chains || ty.structure?.oligomer;
    if (chains && sites > chains) rows.push(['', `Some are alternatives for one position. Each copy holds ${chains} chains.`]);
    if (ty.detected) rows.push(['Detected', esc(ty.detected) + ' marker subunits in this cell']);
  }
  if (ty.note) rows.push(['Note', esc(ty.note)]);
  if (ty.tileCopies && !st.oligomer) rows.push(['Assembly',st.id?'Single-chain model, native state unassigned':'Mass-based sphere, native state unassigned']);
  if (conf != null) rows.push([ty.tileCopies?'Mean pLDDT / 100':'Confidence', conf.toFixed(2) + `<span class="confbar"><i style="width:${(conf * 100).toFixed(0)}%;background:${css(confColor(conf))}"></i></span>`]);
  rows.push(['Shape', `${inf.count} spheres, radius ${inf.radius.toFixed(1)} nm`]);
  const prov = ty.provenance || {};
  for (const k of Object.keys(prov)) rows.push(['Source: ' + esc(k), esc(typeof prov[k] === 'string' ? prov[k] : JSON.stringify(prov[k]))]);
  if (idx != null) rows.push(['Instance', `#${idx} at ${instPos(idx).map((v) => v.toFixed(0)).join(', ')} nm`]);
  const full = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
  $('infoList').innerHTML = !S.simple ? full : plainRows(ty, inf).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('') +
    `<details class="more"><summary>Technical details</summary><dl>${full}</dl></details>`;
  S.selType = t; S.selIdx = idx;
  showRoutesFor(t);
  $('btnIsolate').classList.toggle('on', S.highlight === t);
  $('btnFocus').disabled = idx == null;
  panelGroup('paneInspect'); setPanel(true);
}
function showLipidInfo() {
  S.picked = 0; S.selType = null; S.selIdx = null;
  $('infoRoutes').hidden = true;
  const lf = leaflets();
  $('info').hidden = false;
  $('infoFn').hidden = false;
  $('infoFn').textContent = 'A sheet two lipids thick that seals the compartment. Oily tails face inward and water-loving heads face out, so ions and most molecules can only cross through proteins.';
  $('infoName').textContent = 'Lipid bilayer (procedural)';
  const cell = scene.json.cell || {};
  $('infoList').innerHTML = [
    ['Shown', `${fmt(lf.reduce((a, l) => a + l.count, 0))} head groups`],
    ['Full density', `${AREA_PER_LIPID} nm² per lipid per leaflet`],
    ['Thickness', `${cell.membrane_thickness || 4} nm`],
    ['Source', 'Generated in the viewer from scene.json cell geometry'],
  ].map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('');
  $('btnFocus').disabled = true;
}
function focusSelected() {
  if (!scene || S.selIdx == null) return;
  const p = instPos(S.selIdx), inf = scene.info[S.selType];
  if (scene.types[S.selType].clipOffset) {
    // A tunnel aimed at one chain would also clear its immediate partners.
    S.cut = null; S.highlight = -1;
    S.clip = S.slab = false;
    updateClipUI();
    const anchor = add(p,scene.types[S.selType].clipOffset);
    S.focus = [...anchor,25];
    $('btnIsolate').classList.remove('on');
    flyTo({target:anchor,dist:Math.max(52,fitFlat(10,15)),yaw:.12,pitch:.08});
    dirty = true;
    return;
  }
  S.highlight = S.selType;
  S.focus = [p[0], p[1], p[2], inf.radius * 2 + 15];
  S.cut = [p[0], p[1], p[2], inf.radius * 2.2 + 6];
  if (S.clip) { // make sure the cut keeps the focused molecule
    const sd = dot(p, clipNormal()), [lo, hi] = clipRange();
    if (sd < lo || sd > hi) { S.clipPos = S.slab ? sd : sd + inf.radius; updateClipUI(); }
  }
  $('btnIsolate').classList.add('on');
  // Fit the complete complex in portrait too. On desktop the old 10R
  // placed a human ribosome beyond the residue-detail threshold.
  const dist=inf.compact ? Math.max(inf.radius*6,fitFlat(inf.radius*1.2,inf.radius*1.2)) : inf.radius*10;
  flyTo({ target: p, dist: Math.max(40,dist) });
  dirty = true;
}
function selectType(t, near = cam.target) {
  // nearest instance of the type to the current view target
  let best = -1, bd = Infinity;
  const s = scene.typeStart[t], e = s + scene.typeCount[t], tg = near;
  for (let i = s; i < e; i++) {
    const d = Math.hypot(scene.inst[i * 8] - tg[0], scene.inst[i * 8 + 1] - tg[1], scene.inst[i * 8 + 2] - tg[2]);
    if (d < bd) { bd = d; best = i; }
  }
  if (best < 0) { showInfo(t, null); return; }
  if (scene.types[t].pairedOnly) enablePair();
  S.picked = best + 1;
  showInfo(t, best);
  focusSelected();
}
function clearSelection() {
  S.picked = 0; S.highlight = -1; S.focus = null; S.cut = null; S.selIdx = null; S.selType = null;
  $('info').hidden = true;
  dirty = true;
}

// ------------------------------------------------------------------------------------------------
// Input: mouse, touch, wheel, keyboard
// ------------------------------------------------------------------------------------------------
const ptrs = new Map();
let gesture = null, lastTap = null, tapTimer;
function orbit(dx, dy) {
  if (ANIM.playing) stopAnim();
  if (scene) scene.loopView=false;
  if (CT.on && !CT.paused) ctPause(true); // the visitor takes the controls
  cam.yaw -= dx * 0.006; cam.pitch = clamp(cam.pitch + dy * 0.006, -1.55, 1.55);
  cam.anim = null; dirty = true;
}
function pan(dx, dy) {
  if (ANIM.playing) stopAnim();
  if (scene) scene.loopView=false;
  if (CT.on && !CT.paused) ctPause(true); // the visitor takes the controls
  const k = 2 * cam.dist * Math.tan(cam.fov / 2) / canvas.clientHeight;
  cam.target = add(cam.target, add(scl(F.right, -dx * k), scl(F.up, dy * k)));
  cam.anim = null; dirty = true;
  S.cut = null; // panning leaves the focused molecule, so close the view tunnel
}
function zoom(f) {
  if (ANIM.playing) stopAnim();
  if (scene) scene.loopView=false;
  if (CT.on && !CT.paused) ctPause(true); // the visitor takes the controls
  cam.dist = clamp(cam.dist * f, 3, scene ? (scene.ctx ? Math.max(scene.ctx.R * 14,scene.vessel * 20) : (scene.json.overview?.radius || scene.bR) * 12) : 5000);
  cam.anim = null; dirty = true;
}
canvas.addEventListener('contextmenu', (e) => e.preventDefault());
canvas.addEventListener('pointerdown', (e) => {
  clearTimeout(tapTimer);
  canvas.focus();
  canvas.setPointerCapture(e.pointerId);
  ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (ptrs.size === 1) gesture = { x0: e.clientX, y0: e.clientY, t0: performance.now(), moved: 0, button: e.button, mod: e.shiftKey || e.ctrlKey || e.metaKey };
  else if (gesture) gesture.moved = 1e9; // multi-touch never counts as a click
  if (ptrs.size === 2) {
    const [a, b] = [...ptrs.values()];
    gesture.pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
  }
});
canvas.addEventListener('pointermove', (e) => {
  const p = ptrs.get(e.pointerId);
  if (!p || !gesture) return;
  const dx = e.clientX - p.x, dy = e.clientY - p.y;
  p.x = e.clientX; p.y = e.clientY;
  if (ptrs.size === 1) {
    gesture.moved += Math.abs(dx) + Math.abs(dy);
    if (gesture.button === 2 || gesture.button === 1 || gesture.mod) pan(dx, dy); else orbit(dx, dy);
  } else if (ptrs.size === 2 && gesture.pinch) {
    const [a, b] = [...ptrs.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y), mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
    if (d > 0 && gesture.pinch.d > 0) zoom(gesture.pinch.d / d);
    pan(mx - gesture.pinch.mx, my - gesture.pinch.my);
    gesture.pinch = { d, mx, my };
  }
});
function endPointer(e) {
  if (!ptrs.has(e.pointerId)) return;
  ptrs.delete(e.pointerId);
  if (gesture && ptrs.size === 0) {
    if (e.type==='pointerup' && gesture.moved < 6 && performance.now() - gesture.t0 < 600 && gesture.button === 0) {
      const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, now = performance.now();
      // double tap: two quick, still, one-finger taps at about the same spot (a pinch release never counts)
      const dbl = e.pointerType === 'touch' && lastTap && now - lastTap.t < 320 && Math.hypot(x - lastTap.x, y - lastTap.y) < 30;
      if (e.pointerType==='touch' && !dbl) {
        // Opening the inspector immediately would steal the second tap.
        const tapped=scene;
        lastTap={t:now,x,y};
        tapTimer=setTimeout(()=>{
          if (scene===tapped && lastTap) pickReq={x,y,fly:false};
          lastTap=null;
        },320);
      } else {
        lastTap=null;
        pickReq={x,y,fly:!!dbl};
      }
    } else lastTap = null;
    gesture = null;
  } else if (ptrs.size === 1 && gesture) {
    gesture.pinch = null;
  }
}
canvas.addEventListener('pointerup', endPointer);
canvas.addEventListener('pointercancel', endPointer);
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const d = e.deltaMode === 1 ? e.deltaY * 30 : e.deltaY;
  zoom(Math.exp(clamp(d, -300, 300) * 0.0012));
}, { passive: false });
// ------------------------------------------------------------------------------------------------
// Focus box: drag a rectangle; the view-aligned box behind it is drawn at residue detail.
// ------------------------------------------------------------------------------------------------
const FB = { box: null, drawing: false, drag: null, ready: false, inst: 0, spheres: 0,
  buf: null, vao: null, start: null, count: null };
const dummyTex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT, 1, 1, new Float32Array(4));
function setFocusDraw(on) {
  FB.drawing = on;
  document.body.classList.toggle('fbdraw', on);
  $('btnFocusBox').classList.toggle('on', on);
  if (on && scene?.authored && !scene.json.lods?.length) { notice('This illustration already shows its finest detail.'); return; }
  if (on && CT.on) ctEnd();
  if (on) notice('Drag a rectangle to focus on a region. Esc cancels.');
}
function ensureResidueDetail(quiet=false) {
  const owner=scene;
  if (owner.resTex) return Promise.resolve(true);
  if (owner.resLoading) return owner.resLoading;
  if (owner.authored) streamProgress(.84);
  owner.resLoading=loadResidueDetail(quiet).finally(()=>{
    owner.resLoading=null;
    if (owner===scene) {
      if (owner.authored && !navigating) streamProgress(null);
      dirty=true;
    }
  });
  return owner.resLoading;
}
async function loadResidueDetail(quiet) {
  const owner = scene;
  if (scene.resTex) return true;
  // Mobile retains the base illustration surfaces plus all molecular models.
  const lods = owner.json.lods || [];
  const l = (isMobile && lods.find(x => x.name === 'mobile_residue')) || lods.find(x => x.name === 'residue');
  if (!l || !sceneBase) { notice('This scene has no residue-level detail; the box raises coarse detail instead.'); return false; }
  if (!quiet) notice('Loading residue detail...');
  const buf = await fetchWithProgress(sceneBase + l.file, () => {});
  if (owner !== scene) return false;
  const a = new Float32Array(buf, 0, Math.floor(buf.byteLength / 20) * 5);
  const nS = a.length / 5;
  for (const t of owner.types) if (t.legacyTCR && t.lod?.[l.name]) orientLegacyTCR(a,...t.lod[l.name]);
  scene.resTex = shapeTexture(a);
  const tr = new Float32Array(scene.nt * 4);
  scene.resCount = new Int32Array(scene.nt);
  scene.focusPad = new Float32Array(scene.nt);
  scene.types.forEach((t, i) => {
    const r = t.lod?.[l.name];
    if (r && r[1] > 0 && r[0] + r[1] <= nS) {
      // A single illustrated shell spans many nanometers. Select it when
      // its bounds touch the box, even when its center falls outside.
      if (scene.json.illustration || scene.authored) scene.focusPad[i]=scene.info[i].radius;
      tr.set([r[0], r[1], 1, scene.focusPad[i]], i * 4);
      scene.resCount[i] = r[1];
    }
  });
  scene.typeRTex = floatTex(tr, scene.nt, 1024);
  return true;
}
function screenRay(px, py) { // direction (unnormalized, unit depth along fwd) through canvas pixel
  const W = canvas.clientWidth, H = canvas.clientHeight, ty = Math.tan(cam.fov / 2);
  const nx = (px / W) * 2 - 1, ny = 1 - (py / H) * 2;
  const X = (nx + F.shift) * ty * F.aspect, Y = (ny - (F.shiftY || 0)) * ty;
  return [F.fwd[0] + F.right[0] * X + F.up[0] * Y, F.fwd[1] + F.right[1] * X + F.up[1] * Y, F.fwd[2] + F.right[2] * X + F.up[2] * Y, X, Y];
}
async function makeFocusBox(x0, y0, x1, y1) {
  if (Math.abs(x1 - x0) < 12 || Math.abs(y1 - y0) < 12) return;
  // depth: in a whole cell, the surface or cut face under the box center; otherwise the orbit target's depth
  const illustration = inIllustration();
  const hit = scene?.ctx && !illustration ? rayCellHit((x0 + x1) / 2, (y0 + y1) / 2) : null;
  const envelope = illustration && !scene.reference && nearestVirus();
  const pixel = envelope && project(envelope.center);
  const aroundVirus = pixel && (x0-pixel[0])*(x1-pixel[0]) <= 0 && (y0-pixel[1])*(y1-pixel[1]) <= 0;
  const d0 = dot(sub(hit || (aroundVirus ? envelope.center : cam.target),F.eye),F.fwd);
  const a = screenRay(x0, y0), b = screenRay(x1, y1), m = screenRay((x0 + x1) / 2, (y0 + y1) / 2);
  let hx = Math.abs(b[3] - a[3]) / 2 * d0, hy = Math.abs(b[4] - a[4]) / 2 * d0;
  const maxHalf = RENDER.available ? 240 : 180;
  if (scene?.authored || (!illustration && scene?.ctx && Math.max(hx, hy) > maxHalf)) {
    const k = Math.min(1,(scene.authored ? 42 : maxHalf) / Math.max(hx, hy)); hx *= k; hy *= k;
    if (k<1) notice(`Building detail up to ${scene.authored ? 84 : maxHalf*2} nm across.`);
  }
  const hz = clamp((hx + hy) / 2, 15, scene && scene.ctx ? 80 : 150);
  const c = hit ? hit.slice() : [F.eye[0] + m[0] * d0, F.eye[1] + m[1] * d0, F.eye[2] + m[2] * d0];
  FB.box = { c, ax: [F.right.slice(), F.up.slice(), F.fwd.slice()], h: [hx, hy, hz] };
  FB.ready = false;
  setFocusDraw(false);
  S.focus = [c[0], c[1], c[2], Math.max(hx, hy, hz)];
  const fit = Math.max(hx / (Math.tan(cam.fov / 2) * F.aspect), hy / Math.tan(cam.fov / 2)) * 1.25 + hz;
  flyTo({ target: c, dist: clamp(fit, 10, cam.dist) }, 0.9);
  dirty = true;
  if (scene.json.receptor || (illustration && !scene.json.lods?.length)) {
    notice('Focused at the available model detail.');
  } else if (await ensureResidueDetail() && FB.box?.c === c) buildFocusList();
}
function buildFocusList() {
  const s = scene, P = s.inst, b = FB.box;
  FB.start = new Int32Array(s.nt); FB.count = new Int32Array(s.nt);
  const out = [];
  let sph = 0;
  for (let t = 0; t < s.nt; t++) {
    FB.start[t] = out.length;
    if (!s.resCount[t]) continue;
    if (S.clip && s.types[t].attachment) {
      const d=dot(s.types[t].attachment,clipNormal()),[lo,hi]=clipRange();
      if (d<lo || d>hi) continue;
    }
    const end = s.typeStart[t] + s.typeCount[t];
    for (let i = s.typeStart[t]; i < end; i++) {
      const dx = P[i * 8] - b.c[0], dy = P[i * 8 + 1] - b.c[1], dz = P[i * 8 + 2] - b.c[2];
      let inside = true;
      for (let k = 0; k < 3 && inside; k++) {
        const a = b.ax[k];
        if (Math.abs(dx * a[0] + dy * a[1] + dz * a[2]) >= b.h[k]+s.focusPad[t]) inside = false;
      }
      if (inside) out.push(i);
    }
    FB.count[t] = out.length - FB.start[t];
    sph += FB.count[t] * s.resCount[t];
  }
  if (!FB.buf) {
    FB.buf = gl.createBuffer();
    FB.vao = gl.createVertexArray();
    gl.bindVertexArray(FB.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, FB.buf);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribIPointer(0, 1, gl.UNSIGNED_INT, 0, 0);
    gl.vertexAttribDivisor(0, 1);
    gl.bindVertexArray(null);
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, FB.buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Uint32Array(out.length ? out : [0]), gl.DYNAMIC_DRAW);
  FB.inst = out.length; FB.spheres = sph; FB.ready = true;
  dirty = true;
  if (s.json.illustration) {
    notice(sph ? `Focus box · ${fmt(sph)} spheres including fine surface detail. Schematic groups remain illustrative.`
               : 'No finer models intersect the box. Try the particle or a spike.');
  } else notice(`Focus box: ${fmt(out.length)} molecules at residue detail.`);
  if (sph > 8e6) notice(`The box holds ${fmt(sph)} residue spheres; draw a smaller box if it is slow.`);
}
function focusBoxAt(c, half) { // a view-aligned focus box centered on a world point (tours, scripted views)
  FB.box = { c: c.slice(), ax: [F.right.slice(), F.up.slice(), F.fwd.slice()], h: [half, half, half] };
  FB.ready = false; S.focus = [c[0], c[1], c[2], half]; dirty = true;
  ensureResidueDetail().then((ok) => { if (ok && FB.box) buildFocusList(); });
}
function clearFocusBox() {
  if (scene?.receptorColors) {
    scene.receptorColors = false;
    updateTypeColors();
    $('landmarkNote').hidden = true;
  }
  FB.box = null; FB.ready = false; FB.inst = 0; FB.spheres = 0;
  S.focus = null; dirty = true;
  $('fbSvg').innerHTML = '';
}
function project(p) {
  const dx = p[0] - F.eye[0], dy = p[1] - F.eye[1], dz = p[2] - F.eye[2];
  const zv = dx * F.fwd[0] + dy * F.fwd[1] + dz * F.fwd[2];
  if (zv <= 0.01) return null;
  const xv = dx * F.right[0] + dy * F.right[1] + dz * F.right[2], yv = dx * F.up[0] + dy * F.up[1] + dz * F.up[2];
  const ty = Math.tan(cam.fov / 2);
  const nx = xv / zv / (ty * F.aspect) - F.shift, ny = yv / zv / ty + (F.shiftY || 0);
  return [(nx + 1) / 2 * canvas.clientWidth, (1 - ny) / 2 * canvas.clientHeight];
}
function drawFocusOverlay() {
  const svg = $('fbSvg');
  if (!FB.box) return;
  const b = FB.box, C = [];
  for (let i = 0; i < 8; i++) {
    const sx = i & 1 ? 1 : -1, sy = i & 2 ? 1 : -1, sz = i & 4 ? 1 : -1;
    C.push(project([0, 1, 2].map((k) => b.c[k] + b.ax[0][k] * b.h[0] * sx + b.ax[1][k] * b.h[1] * sy + b.ax[2][k] * b.h[2] * sz)));
  }
  const E = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];
  svg.innerHTML = E.filter(([i, j]) => C[i] && C[j]).map(([i, j]) =>
    `<line x1="${C[i][0].toFixed(1)}" y1="${C[i][1].toFixed(1)}" x2="${C[j][0].toFixed(1)}" y2="${C[j][1].toFixed(1)}"/>`).join('');
}
canvas.addEventListener('pointerdown', (e) => {
  if (!FB.drawing || !scene) return;
  e.stopImmediatePropagation(); e.preventDefault();
  canvas.setPointerCapture(e.pointerId);
  FB.drag = { id: e.pointerId, x0: e.offsetX, y0: e.offsetY };
  const r = $('fbRect'); r.hidden = false;
  Object.assign(r.style, { left: e.offsetX + 'px', top: e.offsetY + 'px', width: '0px', height: '0px' });
}, { capture: true });
canvas.addEventListener('pointermove', (e) => {
  if (!FB.drag || e.pointerId !== FB.drag.id) return;
  e.stopImmediatePropagation();
  const d = FB.drag, r = $('fbRect');
  Object.assign(r.style, { left: Math.min(d.x0, e.offsetX) + 'px', top: Math.min(d.y0, e.offsetY) + 'px',
    width: Math.abs(e.offsetX - d.x0) + 'px', height: Math.abs(e.offsetY - d.y0) + 'px' });
}, { capture: true });
const fbUp = (e) => {
  if (!FB.drag || e.pointerId !== FB.drag.id) return;
  e.stopImmediatePropagation();
  const d = FB.drag; FB.drag = null;
  $('fbRect').hidden = true;
  makeFocusBox(d.x0, d.y0, e.offsetX, e.offsetY).catch((err) => logError(String(err)));
};
canvas.addEventListener('pointerup', fbUp, { capture: true });
canvas.addEventListener('pointercancel', fbUp, { capture: true });
function nearestVirus() {
  const env = scene.json.membranes.find(m => m.id === 'envelope');
  if (!env || !inIllustration()) return env;
  const centers = [env.center,scene.json.fusion_center,scene.json.assembly_center].filter(Boolean);
  const center = centers.reduce((a,b)=>len(sub(a,cam.target)) < len(sub(b,cam.target)) ? a : b);
  return {...env,center};
}
$('btnFocusVirus').onclick = () => {
  const env = nearestVirus();
  if (!env) return;
  if (CT.on) ctEnd();
  setFocusDraw(false);
  const cut = inIllustration() && !scene.reference && S.clip;
  scene.reference = false;
  applyCompartments();
  S.clip = cut; S.slab = false; S.clipAxis = 'z'; S.clipPos = 0;
  updateClipUI();
  const h = env.radius+24, c = env.center.slice();
  // Include the full receptor at the base of the attached virion.
  if (env.id==='envelope' && c[0]===0 && !atAssembly()) c[1] = h;
  $('landmarkNote').textContent = 'Focus adds side-chain centers to resolved spike and ACE2 models, plus finer texture on illustrated structures.';
  $('landmarkNote').hidden = false;
  for (const b of $('landmarks').children) b.setAttribute('aria-pressed','false');
  const box = FB.box = {c, ax:[[1,0,0],[0,1,0],[0,0,1]], h:[h,h+5,h]};
  FB.ready = false; S.focus = [...c,h];
  ensureResidueDetail().then(ok=>{ if (ok && FB.box===box) buildFocusList(); }).catch(e=>logError(String(e)));
  flyTo({target:c,dist:fitFlat(h*1.2,h*1.2)+h,yaw:0,pitch:0});
  dirty = true;
};
$('btnFocusBox').addEventListener('click', () => setFocusDraw(!FB.drawing));
$('btnFocusClear').addEventListener('click', () => { setFocusDraw(false); clearFocusBox(); });

// ------------------------------------------------------------------------------------------------
// Render on PC: only when this page is served by scripts/render_server.py (never in the public edition).
// ------------------------------------------------------------------------------------------------
const RENDER = { available: false, job: null };
async function detectRenderServer() {
  if (window.HOLOCYTE_EDITION === 'public') { $('btnSuggest').hidden = false; return; }
  try {
    const r = await fetch('/api/ping', { cache: 'no-store' });
    const j = r.ok ? await r.json() : null;
    if (j && j.ok && j.blender) { RENDER.available = true; RENDER.snapshot = !!j.snapshot;
      RENDER.movies=!!j.movies;
      $('movieHDRow').hidden=isMobile;
      $('moviePC').hidden=!RENDER.movies || !!ANIM.route;
      $('renderHint').textContent = 'PC renders use the full view with the panel closed. ' + (j.snapshot ? 'Close sections include loaded molecules and lipid heads. Up to 480 nm across for auto detail. A drawn box takes priority. Contact overlays, surroundings and imported proteins stay in the browser.' : 'Packed region only. Restart the PC render server to include streamed close-ups.');
      $('renderSec').hidden = false; pollJobs(true); }
    if (j && j.ok) $('btnSuggest').hidden = false;
  } catch (e) { /* static hosting or artifact: no render server */ }
}
// "Suggest a cell": suggestions go to the hosting server (public site gate or the PC server), never elsewhere
function suggestAvailable() { return window.HOLOCYTE_EDITION === 'public' || RENDER.available; }
$('btnSuggest').addEventListener('click', () => { $('suggest').hidden = false; $('sgMsg').textContent = ''; $('sgName').focus(); });
$('sgClose').addEventListener('click', () => { $('suggest').hidden = true; });
$('suggest').addEventListener('click', (e) => { if (e.target.id === 'suggest') $('suggest').hidden = true; });
$('sgForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const body = { kind: $('sgKind').value, name: $('sgName').value, use: $('sgUse').value, details: $('sgDetails').value,
    contact: $('sgContact').value, website: $('sgWebsite').value, scene: (sceneBase || '').replace(/^\.\//, ''), viewer: VIEWER_VERSION };
  $('sgSend').disabled = true;
  try {
    const r = await fetch('/api/requests', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    $('sgMsg').textContent = j.message || (r.ok ? 'Thanks!' : 'Could not send it right now.');
    if (r.ok) { $('sgName').value = ''; $('sgUse').value = ''; $('sgDetails').value = ''; setTimeout(() => { $('suggest').hidden = true; }, 1600); }
  } catch (err) { $('sgMsg').textContent = 'Could not send it right now.'; }
  $('sgSend').disabled = false;
});
// Only the local renderer advertises snapshot support. Capture the same sorted
// transforms and carved leaflet buffers that are currently in the close-up.
function renderSnapshot(movie=false) {
  const s=scene, authored=s.authored;
  if (!RENDER.snapshot || cam.dist>480 || !(authored || s.ctx)) return null;
  if (cam.anim || STREAM.busy || DYN.on) throw Error('Pause dynamics and let this view finish loading first.');
  if (authored ? !s.crowd : (!STREAM.c || STREAM.empty)) return null;
  if (!authored && len(sub(FB.box?.c || cam.target,STREAM.c))>STREAM.R)
    throw Error('Wait for the new molecular neighborhood to load.');
  const encode=a=>{
    const b=new Uint8Array(a.buffer,a.byteOffset,a.byteLength), chunks=[];
    for (let i=0;i<b.length;i+=16384) chunks.push(String.fromCharCode(...b.subarray(i,i+16384)));
    return btoa(chunks.join(''));
  };
  const transforms=new Float32Array(Math.min(s.n,90000)*8), heads=new Float32Array(400000*4);
  // The host stream spans multiple landmarks, but a PC clip orbits one.
  // Bound the snapshot around that target, including its off-axis margins.
  const local=s.json.illustration==='lung' && (movie || s.n>90000) && !FB.box;
  const c=local?cam.target:authored?s.crowd:STREAM.c;
  const extent=movie?Math.max(...ANIM.keys.map(k=>k.dist)):cam.dist;
  const R=local?Math.min(STREAM.R,Math.max(106,extent*1.16)):authored?s.crowdRadius:STREAM.R;
  const within=(a,i,r)=>Math.hypot(a[i]-c[0],a[i+1]-c[1],a[i+2]-c[2])<=R+r;
  const [lo,hi]=clipRange(), n=clipNormal();
  const tooLarge=()=>{throw Error('Too much detail for one PC render. Zoom in or reduce quality.');};
  let m=0,h=0;
  const cut=[];
  for (let t=0;t<s.nt;t++) {
    if (t>=s.json.packedTypeCount || s.hiddenTypes?.[4*t] || s.skipped?.[t]) continue;
    if (authored && layerCode(s.types[t])===6) cut.push(t);
    const end=s.typeStart[t]+s.typeCount[t];
    for (let i=s.typeStart[t];i<end;i++) {
      const j=8*i;
      if ((!movie && s.mArr[i]<0) || !within(s.inst,j,s.info[t].radius)) continue;
      if (m>=transforms.length) tooLarge();
      transforms.set(s.inst.subarray(j,j+8),m); m+=8;
    }
  }
  if (S.lipids) {
    const old=gl.getParameter(gl.ARRAY_BUFFER_BINDING);
    try {
      const sets=authored?[s.shaft]:[lipidSet2(),...(s.mem2?.stream||[])];
      for (const ls of sets) {
        if (!ls?.count) continue;
        const a=ls.data || new Float32Array(ls.count*7);
        if (!ls.data) { gl.bindBuffer(gl.ARRAY_BUFFER,ls.vbo); gl.getBufferSubData(gl.ARRAY_BUFFER,0,a); }
        for (let j=0,end=visibleLipidCount(ls)*7;j<end;j+=7) {
          if (!within(a,j,2)) continue;
          const d=a[j]*n[0]+a[j+1]*n[1]+a[j+2]*n[2];
          if (S.clip && (d<lo || d>hi)) continue;
          if (h>=heads.length) tooLarge();
          const k=3*a[j+6], byte=i=>Math.round(clamp(ls.pal[k+i],0,1)*255);
          heads[h++]=a[j]; heads[h++]=a[j+1]; heads[h++]=a[j+2];
          heads[h++]=byte(0)*65536+byte(1)*256+byte(2);
        }
      }
    } finally { gl.bindBuffer(gl.ARRAY_BUFFER,old); }
  }
  if (!m && !h) throw Error('Wait for the molecular neighborhood to load.');
  return {instances:encode(transforms.subarray(0,m)),heads:encode(heads.subarray(0,h)),
    center:Array.from(c),radius:R,cut,loop:!!s.loopView};
}
function renderPayload(movie=false) {
  const W = canvas.clientWidth, H = canvas.clientHeight, opt = $('rRes').value;
  let w = W * 2, h = H * 2;
  if (opt !== 'view') { w = +opt; h = Math.round(w * H / W); }
  const sc = Math.min(1, Math.sqrt(3840 * 2160 / (w * h)));
  w = Math.round(w * sc); h = Math.round(h * sc);
  let b = FB.box;
  const lods = scene.json.lods || [];
  const detail = lods.some(l=>l.name==='atom') ? 'atom' : 'residue';
  if (!b && (movie || S.clip) && $('autoDetail').checked && lods.length) {
    const hy = cam.dist * Math.tan(cam.fov/2), hx = hy * F.aspect;
    // The unshifted optical axis meets the focal plane at the orbit target.
    if (Math.max(hx,hy)<=240) b = {c:cam.target, ax:[F.right,F.up,F.fwd], h:[hx,hy,80]};
  }
  const sceneName = (sceneBase || './scene/').replace(/^\.\//, '').replace(/\/$/, '') || 'scene';
  return {
    scene: sceneName, snapshot:renderSnapshot(movie),
    camera: { position: F.eye, target: cam.target, up: F.up, fov_deg: cam.fov * 180 / Math.PI, shift_x: 0, shift_y: 0 },
    width: w, height: h, samples: +$('rSamples').value, style: $('rStyle').value, lipids: S.lipids !== false,
    clip: { enabled: !!S.clip, normal: clipNormal(), range: clipRange(), whole_molecules: !!S.whole },
    focus_box: b ? { center: b.c, axes: b.ax, half: b.h, detail } : null,
  };
}
async function queuePCRender(frameCount = 0) {
  if (!RENDER.available || !scene) return;
  const movie = frameCount > 0;
  const button = $(movie ? 'movieRender' : 'btnRender');
  const status = $(movie ? 'movieStatus' : 'rStatus');
  const wasOpen = !$('panel').classList.contains('collapsed');
  const owner = scene;
  button.disabled = true;
  try {
    if (wasOpen) {
      setPanel(false);
      // Let the viewer rebuild its visible molecule list without the panel
      // before renderSnapshot reads it. The exported lens is always centered.
      await new Promise(requestAnimationFrame);
      if (scene !== owner) throw Error('The scene changed. Choose the view again.');
    }
    const payload = renderPayload(movie);
    if (movie) {
      if (scene.authored && !payload.snapshot) throw Error('No loaded geometry for this clip.');
      payload.width -= payload.width % 2;
      payload.height -= payload.height % 2;
      payload.frames = Array.from({length:frameCount}, (_,i) => {
        const k = sampleKeys(i*(ANIM.keys.length-1)/(frameCount-1));
        return {position:camEye(k), target:k.target};
      });
      payload.camera = {...payload.camera, ...payload.frames[0], up:[0,1,0]};
    }
    const r = await fetch('/api/render', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    status.textContent = movie ? 'Queued '+frameCount+' frames. Download the MP4 from Renders on PC.'
      : 'Queued. You can keep exploring or switch cells. The Renders tray shows progress.';
    RENDER.seen.add(j.job);
    setTrayHidden(false);
    $('rtray').classList.remove('min');
    pollJobs(true);
  } catch (e) {
    status.textContent = 'Render failed: ' + String(e.message || e).slice(0, 300);
    if (wasOpen && $('panel').classList.contains('collapsed')) {
      setPanel(true);
      status.scrollIntoView({block:'nearest'});
    }
  } finally {
    button.disabled = false;
  }
}
// background render jobs: a floating tray with previews, progress, cancel and view
RENDER.seen = new Set(); RENDER.done = new Set(); RENDER.timer = null;
async function pollJobs(force) {
  if (!RENDER.available) return;
  let jobs = [];
  try { jobs = await (await fetch('/api/jobs', { cache: 'no-store' })).json(); } catch (e) { return; }
  const tray = $('rtray');
  if (!RENDER.jobs && !jobs.some(j => j.status === 'queued' || j.status === 'running')) tray.classList.add('min');
  RENDER.jobs = jobs;
  tray.hidden = !jobs.length || localStorage.getItem('holocyte-rtray-hidden') === '1';
  $('rtrayClear').hidden = !jobs.some((j) => j.status !== 'queued' && j.status !== 'running');
  $('rtrayList').innerHTML = jobs.slice(0, 8).map((j) => {
    const img = j.image || j.preview;
    const active = j.status === 'queued' || j.status === 'running';
    return `<div class="rjob ${esc(j.status)}">
      ${img ? `<img src="${esc(img)}?v=${j.image ? 'f' : 'p'}" alt="" data-open="${esc(img)}">` : '<div class="rthumb"></div>'}
      <div class="rmeta"><b>${esc(j.scene || 'scene')}</b> <span>${esc(j.size || '')}</span>
        <div class="rbar"><i style="width:${Math.round((j.progress || 0) * 100)}%"></i></div>
        <small>${esc(j.status === 'done' ? 'Done' : j.status === 'cancelled' ? 'Cancelled' : j.message || j.status)}</small></div>
      ${active ? `<button data-cancel="${esc(j.job)}">Cancel</button>` : j.video ? `<a href="${esc(j.video)}" download="holocyte-${esc(j.job)}.mp4">MP4 ↓</a>` : img ? `<button data-open="${esc(img)}">View</button>` : ''}
      ${active ? '' : `<button class="rdel" data-del="${esc(j.job)}" title="Delete this render from the PC" aria-label="Delete">×</button>`}
    </div>`;
  }).join('');
  for (const j of jobs) {
    if (j.status === 'done' && RENDER.seen.has(j.job) && !RENDER.done.has(j.job)) {
      RENDER.done.add(j.job);
      notice('Render finished. Open it from the Renders tray.');
    }
  }
  const anyActive = jobs.some((j) => j.status === 'queued' || j.status === 'running');
  clearTimeout(RENDER.timer);
  RENDER.timer = setTimeout(pollJobs, anyActive ? 1500 : 10000);
}
$('rtrayList').addEventListener('click', async (e) => {
  const c = e.target.closest('[data-cancel]'), o = e.target.closest('[data-open]'), d = e.target.closest('[data-del]');
  if (d) { await fetch(`/api/render/${d.dataset.del}/delete`, { method: 'POST' }); pollJobs(true); }
  else if (c) { await fetch(`/api/render/${c.dataset.cancel}/cancel`, { method: 'POST' }); pollJobs(true); }
  else if (o) showRender(o.dataset.open);
});
$('rtrayToggle').addEventListener('click', () => $('rtray').classList.toggle('min'));
const setTrayHidden = (h) => { localStorage.setItem('holocyte-rtray-hidden', h ? '1' : '0'); $('rtray').hidden = h || !(RENDER.jobs || []).length; };
$('rtrayHide').addEventListener('click', () => { setTrayHidden(true); notice('Renders tray hidden. Reopen it with Show renders in the panel.'); });
$('btnRenders').addEventListener('click', () => { setTrayHidden(false); $('rtray').classList.remove('min'); if (!(RENDER.jobs || []).length) notice('No renders yet.'); });
$('rtrayClear').addEventListener('click', async () => {
  const n = (RENDER.jobs || []).filter((j) => j.status !== 'queued' && j.status !== 'running').length;
  if (!n || !confirm(`Delete ${n} finished render${n > 1 ? 's' : ''} from the PC? Running jobs are kept.`)) return;
  await fetch('/api/jobs/clear', { method: 'POST' });
  pollJobs(true);
});
function showRender(url) {
  $('rvImg').src = url + '?t=' + Date.now();
  $('rvOpen').href = url;
  $('rvInfo').textContent = 'Rendered on PC with Cycles';
  $('renderView').hidden = false;
}
$('btnRender').addEventListener('click', () => queuePCRender());
$('rvClose').addEventListener('click', () => { $('renderView').hidden = true; });

// ------------------------------------------------------------------------------------------------
// Dynamic labels: compartments when far, visible molecules when near; decluttered, fading, clickable.
// Visibility comes from a downsampled read of the molecule-ID buffer, so labels never point at
// hidden molecules.
// ------------------------------------------------------------------------------------------------
const LB = { due: false, timer: 0, w: 0, h: 0, tex: null, fb: null, buf: null, vis: null, live: new Map(), anchors: new Map(), molIdx: new Map(), offs: new Map() };
// Use a visible sample from the actual object, including hollow shells whose centroid
// can be behind another molecule. Prefer the nearest sample to the visible centroid.
function bindingCloseup() {
  return scene?.json.illustration === 'lung' && cam.dist < 110 && len(sub(cam.target,[0,18,0])) < 32;
}
function infectionOverlay() {
  return S.labelMode === 'infection' || (S.labelMode === 'auto' && bindingCloseup());
}
function infectionLabels(vis,sx,sy) {
  const names = new Map([
    ['ACE2 1','ACE2 dimer'],['ACE2 2','ACE2 dimer'],
    ['ACE2','ACE2'], ['Released viral RNA','RNA release'], ['Fusion pore','Fusion pore'], ['Fusing envelope','Viral envelope'],
    ['Host membrane','Host membrane'], ['Packaged RNA','Packaged RNA'], ['Transport vesicle','Transport vesicle'],
    ['Bound spike A','Bound spike'], ['Bound spike B','Bound spike'], ['Bound spike C','Bound spike'],
    ['Spike trimer','Spike trimer'], ['Genomic RNA','Genomic RNA'], ['Nucleoprotein clusters','Nucleoprotein'],
    ['80S ribosome (human)','Translation · 80S'], ['Viral RNA','Viral RNA'], ['Growing protein','Growing protein'],
    ['Assembling particle','Budding particle'], ['Secretory membrane (ERGIC)','ER–Golgi membrane'],
    ['Golgi cisterna','Golgi'], ['M protein','M protein'], ['E protein','E protein'], ['Apical glycocalyx','Glycocalyx']
  ]);
  const selected = new Map();
  for (const [id,[n,x,y]] of vis) {
    const text = id === VIRAL_LIPID_ID ? 'Viral envelope' : names.get(scene.types[scene.typeOf[id-1]]?.name);
    if (!text || n<3 || n <= (selected.get(text)?.n || 0)) continue;
    selected.set(text,{id,n,x:x/n,y:y/n,text,key:'infection'+text,kind:'comp',best:Infinity,pri:text==='ACE2 dimer' ? 1e6 : Math.sqrt(n)});
  }
  const byId = new Map([...selected.values()].map(v => [v.id,v]));
  for (let y=0; y<LB.h; y++) for (let x=0; x<LB.w; x++) {
    const obj = byId.get(LB.buf[4*(y*LB.w+x)]);
    if (!obj) continue;
    const u=(x+.5)*sx, v=(LB.h-y-.5)*sy;
    // Favor the visible rim on a cut envelope instead of its far interior wall.
    const rim = obj.id===VIRAL_LIPID_ID && S.clip ? Math.sqrt(obj.n*sx*sy/Math.PI) : 0;
    const d=(u-obj.x-rim)**2+(v-obj.y)**2;
    if (d<obj.best) { obj.best=d; obj.screen=[u,v]; }
  }
  return [...selected.values()];
}
function invalidateLabels() {
  // A fixed layer uses a screen anchor. It cannot move from one soma
  // to the other or survive the replacement of the instance buffer.
  for (const node of LB.live.values()) node.remove();
  LB.live.clear(); LB.anchors.clear(); LB.molIdx.clear();
  LB.vis=null; LB.comp=null; LB.want=[]; LB.infection=[];
  LB.due=S.labelMode!=='off' || !!scene?.authored;
  $('lblSvg').innerHTML='';
}
function readLabelIds() {
  LB.due = false;
  const f = 8, w = Math.max(1, Math.floor(RT.w / f)), h = Math.max(1, Math.floor(RT.h / f));
  if (LB.w !== w || LB.h !== h) {
    if (LB.tex) { gl.deleteTexture(LB.tex); gl.deleteFramebuffer(LB.fb); }
    LB.tex = makeTex(gl.R32UI, gl.RED_INTEGER, gl.UNSIGNED_INT, w, h);
    LB.fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, LB.fb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, LB.tex, 0);
    LB.w = w; LB.h = h; LB.buf = new Uint32Array(w * h * 4);
  }
  gl.bindFramebuffer(gl.READ_FRAMEBUFFER, RT.gfb);
  gl.readBuffer(gl.COLOR_ATTACHMENT2);
  gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, LB.fb);
  gl.drawBuffers([gl.COLOR_ATTACHMENT0]);
  gl.blitFramebuffer(0, 0, RT.w, RT.h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
  gl.bindFramebuffer(gl.FRAMEBUFFER, LB.fb);
  gl.readBuffer(gl.COLOR_ATTACHMENT0);
  gl.readPixels(0, 0, w, h, gl.RGBA_INTEGER, gl.UNSIGNED_INT, LB.buf);
  gl.bindFramebuffer(gl.FRAMEBUFFER, RT.gfb);
  // visible pixels per instance, with their screen centroid (CSS px), and per compartment
  const vis = new Map(), sx = canvas.clientWidth / w, sy = canvas.clientHeight / h;
  const comp = new Map();
  let total = 0;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const id = LB.buf[(y * w + x) * 4];
    if (!id) continue;
    total++;
    const px = (x + 0.5) * sx, py = (h - y - 0.5) * sy;
    const key = id === VIRAL_LIPID_ID ? 'mem:envelope' : id === LIPID_ID ? 'mem:lipid' : id >= MESO_BASE ? 'ctx:' + (scene.ctx ? scene.ctx.names[id - MESO_BASE] : '') : compKeyOf(scene.typeOf[id - 1]);
    let c = comp.get(key); if (!c) comp.set(key, c = { n: 0, sx: 0, sy: 0, pts: [] });
    c.n++; c.sx += px; c.sy += py;
    if (scene.loopView && key.startsWith('Plasmid') || ((x * 7 + y * 13) & 3) === 0) c.pts.push([px, py, id]); // fixed subsample: same view, same anchors
    if (id === LIPID_ID) continue;
    let v = vis.get(id); if (!v) vis.set(id, v = [0, 0, 0]);
    v[0]++; v[1] += px; v[2] += py;
  }
  if (infectionOverlay()) LB.infection = infectionLabels(vis,sx,sy);
  LB.vis = vis;
  LB.comp = comp; LB.total = total;
  if ((scene.authored || scene.json.illustration) && !CT.on) updateLegend();
}
function labelText(ty) {
  const st = ty.structure || {}, conf = ty.confidence;
  const short = (ty.gene || (ty.name || '').replace(/\(.*?\)/g, '').trim()).slice(0, 28);
  switch (S.labelMode) {
    case 'function': return (ty.category || 'other').replace(/^./, (c) => c.toUpperCase()) + ' · ' + short;
    case 'structure': {
      const source = st.source?.startsWith('AlphaFold DB') ? 'AF' : st.source || '?';
      const label = [source, st.id].filter(Boolean).join(' ');
      const evidence = st.iptm ? 'ipTM '+st.iptm : conf?.toFixed(2);
      return evidence ? label+' · '+evidence : label;
    }
    case 'abundance':
      if (ty.tileCopies) return `${short} · ${ty.tileCopies} per ${scene.json.templates.cytosol.tile_nm} nm cube`;
      if (ty.budget) return short+' · '+ty.copies+' per local sample';
      return ty.copies == null ? short : `${short} · ${Math.round(ty.copies).toLocaleString()} copies`;
    default: return short;
  }
}
const COMP_NAMES = {
  cytoplasm: 'Cytoplasm', cytosol: 'Cytosol', nucleoid: 'Nucleoid', 'dna': 'Chromosomal DNA', ribosome: 'Ribosomes',
  attachment_organelle: 'Attachment organelle', attachment_organelle_membrane: 'Attachment organelle',
  membrane_peripheral: 'Membrane (inner face)', surface: 'Cell surface', lipoprotein: 'Surface lipoproteins',
  extracellular: 'Extracellular space', cortex: 'Actin cortex', nucleus: 'Nucleoplasm', chromatin: 'Chromatin', er_lumen: 'ER lumen', mito_matrix: 'Mitochondrial matrix',
  mito_ims: 'Intermembrane space', pm_inner: 'Plasma membrane (inner face)', gpi_anchored: 'Plasma membrane',
  glycolipid: 'Plasma membrane', filament: 'Cytoskeleton',
  'mem:cell': 'Cell membrane', 'mem:pm': 'Plasma membrane', 'mem:er': 'ER membrane', 'mem:er1': 'ER membrane', 'mem:er2': 'ER membrane',
  'mem:mito_outer': 'Mitochondrial outer membrane', 'mem:mito_inner': 'Mitochondrial inner membrane', 'mem:lipid': 'Membrane', 'mem:envelope':'Viral envelope',
};
function compKeyOf(t) {
  if (t == null || t < 0) return '?';
  const ty = scene.types[t], inf = scene.info[t];
  if (ty.crowd || ty.localRole) return ty.gene || ty.name;
  if (ty.kind === 'dna') return 'dna';
  if (ty.kind === 'filament' && ty.compartment === 'extracellular') return 'extracellular';
  if (ty.membrane) return 'mem:' + ty.membrane;
  if (inf.inPlane && !scene.json.membranes) return ty.compartment === 'lipoprotein' || ty.compartment === 'surface' ? ty.compartment : 'mem:cell';
  return ty.display_group || ty.compartment || '?';
}
function compName(key) {
  if (key.startsWith('ctx:')) return key.slice(4);
  const j = scene.json;
  const fromScene = (j.compartments || []).find((c) => c.id === key);
  if (fromScene) return fromScene.name;
  return COMP_NAMES[key] || key.replace(/^mem:/, '').replace(/_/g, ' ');
}
// Compartment labels from what is actually on screen: one per compartment covering enough of the
// view, anchored on a visible molecule near the middle of its visible area (for a membrane seen as
// a ring in a cross-section, that is a point on the ring).
function compartmentLabels() {
  if (!LB.comp || !LB.total) return [];
  const out = [], seen = new Set();
  const lipidOnly = ![...LB.comp.keys()].some((k) => k.startsWith('mem:') && k !== 'mem:lipid');
  const ranked = [...LB.comp.entries()].sort((a, b) => b[1].n - a[1].n);
  for (const [key, c] of ranked) {
    if (scene.loopView && !key.startsWith('Plasmid')) continue;
    const thin = scene.loopView || key.startsWith('mem:') || key === 'er_lumen' || key === 'mito_ims'; // thin in any section
    if (key === '?' || c.n < LB.total * (scene.loopView ? .0001 : thin ? 0.003 : 0.015)) continue;
    if (key === 'mem:lipid' && !lipidOnly) continue;
    const name = compName(key);
    if (seen.has(name)) continue;
    seen.add(name);
    const cx = c.sx / c.n, cy = c.sy / c.n;
    let best = null, bd = 1e18;
    for (const p of c.pts) { const d = (p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] === LIPID_ID ? 400 : 0); if (d < bd) { bd = d; best = p; } }
    if (!best) continue;
    // stickiness: keep the previous anchor while it is still visible in this compartment and near the middle
    const prev = LB.anchors.get(name);
    if (prev) {
      let still = null, sd = 1e18;
      for (const p of c.pts) {
        if (p[2] !== prev[2]) continue;
        const d = Math.hypot(p[0] - prev[0], p[1] - prev[1]);
        if (d < sd) { sd = d; still = p; }
      }
      // molecules: same molecule anywhere; area anchors (lipids, cell-scale context): the same spot
      if (still && (prev[2] >= MESO_BASE || prev[2] === LIPID_ID) && sd > 12) still = null;
      const W = canvas.clientWidth;
      if (still && Math.hypot(still[0] - cx, still[1] - cy) < 0.3 * W) best = still;
    }
    LB.anchors.set(name, best);
    const L = { key: 'c:' + name, text: name, pri: 1 + c.n / LB.total, kind: 'comp' };
    if (!scene.info[scene.typeOf[best[2]-1]]?.fixedLayer && best[2] !== LIPID_ID && best[2] < MESO_BASE) L.idx = best[2] - 1; else L.screen = [best[0], best[1]];
    out.push(L);
    if (out.length >= (isMobile ? 6 : 9)) break;
  }
  return out;
}
function chooseLabels() {
  const mode = PW.set && S.labelMode !== 'off' ? 'molecules' : S.labelMode, out = [];
  if (mode === 'off' || !scene) return out;
  const lung = scene.json.illustration === 'lung';
  if (lung && infectionOverlay() && !PW.set) {
    if (cam.dist > 2400) return [{key:'site',text:'Infection site',pos:[0,100,0],pri:10,kind:'comp'}];
    return LB.infection || [];
  }
  const far = scene.authored || (lung ? cam.dist > 2400 : cam.dist > scene.bR * .9);
  if (mode === 'compartments' || (mode === 'auto' && far)) out.push(...compartmentLabels());
  if (mode !== 'compartments' && !(mode === 'auto' && far) && LB.vis) {
    // best visible instance per type, ranked by visible area, near the screen center first
    const per = new Map(), cx = canvas.clientWidth * (0.5 - F.shift / 2), cy = canvas.clientHeight * (0.5 - (F.shiftY || 0) / 2);
    for (const [id, v] of LB.vis) {
      const idx = id - 1;
      if (idx < 0 || idx >= scene.n || v[0] < 4) continue;
      const t = scene.typeOf[idx];
      if (mode === 'auto' && scene.environment==='synapse' && ['Target cell','cytosol','cortex'].includes(scene.types[t].compartment)) continue;
      if (mode === 'auto' && lung && scene.types[t].compartment === 'cytosol' &&
          scene.types[t].structure?.id !== '6QZP') continue;
      if (PW.set && !PW.set.has(t)) continue; // pathway view: name only its members
      const d = Math.hypot(v[1] / v[0] - cx, v[2] / v[0] - cy) / Math.max(cx, cy);
      const score = v[0] * (1.2 - Math.min(1, d));
      const p = per.get(t);
      if (!p) per.set(t, { t, idx, score, area: v[0] }); else { p.area += v[0]; if (score > p.score) { p.score = score; p.idx = idx; } }
    }
    const max = lung && mode === 'auto' ? (isMobile ? 3 : 5) : isMobile ? 6 : 12;
    const ranked = [...per.values()].sort((a, b) => b.area - a.area).slice(0, max);
    const named = new Set();
    for (const r of ranked) {
      if (lung && mode === 'auto') {
        const name = scene.types[r.t].name;
        if (named.has(name)) continue;
        named.add(name);
      }
      const prevIdx = LB.molIdx.get(r.t);
      const idx = prevIdx != null && LB.vis.has(prevIdx + 1) && LB.vis.get(prevIdx + 1)[0] >= 4 ? prevIdx : r.idx;
      LB.molIdx.set(r.t, idx);
      out.push({ key: 't' + r.t, t: r.t, idx, pri: r.area, kind: 'mol' });
    }
  }
  if (S.selIdx != null && S.selType != null) out.push({ key: 't' + S.selType, t: S.selType, idx: S.selIdx, pri: 1e9, kind: 'sel' });
  return out;
}
function updateLabels(dt) {
  const layer = $('labels');
  LB.timer += dt;
  if (scene?.json.illustration)
    $('infectionLabels').setAttribute('aria-pressed', String(S.labelMode === 'infection'));
  if (!infectionOverlay() && LB.timer > 0.4) { LB.timer = 0; LB.due = (S.labelMode !== 'off' || ((scene?.authored || scene?.json.illustration) && !CT.on && !$('flegend').hidden)) && !document.body.classList.contains('noui'); LB.want = chooseLabels(); }
  const want = CT.on && scene?.authored ? [] : LB.want || [];
  const keep = new Set();
  // keep labels clear of on-screen controls (quick bar, panel button, title, legend)
  const placed = [];
  for (const id of ['qbar', 'stats', 'panelToggle', 'flegend', 'scaleBar', 'ver', 'rtray', 'panel', 'ctour']) {
    const el = $(id);
    if (!el || el.hidden || el.classList.contains("collapsed")) continue;
    const r = el.getBoundingClientRect();
    if (r.width) placed.push([r.left - 4, r.top - 4, r.width + 8, r.height + 8]);
  }
  { const r = document.querySelector('#hud h1').getBoundingClientRect(); if (r.width) placed.push([r.left, r.top, r.width + 8, r.height + 26]); }
  const W = canvas.clientWidth, H = canvas.clientHeight;
  const lines = [];
  for (const L of [...want].sort((a, b) => b.pri - a.pri)) {
    const a = L.screen ? L.screen : project(L.idx != null ? instPos(L.idx) : L.pos);
    if (!a || a[0] < 0 || a[1] < 0 || a[0] > W || a[1] > H) continue;
    let el = LB.live.get(L.key);
    if (!el) {
      el = document.createElement('div');
      el.className = 'tag3d ' + L.kind;
      if (L.t != null) { el.dataset.t = L.t; el.addEventListener('click', () => selectType(+el.dataset.t)); }
      layer.appendChild(el); LB.live.set(L.key, el);
      el.style.opacity = '0';
    }
    const text = L.kind === 'comp' ? L.text : labelText(scene.types[L.t]);
    if (el.textContent !== text) el.textContent = text;
    if (S.labelMode === 'structure' && L.t != null) el.style.borderColor = css(confColor(scene.types[L.t].confidence ?? 1));
    else el.style.borderColor = '';
    const w = el.offsetWidth || text.length * 7 + 16, h = el.offsetHeight || 22;
    const base = L.kind === 'comp' ? [[-w / 2, -h - 16], [-w / 2, 16], [18, -h / 2], [-w - 18, -h / 2]] : [[18, -h - 14], [-w - 18, -h - 14], [18, 14], [-w - 18, 14]];
    // Keep the binding interface visible between the callouts.
    if (L.screen && bindingCloseup()) {
      const gap = clamp(H * .16, 56, 160);
      base.unshift([gap, -h / 2], [-w - gap, -h / 2]);
    }
    const offs = base.slice();
    let ok = null;
    const pk = LB.offs.get(L.key);
    if (pk != null && pk < offs.length) offs.unshift(offs.splice(pk, 1)[0]);
    for (const [ox, oy] of offs) {
      const r = [a[0] + ox, a[1] + oy, w, h];
      if (r[0] < 4 || r[1] < 4 || r[0] + w > W - 4 || r[1] + h > H - 4) continue;
      if (placed.some((q) => r[0] < q[0] + q[2] + 4 && r[0] + w + 4 > q[0] && r[1] < q[1] + q[3] + 3 && r[1] + h + 3 > q[1])) continue;
      ok = r; break;
    }
    if (!ok) continue;
    LB.offs.set(L.key, base.findIndex(([x,y]) =>
      Math.abs(a[0]+x-ok[0]) < .5 && Math.abs(a[1]+y-ok[1]) < .5));
    placed.push(ok);
    keep.add(L.key);
    el.style.transform = `translate(${ok[0].toFixed(1)}px, ${ok[1].toFixed(1)}px)`;
    el.style.opacity = '1';
    {
      const ex = clamp(a[0], ok[0], ok[0] + w), ey = clamp(a[1], ok[1], ok[1] + h);
      lines.push(`<line x1="${a[0].toFixed(1)}" y1="${a[1].toFixed(1)}" x2="${ex.toFixed(1)}" y2="${ey.toFixed(1)}"/><circle cx="${a[0].toFixed(1)}" cy="${a[1].toFixed(1)}" r="2.2"/>`);
    }
  }
  for (const [k, el] of LB.live) {
    if (keep.has(k)) continue;
    if (el.style.opacity !== '0') el.style.opacity = '0';
    else if (!el.dataset.dying) { el.dataset.dying = '1'; setTimeout(() => { if (el.style.opacity === '0') { el.remove(); if (LB.live.get(k)===el) LB.live.delete(k); } else delete el.dataset.dying; }, 350); }
  }
  $('lblSvg').innerHTML = lines.join('');
}
$('labelMode').addEventListener('change', (e) => { S.labelMode = e.target.value; LB.timer = 1; });

// ------------------------------------------------------------------------------------------------
// Camera keyframes: add keys, play them back smoothly (Catmull-Rom), record the canvas to WebM.
// ------------------------------------------------------------------------------------------------
// startHold keeps the camera still on the first key before any motion, so a viewer can read the
// opening scene (and a recording opens on a held frame) rather than being moved immediately.
const ANIM = { keys: [], playing: false, t: 0, rec: null, chunks: [], loop: false, startHold: 3 };
// A journey visits real tour stops and Featured Views. Keep the stable
// scene indices here so reordering a tour never changes a recording.
// Use identical anchors and detail radii for a journey and its single shot.
// After a jump from a dense contact the previous LOD can be very small.
const RIBOSOME_SHOTS={
  scene:[[-66,21,-42],69,17],
  scene_tcell:[[28,3,0],72,18],
  scene_fibroblast:[[-13,-3,-14],75,18]
};
// These points say where to look. A rebuilt scene packs its ribosomes elsewhere,
// so aim at the center of the closest one that is really there.
function ribosomeShot(key) {
  const shot=RIBOSOME_SHOTS[key];
  if (!shot) return null;
  let best=null, bd=Infinity;
  for (let i=0;i<scene.n;i++) {
    if (!/^(70S|80S) ribosome/i.test(scene.types[scene.typeOf[i]].name || '')) continue;
    const q=[0,1,2].map(k=>scene.inst[i*8+k]), d=len(sub(q,shot[0]));
    if (d<bd) { bd=d; best=q; }
  }
  return [best || shot[0],shot[1],shot[2]];
}
function cameraJourneys(key) {
  const j=scene.json;
  const local=(title,target,dist,plane=target[2]+2)=>({
    title,v:{target,dist,...CLOSE_UP_ANGLE,clip:{axis:'z',pos:plane}}
  });
  const wide=(title,cut=false)=>({
    title,whole:true,v:{target:scene.ctx?.center || scene.center,
      dist:(scene.ctx?.R || scene.bR)*(key==='lung'?1.33:1.15)/Math.sin(cam.fov/2),
      yaw:.28,pitch:key==='scene_fibroblast'?.88:.32,
      clip:cut?{axis:'z',pos:0}:null}
  });
  const feature=i=>{
    const v=j.views[i];
    return {title:v.title,aspect:v.aspect,molecular:v.molecular,loopView:v.loopView,focus:v.focus,
      v:{...v,clip:v.cut?{axis:v.axis||'z',pos:v.plane??0}:null}};
  };
  const routes=[];
  const addRoute=(name,...stops)=>{
    const path=stops.map(s=>typeof s==='number'?feature(s):s);
    if (path.every(Boolean)) routes.push({name,path});
  };
  const tour=new Map((scene.ctx?ctStops(scene):[]).filter(s=>s.id).map(s=>[s.id,s]));
  const surface=local('Plasma membrane',[0,100,0],118,5);
  const cortex=local('Cortex',[-15,63,-5],97);
  const tip=local('Cell tip',[221,0,0],169);
  const inside=local('Cytoplasm',[-70,50,0],130);
  const shot=ribosomeShot(key);
  const ribosome=shot && {...local('Ribosome',shot[0],shot[1]),focus:shot[2]};
  const hemoglobin=local('Hemoglobin',[3,0,1],43);
  switch (key) {
    case 'scene':
      addRoute('A cell without a wall',wide('Mycoplasma'),tip,local('Lipid bilayer',[0,149,0],114));
      addRoute('Inside the bacterium',wide('Cutaway',true),inside,ribosome);
      addRoute('Back to the surface',ribosome,local('Nucleoid',[0,0,0],430),tip);
      break;
    case 'scene_tcell':
      addRoute('The immune synapse',tour.get('pair'),tour.get('contacts'),tour.get('7PHR'));
      addRoute('Through the cell surface',wide('CD8 T cell'),tour.get('coat'),cortex,ribosome);
      addRoute('The secretory pathway',tour.get('envelope'),tour.get('er'),tour.get('golgi'));
      break;
    case 'scene_fibroblast':
      addRoute('Along the collagen matrix',wide('Fibroblast'),tour.get('matrix'),surface);
      addRoute('From nucleus to Golgi',tour.get('envelope'),tour.get('er'),tour.get('golgi'));
      addRoute('Beneath the membrane',tour.get('coat'),cortex,ribosome);
      break;
    case 'scene_rbc':
      addRoute('Into the red cell',wide('Red blood cell'),surface,cortex,hemoglobin);
      addRoute('A flexible shell',wide('Inside the disc',true),cortex,surface);
      addRoute('From hemoglobin to disc',hemoglobin,surface,wide('Red blood cell'));
      break;
    case 'lung':
      addRoute('At the airway surface',wide('Lung epithelium'),tour.get('site'),2,0);
      addRoute('From spikes to fusion',2,1,3);
      addRoute('Inside the host cell',3,4,5);
      break;
    case 'ecoli':
      addRoute('Reading a message',1,2,7,9);
      addRoute('Two membranes',0,local('Cell envelope',[0,365,0],79,1),6);
      addRoute('Following a flagellum',4,5,8);
      break;
    case 'plant':
      addRoute('Inside the chloroplast',4,5,6);
      addRoute('Building a cell wall',10,7,9,1,2);
      addRoute('Among the fibers',0,2,3,11);
      break;
    case 'neuron':
      addRoute('From neuron to receptor',4,6,2,7);
      addRoute('Across the synapse',0,1,8,3);
      addRoute('Inside the sending neuron',5,11,10);
      break;
  }
  return routes;
}
function journeyKeys(path) {
  // Fit wide views to the unobstructed viewport. A recording uses the
  // full canvas, with no lens shift for a panel absent from the video.
  const w=Math.max(.25,canvas.clientWidth/canvas.clientHeight*(1-viewShift())), h=1-viewShiftY();
  return path.map(({id,title,v,whole,map,molecular,aspect,focus,loopView})=>{
    if (whole && scene.json.context?.shape?.kind==='biconcave') {
      return {title,...redCellOverview(),clip:!!v.clip,clipAxis:'z',clipPos:scene.ctx.center[2],
        slab:false,slabTh:S.slabTh};
    }
    const fit=whole ? 1/Math.min(1,w,h) :
      scene.authored && !molecular ? Math.max(1/h,(aspect||1.18)/w) : 1;
    // Leave room above the peptide interface for the opposing membrane.
    const dist=id==='pair' ? pairDistance(w,h) : id==='7PHR' ? v.dist*1.32/Math.min(1,h) : v.dist*fit;
    return {title,target:v.target.slice(),yaw:v.yaw??.12,pitch:v.pitch??.08,dist,
      clip:!!v.clip,clipAxis:v.clip?.axis||'z',clipPos:v.clip?.pos??0,slab:false,slabTh:S.slabTh,
      map:!!map,focus:focus||0,loopView:!!loopView};
  });
}
function refreshJourney() {
  prepareAnimation();
  ANIM.keys=journeyKeys(ANIM.route.path);
}
function prepareAnimation() {
  if (CT.on) ctEnd();
  if (DYN.on) $('dynOn').click();
  clearFocusBox();
  if (ANIM.route?.path[0].map) enablePair(); else leaveContactMap();
  S.cut=S.focus=null; scene.loopView=false;
  S.turntable=S.rock=$('turntable').checked=$('rock').checked=false;
  markView(null); $('landmarkNote').hidden=true;
}
// Each shot stays within one molecular neighborhood so a Cycles job can
// reuse the same geometry, even where the browser normally streams it.
function setupAnimations() {
  const key=(sceneBase||'').split('/').filter(x=>x && x!=='.').pop();
  const ribo=ribosomeShot(key) || [];
  const shots={
    scene:[['Across the cell tip',[221,0,0],169],['Inside the ribosome',...ribo],['Membrane arc',[0,149,0],114]],
    scene_tcell:[['Along the glycocalyx',[-5,121,-15],110],['Under the membrane',[76,74,15],92],['Ribosome in section',...ribo]],
    scene_fibroblast:[['Across the cell surface',[0,103,0],155],['Inside the cortex',[-77,74,0],94],['Ribosome in section',...ribo]],
    scene_rbc:[['Membrane profile',[0,100,0],104],['Below the surface',[-15,63,-5],97],['Among hemoglobins',[3,0,1],43]],
    lung:[['Receptor contact',0],['Inside the particle',1],['Translation',4]],
    ecoli:[['Over the three pores',6],['Along the message',2],['GroEL folding chamber',9]],
    plant:[['Around the rosette',1],['Transport across the surface',9],['A wall enzyme',3]],
    neuron:[['Across the cleft',2],['Glutamate receptor',7],['Rough ER in the soma',10]]
  };
  ANIM.shots=shots[key]||[];
  ANIM.routes=ANIM.shots.length ? cameraJourneys(key) : [];
  ANIM.manual=[]; ANIM.t=0;
  const sel=$('moviePreset');
  sel.replaceChildren();
  function group(title,list,prefix) {
    if (!list.length) return;
    const g=document.createElement('optgroup');
    g.label=title;
    list.forEach((name,i)=>g.append(new Option(name,prefix+i)));
    sel.append(g);
  }
  group('Journeys',ANIM.routes.map(r=>r.name),'route-');
  group('Single close-ups · one location',ANIM.shots.map(s=>s[0]),'');
  sel.add(new Option('Custom keyframes',''));
  sel.hidden=sel.options.length===1;
  sel.selectedIndex=0;
  $('keyJson').value='';
  chooseShot(false);
}
function chooseShot(preview=true) {
  if (ANIM.playing) stopAnim();
  const id=$('moviePreset').value;
  ANIM.route=id.startsWith('route-') ? ANIM.routes[+id.slice(6)] : null;
  if (id==='') {
    ANIM.keys=ANIM.manual;
    $('movieNote').textContent='Add your own camera positions with K.';
    renderKeys();
    return;
  }
  if (preview) prepareAnimation();
  if (ANIM.route) {
    ANIM.keys=journeyKeys(ANIM.route.path);
    if (preview) { applyKey(ANIM.keys[0]); updateClipUI(); }
    $('movieNote').textContent='Choose a stop to preview. Record captures one pass with live motion.';
    renderKeys();
    return;
  }
  const [label,anchor,dist,focus]=ANIM.shots[+id];
  const v=Array.isArray(anchor)?{target:anchor,dist,focus,cut:true,plane:anchor[2]+2}:scene.json.views[anchor];
  const center={...snapKey(),target:v.target.slice(),dist:v.dist,yaw:v.yaw??.1,pitch:v.pitch??.07,
    clip:!!v.cut,clipAxis:v.axis||'z',clipPos:v.plane??0,slab:false};
  center.focus=v.focus||0;
  const step=(angle,tilt,scale)=>({...center,yaw:center.yaw+angle,
    pitch:clamp(center.pitch+tilt,-1.53,1.53),dist:center.dist*scale});
  const arc=Math.abs(center.pitch)>1.25 ? .84 : .27;
  ANIM.keys=[
    [step(-arc,.055,1.06),step(0,0,.89),step(arc,-.055,1.06)],
    [step(-arc*.6,-.04,1.05),step(0,.035,.95),step(arc*.6,.10,.81)],
    [step(.11,.13,1.1),step(0,0,.76),step(-.11,-.05,.91)]
  ][+id];
  applyKey(ANIM.keys[0]); updateClipUI();
  $('movieNote').textContent=label+' · '+['Orbit','Slow approach','Close pass'][+id]+'. Scrub to preview, or record one pass.';
  renderKeys();
}
function editKeys(keys) {
  if (ANIM.playing) stopAnim();
  ANIM.route=null;
  ANIM.keys=ANIM.manual=keys;
  $('moviePreset').value='';
  $('movieNote').textContent='Custom camera path. Shift-click a key to remove it.';
  renderKeys();
}
$('moviePreset').onchange=()=>chooseShot();
$('movieSeek').oninput=()=>{
  if (ANIM.playing) stopAnim();
  if (ANIM.keys.length<2) return;
  if (ANIM.route) refreshJourney();
  const u=+$('movieSeek').value/1000*(ANIM.keys.length-1);
  applyKey(sampleKeys(u)); markStop(u); updateClipUI();
};
function renderMovie() {
  const status=$('movieStatus'),keys=ANIM.keys;
  if (ANIM.route || !RENDER.available || keys.length<2 || ANIM.playing) return;
  const count=Math.round(24*segDur()*(keys.length-1));
  if (count>360) { status.textContent='Shorten this path to 15 seconds or less.'; return; }
  const first=keys[0];
  const matches=k=>k.clip===first.clip && (!k.clip || k.clipAxis===first.clipAxis && k.clipPos===first.clipPos &&
    k.slab===first.slab && (!k.slab || k.slabTh===first.slabTh)) && len(sub(k.target,first.target))<.01;
  if (FB.box || !keys.every(matches) || !matches(snapKey()) || cam.anim || DYN.on || STREAM.busy || scene.resLoading ||
      (scene.authored && !scene.crowd) || (scene.ctx && !scene.authored && keys.some(k=>k.dist>480))) {
    status.textContent='Use one loaded close-up with a fixed target and cut. Clear the focus box and pause dynamics first.';
    return;
  }
  return queuePCRender(count);
}
$('movieRender').onclick=renderMovie;

function snapKey() {
  return { map:scene?.environment==='synapse', target: cam.target.slice(), dist: cam.dist, yaw: cam.yaw, pitch: cam.pitch,
    clip: !!S.clip, slab: !!S.slab, clipAxis: S.clipAxis, clipPos: S.clipPos, slabTh: S.slabTh };
}
// Bookmarks share the animation camera format, but live independently per scene.
function setupBookmarks() {
  $('bookmarks').hidden = !sceneBase;
  if (!sceneBase) return;
  const key = 'holocyte-views-v1:' + sceneBase, list = $('savedViews');
  let views = [];
  try {
    const stored = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(stored)) views = stored.filter(v => v?.camera && Array.isArray(v.hidden));
  } catch { /* storage may be disabled */ }
  function refresh(selected = '') {
    list.replaceChildren(new Option('Saved views', ''), ...views.map((v,i) => new Option(v.name, i)));
    list.value = selected;
    $('viewList').hidden = !views.length;
    $('loadView').disabled = $('removeView').disabled = list.value === '';
  }
  function storeViews(next, selected) {
    try { localStorage.setItem(key, JSON.stringify(next)); }
    catch { notice('Browser storage unavailable. View list unchanged.'); return; }
    views = next;
    refresh(selected);
  }
  $('saveView').onclick = () => {
    const name = prompt('Name this view in this browser', 'View ' + (views.length+1))?.trim();
    if (!name) return;
    const v = {name, camera:snapKey(), environment:scene.environment, reference:scene.reference || false,
      hidden:[...COMP.hidden], style:S.style, stains:S.stains, exposure:$('exposure').value, labels:S.labelMode, whole:S.whole, lipids:S.lipids};
    storeViews([...views,v], String(views.length));
  };
  list.onchange = () => {
    $('loadView').disabled = $('removeView').disabled = list.value === '';
  };
  $('loadView').onclick = () => {
    if (list.value === '') return;
    const v = views[+list.value];
    if (CT.on) ctEnd();
    if (ANIM.playing) stopAnim();
    $('rock').checked = S.rock = $('turntable').checked = S.turntable = false;
    preset('whole',true);
    $('surroundings').value = v.environment;
    changeSurroundings(false);
    scene.reference = scene.json.types.some(t=>t.reference===v.reference) ? v.reference : false;
    COMP.hidden = new Set(v.hidden);
    applyCompartments();
    S.lipids = $('lipidsOn').checked = v.lipids;
    if (v.stains != null) {
      S.stains=v.stains;
      $('exposure').value=v.exposure;
      for (const input of $('channels').querySelectorAll('input')) input.checked=!!(S.stains & +input.value);
    }
    setStyle(v.style);
    S.labelMode = v.labels;
    if (v.labels !== 'off') lastLabelMode = v.labels;
    setLabels(v.labels !== 'off');
    applyKey({...v.camera, target:v.camera.target.slice()});
    S.whole = v.whole;
    updateClipUI();
  };
  $('removeView').onclick = () => {
    if (list.value !== '' && confirm('Delete “' + views[+list.value].name + '” from this browser?'))
      storeViews(views.filter((_,i) => i !== +list.value));
  };
  refresh();
}
function addKey() {
  if (!scene) return;
  const keys=$('moviePreset').value==='' ? ANIM.keys : ANIM.manual;
  editKeys([...keys,snapKey()]);
}
function markStop(u) {
  if (!ANIM.route) return;
  const i=Math.round(u);
  for (const b of $('keyList').children) {
    const current=String(+b.dataset.i===i);
    if (b.getAttribute('aria-current')!==current) b.setAttribute('aria-current',current);
  }
}
function renderKeys() {
  $('movieSeek').value=0;
  $('movieSeek').disabled=$('btnRecord').disabled=$('btnPlay').disabled=$('movieRender').disabled=ANIM.keys.length<2;
  $('moviePC').hidden=!RENDER.movies || !!ANIM.route;
  $('movieStatus').textContent='Cycles at 24 fps with Render on PC settings. GPU intensive. Up to 15 s with a fixed target and cut. Camera motion only. Browser overlays are excluded.';
  const list=$('keyList');
  list.classList.toggle('route',!!ANIM.route);
  list.replaceChildren(...ANIM.keys.map((k,i)=>{
    const b=document.createElement('button');
    b.className='keychip'; b.dataset.i=i;
    b.title=ANIM.route ? 'Preview this stop' : 'Go to key '+(i+1)+' (Shift-click deletes)';
    if (ANIM.route) {
      const number=document.createElement('span');
      number.textContent=String(i+1).padStart(2,'0');
      b.append(number,k.title);
    } else b.textContent=i+1;
    return b;
  }));
  markStop(0);
  const n=ANIM.keys.length;
  $('keyCount').textContent=n ? n+(ANIM.route?' stops':' keys')+' · '+((n-1)*segDur()).toFixed(1)+' s' : 'No keys yet';
}
// Hold each landmark long enough to see it. A distant jump rises above
// the scene before moving sideways. Close approaches keep the destination
// in frame by interpolating the target in proportion to camera distance.
function journeyPose(from,to,t) {
  t=clamp((t-.13)/.74,0,1);
  if (!t || t===1) return t ? to : from;
  const travel=len(sub(to.target,from.target)),far=Math.max(from.dist,to.dist);
  const peak=travel>far*.6 ? Math.max(far*1.14,travel*1.65) : 0;
  const angle=to.yaw-from.yaw;
  const yaw=from.yaw+Math.atan2(Math.sin(angle),Math.cos(angle));
  const pose=flightPose({t,from,to:{...to,yaw},peak,journey:true});
  const cut=to.clip ? to : from;
  const axis={x:0,y:1,z:2}[cut.clipAxis];
  // Interpolate the depth in screen units. With a linear world-space
  // plane the foreground would still hide a receptor until the last frame.
  const offset=k=>k.clip?(k.clipPos-k.target[axis])/k.dist:.6;
  const progress=!from.clip ? Math.min(1,t/.7) : !to.clip ? Math.max(0,(t-.3)/.7) : t;
  const e=progress*progress*(3-2*progress);
  return {...cut,...pose,clipPos:pose.target[axis]+pose.dist*lerp(offset(from),offset(to),e),
    focus:0,loopView:t<.20 && from.loopView || t>.80 && to.loopView,flight:{t,to}};
}
function segDur() { return clamp(+$('keyDur').value || 10, 0.5, 30); }
const cr = (p0, p1, p2, p3, t) => 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t);
function sampleKeys(u) { // u in [0, n-1]
  const K = ANIM.keys, n = K.length;
  const i = clamp(Math.floor(u), 0, n - 2), t = u - i;
  const k = (j) => K[clamp(j, 0, n - 1)];
  const [a, b, c, d] = [k(i - 1), k(i), k(i + 1), k(i + 2)];
  if (ANIM.route) return ANIM.playing && ANIM.reverse ? journeyPose(c,b,1-t) : journeyPose(b,c,t);
  // unwrap yaw so the camera takes the short way round
  const yw = [a.yaw, b.yaw, c.yaw, d.yaw];
  for (let q = 1; q < 4; q++) { while (yw[q] - yw[q - 1] > Math.PI) yw[q] -= 2 * Math.PI; while (yw[q] - yw[q - 1] < -Math.PI) yw[q] += 2 * Math.PI; }
  const e = t * t * (3 - 2 * t); // ease within each segment so motion starts and stops gently at keys
  return {
    target: [0, 1, 2].map((x) => cr(a.target[x], b.target[x], c.target[x], d.target[x], t)),
    dist: Math.exp(cr(Math.log(a.dist), Math.log(b.dist), Math.log(c.dist), Math.log(d.dist), t)),
    yaw: cr(yw[0], yw[1], yw[2], yw[3], t), pitch: cr(a.pitch, b.pitch, c.pitch, d.pitch, t),
    map: (e < .5 ? b : c).map, focus:(e < .5 ? b : c).focus,
    clip: e < 0.5 ? b.clip : c.clip, slab: e < 0.5 ? b.slab : c.slab, clipAxis: e < 0.5 ? b.clipAxis : c.clipAxis,
    clipPos: lerp(b.clipPos, c.clipPos, e), slabTh: lerp(b.slabTh, c.slabTh, e),
  };
}
function applyKey(k) {
  // A custom stop can be recalled independently of its original route.
  if (scene?.json.contact && k.map!=null) {
    if (k.map) enablePair(); else leaveContactMap();
  }
  if (k.focus!=null) S.focus=k.focus?[...k.target,k.focus]:null;
  if (ANIM.route && k.title) {
    scene.loopView=!!k.loopView;
    ANIM.flight=ANIM.playing ? k.flight : null;
  }
  Object.assign(cam, { target: k.target, dist: k.dist, yaw: k.yaw, pitch: k.pitch, anim: null });
  S.clip = k.clip; S.slab = k.slab; S.clipAxis = k.clipAxis; S.clipPos = k.clipPos; S.slabTh = k.slabTh;
  dirty = true;
}
function playAnim(record) {
  track('animate', record ? 'record' : 'play');
  if (ANIM.keys.length < 2) { notice('Add at least two keys (K) first.'); return; }
  if (CT.on) ctEnd();
  if (ANIM.rec) return;
  ANIM.recording=record;
  ANIM.hd=record && RENDER.available && $('movieHD').checked;
  if (ANIM.route) refreshJourney();
  applyKey(ANIM.keys[0]); $('movieSeek').value=0; markStop(0);
  ANIM.playing = true; ANIM.t = 0; ANIM.reverse=false; ANIM.loop = $('keyLoop').checked && !record;
  S.turntable = S.rock = $('turntable').checked = $('rock').checked = false;
  $('btnPlay').textContent = 'Stop';
  if (record) {
    try {
      resize(); startRecording();
      if (ANIM.rec) document.body.classList.add('recording');
    }
    catch (err) { notice('Recording failed. '+err.message); }
    if (!ANIM.rec) { stopAnim(); return; }
  }
  $('keyLoop').disabled=$('movieHD').disabled=$('keyDur').disabled=
    $('moviePreset').disabled=$('movieRender').disabled=$('btnRecord').disabled=true;
}
function stopAnim() {
  document.body.classList.remove('recording');
  ANIM.playing=ANIM.recording=ANIM.hd=false;
  ANIM.flight=null;
  $('btnPlay').textContent = 'Play';
  $('keyLoop').disabled=$('movieHD').disabled=$('keyDur').disabled=
    $('moviePreset').disabled=$('movieRender').disabled=$('btnRecord').disabled=false;
  if (ANIM.rec?.state==='recording') ANIM.rec.stop();
  updateClipUI();
}
function stepAnim(dt) {
  const n = ANIM.keys.length, travel = (n - 1) * segDur(), T = travel + ANIM.startHold;
  ANIM.t += dt;
  if (ANIM.t >= T && ANIM.loop) {
    ANIM.t %= T;
    if (ANIM.route) ANIM.reverse=!ANIM.reverse;
  }
  // The hold runs before the curve, so each pass (including each loop) opens on a still frame.
  const te = Math.max(0, ANIM.t - ANIM.startHold);
  const u=clamp((ANIM.reverse?travel-te:te)/segDur(),0,n-1);
  if (ANIM.recording) $('endRecording').textContent='Stop recording · '+Math.ceil(Math.max(0,T-ANIM.t))+' s';
  $('movieSeek').value=1000*u/(n-1);
  applyKey(sampleKeys(u)); markStop(u);
  if (ANIM.t>=T) stopAnim();
}
function startRecording() {
  if (!canvas.captureStream || typeof MediaRecorder === 'undefined') { notice('Recording is not supported in this browser.'); return; }
  const type = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm', 'video/mp4'].find((t) => MediaRecorder.isTypeSupported(t));
  if (!type) { notice('No supported video format for recording.'); return; }
  ANIM.chunks = [];
  const stream=canvas.captureStream(60);
  let rec;
  try {
    rec=new MediaRecorder(stream,{mimeType:type,videoBitsPerSecond:ANIM.hd ? 48e6 : 16e6});
    rec.start(250);
  } catch (err) {
    stream.getTracks().forEach(track=>track.stop());
    throw err;
  }
  rec.ondataavailable = (e) => { if (e.data.size) ANIM.chunks.push(e.data); };
  rec.onstop = () => {
    const blob = new Blob(ANIM.chunks, { type: type.split(';')[0] });
    if (ANIM.url) URL.revokeObjectURL(ANIM.url);
    const url = ANIM.url = URL.createObjectURL(blob);
    $('vidOut').src = url; $('vidLink').href = url;
    $('vidLink').download = `holocyte-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.${type.includes('mp4') ? 'mp4' : 'webm'}`;
    $('vidInfo').textContent = `Recorded ${(blob.size / 1e6).toFixed(1)} MB. If the download link does nothing here (the claude.ai frame blocks downloads), open the viewer from the PC or the website.`;
    $('videoView').hidden = false;
    for (const track of rec.stream.getTracks()) track.stop();
    ANIM.rec = null;
    if (ANIM.recording) stopAnim();
  };
  ANIM.rec = rec;
}
function exportKeys() {
  const data=ANIM.route ? {scene:sceneBase,journey:ANIM.route.name,seconds:segDur()} :
    ANIM.keys.map(k=>({...k,target:k.target.map(v=>+v.toFixed(2))}));
  $('keyJson').value=JSON.stringify(data);
  $('keyJson').select();
}
function importKeys() {
  try {
    const k = JSON.parse($('keyJson').value);
    if (k?.journey) {
      const id=ANIM.routes.findIndex(r=>r.name===k.journey);
      if (k.scene!==sceneBase || id<0) throw Error('Open the original cell to load this journey.');
      if (Number.isFinite(k.seconds)) $('keyDur').value=clamp(k.seconds,.5,30);
      $('moviePreset').value='route-'+id;
      chooseShot();
      return;
    }
    if (!Array.isArray(k) || !k.every((x) => Array.isArray(x.target) && x.target.length === 3 && isFinite(x.dist))) throw new Error('not a key list');
    editKeys(k); notice(`Loaded ${k.length} keys.`);
  } catch (e) { notice('Could not read the keys: ' + e.message); }
}
$('btnKey').addEventListener('click', addKey);
$('btnPlay').addEventListener('click', () => (ANIM.playing ? stopAnim() : playAnim(false)));
$('endRecording').onclick=stopAnim;
$('btnRecord').addEventListener('click', () => { if (!ANIM.playing) playAnim(true); });
$('btnKeysClear').addEventListener('click', () => { editKeys([]); });
$('btnKeysCopy').addEventListener('click', async () => { exportKeys(); try { await navigator.clipboard.writeText($('keyJson').value); notice('Keys copied.'); } catch (e) { notice('Select the text box and copy.'); } });
$('btnKeysLoad').addEventListener('click', importKeys);
$('movieHD').onchange=()=>{ $('movieHDNote').hidden=!$('movieHD').checked; };
$('keyDur').addEventListener('input', renderKeys);
$('keyList').addEventListener('click', (e) => {
  const b = e.target.closest('.keychip'); if (!b) return;
  const i = +b.dataset.i;
  if (ANIM.playing) stopAnim();
  if (e.shiftKey && !ANIM.route) { editKeys(ANIM.keys.filter((_,j)=>i!==j)); return; }
  if (ANIM.route) refreshJourney();
  $('movieSeek').value=1000*i/Math.max(1,ANIM.keys.length-1);
  applyKey(ANIM.keys[i]); markStop(i); updateClipUI();
});
$('vidClose').addEventListener('click', () => {
  $('vidOut').pause();
  $('videoView').hidden = true;
});
renderKeys();

// ------------------------------------------------------------------------------------------------
// Membrane dynamics (Milestone 6): a local patch of a plane membrane simulated in real time.
// Lipids and proteins diffuse with Saffman-Delbruck coefficients, hop between actin-fence corrals,
// rafts (ordered domains) drift and merge, raft-loving proteins gather in them, and a driven protein
// drags the 2D viscous membrane: lipids follow the flow around a translating disk (u = U at r = a,
// logarithmic decay out to the Saffman-Delbruck length L), with excluded volume around proteins.
// ------------------------------------------------------------------------------------------------
const DYN = { on: false, ready: false, H: 70, simUs: 0 };
const KT = 4.11e-21, ETA_W = 1e-3, GAMMA = 0.5772;
function sdD(aNm, Lnm) { // Saffman-Delbruck diffusion coefficient, nm^2 per microsecond
  const mu = 2 * ETA_W * Lnm * 1e-9;                 // membrane 2D viscosity (Pa s m)
  const D = KT / (4 * Math.PI * mu) * Math.max(0.3, Math.log(Lnm / aNm) - GAMMA); // m^2/s
  return D * 1e18 * 1e-6;
}
function gauss() { let u = 0, v = 0; while (u === 0) u = Math.random(); v = Math.random(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); }
function setupDynamics() {
  const s = scene, j = s.json;
  const pm = (j.membranes || []).find((m) => m.shape === 'plane');
  if (!pm || !s.mem2 || j.illustration === 'lung') { notice('Membrane dynamics needs a scene with a flat membrane (try the T cell).'); return false; }
  const n = nrm(pm.axis), [b1, b2] = basis(n), t = pm.thickness || 4;
  // patch center: the orbit target, dropped onto the membrane plane
  const d0 = dot(sub(cam.target, pm.center), n);
  let c = sub(cam.target, scl(n, d0));
  const half = (pm.size || [500, 500]).map((x) => x / 2 - DYN.H - 2);
  const cu = clamp(dot(sub(c, pm.center), b1), -half[0], half[0]), cv = clamp(dot(sub(c, pm.center), b2), -half[1], half[1]);
  c = add(pm.center, add(scl(b1, cu), scl(b2, cv)));
  Object.assign(DYN, { c, n, b1, b2, t, H: DYN.H });
  const H = DYN.H, sp = Math.sqrt(AREA_PER_LIPID / Math.min(1, QUALITY[S.quality].lipid * 2 + 0.3));
  // lipids: 2D positions per leaflet
  const L = [];
  for (const lf of [1, -1]) for (let u = -H; u < H; u += sp) for (let v = -H; v < H; v += sp) L.push(u + (Math.random() - 0.5) * sp * 0.6, v + (Math.random() - 0.5) * sp * 0.6, lf);
  DYN.headR = sp * 0.65;
  // One density field per leaflet prevents independent random walks from opening large gaps.
  DYN.bins = Math.ceil(H / sp);
  DYN.density = new Uint16Array(2 * DYN.bins ** 2);
  DYN.nl = L.length / 3;
  DYN.lu = new Float32Array(DYN.nl); DYN.lv = new Float32Array(DYN.nl); DYN.ls = new Int8Array(DYN.nl);
  for (let i = 0; i < DYN.nl; i++) { DYN.lu[i] = L[i * 3]; DYN.lv[i] = L[i * 3 + 1]; DYN.ls[i] = L[i * 3 + 2]; }
  DYN.lord = new Float32Array(DYN.nl);
  DYN.lcol = new Uint8Array(DYN.nl).map(() => (Math.random() < 0.2 ? 1 : 0));
  // Guard the actual contact neighborhood in membrane dynamics. Other
  // glycosylated proteins can diffuse with their own attached sugar beads.
  const docked=[];
  s.types.forEach((t,k)=>{
    if (!t.hero) return;
    for (let i=s.typeStart[k];i<s.typeStart[k]+s.typeCount[k];i++)
      docked.push({pos:instPos(i),radius:s.info[k].radius});
  });
  DYN.prot = [];
  for (let tt = 0; tt < s.nt; tt++) {
    const ty = s.types[tt];
    if (!(ty.membrane === pm.id || (ty.membrane && pm.id === 'pm' && ty.membrane === 'pm'))) continue;
    const inf = s.info[tt];
    let foot = 0;
    for (let k = 0; k < inf.count; k++) { const q = (inf.off + k) * 5; if (Math.abs(s.shapes[q + 2]) < 3 + s.shapes[q + 3]) foot = Math.max(foot, Math.hypot(s.shapes[q], s.shapes[q + 1]) + s.shapes[q + 3] * 0.7); }
    if (!foot) foot = Math.max(1.5, inf.proxyR * 0.6);
    const raft = ty.compartment === 'gpi_anchored' || ty.kind === 'lipoprotein' || (ty.raft_affinity || 0) > 0.5 || (((tt * 2654435761) >>> 0) % 5 === 0);
    const end = s.typeStart[tt] + s.typeCount[tt];
    for (let i = s.typeStart[tt]; i < end; i++) {
      const p = instPos(i), d = sub(p, c);
      if (Math.abs(dot(d, b1)) > H - 2 || Math.abs(dot(d, b2)) > H - 2 || Math.abs(dot(d, n)) > 12) continue;
      const mode=s.motionTag[i]&15;
      const contact=ty.glycans && docked.some(a=>len(sub(a.pos,p))<=a.radius+inf.radius+1);
      const fixed=!!(contact || ty.landmark || ty.anchored || ty.attachment || ty.hero || mode>=GROUP_BASE);
      DYN.prot.push({ i, fixed, original: p, u: dot(d, b1), v: dot(d, b2), h: dot(d, n), a: Math.min(foot, 8), raft,
        q0: [s.inst[i * 8 + 3], s.inst[i * 8 + 4], s.inst[i * 8 + 5], s.inst[i * 8 + 6]], ang: 0 });
    }
  }
  // rafts: a few soft domains that drift, breathe and merge
  DYN.rafts = !$('dynRafts').checked ? [] : Array.from({ length: 7 }, () => ({ u: (Math.random() * 2 - 1) * H, v: (Math.random() * 2 - 1) * H, r: 8 + Math.random() * 14, ph: Math.random() * 6.28 }));
  // Keep the chains of each resolved assembly together as stationary obstacles.
  const mobile = DYN.prot.filter(p=>!p.fixed);
  DYN.driven = mobile.length ? mobile.reduce((a, b) => (b.a > a.a ? b : a)) : null;
  if (S.selIdx != null) { const sel = mobile.find((p) => p.i === S.selIdx); if (sel) DYN.driven = sel; }
  if (DYN.driven) { DYN.driven.cu = DYN.driven.u; DYN.driven.cv = DYN.driven.v; DYN.driven.phase = 0; }
  // GPU buffer (same layout as the static lipids: position, normal, palette index)
  DYN.data = new Float32Array(DYN.nl * 7);
  if (!DYN.vbo) { DYN.vbo = gl.createBuffer(); DYN.vao = gl.createVertexArray(); }
  gl.bindVertexArray(DYN.vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, DYN.vbo);
  gl.bufferData(gl.ARRAY_BUFFER, DYN.data.byteLength, gl.DYNAMIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 28, 0); gl.vertexAttribDivisor(0, 1);
  gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 28, 12); gl.vertexAttribDivisor(1, 1);
  gl.bindVertexArray(null);
  const l2 = lipidSet2();
  DYN.pal = new Float32Array(24);
  if (l2) DYN.pal.set(l2.pal);
  DYN.pal.set([0.93, 0.87, 0.74], 0); DYN.pal.set([0.80, 0.86, 0.95], 3); DYN.pal.set([0.98, 0.66, 0.40], 21); // 0 disordered, 1 second species, 7 raft
  DYN.simUs = 0; DYN.ready = true;
  notice(`Membrane dynamics: ${fmt(DYN.nl)} lipids and ${DYN.prot.length} proteins in a ${2 * H} nm patch.`);
  return true;
}
const CORRAL = 70; // nm, actin picket-fence spacing (hop diffusion)
function corralCross(u0, v0, u1, v1) { return Math.floor(u0 / CORRAL) !== Math.floor(u1 / CORRAL) || Math.floor(v0 / CORRAL) !== Math.floor(v1 / CORRAL); }
function flowAt(du, dv, Ux, Uy, a, Lsd) { // 2D flow around a translating disk (Stokeslet + doublet, u = U at r = a)
  const r2 = du * du + dv * dv, r = Math.sqrt(r2);
  if (r < a) return [Ux, Uy];
  if (r > Lsd) return [0, 0];
  const A = 1 / Math.log(Lsd / a), ex = du / r, ey = dv / r, eU = ex * Ux + ey * Uy;
  const lg = Math.log(Lsd / r) - 0.5, k = a * a / (2 * r2);
  const fade = 1 - smooth01(r / Lsd);
  return [A * ((lg + k) * Ux + (1 - 2 * k) * eU * ex) * fade, A * ((lg + k) * Uy + (1 - 2 * k) * eU * ey) * fade];
}
const smooth01 = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
function stepDynamics(dt) {
  const H = DYN.H, simDt = dt * DYN.rate;           // microseconds of membrane time this frame
  DYN.simUs += simDt;
  const Lsd = DYN.Lsd;
  const Dl = sdD(0.5, Lsd), sl = Math.sqrt(2 * Dl * simDt);
  // rafts drift and breathe
  for (const r of DYN.rafts) {
    const s0 = Math.sqrt(2 * sdD(r.r, Lsd) * simDt);
    r.u += gauss() * s0; r.v += gauss() * s0; r.ph += dt * 0.4;
    r.u = ((r.u + H) % (2 * H) + 2 * H) % (2 * H) - H; r.v = ((r.v + H) % (2 * H) + 2 * H) % (2 * H) - H;
  }
  const rr = DYN.rafts.map((r) => r.r * (1 + 0.18 * Math.sin(r.ph)));
  // driven protein moves on a loop; its velocity sets the flow
  let Ux = 0, Uy = 0, dp = DYN.driven;
  if (dp && DYN.speed > 0) {
    dp.phase += dt * DYN.speed / 35;
    const amplitude = clamp(H - dp.a - Math.max(Math.abs(dp.cu), Math.abs(dp.cv)), 0, 35);
    const nu = dp.cu + amplitude * Math.sin(dp.phase), nv = dp.cv + amplitude * Math.sin(dp.phase) * Math.cos(dp.phase);
    Ux = (nu - dp.u) / Math.max(dt, 1e-3); Uy = (nv - dp.v) / Math.max(dt, 1e-3);
    dp.u = nu; dp.v = nv;
  }
  // proteins: Brownian (Saffman-Delbruck), hop diffusion, raft attraction, flow, overlap
  for (const p of DYN.prot) {
    if (p.fixed || (p === dp && DYN.speed > 0)) continue;
    const sp = Math.sqrt(2 * sdD(p.a, Lsd) * simDt);
    let nu = p.u + gauss() * sp, nv = p.v + gauss() * sp;
    if (dp && DYN.speed > 0) { const f = flowAt(p.u - dp.u, p.v - dp.v, Ux, Uy, dp.a, Lsd); nu += f[0] * dt; nv += f[1] * dt; }
    if (p.raft && DYN.rafts.length) { // drift toward the nearest raft
      let best = null, bd = 1e9;
      DYN.rafts.forEach((r, k) => { const d = Math.hypot(r.u - p.u, r.v - p.v) - rr[k]; if (d < bd) { bd = d; best = r; } });
      if (bd > 0) { const k = Math.min(1, simDt * 0.4) * 0.5; nu += (best.u - p.u) * k * 0.05; nv += (best.v - p.v) * k * 0.05; }
    }
    if (corralCross(p.u, p.v, nu, nv) && Math.random() > 0.03) { nu = p.u; nv = p.v; } // fence: rare hops
    p.u = clamp(nu, -H + p.a, H - p.a); p.v = clamp(nv, -H + p.a, H - p.a);
    p.ang += gauss() * Math.sqrt(2 * simDt * 3 * sdD(p.a, Lsd) / (p.a * p.a + 1));
  }
  // protein-protein overlap
  const P = DYN.prot;
  for (let a = 0; a < P.length; a++) for (let b = a + 1; b < P.length; b++) {
    const du = P[b].u - P[a].u, dv = P[b].v - P[a].v, d = Math.hypot(du, dv), m = P[a].a + P[b].a;
    if (d < m && d > 1e-3) {
      const ma=!P[a].fixed && P[a]!==dp, mb=!P[b].fixed && P[b]!==dp;
      const k=(m-d)/(ma && mb ? 2*d : d);
      if (ma) { P[a].u-=du*k; P[a].v-=dv*k; }
      if (mb) { P[b].u+=du*k; P[b].v+=dv*k; }
    }
  }
  // lipids: Brownian, flow, fences, excluded volume around proteins, periodic patch, raft order
  const lu = DYN.lu, lv = DYN.lv, D = DYN.data, c = DYN.c, b1 = DYN.b1, b2 = DYN.b2, n = DYN.n, t2 = DYN.t / 2;
  const PU = P.map((p) => p.u), PV = P.map((p) => p.v), PA = P.map((p) => p.a * 0.78 + 0.16);
  // protein grid (16 nm cells) so each lipid only checks its neighbors
  const G = 16, GN = Math.ceil(2 * H / G) + 2, grid = Array.from({ length: GN * GN }, () => []);
  for (let k = 0; k < P.length; k++) grid[clamp(Math.floor((PU[k] + H) / G) + 1, 0, GN - 1) * GN + clamp(Math.floor((PV[k] + H) / G) + 1, 0, GN - 1)].push(k);
  const raftOn = DYN.rafts.length > 0;
  const bins = DYN.bins, rho = DYN.density, scale = bins / (2 * H);
  rho.fill(0);
  for (let i = 0; i < DYN.nl; i++) {
    const x = clamp(Math.floor((lu[i]+H)*scale),0,bins-1);
    const y = clamp(Math.floor((lv[i]+H)*scale),0,bins-1);
    rho[(DYN.ls[i] > 0 ? 0 : bins*bins) + y*bins + x]++;
  }
  const pressure = Math.min(sl * .08, .06);
  for (let i = 0; i < DYN.nl; i++) {
    const x = clamp(Math.floor((lu[i]+H)*scale),0,bins-1);
    const y = clamp(Math.floor((lv[i]+H)*scale),0,bins-1);
    const j = (DYN.ls[i] > 0 ? 0 : bins*bins) + y*bins + x;
    lu[i] += pressure * (rho[j+(x ? -1 : bins-1)] - rho[j+(x === bins-1 ? 1-bins : 1)]);
    lv[i] += pressure * (rho[j+(y ? -bins : bins*(bins-1))] - rho[j+(y === bins-1 ? bins*(1-bins) : bins)]);
  }
  for (let i = 0; i < DYN.nl; i++) {
    let u = lu[i] + gauss() * sl, v = lv[i] + gauss() * sl;
    if (dp && DYN.speed > 0) { const f = flowAt(lu[i] - dp.u, lv[i] - dp.v, Ux, Uy, dp.a, Lsd); u += f[0] * dt; v += f[1] * dt; }
    if (corralCross(lu[i], lv[i], u, v) && Math.random() > 0.3) { u = lu[i]; v = lv[i]; }
    const gx = Math.floor((u + H) / G) + 1, gy = Math.floor((v + H) / G) + 1;
    for (let ox = -1; ox <= 1; ox++) for (let oy = -1; oy <= 1; oy++) {
      const cell = grid[clamp(gx + ox, 0, GN - 1) * GN + clamp(gy + oy, 0, GN - 1)];
      for (let q = 0; q < cell.length; q++) {
        const k = cell[q], du = u - PU[k], dv = v - PV[k];
        if (Math.abs(du) > PA[k] || Math.abs(dv) > PA[k]) continue;
        const d = Math.hypot(du, dv);
        if (d < PA[k]) { const s2 = PA[k] / Math.max(d, 1e-3); u = PU[k] + du * s2; v = PV[k] + dv * s2; }
      }
    }
    if (u < -H) u += 2 * H; else if (u > H) u -= 2 * H;
    if (v < -H) v += 2 * H; else if (v > H) v -= 2 * H;
    lu[i] = u; lv[i] = v;
    let ord = 0;
    if (raftOn) for (let k = 0; k < DYN.rafts.length; k++) { const r = DYN.rafts[k]; const q = Math.sqrt((u - r.u)**2 + (v - r.v)**2) / rr[k]; if (q < 1.15) ord = Math.max(ord, 1.15 - q); }
    const sg = DYN.ls[i], o = i * 7;
    const x = c[0] + b1[0] * u + b2[0] * v + n[0] * sg * t2, y = c[1] + b1[1] * u + b2[1] * v + n[1] * sg * t2, z = c[2] + b1[2] * u + b2[2] * v + n[2] * sg * t2;
    D[o] = x; D[o + 1] = y; D[o + 2] = z; D[o + 3] = n[0] * sg; D[o + 4] = n[1] * sg; D[o + 5] = n[2] * sg;
    D[o + 6] = sg > 0 && ord > 0.12 ? 7 : DYN.lcol[i];
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, DYN.vbo);
  gl.bufferSubData(gl.ARRAY_BUFFER, 0, D);
  // write protein poses back to the instance buffer and texture
  const s = scene, tmp = new Float32Array(8);
  gl.bindTexture(gl.TEXTURE_2D, s.instTex);
  for (const p of P) {
    if (p.fixed) continue;
    const pos = add(c, add(add(scl(b1, p.u), scl(b2, p.v)), scl(n, p.h)));
    const qa = [n[0] * Math.sin(p.ang / 2), n[1] * Math.sin(p.ang / 2), n[2] * Math.sin(p.ang / 2), Math.cos(p.ang / 2)];
    const q = qmulJ(qa, p.q0);
    const j = p.i * 8;
    s.inst[j] = pos[0]; s.inst[j + 1] = pos[1]; s.inst[j + 2] = pos[2];
    s.inst[j + 3] = q[0]; s.inst[j + 4] = q[1]; s.inst[j + 5] = q[2]; s.inst[j + 6] = q[3];
    tmp.set([pos[0], pos[1], pos[2], s.typeOf[p.i]+((s.motionTag[p.i]&STREAMED)|ANCHORED)/64, q[0], q[1], q[2], q[3]]);
    const texel = p.i * 2;
    gl.texSubImage2D(gl.TEXTURE_2D, 0, texel & 2047, texel >> 11, 2, 1, gl.RGBA, gl.FLOAT, tmp);
  }
  if ((DYN.frame = (DYN.frame || 0) + 1) % 15 === 0) dirty = true; // proteins move slowly: refresh detail lists now and then
  $('dynTime').textContent = DYN.simUs < 1000 ? `${DYN.simUs.toFixed(1)} µs simulated` : `${(DYN.simUs / 1000).toFixed(2)} ms simulated`;
}
function qmulJ(a, b) {
  return [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
}
function dynControls() {
  DYN.rate = Math.pow(10, +$('dynRate').value);          // microseconds per second
  DYN.Lsd = Math.pow(10, +$('dynLsd').value);            // nm
  DYN.speed = +$('dynSpeed').value;                       // nm per second (driven protein)
  $('dynRateVal').textContent = DYN.rate < 1000 ? `${DYN.rate.toFixed(DYN.rate < 10 ? 1 : 0)} µs/s` : `${(DYN.rate / 1000).toFixed(1)} ms/s`;
  $('dynLsdVal').textContent = `${Math.round(DYN.Lsd)} nm`;
  $('dynSpeedVal').textContent = DYN.speed ? `${DYN.speed} nm/s` : 'off';
  if (!$('dynRafts').checked) DYN.rafts = []; else if (DYN.ready && !DYN.rafts.length) DYN.rafts = Array.from({ length: 7 }, () => ({ u: (Math.random() * 2 - 1) * DYN.H, v: (Math.random() * 2 - 1) * DYN.H, r: 8 + Math.random() * 14, ph: Math.random() * 6.28 }));
}
$('dynOn').addEventListener('change', (e) => {
  if (e.target.checked) { dynControls(); DYN.on = setupDynamics(); e.target.checked = DYN.on; if (DYN.on && cam.dist > 400) flyTo({ target: DYN.c, dist: 220, pitch: 0.55 }); }
  else if (DYN.on) {
    // Static membrane holes match the original poses. Restore them when leaving the patch.
    gl.bindTexture(gl.TEXTURE_2D, scene.instTex);
    for (const p of DYN.prot) {
      scene.inst.set([...p.original, ...p.q0], p.i * 8);
      const t = p.i * 2;
      gl.texSubImage2D(gl.TEXTURE_2D, 0, t & 2047, t >> 11, 2, 1, gl.RGBA, gl.FLOAT,
        new Float32Array([...p.original, scene.typeOf[p.i]+scene.motionTag[p.i]/64, ...p.q0]));
    }
    DYN.on = DYN.ready = false;
    $('dynTime').textContent = 'Off.';
    dirty = true;
  }
});
for (const id of ['dynRate', 'dynLsd', 'dynSpeed', 'dynRafts']) $(id).addEventListener('input', dynControls);
$('dynRafts').addEventListener('change', dynControls);

// ------------------------------------------------------------------------------------------------
// Multi-resolution streaming (human cells): zoom in anywhere and real molecules are tiled around the
// view center from templates cut out of the molecular region (cytosol cube, membrane patch, matrix
// cube); farther out the cell-scale blobs remain. Like Nanite: detail where you look, coarse elsewhere.
// ------------------------------------------------------------------------------------------------
const STREAM = { c: null, R: 0, idle: 0, lastKey: '', busy: false };
const S_NEAR = 2200, S_FAR = 4200; // camera distances (nm) between which molecules fade into cell-scale blobs
function molScale() {
  if (!scene || !scene.ctx) return 1;
  const {near_nm:near=S_NEAR, far_nm:far=S_FAR} = scene.json.context.anatomy || {};
  const t = clamp((cam.dist - near) / (far - near), 0, 1);
  return 1 - t * t * (3 - 2 * t);
}
function buildTemplates(s) {
  const cx = s.ctx, lo = cx.boxLo, hi = cx.boxHi, P = s.inst;
  const pm = (s.json.membranes || []).find((m) => m.shape === 'plane');
  const pmY = pm ? pm.center[1] : hi[1] - 50;
  const comp = (i) => s.types[s.typeOf[i]].compartment, big = (i) => s.info[s.typeOf[i]].radius > 15;
  const pick = (test, o, sz) => {
    const out = [];
    for (let i = 0; i < s.n; i++) {
      const x = P[i * 8] - o[0], y = P[i * 8 + 1] - o[1], z = P[i * 8 + 2] - o[2];
      if (x < 0 || y < 0 || z < 0 || x >= sz[0] || y >= sz[1] || z >= sz[2] || !test(i)) continue;
      out.push([x, y, z, P[i * 8 + 3], P[i * 8 + 4], P[i * 8 + 5], P[i * 8 + 6], s.typeOf[i]]);
    }
    return out;
  };
  const bestCube = (want, T) => { // cube of side T with the most molecules of the wanted compartment and few others
    let best = null, bs = -1;
    for (let x = lo[0]; x + T <= hi[0]; x += T / 2) for (let y = lo[1]; y + T <= hi[1]; y += T / 4) for (let z = lo[2]; z + T <= hi[2]; z += T / 2) {
      let good = 0, bad = 0;
      for (let i = 0; i < s.n; i += 3) {
        const px = P[i * 8], py = P[i * 8 + 1], pz = P[i * 8 + 2];
        if (px < x || py < y || pz < z || px >= x + T || py >= y + T || pz >= z + T) continue;
        if (want(comp(i))) good++; else bad++;
      }
      const sc = good - 4 * bad;
      if (sc > bs) { bs = sc; best = [x, y, z]; }
    }
    return best;
  };
  const tpl = {};
  if (s.json.illustration) {
    // Use explicit generic tiles only. The infection landmarks must remain unique.
    for (const [key,buf] of Object.entries(s.json._tplBufs || {})) {
      const f = new Float32Array(buf), mols = [];
      for (let i=0; i+8<=f.length; i+=8) mols.push(Array.from(f.subarray(i,i+8)));
      const T = s.json.templates[key].tile_nm;
      if (key==='surface') tpl.mem = {S:T,mols};
      else tpl[key==='nucleus' ? 'nuc' : key] = {T,mols};
    }
    tpl.mem ||= {S:200,mols:[]};
    tpl.memLib = curvedMembraneLibrary(s);
    return tpl;
  }
  const Tc = 150, oc = bestCube((c) => c === 'cytosol', Tc);
  if (oc) tpl.cyto = { T: Tc, mols: pick((i) => comp(i) === 'cytosol' && !big(i), oc, [Tc, Tc, Tc]) };
  const Tm = 120, om = bestCube((c) => c === 'mito_matrix', Tm);
  if (om) tpl.mito = { T: Tm, mols: pick((i) => comp(i) === 'mito_matrix', om, [Tm, Tm, Tm]) };
  tpl.memLib = curvedMembraneLibrary(s);
  for (const [key, buf] of Object.entries(s.json._tplBufs || {})) {
    const f = new Float32Array(buf), T = s.json.templates[key].tile_nm, mols = [];
    for (let i = 0; i + 8 <= f.length; i += 8) if (f[i + 7] < s.nt) mols.push([f[i], f[i + 1], f[i + 2], f[i + 3], f[i + 4], f[i + 5], f[i + 6], f[i + 7]]);
    if (key === 'nucleus') tpl.nuc = { T, mols };
    if (key === 'granule') tpl.gran = { T, mols };
  }
  const S = 200, memComps = new Set(['plasma_membrane', 'gpi_anchored', 'pm_inner', 'cortex', 'extracellular', 'glycolipid']);
  const ccx = (lo[0] + hi[0]) / 2, ccz = (lo[2] + hi[2]) / 2;
  const mo = [ccx - S / 2, pmY - 75, ccz - S / 2];
  const mm = pick((i) => memComps.has(comp(i)), mo, [S, 150, S]); // big glycocalyx proteins too, or streamed surfaces look bald next to the region
  tpl.mem = { S, mols: mm.map((m) => [m[0] - S / 2, m[1] - 75, m[2] - S / 2, m[3], m[4], m[5], m[6], m[7]]) }; // local: y = membrane normal, 0 at midplane
  return tpl;
}
// Membrane-protein libraries learned from the region's curved membranes (mitochondrial outer/inner, ER):
// each entry is a type with its orientation and height relative to the local surface frame (Y = outward
// normal, X = tube axis or any tangent), plus the measured density per nm^2. Streamed membranes use them.
function surfaceFrame(m, p) { // outward normal, tangent and height of p for a region membrane (cylinder or ellipsoid)
  const ax = nrm(m.axis || [0, 0, 1]), v = sub(p, m.center);
  if (m.shape === 'cylinder') {
    const rad = sub(v, scl(ax, dot(v, ax))), rr = len(rad) || 1e-6, n = scl(rad, 1 / rr);
    return { n, X: ax, h: rr - m.radius };
  }
  const [b1, b2] = basis(ax), R = m.radii, L = [dot(v, ax), dot(v, b1), dot(v, b2)];
  const g = nrm([L[0] / R[0] ** 2, L[1] / R[1] ** 2, L[2] / R[2] ** 2]), n = nrm(add(scl(ax, g[0]), add(scl(b1, g[1]), scl(b2, g[2]))));
  const lv = Math.hypot(L[0] / R[0], L[1] / R[1], L[2] / R[2]) || 1e-6;
  return { n, X: nrm(cross(n, Math.abs(n[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0])), h: (lv - 1) * len(v) / lv };
}
function qConj(q) { return [-q[0], -q[1], -q[2], q[3]]; }
function curvedMembraneLibrary(s) {
  const B = s.base || s, P = B.inst, box = s.json.region && s.json.region.box, lib = {};
  const inBox = (p) => !box || (p[0] >= box[0][0] && p[0] <= box[1][0] && p[1] >= box[0][1] && p[1] <= box[1][1] && p[2] >= box[0][2] && p[2] <= box[1][2]);
  for (const key of ['mito_outer', 'mito_inner', 'er']) {
    const ms = (s.json.membranes || []).filter((m) => (key === 'er' ? m.compartment === 'er_membrane' : m.id === key) && m.shape !== 'plane');
    if (!ms.length) continue;
    const entries = [];
    for (let i = 0; i < B.n; i++) {
      const t = B.typeOf[i];
      if (s.types[t].membrane !== key) continue;
      const p = [P[i * 8], P[i * 8 + 1], P[i * 8 + 2]], q = [P[i * 8 + 3], P[i * 8 + 4], P[i * 8 + 5], P[i * 8 + 6]];
      let best = null;
      for (const m of ms) { const f = surfaceFrame(m, p); if (!best || Math.abs(f.h) < Math.abs(best.h)) best = f; }
      const Z = cross(best.X, best.n), qF = qFromBasis(best.X, best.n, Z), qL = qmulV(qConj(qF), q);
      entries.push([t, qL[0], qL[1], qL[2], qL[3], best.h]);
    }
    // membrane area inside the box (Monte Carlo over each surface)
    let area = 0;
    const rnd = rng32(5);
    for (const m of ms) {
      if (m.shape === 'cylinder') { area += 2 * Math.PI * m.radius * (m.length || 100); continue; }
      const ax = nrm(m.axis), [b1, b2] = basis(ax), R = m.radii, pp = 1.6075;
      const full = 4 * Math.PI * Math.pow((Math.pow(R[0] * R[1], pp) + Math.pow(R[0] * R[2], pp) + Math.pow(R[1] * R[2], pp)) / 3, 1 / pp);
      let inside = 0, tot = 0;
      const wmax = Math.max(R[1] * R[2], R[0] * R[2], R[0] * R[1]);
      while (tot < 3000) {
        let u = [rnd() * 2 - 1, rnd() * 2 - 1, rnd() * 2 - 1]; const l = Math.hypot(...u);
        if (l > 1 || l < 1e-3) continue; u = scl(u, 1 / l);
        if (rnd() * wmax > Math.hypot(u[0] * R[1] * R[2], u[1] * R[0] * R[2], u[2] * R[0] * R[1])) continue;
        tot++;
        if (inBox(add(m.center, add(scl(ax, u[0] * R[0]), add(scl(b1, u[1] * R[1]), scl(b2, u[2] * R[2])))))) inside++;
      }
      area += full * inside / tot;
    }
    if (entries.length && area > 0) lib[key] = { entries, density: entries.length / area };
  }
  // ER lumen cargo: types and number density from the region's tubules
  const tubes = (s.json.membranes || []).filter((m) => m.compartment === 'er_membrane' && m.shape === 'cylinder');
  if (tubes.length) {
    const lum = [];
    for (let i = 0; i < B.n; i++) if (s.types[B.typeOf[i]].compartment === 'er_lumen') lum.push(B.typeOf[i]);
    const vol = tubes.reduce((a, m) => a + Math.PI * (m.radius - 4) ** 2 * (m.length || 100), 0);
    if (lum.length) lib.erLumen = { types: lum, density: lum.length / vol };
  }
  // The illustrated host has no ER in the packed surface box. Its
  // proxy models use +Z toward the lumen, local +Y toward cytosol.
  if (s.json.illustration==='lung') {
    // Build a compact inverse CDF once, outside the worker sampling loop.
    const weighted=role=>{
      const pool=s.types.filter(t=>t.localRole===role && (!s.json.budgets?.[role] || t.copies>0));
      const weight=t=>t.copies ?? t.weight;
      if (!pool.length) return [];
      const sum=pool.reduce((total,t)=>total+weight(t),0);
      let i=0,hi=weight(pool[0]);
      return Array.from({length:4096},(_,k)=>{
        while (i+1<pool.length && hi<(k+.5)*sum/4096) hi+=weight(pool[++i]);
        return pool[i].id;
      });
    };
    for (const [key,role,sign] of [['er','er',1],['mito_outer','mito',1],['mito_inner','innerMito',-1]]) {
      const entries=weighted(role).map(id=>[id,sign*Math.SQRT1_2,0,0,Math.SQRT1_2,0]);
      const budget=s.json.budgets?.[role];
      if (entries.length) lib[key]={entries,density:budget ? budget.molecules/budget.area_nm2 : .009};
    }
    const types=weighted('erFluid');
    const b=s.json.budgets?.erFluid;
    if (types.length) lib.erLumen={types,density:b ? b.molecules/b.volume_nm3 : .002};
  }
  const ribo = s.types.findIndex(t=>s.json.illustration ? t.localRole==='roughER' : /80S ribosome/i.test(t.name||''));
  if (ribo >= 0) lib.ribosome = ribo;
  const G = s.json.templates && s.json.templates.golgi;
  if (G) {
    const mem = [], lumen = [], cyto = [];
    for (const t of G.types) {
      const ty = s.types[t]; if (!ty) continue;
      const role = ty.golgi_role || (ty.frame === 'membrane' ? 'membrane' : 'lumen');
      if (ty.localRole && s.json.budgets?.[ty.localRole] && !ty.copies) continue;
      (role === 'membrane' ? mem : role === 'cytosolic' ? cyto : lumen).push([t, (ty.localRole && ty.copies) || ty.golgi_share || 0.01, ty.frame === 'membrane' ? 1 : 0]);
    }
    const shareOf = (L) => L.reduce((a, e) => a + e[1], 0);
    const tot = shareOf(mem) + shareOf(lumen) + shareOf(cyto) || 1;
    lib.golgi = { mem, lumen, cyto, memDens: (G.membrane_per_nm2 || 0.004) * Math.max(0.15, shareOf(mem) / tot) * 2,
      cytoDens: (G.membrane_per_nm2 || 0.004) * shareOf(cyto) / tot * 2, lumDens: (G.lumen_g_per_l || 120) * 0.6022 / 60000 }; // g/L x 1e-24 L/nm3 x NA / 60 kDa -> molecules per nm3
  }
  if (G && s.json.budgets?.golgiFluid) {
    const {golgi, golgiFluid}=s.json.budgets;
    lib.golgi.memDens=golgi.molecules/golgi.area_nm2;
    lib.golgi.lumDens=golgiFluid.molecules/golgiFluid.volume_nm3;
  }
  return lib;
}
function qFromBasis(X, Y, Z) { // rotation matrix columns X, Y, Z -> quaternion [x, y, z, w]
  const m00 = X[0], m11 = Y[1], m22 = Z[2], tr = m00 + m11 + m22;
  let q;
  if (tr > 0) { const t = Math.sqrt(tr + 1) * 2; q = [(Y[2] - Z[1]) / t, (Z[0] - X[2]) / t, (X[1] - Y[0]) / t, 0.25 * t]; }
  else if (m00 > m11 && m00 > m22) { const t = Math.sqrt(1 + m00 - m11 - m22) * 2; q = [0.25 * t, (Y[0] + X[1]) / t, (Z[0] + X[2]) / t, (Y[2] - Z[1]) / t]; }
  else if (m11 > m22) { const t = Math.sqrt(1 + m11 - m00 - m22) * 2; q = [(Y[0] + X[1]) / t, 0.25 * t, (Z[1] + Y[2]) / t, (Z[0] - X[2]) / t]; }
  else { const t = Math.sqrt(1 + m22 - m00 - m11) * 2; q = [(Z[0] + X[2]) / t, (Z[1] + Y[2]) / t, 0.25 * t, (X[1] - Y[0]) / t]; }
  const l = Math.hypot(...q); return q.map((v) => v / l);
}
function qmulV(a, b) {
  return [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
}
const NE_SEP = 16, NE_GAP = 24; // nuclear envelope: membranes at +-NE_SEP nm from the surface; molecules keep NE_GAP away
const FALL = 4.0, SHELL = isMobile ? 1.7 : 2.0; // transition shell: keep probability (Rs/d)^FALL out to SHELL x Rs
function streamFill(s, c, Rs, part, shape) {
  // The streamed region is shaped to the frame, not a ball. SH holds the camera axes and a
  // multiplier per axis, normalised so the three multiply to 1: the region covers a wide window
  // without costing more volume than the sphere it replaces. Distances to the centre go through
  // areach(), so every reach test below reads in units of Rs exactly as it did before.
  const SHP = shape && shape.k ? shape : null;
  const areach = SHP
    ? (p) => { const v = sub(p, c);
        const x = dot(v, SHP.rt) / SHP.k[0], y = dot(v, SHP.up) / SHP.k[1], z = dot(v, SHP.fw) / SHP.k[2];
        return Math.sqrt(x * x + y * y + z * z); }
    : (p) => len(sub(p, c));
  const kMax = SHP ? Math.max(SHP.k[0], SHP.k[1], SHP.k[2]) : 1;   // bounding box of the ellipsoid
  const PK = part ? part.k : 0, PN = part ? part.n : 1, mine = (i) => i % PN === PK; // share of the work for this worker
  const random=rng32(71123+PK*1013);
  let tileN = 0;
  const g = s.ctx.geo, tpl = s.tpl, out = [], mems = [], fine = [], TM = {}, t00 = performance.now();
  let tLast = t00; const mark = (k) => { const t = performance.now(); TM[k] = (TM[k] || 0) + t - tLast; tLast = t; };
  const R2 = Rs * SHELL;
  const hrand = (p) => { const v = Math.sin(p[0] * 12.9898 + p[1] * 78.233 + p[2] * 37.719) * 43758.5453; return v - Math.floor(v); };
  const ctxK = (t) => { const cp = s.types[t].compartment; return cp === 'granule' ? 5 : cp.startsWith('mito') ? 4 : cp.startsWith('er_') ? 9 : cp === 'nucleus' || cp === 'chromatin' ? 2 : /plasma_membrane|gpi|pm_inner|extracellular|glycolipid/.test(cp) ? 1 : 0; };
  const tcol = (t) => s.types[t].color || [0.6, 0.6, 0.7];
  const lo = s.ctx.boxLo, hi = s.ctx.boxHi, pad = -10, SH = g.SH; // reach 10 nm into the box: the region packer keeps a molecule-free skin at its walls
  const inRegion = (p) => p[0] > lo[0] - pad && p[0] < hi[0] + pad && p[1] > lo[1] - pad && p[1] < hi[1] + pad && p[2] > lo[2] - pad && p[2] < hi[2] + pad;
  const inMito = (p, m, pad = -12) => { // region mitochondrion: its ellipsoid; others: capsules of total length L
    const v = sub(p, m.p), a = dot(v, m.d);
    if (m.region) { const ra = m.L / 2 + pad, rr = m.r + pad; if (ra <= 0 || rr <= 0) return false; return (a / ra) ** 2 + (len(sub(v, scl(m.d, a))) / rr) ** 2 < 1; }
    const t = clamp(a, -(m.L / 2 - m.r), m.L / 2 - m.r); return len(sub(v, scl(m.d, t))) < m.r + pad;
  };
  const inER = (p, pad2) => g.er.some((e) => { const v = sub(p, e.c), t = dot(v, e.a); return Math.abs(t) < e.L / 2 && len(sub(v, scl(e.a, t))) < e.r + pad2; });
  // per-tile obstacle lists: each molecule is only tested against what is near its tile
  let near = null;
  const tileObstacles = (mid, half) => {
    const rad = half * 1.75 + 40;
    return {
      mito: g.mito.filter((m) => len(sub(mid, m.p)) < m.L / 2 + m.r + rad),
      gran: g.gran.filter((q) => len(sub(mid, q.p)) < q.r + rad),
      nuc: Math.abs(SH.nucDepth(mid)) < rad + 30,
      surf: Math.abs(SH.cellDepth(mid)) < rad + 120,
      er: g.er.filter((e) => { const v = sub(mid, e.c), t = dot(v, e.a); return Math.abs(t) < e.L / 2 + rad && len(sub(v, scl(e.a, t))) < e.r + rad; }),
      sheet: (g.erSheets || []).filter((sh) => { const od = -SH.nucDepth(mid); return dot(nrm(sub(mid, g.N.center)), sh.u0) > sh.cosA - rad / 2000 && Math.abs(od - sh.d) < sh.w + rad; }),
      golgi: (g.golgi || []).filter((gz) => len(sub(mid, gz.c)) < gz.R + rad + 60),
      ves: (g.gves || []).filter((v) => len(sub(mid, v.p)) < v.r + rad),
      region: mid[0] > lo[0] - rad && mid[0] < hi[0] + rad && mid[1] > lo[1] - rad && mid[1] < hi[1] + rad && mid[2] > lo[2] - rad && mid[2] < hi[2] + rad,
    };
  };
  // Both tiled and individual molecules must respect the illustrated lumen.
  const inAssembly = p => {
    if (!g.assembly) return false;
    const x=p[0]-g.assembly[0], z=p[2]-g.assembly[2];
    // Match cisterna() in build_lung.py with clearance for molecular radii.
    if (Math.abs(x)>177 || Math.abs(z)>109) return false;
    const warp=(.00045*x*x+4*Math.sin(z/31+x/43))*Math.min(1,(x*x+z*z)/3600);
    const y=p[1]-g.assembly[1]-18-warp;
    return ((x/177)**2+(z/109)**2)**2+(y/61)**4 < 1;
  };
  const okCyto = (p) => (!near.surf || SH.cellDepth(p) > 12) && (!near.nuc || SH.nucDepth(p) < -NE_GAP) &&
    (!near.er.length || !near.er.some((e) => { const v = sub(p, e.c), t = dot(v, e.a); return Math.abs(t) < e.L / 2 && len(sub(v, scl(e.a, t))) < e.r + 8; })) &&
    !near.mito.some((m) => inMito(p, m, 30)) && !near.gran.some((q) => len(sub(p, q.p)) < q.r + 15) && (!near.region || !inRegion(p)) &&
    (!near.sheet.length || !inSheet(p, 10)) && (!near.golgi.length || !near.golgi.some((gz) => { const L = golgiL(gz, p); return L.rho < gz.R + 12 && Math.abs(L.h) < gz.w + 10; })) &&
    (!near.ves.length || !near.ves.some((v) => len(sub(p, v.p)) < v.r + 6));
  const inSheet = (p, pad) => { const od = -SH.nucDepth(p), u = nrm(sub(p, g.N.center)); return g.erSheets.some((sh) => dot(u, sh.u0) > sh.cosA && Math.abs(od - sh.d) < sh.w + pad); };
  const rotY = [[0, 0, 0, 1], [0, 0.7071068, 0, 0.7071068], [0, 1, 0, 0], [0, 0.7071068, 0, -0.7071068]];
  const hash = (a, b, c2) => (((a * 73856093) ^ (b * 19349663) ^ (c2 * 83492791)) >>> 0);
  const drape = conformer(SH);
  const golgiL = (gz, p) => { const v = sub(p, gz.c), u = dot(v, gz.b1), w = dot(v, gz.b2), rho2 = u * u + w * w; return { u, w, rho: Math.sqrt(rho2), h: dot(v, gz.n) + rho2 / (2 * gz.Rc) }; };
  const randQ = () => { const u1 = random(), u2 = random() * 6.2832, u3 = random() * 6.2832, a = Math.sqrt(1 - u1), b = Math.sqrt(u1); return [a * Math.sin(u2), a * Math.cos(u2), b * Math.sin(u3), b * Math.cos(u3)]; };
  const pickW = (list) => { let tot = 0; for (const e of list) tot += e[1]; let r = random() * tot; for (const e of list) { r -= e[1]; if (r <= 0) return e[0]; } return list[0][0]; };
  // one molecule into the stream: full detail inside Rs (dithered edge), thinned and enlarged stand-ins beyond
  const bound=[];
  const emitMol = (pos, q, t, k, attached=false) => {
    const d = Math.hypot(pos[0] - c[0], pos[1] - c[1], pos[2] - c[2]);
    if (d > R2 || inRegion(pos) || inAssembly(pos)) return;
    const hand = d > Rs * 0.8 && hrand(add(pos, [7, 3, 5])) < (d - Rs * 0.8) / (Rs * 0.2);
    if (d > Rs || hand) {
      const pk = d > Rs ? (Rs / d) ** FALL : 1;
      if (hrand(pos) > pk) return;
      const r0 = s.info[t].proxyR || s.info[t].radius, col = tcol(t);
      fine.push(pos[0], pos[1], pos[2], Math.min(r0 * Math.min(3.2, Math.cbrt(1 / pk)), Math.max(r0, 11)) * 0.8, col[0], col[1], col[2], k + 16);
      return;
    }
    if (attached) bound.push(out.length/8);
    out.push(pos[0], pos[1], pos[2], q[0], q[1], q[2], q[3], t);
  };
  const outline = (p, col, k) => { // bilayer stand-in in the shell
    const d = areach(p);
    if (d < Rs * 0.8 || d > R2 || inRegion(p)) return;
    if (d < Rs && hrand(add(p, [7, 3, 5])) > (d - Rs * 0.8) / (Rs * 0.2)) return;
    const pk = d > Rs ? (Rs / d) ** (FALL * 0.6) : 1;
    if (hrand(p) > pk) return;
    fine.push(p[0], p[1], p[2], Math.min(5.6 / Math.sqrt(pk), 30), col[0], col[1], col[2], k + 16);
  };
  const place = (mols, origin, X, Y, Z, qT, test, dTile = 0, half = 0, cm = null, ownUV = null) => {
    // tiles in the shell visit a subsample: keep probability falls with distance, survivors grow to keep coverage
    const dmin = Math.max(Rs, dTile - half * 1.75), step = dTile - half * 1.75 > Rs ? Math.max(1, Math.floor((dmin / Rs) ** FALL)) : 1;
    const R2q = (R2 + 40) * (R2 + 40);
    for (let i = 0; i < mols.length; i += step) {
      const m = mols[i];
      if (ownUV && !ownUV(m[0], m[2])) continue; // patch ownership in tangent coordinates, before any work
      let px = origin[0] + X[0] * m[0] + Y[0] * m[1] + Z[0] * m[2], py = origin[1] + X[1] * m[0] + Y[1] * m[1] + Z[1] * m[2], pz = origin[2] + X[2] * m[0] + Y[2] * m[1] + Z[2] * m[2];
      if ((px - c[0]) ** 2 + (py - c[1]) ** 2 + (pz - c[2]) ** 2 > R2q) continue;
      let p = [px, py, pz];
      if (cm) p = drape(cm, p, [origin[0] + X[0] * m[0] + Z[0] * m[2], origin[1] + X[1] * m[0] + Z[1] * m[2], origin[2] + X[2] * m[0] + Z[2] * m[2]]);
      const d = areach(p);
      if (d > R2 || inAssembly(p)) continue;
      // dithered hand-over: across the outer fifth of Rs, molecules give way to stand-ins of the same size
      const hand = d > Rs * 0.8 && hrand(add(p, [7, 3, 5])) < (d - Rs * 0.8) / (Rs * 0.2);
      if (d > Rs || hand) {
        const pk = d > Rs ? (Rs / d) ** FALL : 1;
        if (hrand(p) > pk * step || !test(p)) continue;
        const t = m[7], r0 = s.info[t].proxyR || s.info[t].radius, r = Math.min(r0 * Math.min(3.2, Math.cbrt(1 / pk)), Math.max(r0, 11)) * 0.8, col = tcol(t);
        fine.push(p[0], p[1], p[2], r, col[0], col[1], col[2], ctxK(t) + 16);
        continue;
      }
      if (!test(p)) continue;
      const q = qmulV(qT, [m[3], m[4], m[5], m[6]]);
      out.push(p[0], p[1], p[2], q[0], q[1], q[2], q[3], m[7]);
    }
  };
  // cytoplasm and mitochondrial matrix tiles
  const okNuc = (p) => SH.nucDepth(p) > NE_GAP && (!near.region || !inRegion(p));
  const okGran = (p) => near.gran.some((q) => len(sub(p, q.p)) < q.r - 8) && (!near.region || !inRegion(p));
  for (const [key, T] of [['cyto', tpl.cyto && tpl.cyto.T], ['mito', tpl.mito && tpl.mito.T], ['nuc', tpl.nuc && tpl.nuc.T], ['gran', tpl.gran && tpl.gran.T]]) {
    if (!T) continue;
    const mols = tpl[key].mols;
    const Rb = R2 * kMax;
    for (let ix = Math.floor((c[0] - Rb) / T); ix <= Math.floor((c[0] + Rb) / T); ix++)
      for (let iy = Math.floor((c[1] - Rb) / T); iy <= Math.floor((c[1] + Rb) / T); iy++)
        for (let iz = Math.floor((c[2] - Rb) / T); iz <= Math.floor((c[2] + Rb) / T); iz++) {
          const o = [ix * T, iy * T, iz * T], mid = add(o, [T / 2, T / 2, T / 2]);
          const dT = areach(mid);
          if (dT > R2 + T * kMax) continue;
          const mito = g.mito.find((m) => len(sub(mid, m.p)) < m.L / 2 + m.r && inMito(mid, m, T / 2));
          if ((key === 'mito') !== !!mito) continue;
          const nd = SH.nucDepth(mid);
          // whole tile inside the nucleus or outside the cell (cytoplasm), or outside the nucleus (nucleoplasm)
          if (key === 'cyto' && (nd > T || SH.cellDepth(mid) < -T)) continue;
          if (key === 'nuc' && nd < -T) continue;
          if (key === 'gran' && !g.gran.some((q) => len(sub(mid, q.p)) < q.r + T * 0.87)) continue;
          if (!mine(tileN++)) continue;
          near = tileObstacles(mid, T / 2);
          const k = hash(ix, iy, iz) & 3, qT = rotY[k];
          const X = qrot(qT, [1, 0, 0]), Y = qrot(qT, [0, 1, 0]), Z = qrot(qT, [0, 0, 1]);
          const corner = add(mid, add(scl(X, -T / 2), add(scl(Y, -T / 2), scl(Z, -T / 2))));
          place(mols, corner, X, Y, Z, qT, key === 'mito' ? (p) => near.mito.some((m) => inMito(p, m)) && (!near.region || !inRegion(p)) : key === 'nuc' ? okNuc : key === 'gran' ? okGran : okCyto, dT, T / 2);
        }
  }
  mark('tiles');
  // Surface patches (cell membrane, nuclear envelope). Patch centers come from the grid cubes the surface
  // crosses; their spacing varies with slope, so each patch is drawn larger than its cube and every
  // molecule or lipid belongs only to its nearest patch center (a Voronoi tiling): no gaps, no doubles.
  const Sm = tpl.mem.S;
  const surfacePatches = (depthFn, surfFn, normFn, c0,reach=R2) => {
    const out = [];
    for (let ix = Math.floor((c[0] - reach) / Sm); ix <= Math.floor((c[0] + reach) / Sm); ix++)
      for (let iy = Math.floor((c[1] - reach) / Sm); iy <= Math.floor((c[1] + reach) / Sm); iy++)
        for (let iz = Math.floor((c[2] - reach) / Sm); iz <= Math.floor((c[2] + reach) / Sm); iz++) {
          const mid = [(ix + 0.5) * Sm, (iy + 0.5) * Sm, (iz + 0.5) * Sm];
          if (Math.abs(depthFn(mid)) > Sm * 2.2) continue;
          // Nearest surface point, not the one straight out from the center. Where a measured outline
          // slopes away from the center line, the straight projection lands in a neighboring cube and
          // the cube the surface really crosses is left without a patch.
          let ps = surfFn(nrm(sub(mid, c0)));
          for (let k = 0; k < 3; k++) { const m = normFn(ps); ps = surfFn(nrm(sub(sub(mid, scl(m, dot(sub(mid, ps), m))), c0))); }
          if (Math.floor(ps[0] / Sm) !== ix || Math.floor(ps[1] / Sm) !== iy || Math.floor(ps[2] / Sm) !== iz) continue;
          const dP = areach(ps);
          if (dP > reach + Sm * 1.5) continue;
          const n = normFn(ps), X = nrm(cross(n, Math.abs(n[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0])), Z = cross(X, n);
          out.push({ ps, n, X, Z, dP, ix, iz });
        }
    for (const P of out) P.cells = out.filter((Q) => Q !== P && len(sub(Q.ps, P.ps)) < Sm * 1.7).map((Q) => Q.ps);
    return out;
  };
  const owns = (P, f) => { const d0 = (f[0] - P.ps[0]) ** 2 + (f[1] - P.ps[1]) ** 2 + (f[2] - P.ps[2]) ** 2; return P.cells.every((q) => (f[0] - q[0]) ** 2 + (f[1] - q[1]) ** 2 + (f[2] - q[2]) ** 2 >= d0); };
  const standIns = (P, cm, k, col0, col1, skip) => { // bilayer stand-ins in the shell (lipids proper stop at Rs)
    if (P.dP + Sm > Rs * 0.8) {
      const nb = P.cells.map((q) => { const v = sub(q, P.ps); return [dot(v, P.X), dot(v, P.Z)]; });
      const cu = dot(sub(c, P.ps), P.X), cv = dot(sub(c, P.ps), P.Z), lo2 = (Rs * 0.8 - 30) ** 2, hi2 = (R2 + 30) ** 2;
      for (let u0 = -Sm * 0.8; u0 < Sm * 0.8; u0 += 7) for (let v0 = -Sm * 0.8; v0 < Sm * 0.8; v0 += 7) {
      const u = u0 + (hrand([u0, v0, P.ix]) - 0.5) * 4, v = v0 + (hrand([v0, u0, P.iz]) - 0.5) * 4;
      const dd = (u - cu) ** 2 + (v - cv) ** 2; // tangent-plane distance: a cheap bound before any 3D work
      if (dd > hi2) continue;
      const d0 = u * u + v * v;
      let mine = true;
      for (let j = 0; j < nb.length && mine; j++) if ((u - nb[j][0]) ** 2 + (v - nb[j][1]) ** 2 < d0) mine = false;
      if (!mine) continue;
      const foot = [P.ps[0] + P.X[0] * u + P.Z[0] * v, P.ps[1] + P.X[1] * u + P.Z[1] * v, P.ps[2] + P.X[2] * u + P.Z[2] * v];
      const p = drape(cm, foot), d = areach(p);
      if (d < Rs * 0.8 || d > R2 || skip(p)) continue;
      if (d < Rs && hrand(add(p, [7, 3, 5])) > (d - Rs * 0.8) / (Rs * 0.2)) continue;
      const pk = d > Rs ? (Rs / d) ** (FALL * 0.6) : 1;
      if (hrand(p) > pk) continue;
      const col = hrand(add(p, [1, 2, 3])) < 0.8 ? col0 : col1;
      fine.push(p[0], p[1], p[2], Math.min(5.2 / Math.sqrt(pk), 30), col[0], col[1], col[2], k);
      }
    }
  };
  for (const [pi, P] of surfacePatches(SH.cellDepth, SH.cellSurf, SH.cellNormal, g.cc).entries()) {
    if (!mine(pi)) continue;
    const qT = qFromBasis(P.X, P.n, P.Z), cmP = { conform: 'cell' };
    const test = (p) => !inRegion(p);
    const nb = P.cells.map((q) => { const v = sub(q, P.ps); return [dot(v, P.X), dot(v, P.Z)]; }); // neighbors in this patch's tangent plane
    for (const du of [-Sm, 0, Sm]) for (const dv of [-Sm, 0, Sm]) { // the template repeats; ownership trims it
      const o = add(P.ps, add(scl(P.X, du), scl(P.Z, dv))), lim = Sm * 0.8;
      place(tpl.mem.mols, o, P.X, P.n, P.Z, qT, test, P.dP, Sm * 0.9, cmP, (mu, mv) => {
        const u = du + mu, v = dv + mv;
        if (u > lim || u < -lim || v > lim || v < -lim) return false;
        const d0 = u * u + v * v;
        for (let j = 0; j < nb.length; j++) if ((u - nb[j][0]) ** 2 + (v - nb[j][1]) ** 2 < d0) return false;
        return true;
      });
    }
    standIns(P, cmP, 17, [0.93, 0.87, 0.74], [0.80, 0.86, 0.95], inRegion);
    mems.push({ shape: 'plane', center: P.ps, axis: P.n, basis: [P.X, P.Z], size: [Sm * 1.6, Sm * 1.6], thickness: 4, outsideBox: true, conform: 'cell', cells: P.cells,
      lipid_colors: [[0.93, 0.87, 0.74], [0.80, 0.86, 0.95]], lipid_weights: [0.8, 0.2], clipC: c, clipR: Rs });
  }
  mark('pm');
  // nuclear envelope: inner and outer membranes on the irregular nucleus, with holes at the pores
  // ER sheets are offset from the nuclear hull. Include the source
  // patches even when a tight molecular window excludes the hull itself.
  const depth=Math.abs(SH.nucDepth(c));
  const erReach=Math.max(0,...(g.erSheets||[]).map(sh=>sh.d+sh.w));
  const neP = (tpl.nuc || erReach) && depth<R2+erReach+Sm
    ? surfacePatches(SH.nucDepth, SH.nucSurf, SH.nucNormal, g.N.center,R2+Math.min(depth+Sm,erReach)) : [];
  // lipidPoints assigns each head to the nearest patch. Both sides of a seam
  // must compare the same two centers, even across different stream workers.
  // Translating all neighbors along the current patch's direction leaves a
  // strip that neither patch owns on the outside of a curved sheet.
  const normals = new Map(neP.map(P => [P.ps, P.n]));
  const envelopeCenter = (p, off) => add(p, scl(normals.get(p), off));
  const erCenter = (p, off) => add(p, scl(nrm(sub(p, g.N.center)), off));
  if (tpl.nuc) for (const [pi, P] of neP.entries()) {
    if (P.dP>R2+Sm*1.5) continue;
    if (!mine(pi + 7)) continue;
    const holes = g.pores.filter((q) => len(sub(q, P.ps)) < Sm * 1.2).map((q) => [q, 52]);
    for (const off of [-NE_SEP, NE_SEP]) {
      const pc = envelopeCenter(P.ps, off), cm = { conform: 'nuc', conformDepth: off };
      const Pc = { ...P, ps: pc, cells: P.cells.map(q => envelopeCenter(q, off)) };
      if (areach(pc) < Rs + Sm*1.15) mems.push({ shape: 'plane', center: pc, axis: P.n, basis: [P.X, P.Z], size: [Sm * 1.6, Sm * 1.6], thickness: 4, outsideBox: true,
        conform: 'nuc', conformDepth: off, cells: Pc.cells, lipid_colors: [[0.86, 0.80, 0.93], [0.93, 0.87, 0.74]], lipid_weights: [0.7, 0.3], clipC: c, clipR: Rs, holes });
      standIns(Pc, cm, 19, [0.86, 0.80, 0.93], [0.86, 0.80, 0.93], (p) => holes.some(([q, r]) => len(sub(p, q)) < r));
    }
  }
  mark('ne');
  // rough ER sheets: paired membranes over a cap of the nuclear surface, ER proteins, ribosomes on both
  // cytosolic faces, lumen cargo between (libraries learned from the region)
  const lib0 = tpl.memLib || {};
  for (const [pi, P] of neP.entries()) {
    if (!mine(pi + 11)) continue;
    const dirP = nrm(sub(P.ps, g.N.center));
    for (const sh of g.erSheets || []) {
      if (dot(dirP, sh.u0) < sh.cosA - 0.08 || len(sub(add(P.ps,scl(dirP,sh.d)),c))>R2+Sm*1.25+sh.w) continue;
      const cap = { c0: g.N.center, u0: sh.u0, cosA: sh.cosA };
      const inCap = (p) => dot(nrm(sub(p, g.N.center)), sh.u0) > sh.cosA;
      const nb = P.cells.map((q) => { const v = sub(q, P.ps); return [dot(v, P.X), dot(v, P.Z)]; });
      const own = (u, v) => { if (Math.abs(u) > Sm * 0.8 || Math.abs(v) > Sm * 0.8) return false; const d0 = u * u + v * v; return nb.every(([a, b]) => (u - a) ** 2 + (v - b) ** 2 >= d0); };
      const at = (u, v, depthOff) => drape({ conform: 'nuc', conformDepth: depthOff }, [P.ps[0] + P.X[0] * u + P.Z[0] * v, P.ps[1] + P.X[1] * u + P.Z[1] * v, P.ps[2] + P.X[2] * u + P.Z[2] * v]);
      for (const sg of [-1, 1]) {
        const off = sh.d + sg * sh.w, nc = scl(P.n, sg); // cytosolic side: away from the lumen
        const pc = erCenter(P.ps, off);
        if (areach(pc) < Rs + Sm*1.15) mems.push({ shape: 'plane', center: pc, axis: P.n, basis: [P.X, P.Z], size: [Sm * 1.6, Sm * 1.6], thickness: 4, outsideBox: true,
          conform: 'nuc', conformDepth: off, cells: P.cells.map(q => erCenter(q, off)), cap, lipid_colors: [[0.74, 0.88, 0.70], [0.93, 0.87, 0.74]], lipid_weights: [0.7, 0.3], clipC: c, clipR: Rs });
        const area = Sm * Sm;
        const nP = lib0.er ? Math.round(lib0.er.density * area) : 0, nR = lib0.ribosome != null ? Math.round(0.0006 * area) : 0;
        for (let i = 0; i < nP + nR; i++) {
          const u = (random() - 0.5) * Sm * 1.6, v = (random() - 0.5) * Sm * 1.6;
          if (!own(u, v)) continue;
          const sp = at(u, v, off);
          if (!inCap(sp) || areach(sp) > R2) continue;
          if (i < nP) {
            const e = lib0.er.entries[Math.floor(random() * lib0.er.entries.length)], Z = cross(P.X, nc);
            emitMol(add(sp, scl(nc, e[5])), qmulV(qFromBasis(P.X, nc, Z), [e[1], e[2], e[3], e[4]]), e[0], 9);
          } else emitMol(add(sp, scl(nc, 15)), randQ(), lib0.ribosome, 9, true);
        }
        for (let u = -Sm * 0.8; u < Sm * 0.8; u += 8) for (let v = -Sm * 0.8; v < Sm * 0.8; v += 8) {
          if (!own(u, v)) continue;
          const sp = at(u + (random() - 0.5) * 4, v + (random() - 0.5) * 4, off);
          if (inCap(sp)) outline(sp, [0.74, 0.88, 0.70], 9);
        }
      }
      if (lib0.erLumen) for (let i = 0, n = Math.round(lib0.erLumen.density * Sm * Sm * (2 * sh.w - 12)); i < n; i++) {
        const u = (random() - 0.5) * Sm * 1.6, v = (random() - 0.5) * Sm * 1.6;
        if (!own(u, v)) continue;
        const sp = at(u, v, sh.d + (random() * 2 - 1) * (sh.w - 7));
        if (inCap(sp)) emitMol(sp, randQ(), lib0.erLumen.types[Math.floor(random() * lib0.erLumen.types.length)], 9);
      }
    }
  }
  // ER tubule lumens
  if (lib0.erLumen) for (const [ei, e] of g.er.entries()) {
    if (!mine(ei + 3)) continue;
    const v0 = sub(c, e.c), tc = dot(v0, e.a), t0 = Math.max(-e.L / 2, tc - R2), t1 = Math.min(e.L / 2, tc + R2);
    if (t1 <= t0 || len(sub(v0, scl(e.a, tc))) > R2 + e.r) continue;
    const [b1, b2] = basis(e.a), ri = e.r - 8;
    for (let i = 0, n = Math.round(lib0.erLumen.density * Math.PI * ri * ri * (t1 - t0)); i < n; i++) {
      const t = t0 + random() * (t1 - t0), a = random() * 6.2832, q = ri * Math.sqrt(random());
      emitMol(add(e.c, add(scl(e.a, t), add(scl(b1, Math.cos(a) * q), scl(b2, Math.sin(a) * q)))), randQ(), lib0.erLumen.types[Math.floor(random() * lib0.erLumen.types.length)], 9);
    }
  }
  // Golgi cisternae: membranes, docked enzymes (catalytic domain in the lumen), lumen cargo, rim vesicles
  const GL = lib0.golgi;
  for (const [gi, gz] of (g.golgi || []).entries()) {
    if (!mine(gi + 13) || areach(gz.c) > R2 + gz.R) continue;
    for (const sg of [-1, 1]) {
      if (areach(gz.c) < Rs + gz.R) mems.push({ shape: 'disc', center: gz.c, axis: gz.n, basis: [gz.b1, gz.b2], radius: gz.R, curvature: gz.Rc, offset: sg * gz.w,
        thickness: 4, outsideBox: true, clipC: c, clipR: Rs, lipid_colors: [[0.96, 0.80, 0.52], [0.93, 0.87, 0.74]], lipid_weights: [0.7, 0.3] });
    }
    const surfAt = (rho, a, hOff) => {
      const u = rho * Math.cos(a), w = rho * Math.sin(a), nl = nrm(add(gz.n, scl(add(scl(gz.b1, u), scl(gz.b2, w)), 1 / gz.Rc)));
      const foot = add(gz.c, add(scl(gz.b1, u), add(scl(gz.b2, w), scl(gz.n, -(u * u + w * w) / (2 * gz.Rc)))));
      return { p: add(foot, scl(nl, hOff)), nl };
    };
    const area = Math.PI * gz.R * gz.R;
    if (GL && GL.mem.length) for (const sg of [-1, 1]) for (let i = 0, n = Math.round(GL.memDens * area); i < n; i++) {
      const S2 = surfAt(gz.R * Math.sqrt(random()), random() * 6.2832, sg * gz.w);
      if (areach(S2.p) > R2) continue;
      const t = pickW(GL.mem), oriented = GL.mem.find((e) => e[0] === t)[2];
      // oriented enzymes: shape +z (non-cytoplasmic side) into the lumen; others centered on the bilayer
      const Z = scl(S2.nl, -sg), X0 = nrm(cross(Z, Math.abs(Z[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])), a = random() * 6.2832;
      const X = add(scl(X0, Math.cos(a)), scl(cross(Z, X0), Math.sin(a)));
      emitMol(S2.p, oriented ? qFromBasis(X, cross(Z, X), Z) : randQ(), t, 6);
    }
    if (GL && GL.cyto.length) for (const sg of [-1, 1]) for (let i = 0, n = Math.round(GL.cytoDens * area); i < n; i++) {
      const t = pickW(GL.cyto), r = (s.types[t].reff || 3) + 4;
      const S2 = surfAt(gz.R * Math.sqrt(random()), random() * 6.2832, sg * (gz.w + r)); // coat and traffic proteins on the cytosolic faces
      if (areach(S2.p) <= R2) emitMol(S2.p, randQ(), t, 6);
    }
    // lumen: resident soluble proteins plus secretory cargo in transit from the ER
    const cargo = lib0.erLumen ? lib0.erLumen.types : [];
    if (GL && (GL.lumen.length || cargo.length)) for (let i = 0, n = Math.round(GL.lumDens * area * (2 * gz.w - 8)); i < n; i++) {
      const S2 = surfAt(gz.R * Math.sqrt(random()), random() * 6.2832, (random() * 2 - 1) * (gz.w - 5));
      const t = GL.lumen.length && (random() < 0.3 || !cargo.length) ? pickW(GL.lumen) : cargo[Math.floor(random() * cargo.length)];
      emitMol(S2.p, randQ(), t, 6);
    }
    for (let i = 0, n = Math.round(area / 60); i < n; i++) for (const sg of [-1, 1]) {
      const S2 = surfAt(gz.R * Math.sqrt(random()), random() * 6.2832, sg * gz.w);
      outline(S2.p, [0.96, 0.80, 0.52], 6);
    }
  }
  for (const [vi, v] of (g.gves || []).entries()) {
    if (!mine(vi + 17) || areach(v.p) > Rs + v.r) continue;
    mems.push({ shape: 'sphere', center: v.p, radius: v.r, thickness: 4, outsideBox: true, clipC: c, clipR: Rs, lipid_colors: [[0.96, 0.80, 0.52]], lipid_weights: [1] });
  }
  mark('er+golgi');
  // proteins on curved organelle membranes outside the region (mitochondria, ER), from the region's libraries,
  // plus bilayer stand-ins in the shell so organelle outlines stay closed across the transition
  const lib = tpl.memLib || {};
  const curved = [];
  for (const [mi, m] of g.mito.entries()) {
    if (!mine(mi) || areach(m.p) > R2 + m.L / 2 + m.r) continue;
    if (m.region) {
      curved.push({ kind: 'ell', center: m.p, axis: m.d, radii: [m.L / 2, m.r, m.r], key: 'mito_outer', k: 4 });
      curved.push({ kind: 'ell', center: m.p, axis: m.d, radii: [m.L / 2 - m.ims, m.r - m.ims, m.r - m.ims], key: 'mito_inner', k: 4 });
    } else {
      curved.push({ kind: 'cap', center: m.p, axis: m.d, Lc: m.L - 2 * m.r, radius: m.r - 12, key: 'mito_outer', k: 4 });
      curved.push({ kind: 'cap', center: m.p, axis: m.d, Lc: m.L - 2 * m.r, radius: m.r - 21, key: 'mito_inner', k: 4 });
    }
  }
  for (const [ei, e] of g.er.entries()) if (mine(ei + 3)) curved.push({ kind: 'cyl', center: e.c, axis: e.a, Lc: e.L, radius: e.r, key: 'er', k: 9 });
  if (tpl.gran) for (const [gi, q] of g.gran.entries()) {
    if (!mine(gi + 5) || areach(q.p) > R2 + q.r) continue;
    curved.push({ kind: 'ell', center: q.p, axis: [1, 0, 0], radii: [q.r, q.r, q.r], key: 'granule', k: 5 });
    if (areach(q.p) < Rs + q.r) mems.push({ shape: 'sphere', center: q.p, radius: q.r, thickness: 4, outsideBox: true, clipC: c, clipR: Rs,
      lipid_colors: [[0.92, 0.74, 0.80], [0.93, 0.87, 0.74]], lipid_weights: [0.6, 0.4] });
  }
  const sampleSurface = (S, dens, fn) => { // area-uniform random points (with outward normals) within R2 of c
    const ax = nrm(S.axis), [b1, b2] = basis(ax), tc = dot(sub(c, S.center), ax);
    if (S.kind === 'ell') {
      const R = S.radii, pp = 1.6075, wmax = Math.max(R[1] * R[2], R[0] * R[2], R[0] * R[1]);
      const area = 4 * Math.PI * Math.pow((Math.pow(R[0] * R[1], pp) + Math.pow(R[0] * R[2], pp) + Math.pow(R[1] * R[2], pp)) / 3, 1 / pp);
      for (let got = 0, n = Math.round(area * dens), tries = 0; got < n && tries < n * 8; tries++) {
        let u = [random() * 2 - 1, random() * 2 - 1, random() * 2 - 1]; const l = Math.hypot(...u);
        if (l > 1 || l < 1e-3) continue; u = scl(u, 1 / l);
        if (random() * wmax > Math.hypot(u[0] * R[1] * R[2], u[1] * R[0] * R[2], u[2] * R[0] * R[1])) continue;
        got++;
        const p = add(S.center, add(scl(ax, u[0] * R[0]), add(scl(b1, u[1] * R[1]), scl(b2, u[2] * R[2]))));
        if (areach(p) > R2) continue;
        const gq = nrm([u[0] / R[0], u[1] / R[1], u[2] / R[2]]);
        fn(p, nrm(add(scl(ax, gq[0]), add(scl(b1, gq[1]), scl(b2, gq[2])))), null);
      }
      return;
    }
    const t0 = Math.max(-S.Lc / 2, tc - R2), t1 = Math.min(S.Lc / 2, tc + R2);
    if (t1 > t0) for (let i = 0, n = Math.round(2 * Math.PI * S.radius * (t1 - t0) * dens); i < n; i++) {
      const t = t0 + random() * (t1 - t0), a = random() * 6.2832, rad = add(scl(b1, Math.cos(a)), scl(b2, Math.sin(a)));
      const p = add(S.center, add(scl(ax, t), scl(rad, S.radius)));
      if (areach(p) <= R2) fn(p, rad, ax);
    }
    if (S.kind === 'cap') for (const sg of [-1, 1]) {
      const cc0 = add(S.center, scl(ax, sg * S.Lc / 2));
      if (areach(cc0) > R2 + S.radius) continue;
      for (let i = 0, n = Math.round(2 * Math.PI * S.radius ** 2 * dens); i < n; i++) {
        let u = nrm([random() - 0.5, random() - 0.5, random() - 0.5]);
        if (dot(u, ax) * sg < 0) u = sub(u, scl(ax, 2 * dot(u, ax)));
        const p = add(cc0, scl(u, S.radius));
        if (areach(p) <= R2) fn(p, u, null);
      }
    }
  };
  const occ = new Map(), OC = 6, okey = (x, y, z) => ((Math.floor(x / OC) + 8192) * 16384 + (Math.floor(y / OC) + 8192)) * 16384 + (Math.floor(z / OC) + 8192);
  const free = (p, r) => {
    const ix = Math.floor(p[0] / OC), iy = Math.floor(p[1] / OC), iz = Math.floor(p[2] / OC), reach = Math.ceil((r + 12) / OC);
    for (let a = -reach; a <= reach; a++) for (let b = -reach; b <= reach; b++) for (let d = -reach; d <= reach; d++) {
      const L = occ.get(((ix + a + 8192) * 16384 + (iy + b + 8192)) * 16384 + (iz + d + 8192)); if (!L) continue;
      for (let j = 0; j < L.length; j += 4) { const dx = p[0] - L[j], dy = p[1] - L[j + 1], dz = p[2] - L[j + 2], rr = (r + L[j + 3]) * 0.85; if (dx * dx + dy * dy + dz * dz < rr * rr) return false; }
    }
    return true;
  };
  for (const S of curved) {
    const L = lib[S.key];
    if (L) sampleSurface(S, L.density, (p, n, tubeAx) => {
      if (inRegion(p)) return;
      const e = L.entries[Math.floor(random() * L.entries.length)], t = e[0];
      const X = tubeAx || nrm(cross(n, Math.abs(n[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0])), Z = cross(X, n);
      const q = qmulV(qFromBasis(X, n, Z), [e[1], e[2], e[3], e[4]]), pos = add(p, scl(n, e[5]));
      const d = areach(pos), reff = s.types[t].reff || 3;
      if (!free(pos, reff)) return;
      const k = okey(pos[0], pos[1], pos[2]); let a = occ.get(k); if (!a) occ.set(k, a = []); a.push(pos[0], pos[1], pos[2], reff);
      const hand = d > Rs * 0.8 && hrand(add(pos, [7, 3, 5])) < (d - Rs * 0.8) / (Rs * 0.2);
      if (d > Rs || hand) {
        const pk = d > Rs ? (Rs / d) ** FALL : 1;
        if (hrand(pos) > pk) return;
        const r0 = s.info[t].proxyR || s.info[t].radius, col = tcol(t);
        fine.push(pos[0], pos[1], pos[2], Math.min(r0 * Math.min(3.2, Math.cbrt(1 / pk)), Math.max(r0, 11)) * 0.8, col[0], col[1], col[2], S.k + 16);
        return;
      }
      out.push(pos[0], pos[1], pos[2], q[0], q[1], q[2], q[3], t);
    });
    // closed organelle outlines through the shell: bilayer stand-ins beyond 0.8 Rs
    const col = S.k === 9 ? [0.74, 0.88, 0.70] : S.k === 5 ? [0.92, 0.74, 0.80] : [0.93, 0.70, 0.62];
    sampleSurface(S, 1 / 60, (p) => {
      const d = areach(p);
      if (d < Rs * 0.8 || inRegion(p)) return;
      if (d < Rs && hrand(add(p, [7, 3, 5])) > (d - Rs * 0.8) / (Rs * 0.2)) return;
      const pk = d > Rs ? (Rs / d) ** (FALL * 0.6) : 1;
      if (hrand(p) > pk) return;
      fine.push(p[0], p[1], p[2], Math.min(5.6 / Math.sqrt(pk), 30), col[0], col[1], col[2], S.k + 16);
    });
  }
  mark('curved');
  // organelle membranes in the streamed zone: double membranes of mitochondria, ER tubules
  for (const [mi, m] of g.mito.entries()) {
    if (!mine(mi) || areach(m.p) > Rs + m.L / 2 + m.r) continue;
    const base = { center: m.p, axis: m.d, thickness: 4, outsideBox: true, clipC: c, clipR: Rs,
      lipid_colors: [[0.93, 0.70, 0.62], [0.86, 0.62, 0.70]], lipid_weights: [0.7, 0.3] };
    if (m.region) {
      mems.push({ ...base, shape: 'ellipsoid', radii: [m.L / 2, m.r, m.r] });
      mems.push({ ...base, shape: 'ellipsoid', radii: [m.L / 2 - m.ims, m.r - m.ims, m.r - m.ims] });
    } else {
      mems.push({ ...base, shape: 'capsule', length: m.L - 2 * m.r, radius: m.r - 12 });
      mems.push({ ...base, shape: 'capsule', length: m.L - 2 * m.r, radius: m.r - 21 });
    }
  }
  for (const [ei, e] of g.er.entries()) {
    if (!mine(ei + 3)) continue;
    const v = sub(c, e.c), t = clamp(dot(v, e.a), -e.L / 2, e.L / 2);
    if (len(sub(v, scl(e.a, t))) > Rs + e.r) continue;
    mems.push({ shape: 'cylinder', center: add(e.c, scl(e.a, t)), axis: e.a, radius: e.r, length: 2 * Rs, thickness: 4, outsideBox: true, clipC: c, clipR: Rs,
      lipid_colors: [[0.74, 0.88, 0.70]], lipid_weights: [1] });
  }
  mark('mems');
  return { data: out, bound, mems, fine, TM };
}
// Low-detail geometry shares depth and lighting with the scene but stays outside picking and streaming.
const ENVIRONMENTS = {
  none:['Cell alone',''],
  ecoli:['Bacterial community','Nearby rods and filaments at different depths.'],
  neuron:['Neural tissue','Branching processes and neighboring cell bodies behind the pair.'],
  plant:['Plant tissue','Neighboring plant cells with shared wall boundaries in a cutaway.'],
  patch:['Membrane neighborhood','Illustrative membrane and surface proteins surrounding the resolved complex.'],
  capillary:['Capillary · single file','8 µm lumen, one file of red cells. The wall is open for visibility.'],
  venule:['Venule · blood flow','30 µm lumen with red cells and platelets. A static illustration of the blood column.'],
  artery:['Artery · layered wall','1 mm lumen. The window shows the inner lining, muscular media and outer connective tissue. Blood cells are sampled sparsely.'],
  synapse:['Immune synapse · two cells','A drawn tumor-like cell pressed against a CD8 T cell. Use Split cell to see inside both. Its outline, ruffles and organelles are illustrative, and it borrows the CD8 protein mixture.'],
  node:['Lymph node · T-cell zone','Resting lymphocytes, about 7 µm across, crowd around this larger activated cell. A dendritic cell and a net of reticular fibers run between them. The arrangement is illustrative.'],
  epithelium:['Airway epithelium','Ciliated, goblet and basal cells on their basement membrane, drawn at the size of this cell. Split cell opens the front row too. A capillary and collagen lie below. The arrangement is illustrative.'],
  dermis:['Dermis · collagen bundles','Collagen bundles with neighboring fibroblasts, which are turned copies of the measured outline. The arrangement is illustrative.'],
  airway:['Airway surface · true scale','Each post is one cilium, about 0.25 µm thick and 6 to 7 µm tall, so nearly as thick as the bacterium. The bacterium holds a cilium by its tip. Short microvilli cover the cell surface below.'],
  colony:['Nearby bacteria','Neighbors with the size and outline of this cell. Their positions are illustrative.']
};
function setupSurroundings(s) {
  const select = $('surroundings'), prior = select.value;
  const keys = s.authored ? [s.json.environment].filter(Boolean) : s.json.receptor ? ['patch'] : s.mem ? ['airway','colony'] : s.json.illustration ? ['epithelium'] :
    s.json.context?.shape?.kind === 'biconcave' ? ['capillary','venule','artery'] :
    s.types.some(t => t.structure?.id === '6JXR') ? (s.json.contact ? ['synapse','node','venule','artery'] : ['node','venule','artery']) : ['dermis'];
  select.disabled = !keys.length;
  select.replaceChildren(...['none', ...keys].map(k => new Option(ENVIRONMENTS[k][0], k)));
  select.value = keys.includes(prior) ? prior : s.json.environment || 'none';
  changeSurroundings(false);
}
function changeSurroundings(fit = true) {
  if (!scene) return;
  const env = $('surroundings').value;
  if (scene.neighbors) {
    const m = scene.neighbors;
    gl.deleteBuffer(m.ibo); gl.deleteBuffer(m.vbo); gl.deleteVertexArray(m.vao);
    scene.neighbors = null;
  }
  if (scene.surface && (env==='synapse') !== (scene.environment==='synapse')) {
    gl.deleteBuffer(scene.surface.ibo); gl.deleteBuffer(scene.surface.vbo);
    gl.deleteVertexArray(scene.surface.vao); scene.surface = null;
  }
  const wasWide = scene.vessel && cam.dist > 8*scene.ctx.R;
  const mapChanged = (scene.environment==='synapse') !== (env==='synapse');
  if (mapChanged && env==='synapse') scene.previousEnvironment=scene.environment || 'none';
  scene.environment = env;
  if (mapChanged) {
    if (env!=='synapse' && scene.types[S.selType]?.pairedOnly) clearSelection();
    applyCompartments(true);
    invalidateLabels();
    updateLegend();
  }
  scene.vessel = ({capillary:4000, venule:15000, artery:500000})[env] || 0;
  $('contextNote').textContent = ENVIRONMENTS[env][1];
  $('contextNote').hidden = env === 'none';
  $('vesselTools').hidden = !scene.vessel;
  if (fit && env==='synapse') showContactMap();
  else if (fit && scene.vessel && env !== 'capillary') fitVessel();
  else if (fit && wasWide) preset('whole');
  dirty = true;
}
function fitVessel() {
  if (!scene?.vessel) return;
  preset('whole',true);
  const r = scene.vessel;
  flyTo({target:scene.ctx.center.slice(),dist:fitFlat(3*r,1.65*r)+1.3*r,yaw:.42,pitch:.22});
}
$('surroundings').addEventListener('change', () => changeSurroundings());
$('fitVessel').onclick = fitVessel;
$('returnCell').onclick = () => preset('whole');

// Target cell in the same nm coordinates as the five 7PHR contacts.
// Adapt the underside to the T-cell surface across a ~5 µm footprint.
// Smooth value noise on a fixed lattice, about -1 to 1.
function noise3(x,y,z) {
  const i=Math.floor(x),j=Math.floor(y),k=Math.floor(z);
  const h=(a,b,c)=>{ let n=Math.imul(a,73856093)^Math.imul(b,19349663)^Math.imul(c,83492791);
    n=Math.imul(n^n>>>13,1274126177); return ((n^n>>>16)>>>0)/2147483648-1; };
  const f=t=>t*t*t*(t*(6*t-15)+10), u=f(x-i),v=f(y-j),w=f(z-k);
  const e=(b,c)=>lerp(h(i,b,c),h(i+1,b,c),u);
  return lerp(lerp(e(j,k),e(j+1,k),v),lerp(e(j,k+1),e(j+1,k+1),v),w);
}
// The target is a drawn tumor-like cell. It is larger than a T cell and has the
// uneven outline, curved ruffles and dense microvilli seen in electron
// micrographs of cultured cells. It flattens where the killer cell presses.
const TARGET={center:[260,4760,-120], radii:[5750,4720,5100], nuc:[-620,5250,-160], nucRadii:[2700,2250,2480]};
function targetSurface(s) {
  if (s.targetShape) return s.targetShape;
  const SH=s.ctx.geo.SH, {sin,cos}=Math;
  const bottom=new Map();
  function interfaceY(x,z) {
    const k=Math.round(x/32)+Math.round(z/32)*1000;
    if (bottom.has(k)) return bottom.get(k);
    let lo=-3300,hi=650;
    for (let i=0;i<14;i++) {
      const y=(lo+hi)/2;
      if (SH.lvlCell([x,y,z])<1) lo=y; else hi=y;
    }
    bottom.set(k,hi+38);
    return hi+38;
  }
  const {center:c,radii:R}=TARGET;
  s.targetShape=(u,v,smooth=false)=>{
    const a=2*Math.PI*u, b=Math.PI*v;
    const d=[sin(b)*cos(a),-cos(b),sin(b)*sin(a)];
    const n=(f,o)=>noise3(d[0]*f+o,d[1]*f+2.3*o,d[2]*f-o);
    let r=1+.115*n(1.5,3.1)+.055*n(3.4,7.7);
    if (!smooth) {
      r+=.017*n(9,1.4)+.005*n(24,5.2);
      // Ruffles are curved ridges, gathered in a few patches of the surface.
      const patch=clamp(n(2.1,11.3)*2.4+.25,0,1);
      const fold=Math.max(0,1-Math.abs(n(5.2,4.6)+.22*n(13,8.8))*8.5);
      r+=.044*patch*fold*fold*(3-2*fold);
    }
    const x=c[0]+R[0]*r*d[0], z=c[2]+R[2]*r*d[2];
    let y=c[1]+R[1]*r*d[1];
    if (v<.5) {
      const q=Math.hypot(x,z), w=clamp((q-2280)/900,0,1);
      if (w<1) y=lerp(interfaceY(x,z),y,w*w*(3-2*w));
    }
    return [x,y,z];
  };
  return s.targetShape;
}

function targetInterior(s) {
  const random=rng32(442), surf=targetSurface(s);
  // Bounded, lazy illustration. Use the target's own coordinates for skin
  // normals, volumes and stains, independent of the CD8 nucleus below.
  const {center,radii,nuc,nucRadii}=TARGET;
  const limit=330000, data=new Float32Array(limit*8);
  let n=0;
  function put(p,r,c,k) {
    if (n>=data.length) return;
    const f=.82+.29*random();
    data.set([...p,r,c[0]*f,c[1]*f,c[2]*f,k],n); n+=8;
  }
  // An uneven nucleus with one shallow fold, as in many cultured tumor cells.
  const notch=nrm([.93,-.22,.28]);
  const lobe=d=>1+.10*noise3(d[0]*1.7+5,d[1]*1.7,d[2]*1.7)+.035*noise3(d[0]*4.3,d[1]*4.3+9,d[2]*4.3)
    -.20*Math.exp((dot(d,notch)-1)*9);
  const inside=p=>{ const q=sub(p,nuc).map((d,i)=>d/nucRadii[i]), r=len(q); return r/lobe(scl(q,1/(r||1))); };
  const depthOf=p=>len(sub(p,center).map((d,j)=>d/radii[j]));
  const membrane=[.43,.69,.84], cyto=[.43,.56,.74], chrom=[.67,.53,.8];
  const nearPlane=()=>(random()+random()-1);   // favor the plane the default section opens
  // Curved ER cisternae follow part of the nuclear envelope. A shorter
  // peripheral stack occupies a separate sector on the opposite side.
  const sheets=[[2.55,1.0,3],[4.25,1.1,4],[5.35,.52,2],[-.16,.50,5]];
  const sector=(p,a,w)=>Math.abs(Math.atan2(Math.sin(p-a),Math.cos(p-a)))<w;
  for (const [angle,width,count] of sheets) {
    const golgi=count===5;
    for (let j=0;j<count;j++) for (let z=-660;z<=660;z+=58) {
      const w=width*(1-.16*(z/660)**2-.05*j+.10*Math.sin(j*2.3+z/260));
      for (let u=-w/2;u<w/2;u+=.0195) {
        // Fenestrations break the outer sheets into a net.
        if (!golgi && noise3(u*9+j*3,z/210,angle)>.52-.07*j) continue;
        const a=angle+u, d=(golgi?330:170)+j*(golgi?92:128)+52*Math.sin(8*a+z/290+j*.6)-z*z/5200;
        const e=lobe(nrm([Math.cos(a),Math.sin(a),z/nucRadii[2]]))*Math.sqrt(Math.max(.2,1-(z/nucRadii[2])**2));
        put(add(nuc,[(nucRadii[0]*e+d)*Math.cos(a),(nucRadii[1]*e+d)*Math.sin(a),z]),
            golgi?36:41,golgi?[.45,.84,.63]:[.63,.7,.99],golgi?6:9);
      }
    }
  }
  const solid=[];   // [point, radius] spheres that the cytoplasm avoids
  const cells=new Map(), key=p=>Math.floor(p[0]/700)*4096+Math.floor(p[1]/700)*64+Math.floor(p[2]/700);
  const hits=(p,pad)=>{
    for (let i=-1;i<2;i++) for (let j=-1;j<2;j++) for (let k=-1;k<2;k++)
      for (const [q,r] of cells.get(key([p[0]+700*i,p[1]+700*j,p[2]+700*k]))||[]) if (len(sub(p,q))<r+pad) return true;
    return false;
  };
  const block=(p,r)=>{ const k=key(p); if (!cells.has(k)) cells.set(k,[]); cells.get(k).push([p,r]); solid.push(p); };
  const inSheet=p=>{
    const [x,y,z]=sub(p,nuc), a=Math.atan2(y/nucRadii[1],x/nucRadii[0]);
    return Math.abs(z)<720 && inside(p)<1.33 && sheets.some(([b,w])=>sector(a,b,w/2+.04));
  };
  // Long, branched mitochondria.
  for (let i=0,made=0;i<900 && made<78;i++) {
    const d=nrm([random()-.5,random()-.5,.7*nearPlane()]);
    let p=add(center,d.map((v,j)=>v*radii[j]*(.42+.46*random())));
    let way=nrm(cross(d,[random()-.5,random()-.5,random()-.5]));
    const path=[], steps=14+Math.floor(random()*30), r0=118+random()*42;
    for (let j=0;j<steps;j++) {
      if (inside(p)<1.10 || depthOf(p)>.88 || p[1]<620 || hits(p,r0+60) || inSheet(p)) break;
      path.push(p);
      way=nrm(add(way,scl([random()-.5,random()-.5,random()-.5],.62)));
      p=add(p,scl(way,52));
    }
    if (path.length<9) continue;
    made++;
    path.forEach((q,j)=>{
      const end=Math.min(j,path.length-1-j);
      const r=r0*Math.min(1,.62+.2*end)*(1+.08*Math.sin(j*.9+i));
      put(q,r,[.93,.54,.34],4); block(q,r);
    });
  }
  // Tubular ER reaches from the sheets toward the cell edge.
  for (let i=0;i<150;i++) {
    const d=nrm([random()-.5,random()-.5,.55*nearPlane()]);
    let p=add(nuc,d.map((v,j)=>v*nucRadii[j]*1.24)), way=nrm(add(d,scl([random()-.5,random()-.5,random()-.5],1.3)));
    for (let j=0;j<62;j++) {
      if (inside(p)<1.05 || depthOf(p)>.91 || p[1]<340 || hits(p,45)) break;
      put(p,34,[.60,.68,.96],9);
      way=nrm(add(way,scl([random()-.5,random()-.5,random()-.5],.55)));
      p=add(p,scl(way,38));
    }
  }
  // Endosomes, lysosomes and a few lipid droplets.
  for (let i=0,made=0;i<2200 && made<130;i++) {
    const d=nrm([random()-.5,random()-.5,.8*nearPlane()]);
    const p=add(center,d.map((v,j)=>v*radii[j]*(.40+.50*random())));
    const kind=random(), r=kind<.12?230+110*random():kind<.45?170+110*random():75+70*random();
    if (inside(p)<1.08+r/2400 || depthOf(p)>.9 || p[1]<450+r || hits(p,r+40) || inSheet(p)) continue;
    made++; block(p,r);
    put(p,r,kind<.12?[.97,.87,.52]:kind<.45?[.86,.46,.66]:[.95,.70,.45],5);
  }
  for (let i=0;i<112000;i++) {
    const u=random(), v=Math.acos(1-2*random())/Math.PI;
    const p=surf(u,v);
    if (i<84000) put(p,66,membrane,1);
    const q=mix3(center,surf(u,v,true),Math.cbrt(random())*.965);
    if (inside(q)<1.04 || hits(q,34) || inSheet(q)) continue;
    put(q,54+random()*40,cyto,0);
  }
  const bodies=[[-900,420,10,560],[930,-560,-230,400],[150,980,600,330]];
  for (let i=0;i<58000;i++) {
    const a=random()*6.283,b=Math.acos(1-2*random());
    const dir=[Math.cos(a)*Math.sin(b),Math.sin(a)*Math.sin(b),Math.cos(b)];
    const surface=i<14500;
    const r=(surface?1:Math.cbrt(random())*.962)*lobe(dir);
    const delta=dir.map((d,j)=>d*r*nucRadii[j]);
    const body=!surface && bodies.some(p=>len(sub(delta,p))<p[3]*(1+.18*noise3(delta[0]/190,delta[1]/190,delta[2]/190)));
    // Dense chromatin lines the envelope and gathers in clumps.
    const dense=r/lobe(dir)>.90 || noise3(delta[0]/330,delta[1]/330,delta[2]/330)+.5*noise3(delta[0]/140,delta[1]/140,delta[2]/140)>.27;
    put(add(nuc,delta),surface?56:65,surface?[.77,.69,.94]:body?[.97,.47,.52]:
        dense?[.51,.37,.68]:chrom,surface?3:body?2.2:2);
  }
  const obj={};
  setFine(obj,data.subarray(0,n));
  return Object.assign(obj.fine,{center,radii,nuc,nucRadii});
}

function makeSurroundings(s, specimen) {
  const began=performance.now();
  let ciliaFirst = 0, cutCount = 0, sharedEnd = 0;   // cut faces, then parts for both, then the uncut fronts
  const env = s.environment;
  const vertices = [], indices = [], C = s.json.context;
  const lung = s.json.illustration === 'lung';
  const center = s.ctx?.center || s.center, R = s.ctx?.R || (lung ? 155 : s.bR);
  const tau = Math.PI * 2, {sin, cos} = Math;
  // Parametric patches share vertices. Derivatives at the seam keep the lighting continuous.
  function patch(cols, rows, point, color) {
    const start = vertices.length / 9, e = .0001;
    for (let j = 0; j <= rows; j++) for (let i = 0; i <= cols; i++) {
      const u = i / cols, v = j / rows, p = point(u,v);
      const du = sub(point(u+e,v), point(u-e,v));
      const dv = sub(point(u,v+e), point(u,v-e));
      const n = nrm(cross(du,dv));
      const rho2 = p[0]*p[0]+p[2]*p[2];
      const k = specimen && C.shape?.kind === 'biconcave' ? .75 + .3*(1-Math.exp(-5*rho2))
                         : 1 + .042*sin(p[0]*14+p[2]*8)*cos(p[1]*17-p[0]*6);
      vertices.push(...add(center,scl(p,R)), ...n, ...scl(color,k));
      if (i && j) {
        const b = start + j*(cols+1)+i, a = b-cols-2;
        indices.push(a,a+1,b, a,b,b-1);
      }
    }
  }
  function oval(c, size, color, rough = 0) {
    patch(32, 20, (u,v) => {
      const a = tau*u, t = (v-.5)*3.1414;
      const r = cos(t)*(1+rough*sin(5*a+3*t)*cos(4*t));
      return add(c, [size[0]*r*cos(a), size[1]*sin(t), size[2]*r*sin(a)]);
    }, color);
  }
  // Neighbors repeat real outlines. Capture a drawn shape once, then place turned copies of it.
  function capture(draw) {
    const v0=vertices.length, i0=indices.length;
    draw();
    return {v:vertices.splice(v0), i:indices.splice(i0).map(k=>k-v0/9)};
  }
  function turn(yaw=0,pitch=0,roll=0,k=1) {   // columns of a rotation scaled by k
    const [cy,sy,cp,sp,cr,sr]=[cos(yaw),sin(yaw),cos(pitch),sin(pitch),cos(roll),sin(roll)];
    return [[k*(cy*cr+sy*sp*sr),k*cp*sr,k*(cy*sp*sr-sy*cr)],[k*(sy*sp*cr-cy*sr),k*cp*cr,k*(sy*sr+cy*sp*cr)],[k*sy*cp,-k*sp,k*cy*cp]];
  }
  function stamp(m,at,[X,Y,Z],tint) {   // at is in nm from the center of the cell
    const base=vertices.length/9, o=add(center,at), v=m.v;
    for (let i=0;i<v.length;i+=9) {
      const a=v[i]-center[0], b=v[i+1]-center[1], c=v[i+2]-center[2];
      const n=nrm(add(scl(X,v[i+3]),add(scl(Y,v[i+4]),scl(Z,v[i+5]))));
      vertices.push(o[0]+X[0]*a+Y[0]*b+Z[0]*c,o[1]+X[1]*a+Y[1]*b+Z[1]*c,o[2]+X[2]*a+Y[2]*b+Z[2]*c,...n);
      for (let k=0;k<3;k++) vertices.push(tint ? tint[k]*(.96+.08*v[i+6+k]) : v[i+6+k]);
    }
    for (const k of m.i) indices.push(base+k);
  }
  const nm=p=>scl(p,1/R);                 // nm from the center, for patch()
  function rod(curve,radius,tint,sides=6,steps=14) {   // a tube along curve(0..1), radius may vary
    const wide=typeof radius==='function' ? radius : ()=>radius;
    patch(sides,steps,(u,v)=>{
      const axis=nrm(sub(curve(v+.002),curve(v-.002))), [a,b]=basis(axis), r=wide(v);
      return nm(add(curve(v),add(scl(a,r*cos(tau*u)),scl(b,r*sin(tau*u)))));
    },tint);
  }
  // The outline of the cell itself, sampled once.
  function ownOutline(cols,rows) {
    const g=s.ctx.geo, size=g.R, seen=new Map();
    return capture(()=>patch(cols,rows,(u,v)=>{
      const key=u+','+v;
      if (!seen.has(key)) {
        const a=tau*u, t=(v-.5)*3.1414;
        seen.set(key,nm(sub(g.SH.cellSurf(nrm([size[0]*cos(a)*cos(t),size[1]*sin(t),size[2]*sin(a)*cos(t)])),center)));
      }
      return seen.get(key);
    },[1,1,1]));
  }
  if (specimen && C.shape?.kind !== 'biconcave') {
    const g = s.ctx.geo, size = g.R;
    // Use the same implicit surface as the streamed layers. Sample once per vertex.
    const samples = new Map();
    function surface(u,v) {
      const a = tau*u, t = (v-.5)*3.1414;
      const dir = nrm([size[0]*cos(a)*cos(t),size[1]*sin(t),size[2]*sin(a)*cos(t)]);
      const key = u+','+v;
      if (!samples.has(key)) samples.set(key, scl(sub(g.SH.cellSurf(dir),center),1/R));
      return samples.get(key);
    }
    patch(88,54,surface,C.cell.color);
    // The contact map represents the apposed interface. Keep uncompressed
    // resting projections outside the mapped area only.
    const contactMap = s.environment==='synapse';
    for (const m of g.SH.mv) {
      if (contactMap && m.p[1]>center[1] && Math.hypot(m.p[0],m.p[2])<2570) continue;
      const [e1,e2] = basis(m.d);
      patch(9,8,(u,v) => {
        const side = add(scl(e1,cos(tau*u)),scl(e2,sin(tau*u)));
        const r = m.r * Math.sqrt(Math.max(.001,1-v**12));
        const d = add(scl(m.d,m.L*v),add(scl(side,r),scl(e1,m.L*.085*sin(v*Math.PI))));
        return scl(add(sub(m.p,center),d),1/R);
      }, C.cell.color);
    }
    if (lung) {
      ciliaFirst = indices.length;
      const rnd=rng32(37);
      // Length and number from electron microscopy of human airway cells: 200 to 300 cilia, 6 to 7 um.
      const cil=C.shape.cilia || {count:260,length:[.12*R,.28*R],radius:.007*R};
      const wide=[1.66*size[0]/R,1.66*size[2]/R], fat=cil.radius/R;
      for (let i=0;i<cil.count;i++) {
        const x=(rnd()-.5)*wide[0],z=(rnd()-.5)*wide[1],h=(cil.length[0]+(cil.length[1]-cil.length[0])*rnd())/R;
        if (Math.hypot(x,z)<340/R) continue;
        const base=(1-(x*R/size[0])**6-(z*R/size[2])**6)**(1/6)-.024;
        // The beat is coordinated, so neighbors lean together.
        const lean=.10+.05*sin(x*9+z*4), thin=v=>v>.94?Math.sqrt(Math.max(.02,1-((v-.94)/.06)**2)):1;
        patch(7,12,(u,v) => [x+fat*thin(v)*cos(tau*u)+v*v*lean,base+v*h,z+fat*thin(v)*sin(tau*u)], [.57,.82,.75]);
      }
    }
  } else if (specimen) {
    // Match the cellShape thickness profile at the axis and the rim.
    const h = s.ctx.geo.R[1]/R;
    patch(112,64,(u,v) => {
      const a = tau*u, t = (v-.5)*3.1414, r = cos(t);
      const e = C.shape.profile_um, x = r*r;
      const y = h*sin(t)*(e ? (e[0]+e[1]*x+e[2]*x*x)*500/s.ctx.geo.R[1] : 1-C.shape.dimple*(1-x)*(1-.45*x));
      return [r*cos(a),y,r*sin(a)];
    }, [.92,.255,.29]);
  } else if (s.authored) {
    // Center coordinates and lengths here are in the same nm as the packs.
    const rnd = rng32(378), local = p=>scl(sub(p,center),1/R);
    function thread(curve,radius,tint) {
      patch(9,56,(u,v)=>{
        const axis=nrm(sub(curve(v+.001),curve(v-.001)));
        const [a,b]=basis(axis);
        return local(add(curve(v),scl(add(scl(a,cos(tau*u)),scl(b,sin(tau*u))),radius)));
      },tint);
    }
    if (env==='ecoli') {
      const flagella=s.types.filter(t=>t.name==='Flagella').map(t=>{
        const {off,count}=s.info[t.id], home=sub(instPos(s.typeStart[t.id]),center), a=s.shapes;
        return u=>{
          const h=clamp(u,-.01,1.01)*(count-1), i=clamp(Math.floor(h),0,count-2), f=h-i, k=(off+i)*5;
          return add(home,[0,1,2].map(d=>a[k+d]+(a[k+5+d]-a[k+d])*f));
        };
      });
      for (let i=0;i<20;i++) {
        const x = -4750+(i%5)*1960+330*rnd(), y = -1700+1120*Math.floor(i/5)+100*rnd();
        const z = -1210-rnd()*1470, angle = (rnd()-.5)*1.8;
        const at = (a,b,c)=>[x+a*cos(angle)-b*sin(angle),y+a*sin(angle)+b*cos(angle),z+c];
        const tint = [[.24,.48,.51],[.27,.37,.52],[.43,.42,.55]][i%3];
        patch(32,48,(u,v)=>{
          const a=(v-.5)*1480, r=Math.sqrt(Math.max(0,335**2-Math.max(0,Math.abs(a)-405)**2));
          return local(at(a,r*cos(tau*u),r*sin(tau*u)));
        },tint);
        // The flagella of the specimen, turned with each neighbor's body.
        const tails=flagella.length ? flagella : [t=>[-685-t*2060,132*sin(t*9),130*cos(t*9)]];
        for (let j=0;j<4;j++) thread(t=>at(...tails[(i+j)%tails.length](t)),10,tint);
        for (let j=0;j<9;j++) {
          const a=tau*rnd();
          oval(local(at(790*rnd()-395,331*cos(a),331*sin(a))),[15/R,15/R,15/R],tint);
        }
      }
    } else if (env==='neuron') {
      for (let i=0;i<16;i++) {
        const x=(i%4-1.5)*23100+16300*(rnd()-.5), y=(Math.floor(i/4)-1.5)*16500+12400*(rnd()-.5);
        const z=-14500-rnd()*24400, tint=i%2?[.25,.38,.47]:[.4,.34,.51];
        oval(local([x,y,z]),[4500/R,4000/R,3800/R],tint,.09);
        // The traced arbors of the two cells in front, turned about their long axis.
        const arbor=s.json.arbors?.[i%2] || [], M=turn(tau*rnd(),.25*(rnd()-.5),.5*(rnd()-.5)+(i%3 ? 0 : 2.6),.88+.2*rnd());
        for (const line of arbor) {
          const at=t=>{
            const h=clamp(t,-.01,1.01)*(line.length-1), k=clamp(Math.floor(h),0,line.length-2), f=h-k;
            const q=line[k].map((v,d)=>v+(line[k+1][d]-v)*f);
            return [add([x,y,z],add(scl(M[0],q[0]),add(scl(M[1],q[1]),scl(M[2],q[2])))),Math.max(150,q[3])];
          };
          patch(6,Math.max(2,line.length-1),(u,v)=>{
            const [p,r]=at(v), axis=nrm(sub(at(v+.004)[0],at(v-.004)[0])), [e1,e2]=basis(axis);
            return local(add(p,add(scl(e1,r*cos(tau*u)),scl(e2,r*sin(tau*u)))));
          },tint);
        }
      }
    } else if (env==='plant') {
      // The tissue continues on every side. While the cell is cut open the
      // cells beside it are cut in the same plane. They reuse this cell's
      // own section, mirrored and taken at another depth.
      const top=s.json.doorways?.top || 340, [rx,ry,rz]=C?C.cell.radii:[14700,8100,8200];
      const cells=[], pitch=2*rx+top, rise=2*ry+top;
      for (let row=-2;row<=2;row++) for (let col=-2;col<=2;col++) {
        const x=[-4100,7600,0,-9000,3900][row+2]+col*pitch;
        if (row || col) cells.push([x,-ry+row*rise,row*5+col+12]);
      }
      const vac=s.json.bodies?.find(b=>b.drape), sap=vac && drapedSurface(vac,s.json.bodies);
      const disc=(edge,cx,cy,z,tint,cols=40)=>patch(cols,3,(u,v)=>{
        const k=.002+.998*v, e=edge(u); return local([cx+e[0]*k,cy+e[1]*k,z]);},tint);
      const outline=(a,b,grow=0)=>u=>{
        const x=cos(tau*u),y=sin(tau*u),k=((x/a)**8+(y/b)**8)**-.125; return [x*(k+grow),y*(k+grow)];};
      if (sap) for (const [cx,cy,n] of cells) {
        const rand=rng32(700+n), fx=n%2?-1:1, fy=n%3?-1:1, z0=[90,-560,420,-930,760][n%5];
        disc(outline(rx,ry,top/2),cx,cy,-560,[.58,.59,.33],240);
        disc(outline(rx,ry,-40),cx,cy,-500,[.27,.40,.48],240);
        const inside=(x,y)=>sap.depth([fx*x,-ry+fy*y,z0]);
        const reach=[];
        for (let i=0;i<=320;i++) {
          const a=tau*i/320, x=cos(a),y=sin(a);
          let t=300;
          while (t<rx && inside(x*(t+220),y*(t+220))>0) t+=220;
          let lo=t,hi=t+220;
          for (let k=0;k<7;k++) { const m=(lo+hi)/2; if (inside(x*m,y*m)>0) lo=m; else hi=m; }
          reach.push(lo);
        }
        // Follow the organelles without spikes where a ray grazes one.
        const near=reach.map((_,i)=>Math.min(...[-3,-2,-1,0,1,2,3].map(k=>reach[(i+k+320)%320])));
        near.forEach((_,i)=>{ reach[i]=[-3,-2,-1,0,1,2,3].reduce((a,k)=>a+near[(i+k+320)%320]/7,0); });
        const shore=pad=>u=>{
          const h=clamp(u,0,1)*320,i=Math.min(319,Math.floor(h)),t=reach[i]+(reach[i+1]-reach[i])*(h-i)-pad;
          return [t*cos(tau*u),t*sin(tau*u)];};
        disc(shore(0),cx,cy,-440,[.27,.52,.60],200);
        disc(shore(210),cx,cy,-380,[.30,.56,.72],200);
        for (const b of s.json.bodies) {
          if (!b.axes) continue;
          const h=1-((z0-b.center[2])/b.axes[2])**2;
          if (h<=.04) continue;
          const k=Math.sqrt(h), [a,e]=[b.axes[0]*k,b.axes[1]*k];
          const x=cx+fx*b.center[0], y=cy+fy*(b.center[1]+ry);
          const ring=(q,w)=>u=>[q*cos(tau*u),w*sin(tau*u)];
          if (b.name==='Mitochondria') disc(ring(a,e),x,y,-320,[.70,.36,.26]);
          if (b.name==='Nucleus') {
            disc(ring(a,e),x,y,-320,[.48,.33,.53]);
            disc(ring(a-230,e-230),x,y,-260,[.36,.27,.50]);
            disc(ring(560*k,560*k),x+130,y+260,-200,[.66,.42,.56],24);
          }
          if (b.name!=='Chloroplast') continue;
          disc(ring(a,e),x,y,-320,[.28,.60,.48]);
          disc(ring(a-130,e-130),x,y,-260,[.24,.42,.38]);
          for (let i=0;i<11;i++) {
            const q=tau*rand(), r=.78*Math.sqrt(rand());
            const [w,t]=a>e?[190,105]:[105,190];
            if (Math.min(a,e)<420) continue;
            disc(u=>{const c=cos(tau*u),d=sin(tau*u),m=(c**8+d**8)**-.125;return [w*m*c,t*m*d];},
              x+(a-w-130)*r*cos(q),y+(e-t-130)*r*sin(q),-200+i,[.54,.70,.33],12);
          }
        }
      }
      cutCount=indices.length;
      for (const [x,y] of cells) patch(44,32,(u,v)=>{
        const a=tau*u,b=(v-.5)*3.1414, q=[cos(a)*cos(b),sin(b),sin(a)*cos(b)];
        const k=Math.hypot(...q.map(x=>x**4))**.25;
        return local(add([x,y,0],q.map((x,h)=>x/k*([rx,ry,rz][h]+top/2-30))));
      },[.36,.42,.26]);
    }
  } else if (env === 'synapse') {
    const surf=targetSurface(s),random=rng32(216);
    const local=p=>scl(sub(p,center),1/R), tint=[.42,.68,.83];
    patch(300,190,(u,v)=>local(surf(u,v)),tint);
    const frame=(u,v)=>{
      const p=surf(u,v),e=.004;
      const n=nrm(cross(sub(surf(u+e,v),surf(u-e,v)),sub(surf(u,v+e),surf(u,v-e))));
      return [p,dot(n,sub(p,TARGET.center))<0?scl(n,-1):n];
    };
    const outside=p=>p[1]>1500 || Math.hypot(p[0],p[2])>3500;
    // Microvilli crowd the free surface. A few longer filopodia reach out.
    for (let i=0;i<1150;i++) {
      const u=random(),v=Math.acos(1-2*random())/Math.PI, [p,m]=frame(u,v);
      if (!outside(p) || noise3(p[0]/1500,p[1]/1500,p[2]/1500)<-.38) continue;
      const long=i%62===0, L=long?1500+1500*random():260+620*random()**1.6, r=long?58:38+11*random();
      const d=nrm(add(m,scl([random()-.5,random()-.5,random()-.5],long?.7:.95))), [e1,e2]=basis(d), sway=.16*(random()-.3);
      patch(long?8:6,long?12:7,(a,v)=>{
        const t=1-(1-v)**2, w=r*Math.sqrt(Math.max(.002,1-Math.max(0,(t-1+r/L)*L/r)**2));
        const side=add(scl(e1,Math.cos(tau*a)*w+L*sway*t*t),scl(e2,Math.sin(tau*a)*w));
        return local(add(sub(p,scl(m,40)),add(scl(d,(L+40)*t),side)));
      },[.47,.72,.86]);
    }
    // Rounded blebs.
    for (let i=0;i<26;i++) {
      const [p,m]=frame(random(),.36+.6*random());
      if (!outside(p)) continue;
      const r=170+360*random()**2;
      oval(local(add(p,scl(m,r*.45))),[r/R,r/R,r/R],[.45,.71,.85],.03);
    }
  } else if (env === 'patch') {
    // Continue the 26 x 20 nm reference patch on three sides, leaving the cut face open.
    const rnd = rng32(624), local = p => scl(sub(p,center),1/R);
    for (const [x0,x1,z0,z1] of [[-38,38,-36,-10],[-38,-13,-10,10],[13,38,-10,10]]) {
      for (const sign of [-1,1]) patch(42,18,(u,v) => {
        const x=x0+(x1-x0)*u, z=z0+(z1-z0)*v;
        return local([x,2*sign+.06*cos(x*.82)*sin(z*.72),z]);
      },[.75,.68,.56]);
      for (let i=0;i<Math.floor((x1-x0)/4);i++) {
        const x=x0+2+4*i, z=z0+2+rnd()*(z1-z0-4);
        const color=[.36+.32*rnd(),.52+.24*rnd(),.62+.24*rnd()];
        const layers=2+Math.floor(3*rnd());
        for(let j=0;j<layers;j++)
          oval(local([x+.6*sin(j),2+j*1.85,z]),scl([1.4,1.6,1.3],1/R),color,.15);
      }
    }
  } else if (s.vessel) {
    const artery = env === 'artery', cap = env === 'capillary', radius = s.vessel/R;
    const length = cap ? 5.5 : 2.55, rnd = rng32(53);
    // Keep the central window open and retain complete rings at both arterial ends.
    const layers = artery ? [
      [1,1.021,[.9,.54,.46]], [1.021,1.034,[.95,.72,.39]],
      [1.034,1.179,[.72,.24,.28]], [1.179,1.192,[.95,.68,.42]], [1.192,1.28,[.87,.53,.45]]
    ] : [[1,1.035,[.67,.36,.4]]];
    const wall = (x,a,r) => {
      const h = radius*r*(1+.006*cos(19*a+1.7*x)+.009*sin(4*x+2*a));
      return [radius*x, h*cos(a), -h*sin(a)];
    };
    const span = artery ? 1.64 : length;
    for (const [inner,outer,col] of layers) {
      for (const a of [0,Math.PI]) {
        patch(64,3,(u,v) => wall((2*u-1)*span,a,inner+(outer-inner)*v),col);
      }
      if (artery) for (const side of [-1,1]) for (const x of [length,span])
        patch(64,3,(u,v) => wall(side*x,(x===length ? tau : Math.PI)*u+(x===length ? 0 : Math.PI),inner+(outer-inner)*v),col);
    }
    const outer = layers.at(-1)[1];
    for (const r of [1,outer]) {
      const color = r === 1 ? (cap ? [.42,.21,.29] : [.54,.25,.3]) : layers.at(-1)[2];
      patch(96,72,(u,v) => wall((2*u-1)*length, Math.PI*v, r),color);
      if (artery) for (const sign of [-1,1]) {
        patch(32,72,(u,v) => wall(sign*(span+u*(length-span)), Math.PI*(1+v), r),color);
      }
    }
    if (artery) {
      // Interlaced adventitial strands cross the exposed ends obliquely.
      for (const side of [-1,1]) for (let i=0;i<54;i++) {
        const angle=tau*i/54, slope=i%2 ? -.52 : .65;
        patch(24,6,(u,v)=>wall(side*(span+.9*u),angle+slope*u+.026*sin(13*u+i)+.014*cos(tau*v),
          outer+.008+.012*sin(tau*v)), i%2 ? [.89,.65,.5] : [.77,.47,.41]);
      }
    }
    // Staggered endothelial cells curve with the lumen. Axial ridges suggest nuclei.
    const rows=artery ? 22 : cap ? 5 : 9, cols=artery ? 12 : 5;
    for (let j=0; j<rows; j++) for (let i=0; i<=cols; i++) {
      const mid=-length+(i+.45*(j%2))*2*length/cols, a0=(j+.5)*Math.PI/rows;
      const height=artery ? .012 : .05;
      const lining=(u,v,nucleus) => {
        const y=(2*v-1)*(nucleus ? .24 : .98), x=(2*u-1)*(nucleus ? .49 : .994);
        const a=a0+(y+.13*sin(x*2.1+i+j))*Math.PI/(2*rows);
        const at=clamp(mid+x*length/cols*(1-.23*y*y),-length,length);
        const lift=nucleus ? .25+.72*(1-(y/.24)**2)*(1-(x/.49)**2) : .22*(1-x*x)*(1-y*y);
        return wall(at,clamp(a,.001,Math.PI-.001),1-.002-height*lift);
      };
      patch(10,6,(u,v)=>lining(u,v,false),[.67+.08*rnd(),.31+.06*rnd(),.38+.08*rnd()]);
      if (Math.abs(mid)<length*.96) patch(9,6,(u,v)=>lining(u,v,true),[.46,.22,.4]);
    }
    const bloodR = 3850/R;
    const blood = (x,y,z,angle,detail) => {
      patch(detail,Math.ceil(detail/2),(u,v) => {
        const a = tau*u, t = (v-.5)*3.1414, r = cos(t);
        const h = sin(t)*(.81+7.83*r*r-4.39*r**4)*.128, d = r*sin(a);   // Evans and Fung 1972
        return [x+bloodR*r*cos(a), y+bloodR*(cos(angle)*h+sin(angle)*d),
                z+bloodR*(cos(angle)*d-sin(angle)*h)];
      }, [.76+.17*rnd(),.18+.06*rnd(),.23]);
    };
    if (cap) {
      for (const side of [-1,1]) {
        for (let i=1;i<=2;i++) blood(side*2.11*i,0,0,side*(.26+.32*i),44);
        oval([side*1.65,side*.93,-.59],[.83,.21,.19],[.61,.39,.47],.08);
        for(let i=0;i<7;i++) patch(32,6,(u,v) => wall(side*(1.5+u*(i-3)*.82),
          (side>0 ? .5 : 2.64)+sin(i*2)*u*.44+.027*cos(tau*v),1.05+.027*sin(tau*v)),[.78,.47,.48]);
      }
      for(let i=0;i<8;i++) oval([(i%2?1:-1)*1.06,(rnd()-.5)*1.2,-.38-rnd()*.25],[.09,.06,.14],[.84,.63,.79],.12);
    } else {
      const points = [], bins = new Set();
      // Keep the specimen visible from Whole Cell through the approach to
      // the membrane. Reserve space once so neighbors never pop in or out.
      const sightlines=C.shape?.kind==='biconcave' ? Array.from({length:6},(_,i)=>
        camEye({target:[0,0,0],dist:1,
          yaw:lerp(RED_CELL_ANGLE.yaw,CLOSE_UP_ANGLE.yaw,i/5),
          pitch:lerp(RED_CELL_ANGLE.pitch,CLOSE_UP_ANGLE.pitch,i/5)})) :
        [[.35,.35],[.2,.2],[0,0]].map(([yaw,pitch])=>camEye({target:[0,0,0],dist:1,yaw,pitch}));
      // A local group remains visible when returning from the vessel overview.
      for(let i=0;i<9;i++) {
        const a=tau*i/9, h=Math.max((i%2 ? 2.35 : 2.73)*bloodR,1.03+(i%2 ? 1.1 : 1.5)*bloodR);
        const p=[h*cos(a),h*sin(a),-(i%2 ? .42 : 1.75)*bloodR];   // clear of a larger cell too
        points.push(p);
        blood(...p,rnd()*Math.PI,36);
      }
      for (let i=0; i<(artery ? 3200 : 600); i++) {
        const x = (rnd()*2-1)*length*radius, a = tau*rnd(), h = Math.sqrt(rnd())*(radius-bloodR);
        const y = h*cos(a), z = h*sin(a);
        if (Math.hypot(x,y,z) < Math.max(2.1*bloodR,1.04+bloodR) || (z>0 && Math.abs(x)<1.15*bloodR && Math.abs(y)<bloodR)) continue;
        const candidate=[x,y,z];
        if (z>0 && sightlines.some(dir=>dot(candidate,dir)>0 && len(cross(candidate,dir))<1+bloodR)) continue;
        if ((!artery || Math.hypot(x,y,z)<5*bloodR) && points.some(p => Math.hypot(x-p[0],y-p[1],z-p[2]) < 2*bloodR)) continue;
        const key = [x,y,z].map(v => Math.floor(v/(bloodR*2))).join(',');
        if (bins.has(key)) continue;
        bins.add(key); points.push([x,y,z]);
        blood(x,y,z,rnd()*Math.PI,artery ? 8 : 24);
      }
      for (let i=0;i<64;i++) {
        const p=[(rnd()-.5)*12,(rnd()-.5)*4,-.3-2.2*rnd()];
        if (len(p)<1.3 || points.some(q=>len(sub(p,q))<bloodR+.24)) continue;
        oval(p,[.24,.12,.23],[.76,.57,.77],.22);
        for(let j=0;j<4;j++) oval(add(p,[.16*cos(j*1.57),.066,.16*sin(j*1.57)]),[.06,.07,.06],[.89,.68,.8]);
      }
    }
  } else if (env === 'node') {
    // Resting lymphocytes are 6 to 8 um across, so they are much smaller than this activated cell.
    const rnd = rng32(56);
    const resting=[0,1,2].map(k=>capture(()=>{
      const r0=3500, lump=(n)=>1+.05*noise3(n[0]*2+9*k,n[1]*2,n[2]*2)+.02*noise3(n[0]*6,n[1]*6+7*k,n[2]*6);
      patch(26,17,(u,v)=>{
        const a=tau*u, t=(v-.5)*3.1414, n=[cos(t)*cos(a),sin(t),cos(t)*sin(a)];
        return nm(scl(n,r0*lump(n)));
      },[1,1,1]);
      for (let m=0;m<46;m++) {   // short, sparse microvilli
        const y=2*rnd()-1, a=tau*rnd(), w=Math.sqrt(1-y*y), n=[w*cos(a),y,w*sin(a)], L=260+330*rnd();
        const lean=nrm(add(n,scl([rnd()-.5,rnd()-.5,rnd()-.5],.8)));
        rod(t=>add(scl(n,r0*lump(n)-40),scl(lean,L*t)),v=>70*Math.sqrt(Math.max(.01,1-v**6)),[1,1,1],5,4);
      }
    }));
    const own=ownOutline(44,28), cells=[], palette=[[.36,.53,.74],[.34,.62,.63],[.55,.45,.69],[.44,.54,.77]];
    const free=(p,h)=>len(p)>1.04+h && !(p[2]>0 && Math.hypot(p[0],p[1])<1.1+h) && cells.every(c=>len(sub(p,c.p))>1.01*(h+c.h));
    // A dendritic cell reaches between the lymphocytes behind the specimen.
    const hub=[-1.05,1.0,-1.35];
    cells.push({p:hub,h:.42});
    oval(hub,[.40,.33,.34],[.80,.52,.42],.16);
    for (let i=0;i<13;i++) {
      const y=2*rnd()-1, a=tau*rnd(), w=Math.sqrt(1-y*y), n=[w*cos(a),y,w*sin(a)], L=5200+7600*rnd(), q=scl(hub,R), sway=basis(n)[0];
      rod(t=>add(q,add(scl(n,2200+L*t),scl(sway,900*sin(3.4*t+i)))),v=>760*(1-v)**1.4+110,[.80,.52,.42],9,22);
    }
    // Two more activated cells share the outline of this one.
    for (const [p,y,x,z] of [[[2.05,.75,-1.35],2.2,.4,.9],[[-2.2,-.95,-.9],4.1,-.5,2.3]]) {
      cells.push({p,h:.86}); stamp(own,scl(p,R),turn(y,x,z,.82),[1,.80,.52]);
    }
    for (let i=0;i<9000 && cells.length<230;i++) {
      const k=.86+.32*rnd(), h=3500*k/R, p=[(rnd()-.5)*8.4,(rnd()-.5)*6,.55-5.2*rnd()];
      if (!free(p,h)) continue;
      cells.push({p,h});
      stamp(resting[i%3],scl(p,R),turn(tau*rnd(),tau*rnd(),tau*rnd(),k),scl(palette[Math.floor(4*rnd())],.88+.24*rnd()));
    }
    // Reticular fibers about 1 um thick join star-shaped stromal cells into a net.
    const knots=[];
    for (let i=0;i<900 && knots.length<26;i++) {
      const p=[(rnd()-.5)*8,(rnd()-.5)*5.6,-.4-4.2*rnd()];
      if (len(p)<1.5 || knots.some(q=>len(sub(p,q))<1.25)) continue;
      knots.push(p);
      oval(p,[.17,.11,.13],[.80,.62,.46],.2);
    }
    knots.forEach((p,i)=>{
      const near=knots.map((q,j)=>[len(sub(p,q)),j]).filter(([d,j])=>j>i && d<2.7).sort((a,b)=>a[0]-b[0]).slice(0,3);
      for (const [d,j] of near) {
        const q=knots[j], mid=scl(add(p,q),.5);
        // Bow around the specimen.
        const away=len(mid)<1.5 ? scl(nrm(mid),1.6-len(mid)) : scl([sin(i),cos(i*2),sin(j)],.12*d);
        rod(t=>scl(add(add(scl(p,1-t),scl(q,t)),scl(away,4*t*(1-t))),R),v=>520+620*(2*v-1)**4,[.80,.62,.46],8,26);
      }
    });
  } else if (env === 'dermis') {
    const rnd = rng32(591);
    for (let i=0;i<23;i++) {
      const a = (i%2 ? .32 : -.48)+.26*(rnd()-.5), phase=tau*rnd();
      for(let j=0;j<6;j++) {
        const tone=.82+.22*rnd();
        patch(60,6,(u,v) => {
          const x = 6*u-3, t=2.7*x+phase, r=.016+.002*cos(78*x);
          const y = ((i>>1)-5.5)*.28+.11*sin(t)+.036*j+.025*sin(2*t+.35*j)+r*cos(tau*v);
          return [x*cos(a)-y*sin(a),x*sin(a)+y*cos(a),-.72-.58*(i%2)+.05*cos(t+j)+r*sin(tau*v)];
        }, scl([.84,.62+.09*sin(i),.55],tone));
      }
    }
    // Neighboring fibroblasts are turned copies of the measured outline.
    const own=ownOutline(72,40);
    for (const [x,y,z,yaw,pitch,roll,k] of [[-1.25,.62,-.62,.5,.3,.34,.86],[.75,.78,-.95,2.9,-.2,-.30,.94],[1.45,-.35,-.55,3.5,.4,.22,.8],
      [-.55,-.66,-.85,.3,-.3,-.42,.9],[-1.95,-.25,-1.2,2.7,.2,.5,1],[.35,1.35,-1.3,.2,.5,.16,.9]])
      stamp(own,[x*R,y*R,z*R],turn(yaw,pitch,roll,k),[1,.86,.62]);
  } else if (env === 'epithelium') {
    // Pseudostratified airway lining at the size of the specimen: every cell stands on the basement
    // membrane, nuclei sit at different heights, and basal cells fill the wedges between the columns.
    const rnd=rng32(77), g=s.ctx.geo, [rx,ry,rz]=g.R, cil=C.shape.cilia, seen=new Map();
    const top=ry, floor=-ry-160;
    const wall=(a,t)=>{   // the specimen's own column, by azimuth and latitude
      const key=a.toFixed(6)+','+t.toFixed(6);
      if (!seen.has(key)) seen.set(key,sub(g.SH.cellSurf(nrm([rx*cos(a)*cos(t),ry*sin(t),rz*sin(a)*cos(t)])),center));
      return seen.get(key);
    };
    const goblet=(a,t)=>{   // narrow foot, wide top packed with mucus
      const y=sin(t), c=cos(a), d=sin(a), k=(Math.abs(c)**4+Math.abs(d)**4)**-.25;
      const w=y>.93 ? Math.sqrt(Math.max(0,1-((y-.93)/.07)**2)) : 1;
      const foot=y<-.94 ? Math.sqrt(Math.max(0,1-((-.94-y)/.06)**2)) : 1;
      const h=clamp((y+.62)/1.25,0,1), m=(.40+.58*h*h*(3-2*h))*w*foot;
      return [rx*m*k*c,ry*y,rz*m*k*d];
    };
    const kinds={
      ciliated:{form:wall,tints:[[.33,.62,.60],[.28,.55,.62],[.36,.60,.52]]},
      goblet:{form:goblet,tints:[[.60,.56,.74],[.66,.55,.66]]}};
    const cells=[];
    for (let row=0;row<5;row++) for (let i=-4;i<=4;i++) {
      if (!row && !i) continue;
      const x=i*(2*rx+130)+(row%2)*rx, z=-row*(2*rz+130);
      const goblets=[[-1,0],[3,0],[0,1],[-3,1],[2,2],[-2,3],[1,4]];
      const kind=goblets.some(([a,b])=>a===i && b===row) ? 'goblet' : 'ciliated';
      cells.push({x,z,row,kind,flip:rnd()<.5?-1:1,k:.94+.05*rnd(),tint:scl(kinds[kind].tints[Math.floor(rnd()*kinds[kind].tints.length)],.9+.2*rnd())});
    }
    const body=(q,from,span,cols=30)=>patch(cols,34,(u,v)=>{
      const p=kinds[q.kind].form(from+span*u,(v-.5)*3.1414);
      return nm([q.x+q.flip*q.k*p[0],p[1],q.z+q.k*p[2]]);
    },q.tint);
    const wave=(x,z)=>.10+.055*sin(x/2600+z/3900);   // neighbors beat together
    function cilia(q,front) {
      if (q.kind!=='ciliated') return;
      const rand=rng32(q.x*7+q.z*3|0);
      for (let i=0;i<(q.row?150:230);i++) {
        const a=rand()*2-1, b=rand()*2-1, L=cil.length[0]+(cil.length[1]-cil.length[0])*rand();
        if (q.row<1 && front!==(b>0)) continue;
        const x=q.x+a*rx*.84, z=q.z+b*rz*.84, y=top*(1-a**6*.3-b**6*.3)**(1/6)-220, lean=wave(x,z)*R;
        patch(q.row>1?4:5,q.row>1?5:7,(u,v)=>{
          const w=cil.radius*(v>.92 ? Math.sqrt(Math.max(.02,1-((v-.92)/.08)**2)) : 1);
          return nm([x+w*cos(tau*u)+v*v*lean,y+L*v,z+w*sin(tau*u)]);
        },[.50,.76,.70]);
      }
    }
    function mucus(q,front) {   // granules swell the top of a goblet cell
      if (q.kind!=='goblet') return;
      const rand=rng32(q.x*5+q.z|0);
      for (let i=0;i<44;i++) {
        const a=tau*rand(), w=.78*Math.sqrt(rand()), x=w*cos(a)*rx, z=w*sin(a)*rz, h=380+330*rand();
        if (q.row<1 && front!==(z>0)) continue;
        oval(nm([q.x+x,top-260+120*rand()-1100*w**6,q.z+z]),[h/R,h*.8/R,h/R],[.80,.77,.88],.04);
      }
    }
    // Everything below the cells. The front edge follows the cut.
    function ground(edge) {
      const wide=62000, deep=-66000, sheet=(x,z)=>floor-150*(1+sin(x/5200+z/7100));
      patch(60,20,(u,v)=>{ const x=wide*(2*u-1), z=lerp(edge,deep,v); return nm([x,sheet(x,z),z]); },[.80,.70,.60]);
      patch(60,4,(u,v)=>{ const x=wide*(2*u-1); return nm([x,sheet(x,edge)-3600*v,edge]); },[.72,.60,.52]);   // 4 um of reticular fibers
      const rand=rng32(41);
      for (let i=0;i<64;i++) {
        const y=floor-5600-13500*rand(), z=edge-1200-24000*rand(), rise=5200*(rand()-.5), phase=tau*rand(), w=260+330*rand();
        rod(t=>[wide*(2*t-1),y+rise*(2*t-1)+900*sin(9*t+phase),z+1500*sin(6*t+phase)],w,scl([.80,.61,.55],.85+.25*rand()),6,44);
      }
      // A capillary runs under the lining, cut at the front.
      const cx=9800, cy=floor-9600, tube=(k)=>(u,v)=>nm([cx+k*cos(tau*u)*(1+.04*sin(2*tau*u)),cy+.86*k*sin(tau*u),lerp(edge+700,deep,v)]);
      patch(44,10,tube(4900),[.62,.33,.38]);
      patch(44,10,tube(4300),[.44,.20,.26]);
      patch(44,1,(u,v)=>nm([cx+lerp(4300,4900,v)*cos(tau*u)*(1+.04*sin(2*tau*u)),cy+.86*lerp(4300,4900,v)*sin(tau*u),edge+700]),[.78,.46,.48]);
      for (let i=0;i<4;i++) {
        const M=turn(.5+.3*i,1.15+.2*sin(i*3),.4*i), at=[cx+500*sin(i*4),cy+350*cos(i*3),edge-2300-6400*i];
        patch(30,16,(u,v)=>{
          const a=tau*u,t=(v-.5)*3.1414,r=cos(t),h=sin(t)*(.81+7.83*r*r-4.39*r**4)*500;
          const q=[3500*r*cos(a),h,3500*r*sin(a)];
          return nm(add(at,add(scl(M[0],q[0]),add(scl(M[1],q[1]),scl(M[2],q[2])))));
        },[.82,.22,.25]);
      }
      for (const [x,y,z,tilt] of [[-15500,floor-9200,edge-3200,.10],[27500,floor-12500,edge-6800,-.16]]) {   // fibroblasts
        patch(40,12,(u,v)=>{
          const l=(2*u-1), w=2100*Math.max(.02,1-l*l)**1.6+130;
          return nm([x+13500*l,y+13500*l*tilt+w*cos(tau*v),z+.7*w*sin(tau*v)]);
        },[.63,.68,.66]);
      }
    }
    const basal=[];
    for (let row=0;row<4;row++) for (let i=-4;i<4;i++)
      basal.push([(i+.5)*(2*rx+130)+(row%2)*rx,-row*(2*rz+130)-(row?0:900),3600+900*rnd(),row]);
    const wedge=(q,from,span)=>patch(24,16,(u,v)=>{
      const [x,z,h]=q, a=from+span*u, t=(v-.5)*3.1414, y=sin(t), w=cos(t)**.7*(y>0?1-.42*y:1);
      return nm([x+4300*w*cos(a),floor+240+h*(1+y),z+4300*w*sin(a)]);
    },[.70,.58,.45]);

    // 1. Faces of the front row in the plane of the cut.
    const front=cells.filter(q=>!q.row), P=Math.PI;
    for (const q of front) {
      const form=kinds[q.kind].form, flip=q.flip<0, rand=rng32(q.x|0);
      const edge=(side,t)=>{ const p=form(side>0 ? 0 : P,t); return [q.flip*q.k*p[0],p[1]]; };
      const span=t=>{ const a=edge(1,t),b=edge(-1,t); return a[0]<b[0] ? [a,b] : [b,a]; };
      const face=(inset,z,tint)=>patch(8,44,(u,v)=>{
        const [a,b]=span((v-.5)*3.1414), w=Math.max(0,(b[0]-a[0])/2-inset), y=(a[1]+b[1])/2;
        return nm([q.x+(a[0]+b[0])/2+w*(2*u-1),clamp(y,-ry+inset,ry-inset),z]);
      },tint);
      const spot=(x,y,a,b,z,tint,turnBy=0,rough=0,cols=22)=>patch(cols,2,(u,v)=>{
        const e=tau*u, k=(.002+.998*v)*(1+rough*sin(3*e+x)), X=a*k*cos(e), Y=b*k*sin(e);
        return nm([q.x+x+X*cos(turnBy)-Y*sin(turnBy),y+X*sin(turnBy)+Y*cos(turnBy),z]);
      },tint);
      body(q,P,P,18);
      face(0,20,scl(q.tint,1.12));
      face(260,60,q.kind==='goblet' ? [.38,.36,.52] : [.30,.36,.55]);
      const slim=q.kind==='goblet', ny=slim ? -8600 : [-5200,-2300,-6900,-3700][Math.abs(Math.round(q.x/rx))%4], nr=slim ? [2350,3000] : [4100,4900];
      const nx=slim ? 0 : 350*q.flip;
      spot(nx,ny,nr[0],nr[1],100,[.60,.50,.62],.12*q.flip,.035,40);
      spot(nx,ny,nr[0]-230,nr[1]-230,140,[.42,.33,.50],.12*q.flip,.035,40);
      for (let i=0;i<16;i++) {   // condensed chromatin
        const a=tau*rand(), w=.80*Math.sqrt(rand()), h=260+420*rand();
        spot(nx+w*nr[0]*cos(a),ny+w*nr[1]*sin(a),h,h*.7,170+i,[.55,.40,.40],a,.12,14);
      }
      spot(nx+900,ny+700,720,680,200,[.66,.36,.42],0,.05);
      if (slim) {
        for (let i=0;i<150;i++) {   // mucus granules fill the upper half
          const y=lerp(-2600,ry-900,Math.sqrt(rand())), [a,b]=span(Math.asin(clamp(y/ry,-1,1))), h=420+330*rand(), w=(b[0]-a[0])/2-h-330;
          if (w>0) spot((a[0]+b[0])/2+w*(2*rand()-1),y,h,h*.92,100+i*.7,scl([.78,.74,.87],.86+.2*rand()),0,.05,14);
        }
      } else {
        for (let i=0;i<34;i++) {   // mitochondria crowd under the cilia
          const y=ry-1500-6200*rand()**1.3, w=(rx-1300)*(2*rand()-1), L=420+520*rand();
          spot(w,y,L,210,100+i,[.74,.44,.36],P/2+.7*(rand()-.5),.04,14);
        }
        for (let i=-19;i<=19;i++) spot(i*300,ry*(1-(Math.abs(i*300)/rx)**6*.3)**(1/6)-560,95,260,160,[.62,.84,.78],0,0,8);   // basal bodies
        for (let i=0;i<6;i++) spot(1900*q.flip+40*i,1700+330*i,1500-90*i,85,120,[.86,.68,.38],.1*sin(i),0,16);   // Golgi
      }
      for (let i=0;i<9;i++) {   // rough ER beside the nucleus
        const side=rand()<.5?-1:1, y=ny+nr[1]*(1.7*rand()-.6), [a,b]=span(Math.asin(clamp(y/ry,-1,1))), room=(b[0]-a[0])/2-nr[0]-500;
        if (room>300) spot(side*(nr[0]+room*.55),y,90,900+500*rand(),110,[.36,.62,.62],.15*side,0,14);
      }
    }
    for (const q of basal.filter(q=>!q[3])) {
      wedge(q,P,P);
      const [x,z,h]=q, disc=(k,dz,tint,ky=1)=>patch(24,2,(u,v)=>{
        const y=sin(tau*u), w=Math.abs(cos(tau*u))**.7*Math.sign(cos(tau*u))*(y>0?1-.42*y:1), e=(.002+.998*v)*k;
        return nm([x+4300*w*e,floor+240+h*(1+y*e*ky),z+dz]);
      },tint);
      disc(1,20,[.78,.65,.50]); disc(.93,60,[.44,.38,.48]); disc(.62,100,[.52,.38,.52],.92); disc(.56,140,[.40,.29,.45],.92);
    }
    ground(-40);
    cutCount=indices.length;
    // 2. Parts shown in both states.
    for (const q of cells) {
      if (q.row) { body(q,0,tau); mucus(q); cilia(q); }
      else { mucus(q,false); cilia(q,false); }
    }
    for (const q of basal) if (q[3]) wedge(q,0,tau);
    sharedEnd=indices.length;
    // 3. The intact front row.
    for (const q of front) { body(q,0,tau); mucus(q,true); cilia(q,true); }
    for (const q of basal) if (!q[3]) wedge(q,0,tau);
    ground(rz-300);
  } else if (env === 'airway') {
    // True scale: a cilium is about as thick as this bacterium is wide.
    const rnd=rng32(91), floor=-980, own=bacterium();
    const skin=(x,z)=>floor+70*noise3(x/900,z/900,2)+26*noise3(x/260,z/260,5);
    patch(110,80,(u,v)=>{ const x=9000*(2*u-1), z=lerp(1500,-9000,v); return nm([x,skin(x,z),z]); },[.30,.52,.56]);
    // Each cilium stands in a shallow collar and leans with its neighbors. Its tip is 6 to 7 um up.
    const posts=[];
    const lean=(x,z)=>[.16+.05*sin(x/1700+z/2300),.05*sin(z/1500)];
    function cilium(x,z,tint=[.47,.73,.68]) {
      const y=skin(x,z)-40, L=6000+900*rnd(), [a,b]=lean(x,z), at=t=>[x+a*L*t*t,y+L*t,z+b*L*t*t];
      posts.push([x,z]);
      rod(at,v=>125*(v>.97 ? Math.sqrt(Math.max(.02,1-((v-.97)/.03)**2)) : 1)*(1+.32*Math.exp(-v*L/60)),scl(tint,.9+.2*rnd()),12,30);
      return at;
    }
    // The attachment tip of the specimen touches this one.
    cilium(482,0,[.56,.82,.76]);
    for (let i=0;i<2600 && posts.length<330;i++) {
      const x=(rnd()-.5)*15000, z=-430-7800*rnd()**1.25;
      if (posts.some(([a,b])=>Math.hypot(a-x,b-z)<335)) continue;
      cilium(x,z);
    }
    for (const [x,z] of [[-1250,-60],[-1640,190],[1240,-170],[1600,120],[2030,-120],[-2080,-30]]) cilium(x,z);
    for (let i=0;i<620;i++) {   // microvilli between the cilia
      const x=(rnd()-.5)*7600, z=700-4600*rnd()**1.2, L=260+520*rnd(), a=.35*(rnd()-.5), b=.35*(rnd()-.5);
      if (posts.some(([p,q])=>Math.hypot(p-x,q-z)<200)) continue;
      const y=skin(x,z)-20;
      rod(t=>[x+a*L*t,y+L*t,z+b*L*t],v=>50*Math.sqrt(Math.max(.004,1-v**10)),[.38,.62,.63],8,12);
    }
    // More bacteria hold on by their tips.
    for (const [x,y,z,yaw,pitch,roll] of [[-900,420,-420,.25,0,-.5],[1150,-330,-420,-.5,0,.35],[-1900,-240,-560,.4,0,.7],[1500,800,-760,2.7,0,-.45],[-300,1050,-760,2.9,0,.3]])
      stamp(own,[x,y,z],turn(yaw,pitch,roll,.94+.1*rnd()),[.70,.63,.36]);
  } else {
    // Neighbors have the outline and size of the specimen.
    const rnd=rng32(33), own=bacterium(), placed=[];
    const ends=(p,M)=>[-250,-125,0,125,250].map(t=>add(p,scl(M[0],t)));
    placed.push(...ends([0,0,0],turn()));
    for (let i=0,n=0;i<6000 && n<44;i++) {
      const p=[(rnd()-.5)*3300,(rnd()-.5)*2300,140-1700*rnd()], M=turn(tau*rnd(),.9*(rnd()-.5),tau*rnd(),.9+.16*rnd()), q=ends(p,M);
      if (p[2]>-330 && Math.hypot(p[0]*.72,p[1])<560) continue;
      if (q.some(a=>placed.some(b=>len(sub(a,b))<318))) continue;
      placed.push(...q); n++;
      stamp(own,p,M,[.74+.08*rnd(),.64+.1*rnd(),.36+.06*rnd()]);
    }
  }
  // A capsule of the specimen's size with the narrower attachment tip at +x.
  function bacterium() {
    const {radius:r,length:L}=s.json.cell;
    return capture(()=>{
      patch(30,40,(u,v)=>{
        const x=(v-.5)*(L+2*r)*.999999, h=Math.sqrt(Math.max(0,r*r-Math.max(0,Math.abs(x)-L/2)**2)), a=tau*u;
        const k=1+.022*noise3(x/70,3*cos(a),3*sin(a))+.012*noise3(x/22,9*cos(a),9*sin(a));
        return nm([x,h*k*cos(a),h*k*sin(a)]);
      },[1,1,1]);
    });
  }
  if (!specimen) s.surroundingStats={vertices:vertices.length/9, triangles:indices.length/3, ms:Math.round(performance.now()-began)};
  const vao = gl.createVertexArray(), vbo = gl.createBuffer(), ibo = gl.createBuffer();
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER,vbo);
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);
  for (let i=0; i<3; i++) {
    gl.enableVertexAttribArray(i);
    gl.vertexAttribPointer(i,3,gl.FLOAT,false,36,i*12);
  }
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ibo);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint32Array(indices),gl.STATIC_DRAW);
  gl.bindVertexArray(null);
  return { vao, vbo, ibo, ciliaFirst, cutCount, sharedEnd, count:indices.length };
}

function setFine(s, arr) {
  if (!s.fine) {
    const vbo = gl.createBuffer(), vao = gl.createVertexArray();
    gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 32, 0); gl.vertexAttribDivisor(0, 1);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 32, 16); gl.vertexAttribDivisor(1, 1);
    gl.bindVertexArray(null);
    s.fine = { vao, vbo, count: 0 };
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, s.fine.vbo);
  gl.bufferData(gl.ARRAY_BUFFER, arr instanceof Float32Array ? arr : new Float32Array(arr), gl.STATIC_DRAW);
  s.fine.count = arr.length / 8;
}
// A pathway step can name a molecule too rare to occur in the loaded sample. Give it the place of
// a similar-sized neighbor from the same compartment, and clear the space it needs.
function seatGuest(s, tOf, row, tag) {
  const g=s.guest, home=s.types[g.t].compartment, size=s.info[g.t].radius, at=g.at||cam.target;
  let best=-1, score=Infinity;
  for (let i=0;i<tOf.length;i++) {
    const ty=s.types[tOf[i]];
    if (ty.compartment!==home || tag(i)===ANCHORED || ty.kind==='illustration') continue;
    const q=row(i), d=Math.hypot(q[0]-at[0],q[1]-at[1],q[2]-at[2]);
    const cost=d+(g.at ? 0 : 6*Math.abs(size-s.info[tOf[i]].radius));
    if (cost<score) { score=cost; best=i; }
  }
  if (best<0) return;
  const p=g.at=Array.from(row(best).subarray(0,3));
  for (let i=0;i<tOf.length;i++) {
    if (i===best || tag(i)===ANCHORED || s.types[tOf[i]].kind==='illustration') continue;
    const q=row(i);
    if (Math.hypot(q[0]-p[0],q[1]-p[1],q[2]-p[2])<.72*(size+s.info[tOf[i]].radius)) tOf[i]=-1;
  }
  tOf[best]=g.t;
}
function setInstances(s, extra, bound=[]) {
  // rebuild the instance arrays (base region + streamed tiles), sorted by type, and re-upload
  if (!s.base) s.base = { inst: s.inst.slice(), typeOf: s.typeOf.slice(), motionTag:s.motionTag, n: s.n };
  if (!(extra instanceof Float32Array)) extra = new Float32Array(extra);
  s.streamed = { extra, bound };
  const B = s.base, nE = extra.length / 8, all = B.n + nE;
  const fixed=bound.length ? new Set(bound) : null;
  const tOf = new Int32Array(all);
  tOf.set(B.typeOf);
  for (let j = 0; j < nE; j++) tOf[B.n + j] = extra[j * 8 + 7];
  const row = i => i < B.n ? B.inst.subarray(i * 8, i * 8 + 8) : extra.subarray((i - B.n) * 8, (i - B.n) * 8 + 8);
  const tag = i => i<B.n ? B.motionTag[i] : fixed?.has(i-B.n) ? ANCHORED : s.info[tOf[i]].motion;
  if (s.guest?.swap && !tOf.includes(s.guest.t)) seatGuest(s, tOf, row, tag);
  const counts = new Int32Array(s.nt);
  let n = 0;
  for (let i = 0; i < all; i++) if (tOf[i] >= 0) { counts[tOf[i]]++; n++; }
  const start = new Int32Array(s.nt);
  for (let t = 1; t < s.nt; t++) start[t] = start[t - 1] + counts[t - 1];
  const fill = start.slice(), motionTag=new Uint8Array(n);
  const inst = new Float32Array(n * 8), typeOf = new Int32Array(n), it = new Float32Array(n * 8);
  for (let i = 0; i < all; i++) {
    if (tOf[i] < 0) continue;
    const t = tOf[i], k = fill[t]++, src = row(i);
    inst.set(src, k * 8); inst[k * 8 + 7] = t; typeOf[k] = t;
    it[k * 8] = src[0]; it[k * 8 + 1] = src[1]; it[k * 8 + 2] = src[2];
    motionTag[k]=i<B.n ? tag(i) : STREAMED | tag(i);
    it[k * 8 + 3]=t+motionTag[k]/64;
    it[k * 8 + 4] = src[3]; it[k * 8 + 5] = src[4]; it[k * 8 + 6] = src[5]; it[k * 8 + 7] = src[6];
  }
  gl.deleteTexture(s.instTex);
  s.instTex = floatTex(it, n * 2, 2048);
  Object.assign(s, { inst, typeOf, motionTag, n, typeStart: start, typeCount: counts, list: new Uint32Array(Math.max(1, n)), mArr: new Float32Array(n) });
  gl.bindBuffer(gl.ARRAY_BUFFER, s.listBuf);
  gl.bufferData(gl.ARRAY_BUFFER, s.list.byteLength, gl.DYNAMIC_DRAW);
  s.totalSpheres = 0;
  for (let t = 0; t < s.nt; t++) s.totalSpheres += counts[t] * s.info[t].count;
  // everything indexed by instance changes: reset dependents
  // region lipids depend only on the region: kept; streamed lipids arrive with the stream (applyStream)
  invalidateLabels();
  if (FB.box) { FB.ready = false; if (s.resTex) setTimeout(() => { if (FB.box && scene === s) buildFocusList(); }, 0); } // keep the box: refill it
  if (DYN.on) { DYN.on = false; DYN.ready = false; $('dynOn').checked = false; }
  S.selIdx = null; S.picked = 0;
  dirty = true;
}
// Streaming runs in a worker built from the same function sources, so the view never stalls while a
// new neighborhood fills in. The worker rebuilds the cell shape from the scene's seed (identical result).
const SWORK = { w: null, failed: false, ready: false, seq: 0, scene: null };
function streamWorkerSource() {
  const fns = [targetHeight, rng32, lobeField, radialMap, cellShape, basis, qrot, qmulV, qFromBasis, qConj, mix3, streamFill, lipidPoints, membraneSpheres, sphereHash, conformer];
  return `'use strict';
const sub = ${sub}, add = ${add}, scl = ${scl}, dot = ${dot}, cross = ${cross}, len = ${len}, nrm = ${nrm}, clamp = ${clamp};
const FALL = ${FALL}, SHELL = ${SHELL}, NE_SEP = ${NE_SEP}, NE_GAP = ${NE_GAP}, AREA_PER_LIPID = ${AREA_PER_LIPID};
${fns.map(String).join('\n')}
let S = null;
onmessage = (e) => {
  const m = e.data;
  if (m.init) { const ti = Date.now(); const g = m.geo; g.SH = cellShape(m.C); S = { ctx: { geo: g, boxLo: m.boxLo, boxHi: m.boxHi }, tpl: m.tpl, types: m.types, info: m.info, shapes: m.shapes, carve: m.carve, box: m.box }; S.initMs = Date.now() - ti; S.initAt = Date.now(); return; }
  if (m.baseLip) { // the region's own bilayer, carved around the region's membrane proteins
    const L = lipidPoints(m.membranes, m.f, sphereHash(membraneSpheres(m.inst, m.n, S.carve, S.info, S.shapes)), S.box, 7, AREA_PER_LIPID), out = new Float32Array(L.out);
    postMessage({ baseLip: true, key: m.key, out, pal: L.pal, targetStart:L.targetStart, f: m.f }, [out.buffer]);
    return;
  }
  try {
    const recv = Date.now(), t0 = performance.now(), R = m.R, r = streamFill(S, m.c, R, m.part, m.shape);
    const data = new Float32Array(r.data), fine = new Float32Array(r.fine);
    // Transfer protein buffers while the same worker prepares the matching bilayer.
    const carved = m.f > 0 && r.mems.length ? sphereHash(membraneSpheres(data, data.length / 8, S.carve, S.info, S.shapes)) : null;
    postMessage({ seq: m.seq, data, fine, bound:r.bound, mems: r.mems, R, f: m.f, ms: performance.now() - t0, TM: r.TM, recv, sent: Date.now(), initMs: S.initMs, initAt: S.initAt }, [data.buffer, fine.buffer]);
    if (!carved) postMessage({ seq: m.seq, lipOnly: true, part: m.part.k, lip: { out: new Float32Array(0), pal: [] }, f: m.f, ms: 0 }); // nothing to coat: still report, for progress
    if (carved) {
      const L = lipidPoints(r.mems, m.f, carved, S.box, 11, AREA_PER_LIPID, conformer(S.ctx.geo.SH)), out = new Float32Array(L.out);
      postMessage({ seq: m.seq, lipOnly: true, part: m.part.k, lip: { out, pal: L.pal }, f: m.f, ms: performance.now() - t0 }, [out.buffer]);
    }
  } catch (err) { postMessage({ seq: m.seq, error: String(err && err.stack || err) }); }
};`;
}
const POOL_N = Math.max(1, Math.min(isMobile ? 2 : 4, (navigator.hardwareConcurrency || 4) - 2));
function streamWorkers(s) { // a small pool, each filling its share of the neighborhood
  if (SWORK.failed) return null;
  if (SWORK.pool && SWORK.scene === s) return SWORK.pool;
  // A direct jump to a molecular view can request lipids before idle warm-up.
  if (!s.tpl) s.tpl = buildTemplates(s);
  try {
    if (SWORK.pool) SWORK.pool.forEach((w) => w.terminate());
    const url = URL.createObjectURL(new Blob([streamWorkerSource()], { type: 'text/javascript' }));
    const g = s.ctx.geo;
    const init = { init: true, C: s.json.context, boxLo: s.ctx.boxLo, boxHi: s.ctx.boxHi, tpl: s.tpl,
      geo: { assembly:g.assembly, cc: g.cc, R: g.R, N: g.N, mito: g.mito, gran: g.gran, er: g.er, pores: g.pores, golgi: g.golgi, gves: g.gves, erSheets: g.erSheets },
      types: s.types.map((t, i) => ({ compartment: t.compartment, color: t.color, reff: t.r_eff || s.info[i].radius * 0.6 })),
      info: s.info.map((i) => ({ radius: i.radius, proxyR: i.proxyR, off: i.off, count: i.count })),
      shapes: s.shapes, carve: carveTypes(s), box: s.json.region && s.json.region.box };
    const pool = [];
    // Each worker owns a structured clone of the lung geometry and templates.
    const poolSize = isMobile && s.json.illustration === 'lung' ? 1 : POOL_N;
    for (let k = 0; k < poolSize; k++) {
      const w = new Worker(url);
      w.postMessage(init);
      w.onerror = (e) => { console.warn('stream worker failed; filling on the main thread', e.message); SWORK.failed = true; STREAM.busy = false; };
      pool.push(w);
    }
    URL.revokeObjectURL(url);
    Object.assign(SWORK, { pool, scene: s });
    return pool;
  } catch (e) { SWORK.failed = true; return null; }
}
function requestBaseLipids(s, f, key) {
  const pool = streamWorkers(s);
  if (!pool) return;
  s.mem2.pendingKey = key;
  const B = s.base || s, w = pool[pool.length - 1];
  w.addEventListener('message', function once(e) {
    const m = e.data;
    if (!m.baseLip || m.key !== key) return;
    w.removeEventListener('message', once);
    if (scene !== s || !s.mem2) return;
    for (const v of s.mem2.cache.values()) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); }
    s.mem2.cache.clear();
    s.mem2.cache.set(key, uploadLipids(m.out, m.pal, m.f, m.targetStart));
    s.mem2.pendingKey = null; dirty = true;
    console.log(`region lipids: ${fmt(m.out.length / 7)} heads (worker)`);
  });
  w.postMessage({ baseLip: true, key, f, inst: B.inst.slice(0, B.n * 8), n: B.n, membranes: s.json.membranes || [] });
}
let barTimer = null, navigating=false;
function streamProgress(f) { // f in 0..1, or null to finish
  const el = $('streamBar');
  if (!el) return;
  if (navigating && cam.anim && (f==null || f>=1)) return;
  clearTimeout(barTimer);
  if (f == null || f >= 1) { el.firstElementChild.style.width = '100%'; barTimer = setTimeout(() => {
    el.classList.remove('on'); el.setAttribute('aria-hidden','true');
  }, 350); return; }
  el.classList.add('on'); el.setAttribute('aria-hidden','false');
  el.firstElementChild.style.width = (Math.max(0.04, f) * 100).toFixed(1) + '%';
}
function streamRadius(s, c, Rs, cap) { // the densest template at the center sets how far molecules reach within the budget
  const tp = s.tpl, g = s.ctx.geo;
  let T = tp.cyto;
  const inMitoC = g.mito.some((m) => { const v = sub(c, m.p), t = clamp(dot(v, m.d), -(m.L / 2 - m.r), m.L / 2 - m.r); return len(sub(v, scl(m.d, t))) < m.r; });
  if (inMitoC && tp.mito) T = tp.mito;
  else if (tp.nuc && g.SH.nucDepth(c) > 0) T = tp.nuc;
  else if (tp.gran && g.gran.some((q) => len(sub(c, q.p)) < q.r + 100)) T = tp.gran;
  const dens = Math.max(T ? T.mols.length / T.T ** 3 : 1e-3, 1e-4);
  return Math.min(Rs, Math.cbrt(cap / (dens * 4.19)));
}
// the region's own molecules beyond the streaming radius become stand-ins too, so the region box is
// just another part of the cell: same dithered edge, same thinning shell, blobs beyond
function regionStandIns(s, c, R, fine) {
  const B = s.base || s, P = B.inst, R2 = R * SHELL, out = [];
  const hr = (x, y, z) => { const v = Math.sin(x * 12.9898 + y * 78.233 + z * 37.719) * 43758.5453; return v - Math.floor(v); };
  const kOf = (cp) => cp === 'granule' ? 5 : cp.startsWith('mito') ? 4 : cp.startsWith('er_') ? 9 : cp === 'nucleus' || cp === 'chromatin' ? 2 : /plasma_membrane|gpi|pm_inner|extracellular|glycolipid/.test(cp) ? 1 : 0;
  for (let i = 0; i < B.n; i++) {
    const x = P[i * 8], y = P[i * 8 + 1], z = P[i * 8 + 2], d = Math.hypot(x - c[0], y - c[1], z - c[2]);
    if (d < R * 0.8 || d > R2) continue;
    let pk = 1;
    if (d < R) { if (hr(x + 7, y + 3, z + 5) >= (d - 0.8 * R) / (0.2 * R)) continue; } // still drawn as a molecule
    else { pk = (R / d) ** FALL; if (hr(x, y, z) > pk) continue; }
    const t = B.typeOf[i], ty = s.types[t];
    if (ty.reference || ty.clipOffset || ty.comparison) continue;
    const r0 = s.info[t].proxyR || s.info[t].radius, col = ty.color || [0.6, 0.6, 0.7];
    out.push(x, y, z, Math.min(r0 * Math.min(3.2, Math.cbrt(1 / pk)), Math.max(r0, 11)) * 0.8, col[0], col[1], col[2], kOf(ty.compartment) + 16);
  }
  // bilayer stand-ins for the region's flat membranes in the band (its lipids fade out at R like streamed ones)
  const box = s.json.region && s.json.region.box;
  for (const m of s.json.membranes || []) {
    if (m.shape !== 'plane' || !box) continue;
    const ax = nrm(m.axis || [0, 0, 1]), [b1, b2] = m.basis || basis(ax), [sx, sy] = m.size || [500, 500], col0 = (m.lipid_colors || [[0.93, 0.87, 0.74]])[0];
    for (let u = -sx / 2; u < sx / 2; u += 7) for (let v = -sy / 2; v < sy / 2; v += 7) {
      const q = add(m.center, add(scl(b1, u + (hr(u, v, 1) - 0.5) * 4), scl(b2, v + (hr(v, u, 2) - 0.5) * 4)));
      if (q[0] < box[0][0] || q[0] > box[1][0] || q[2] < box[0][2] || q[2] > box[1][2]) continue;
      const d = len(sub(q, c));
      if (d < R * 0.8 || d > R2) continue;
      if (d < R && hr(q[0] + 7, q[1] + 3, q[2] + 5) >= (d - 0.8 * R) / (0.2 * R)) continue;
      const pk = d > R ? (R / d) ** (FALL * 0.6) : 1;
      if (hr(q[0], q[1], q[2]) > pk) continue;
      out.push(q[0], q[1], q[2], Math.min(5.2 / Math.sqrt(pk), 30), col0[0], col0[1], col0[2], 17);
    }
  }
  // Most compartment visits add nothing from the base region. Keep the
  // transferred array instead of boxing every float and converting it back.
  if (!out.length) return fine;
  const combined = new Float32Array(fine.length + out.length);
  combined.set(fine);
  combined.set(out, fine.length);
  return combined;
}
function applyStream(c, Rs, r, R, ms) {
  const t1 = performance.now();
  scene.streamMembranes = r.mems;
  setInstances(scene, r.data, r.bound);
  setFine(scene, regionStandIns(scene, c, R, r.fine));
  if (scene.mem2 && r.lip) { // main-thread path: lipids come with the fill (workers send theirs separately)
    if (scene.mem2.stream) for (const v of scene.mem2.stream) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); }
    scene.mem2.stream = r.lip.out.length ? [uploadLipids(r.lip.out, r.lip.pal, r.f)] : [];
  }
  STREAM.c = c.slice(); STREAM.R = R; STREAM.R2 = R * SHELL; STREAM.want = Rs;
  STREAM.empty = r.data.length === 0 && r.fine.length === 0; // nothing outside the region here
  STREAM.tFill = ms; STREAM.tSet = performance.now() - t1;
  console.log(`stream: ${fmt(r.data.length / 8)} molecules, ${fmt(r.fine.length / 8)} shell stand-ins, ${r.mems.length} membrane patches, R ${R.toFixed(0)} nm, fill ${ms.toFixed(0)} ms${SWORK.pool && !SWORK.failed ? ' (workers)' : ''}, apply ${STREAM.tSet.toFixed(0)} ms`);
}
function atAssembly() {
  const p=scene?.json.assembly_center;
  if (!p || cam.dist >= 1000) return false;
  // The ERGIC sac spans ±172 nm in X, -42…80 in Y and ±104 in Z.
  // Allow a small margin around its rim. A spherical 250 nm trigger caught
  // taps on adjacent Golgi layers and moved the entire stream off target.
  const [x,y,z] = sub(cam.target,p);
  return Math.abs(x)<195 && Math.abs(y-18)<85 && Math.abs(z)<127;
}
function inIllustration() {
  if (!scene?.json.illustration || cam.dist >= 1000) return false;
  return len(sub(cam.target,scene.center)) < 260 || atAssembly();
}
function updateStream(dt) {
  if (DYN.on) return; // patch indices must stay stable until dynamics stop
  const moving = !!cam.anim || ANIM.flight?.t<.66 || ptrs.size > 0;
  STREAM.idle = moving ? 0 : STREAM.idle + dt;
  // warm up while idle: templates and the worker pool are ready before the first zoom
  if (STREAM.idle > 0.8 && !SWORK.failed && (!SWORK.pool || SWORK.scene !== scene)) {
    if (!scene.tpl) scene.tpl = buildTemplates(scene);
    streamWorkers(scene);
    if (!scene.json.illustration && scene.mem2 && S.lipids) { const f = lipidF(), k = f.toFixed(3); if (!scene.mem2.cache.has(k)) requestBaseLipids(scene, f, k); }
  }
  if (STREAM.busy || STREAM.idle < 0.35) return;
  if (!scene.tpl) scene.tpl = buildTemplates(scene);
  const want = (cam.dist < S_FAR * 0.9 || !!FB.box); // streams before molecules finish fading in, so no square seam
  if (!want) {
    if (STREAM.c) { STREAM.c = null; scene.streamMembranes = []; setInstances(scene, []); setFine(scene, []); streamProgress(null); }
    if (scene.mem2 && scene.mem2.stream) { for (const v of scene.mem2.stream) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); } scene.mem2.stream = null; }
    return;
  }
  const cinema=S.quality==='cinema' && !isMobile;
  // Fit the farthest visible corner of the focal plane, including the
  // side panel's lens shift and the dithered outer fifth of the tile.
  const diagonal=Math.hypot(F.aspect*(1+Math.abs(F.shift)),1+Math.abs(F.shiftY));
  const screenRadius=cam.dist*Math.tan(cam.fov/2)*diagonal*1.25;
  let Rs = cinema ? clamp(screenRadius,220,670) : clamp(Math.max(cam.dist * 0.6, screenRadius), 160, isMobile ? 300 : 560);
  // Shape the region to the frame. The multipliers are normalised so their product is 1, so a wide
  // window is covered by widening one axis and shortening the others, at the same volume and so at
  // the same molecule cost. Capped so an extreme aspect cannot make a splinter.
  const shapeK = (() => {
    const ax = clamp(F.aspect * (1 + Math.abs(F.shift || 0)), 0.5, 3), ay = 1 + Math.abs(F.shiftY || 0);
    const g3 = Math.cbrt(ax * ay);
    return [ax / g3, ay / g3, 1 / g3];
  })();
  const shape = { k: shapeK, rt: F.right.slice(), up: F.up.slice(), fw: F.fwd.slice() };
  // Size a mobile lung close-up to the visible field plus the fade margin.
  // Keep explicit focus boxes and shared surface landmarks at their usual size.
  if (isMobile && scene.json.illustration === 'lung' && !FB.box) Rs = clamp(screenRadius, 95, Rs);
  let c = cam.target;
  if (atAssembly()) {
    c=scene.json.assembly_center; Rs=cinema?Math.max(300,Rs):300;
  } else if (inIllustration()) {
    // Stream the surrounding cell from one shared center so the two particles
    // stay in range while the camera moves between surface landmarks.
    c=scene.center; Rs=cinema?Math.max(280,Rs):280;
  } else if (FB.box) { c = FB.box.c; Rs = Math.max(Rs, Math.min(isMobile ? 300 : 460, Math.hypot(...FB.box.h) * 1.15)); } // a focus box streams its own volume
  if (STREAM.c && len(sub(c, STREAM.c)) < STREAM.R * 0.3 && Math.abs(Rs - STREAM.want) / Rs < 0.3) return;
  STREAM.busy = true;
  const cap = isMobile ? 120000 : cinema ? 980000 : 380000, s = scene, pool = streamWorkers(s);
  if (pool) {
    const seq = ++SWORK.seq, R = streamRadius(s, c, Rs, cap), parts = [], t0 = performance.now();
    // Keep the last complete neighborhood while workers assemble the next
    // one. Each worker sends its protein data before its leaflet buffers.
    const leaflets=[];
    streamProgress(0.06);
    pool.forEach((w, k) => {
      w.onmessage = (e) => {
        const m = e.data;
        if (DYN.on) { STREAM.busy = false; streamProgress(null); return; }
        if (m.baseLip) return; // region lipids: handled by requestBaseLipids
        if (m.seq !== seq || seq !== SWORK.seq || scene !== s) return;
        if (m.error) {
          SWORK.failed=true; STREAM.busy=false; SWORK.seq++;
          console.warn('Retrying neighborhood on main thread',m.error);
          dirty=true; return;
        }
        if (m.lipOnly) leaflets.push(m);
        else parts.push(m);
        streamProgress(.06+.60*parts.length/pool.length+.29*leaflets.length/pool.length);
        if (parts.length!==pool.length || leaflets.length!==pool.length) return;
        const cat = key => {
          if (parts.length === 1 && parts[0][key]) return parts[0][key];
          const n = parts.reduce((a, q) => a + (q[key]?.length || 0), 0);
          const data = new Float32Array(n);
          let offset = 0;
          for (const q of parts) if (q[key]) {
            data.set(q[key], offset);
            offset += q[key].length;
          }
          return data;
        };
        try {
          const bound=[];
          let offset=0;
          for (const part of parts) {
            for (const i of part.bound) bound.push(offset+i);
            offset+=part.data.length/8;
          }
          applyStream(c, Rs, { data: cat('data'), bound, fine: cat('fine'), mems: parts.flatMap((q) => q.mems || []) }, R, performance.now() - t0);
          console.log(`stream: ${pool.length} workers, slowest share ${Math.max(...parts.map((q) => q.ms || 0)).toFixed(0)} ms`);
          if (s.mem2) {
            const previous=s.mem2.stream || [];
            s.mem2.stream=leaflets.filter(l=>l.lip.out.length).map(l=>uploadLipids(l.lip.out,l.lip.pal,l.f));
            for (const v of previous) { gl.deleteBuffer(v.vbo); gl.deleteVertexArray(v.vao); }
          }
          dirty=true;
          streamProgress(1);
        } catch (err) { logError(err.stack || String(err)); }
        parts.length = leaflets.length = 0;
        STREAM.busy = false;
      };
      w.postMessage({ seq, c: c.slice(), R, shape, f: s.mem2 && S.lipids ? lipidF() : 0, part: { k, n: pool.length }, posted: Date.now() });
      SWORK.posted = Date.now();
    });
    return;
  }
  setTimeout(() => {
    try {
      const t0 = performance.now();
      const R = streamRadius(scene, c, Rs, cap), r = streamFill(scene, c, R, null, shape);
      if (scene.mem2 && S.lipids && r.mems.length) {
        r.f = lipidF();
        const L = lipidPoints(r.mems, r.f, sphereHash(membraneSpheres(r.data, r.data.length / 8, carveTypes(scene), scene.info, scene.shapes)), scene.json.region && scene.json.region.box, 11, AREA_PER_LIPID, conformer(scene.ctx.geo.SH));
        r.lip = { out: L.out, pal: L.pal };
      }
      STREAM.shape = shape;
    applyStream(c, Rs, r, R, performance.now() - t0);
    } catch (e) { logError(e.stack || String(e)); }
    STREAM.busy = false;
  }, 0);
}
// double-click / double-tap: fly in to that spot (molecule, blob or cut face), anywhere in the cell
// Stream the same periodic packing as the baked-in molecular cutaways.
// Resolve a segment of either neurite from the same centerline beads that
// draw the shaft. Never reuse a soma radius for a thin axon or dendrite.
function neuriteAt(s,c,rad) {
  const id=s.types.findIndex(t=>t.name==='Axoplasm');
  if (id<0) return null;
  const {off,count}=s.info[id], origin=instPos(s.typeStart[id]);
  let best=Infinity, index=-1;
  const point=i=>add(origin,s.shapes.subarray((off+i)*5,(off+i)*5+3));
  for (let i=0;i<count;i++) {
    const d=len(sub(c,point(i)));
    if (d<best) { best=d; index=i; }
  }
  const r=s.shapes[(off+index)*5+3]/.6;
  if (best>rad+r*1.12) return null;
  const begin=index<count/2?0:count/2;
  const axis=nrm(sub(point(Math.min(begin+count/2-1,index+1)),point(Math.max(begin,index-1))));
  const center=point(index);
  return tubeSurface(p=>add(center,scl(axis,dot(sub(p,center),axis))),r);
}

const inGrain=([a,b,c,rx,ry,rz],x,y,z,pad=0)=>((x-a)/(rx+pad))**2+((y-b)/(ry+pad))**2+((z-c)/(rz+pad))**2<1;
// The plant vacuole fills the space its neighbors leave free. Its membrane
// keeps a margin from the cell surface and a gap from each organelle, blended
// with a soft minimum. This repeats vacuole_depth() in build_illustrations.py.
const DRAPED=new WeakMap();
function drapedSurface(body,bodies=scene.json.bodies) {
  if (DRAPED.has(body)) return DRAPED.get(body);
  const {cell:[cc,cr,power],margin,gap,soft}=body.drape;
  const others=bodies.filter(b=>b!==body).map(b=>({c:b.center,h:b.half,a:b.axes||b.half.map(x=>x*1.12),pad:b.axes?Math.max(0,b.half[0]-b.axes[0]-83):40}));
  const n=[0,0,0], reach=gap+soft*8;
  function shell(p,c,a,pow) {   // first-order distance outside, slope left in n
    const u=(p[0]-c[0])/a[0],v=(p[1]-c[1])/a[1],w=(p[2]-c[2])/a[2];
    if (pow===2) {
      const l=Math.sqrt(u*u+v*v+w*w)||1e-9;
      n[0]=u/(l*a[0]);n[1]=v/(l*a[1]);n[2]=w/(l*a[2]);
      const g=Math.hypot(n[0],n[1],n[2])||1e-9;
      n[0]/=g;n[1]/=g;n[2]/=g;
      return (l-1)/g;
    }
    const p8=x=>{x*=x;x*=x;return x*x;}, l=Math.sqrt(Math.sqrt(Math.sqrt(p8(u)+p8(v)+p8(w))))||1e-9;
    const p7=x=>{const q=x*x*x;return q*q*x;};
    n[0]=p7(u/l)/a[0];n[1]=p7(v/l)/a[1];n[2]=p7(w/l)/a[2];
    const g=Math.hypot(n[0],n[1],n[2])||1e-9;
    n[0]/=g;n[1]/=g;n[2]/=g;
    return (l-1)/g;
  }
  function field(p,normal) {
    const first=-shell(p,cc,cr,power)-margin;
    let sum=1, x=n[0],y=n[1],z=n[2];
    for (const {c,h,a,pad} of others) {
      if (Math.abs(p[0]-c[0])>h[0]+reach+pad || Math.abs(p[1]-c[1])>h[1]+reach+pad || Math.abs(p[2]-c[2])>h[2]+reach+pad) continue;
      const w=Math.exp((first-(shell(p,c,a,2)-gap-pad))/soft);
      sum+=w; x-=w*n[0]; y-=w*n[1]; z-=w*n[2];
    }
    if (normal) { const g=Math.hypot(x,y,z)||1; normal[0]=x/g;normal[1]=y/g;normal[2]=z/g; }
    return first-soft*Math.log(sum);
  }
  const surface={
    depth:p=>field(p),
    project(p) {
      const q=[p[0],p[1],p[2]], m=[0,0,0];
      for (let i=0;i<6;i++) {
        const d=clamp(field(q,m),-300,300);
        if (Math.abs(d)<.01) break;
        q[0]+=m[0]*d;q[1]+=m[1]*d;q[2]+=m[2]*d;
      }
      return [q,m];
    }
  };
  DRAPED.set(body,surface);
  return surface;
}
function bodyContains(body,x,y,z,pad=0) {
  if (body.drape) return drapedSurface(body).depth([x,y,z])>-155-pad;
  const a=Math.abs(x-body.center[0])/(body.half[0]+pad);
  const b=Math.abs(y-body.center[1])/(body.half[1]+pad);
  const c=Math.abs(z-body.center[2])/(body.half[2]+pad);
  return body.box ? Math.max(a,b,c)<1 : a*a+b*b+c*c<1;
}
function organelleDetail(s,c,rad,bodies,extra,pack) {
  for (const body of bodies) {
    const stroma=body.name==='Chloroplast';
    if (!stroma && !body.name.toLowerCase().includes('nucleus')) continue;
    const type=s.types.findIndex(t=>t.structure?.id===(stroma?'1RCX':'1KX5'));
    if (type<0) continue;
    const surface=bodySurface(body);
    const step=stroma ? 17 : 16, origin=c.map(x=>Math.round(x/step)), n=Math.ceil(rad/step);
    for (let a=-n;a<=n;a++) for (let b=-n;b<=n;b++) for (let d=-n;d<=n;d++) {
      const i=a+origin[0],j=b+origin[1],k=d+origin[2];
      const rand=rng32(Math.imul(i,73856093)^Math.imul(j,19349663)^Math.imul(k,83492791));
      const x=(i+.88*rand())*step,y=(j+.88*rand())*step,z=(k+.88*rand())*step;
      if ((x-c[0])**2+(y-c[1])**2+(z-c[2])**2>rad*rad || surface.depth([x,y,z])<(stroma?36:46)) continue;
      if (stroma) {
        if (Math.abs(x)<265 && Math.abs(y+1390)<250 && Math.abs(z+30)<170) continue;
        if (s.json.grana?.some(g=>g[0]===body.center[0] && inGranum(g,x,y,z))) continue;
        if (s.json.starch?.some(g=>inGrain(g,x,y,z,8))) continue;
      } else if (inNucleolus(s,body,x,y,z)) continue;
      if (!pack.reserve([x,y,z],stroma?6:5)) continue;
      const q=rand(),u=rand()*6.283,v=rand()*6.283;
      extra.push(x,y,z,Math.sqrt(q)*Math.sin(u),Math.sqrt(q)*Math.cos(u),Math.sqrt(1-q)*Math.sin(v),Math.sqrt(1-q)*Math.cos(v),type);
    }
  }
}
// Signed distance is positive inside. Retain the surface origin from the
// builder, including on the end caps and on the rounded plant cell corners.
function ellipsoidSurface(center,axes,power=2) {
  const level=p=>Math.pow(p.reduce((a,x,i)=>a+((x-center[i])/axes[i])**power,0),1/power);
  function project(p) {
    const r=level(p);
    const q=r>0?scl(sub(p,center),1/r):[axes[0],0,0];
    return [add(center,q),nrm(q.map((x,i)=>(x/axes[i])**(power-1)/axes[i]))];
  }
  function depth(p) {
    const r=level(p);
    if (!r) return Math.min(...axes);
    // First-order distance near the membrane.
    const q=sub(p,center);
    return (1-r)/Math.hypot(...q.map((x,i)=>(x/(r*axes[i]))**(power-1)/axes[i]));
  }
  return {project,depth};
}
function tubeSurface(axisPoint,r) {
  const depth=p=>r-len(sub(p,axisPoint(p)));
  function project(p) {
    const a=axisPoint(p), n=nrm(sub(p,a));
    return [add(a,scl(n,r)),n];
  }
  return {project,depth};
}
// The polar caps, bilayers, cytosol and off-center picks use the same axis.
function bacterialStem(s) {
  const radii=s.json.context?.cell.radii;
  return radii ? radii[0]-radii[1] : 400;
}
const bacterialRadius=(s,x,y,z)=>Math.hypot(Math.max(0,Math.abs(x)-bacterialStem(s)),y,z);
function bacterialSurface(s,r) {
  const stem=bacterialStem(s);
  return tubeSurface(p=>[clamp(p[0],-stem,stem),0,0],r);
}
const legacyPlantSurface=ellipsoidSurface([0,-8100,0],[14700,8100,8200],8);
const plantSurface=s=>s.ctx?.geo.surface || legacyPlantSurface;
function somaSurface(sign) {
  const soma=scene.json.context?.anatomy?.volumes.find(v=>v.layer==='Soma cytoplasm');
  return soma ? ellipsoidSurface(soma.centers[sign>0?0:1],soma.axes)
              : ellipsoidSurface([-sign*14500,sign*11100,0],[5100,4400,4200]);
}

function bodySurface(b) {
  if (b.drape) return drapedSurface(b);
  if (b.axes) return ellipsoidSurface(b.center,b.axes);
  // Compatibility with 2.1 packs, where bounds included the shell beads.
  const pad=b.name==='Mitochondria' ? (b.half[0]<200?3.8:b.half[0]<500?61:45) :
    b.name==='Chloroplast'?83:b.name==='Vacuole'?295:b.name==='Nucleus'?213:132;
  return ellipsoidSurface(b.center,b.half.map(x=>x-pad));
}

// Sample local protein footprints before rasterizing the two leaflets.
// Every model uses a +Z membrane frame. Turn that axis into the local
// normal, with a seeded azimuth, and cut lipids around actual coarse beads.
function localPacking(s,c,rad,extra,nearby) {
  const pools={}, lipids=[], palette=[], patches=[], layers=new Map();
  for (const t of s.types) if (t.localRole) {
    const pool=pools[t.localRole]??={total:0,types:[]};
    pool.total+=t.weight;
    pool.types.push([pool.total,t.id]);
  }
  function choose(role,u) {
    const pool=pools[role];
    if (!pool) return -1;
    const value=Math.min(.999999999,u)*pool.total;
    return pool.types.find(([end])=>value<end)[1];
  }
  const key=(x,y,z)=>(x*16384+y)*16384+z;
  // Proteins in facing membranes of a tight stack interlock, so each such membrane keeps its own
  // list. Everything else shares one.
  function reserve(p,r,name='') {
    if (!layers.has(name)) layers.set(name,{placed:new Map(),largest:0});
    const layer=layers.get(name), {placed,largest}=layer;
    const [x,y,z]=p.map(v=>Math.floor(v/12));
    const reach=Math.ceil((r+largest)/12);
    for (let a=x-reach;a<=x+reach;a++) for (let b=y-reach;b<=y+reach;b++) for (let d=z-reach;d<=z+reach;d++) {
      const bin=placed.get(key(a,b,d));
      if (bin) for (const [q,h] of bin) if (len(sub(p,q))<r+h) return false;
    }
    const k=key(x,y,z);
    layer.largest=Math.max(largest,r);
    if (!placed.has(k)) placed.set(k,[]);
    placed.get(k).push([p,r]);
    return true;
  }
  function patch(role,color,surface,accept=()=>true,sign=1,salt=0) {
    if (!pools[role] || Math.abs(surface.depth(c))>rad+4) return;
    const [origin,n]=surface.project(s.patchOrigin);
    if (!len(n)) return;
    const [u,v]=basis(n), index=palette.findIndex(v=>v.every((x,i)=>x===color[i]));
    const shade=index<0 ? palette.push(color)-1:index;
    const dx=dot(sub(c,origin),u),dy=dot(sub(c,origin),v);
    if (role==='mesh') {
      // Continuous strands staggered across the curved peptidoglycan layer.
      const t=choose(role,0);
      for (let i=Math.floor((dx-rad)/5.8);i<=(dx+rad)/5.8;i++)
        for (let j=Math.floor((dy-rad)/4);j<=(dy+rad)/4;j++) {
          const [p,m]=surface.project(add(origin,add(scl(u,i*5.8),scl(v,j*4+.4*Math.sin(i+j)))));
          if (len(sub(p,c))>rad) continue;
          const a=nrm(cross(v,m));
          extra.push(...p,...qFromBasis(a,cross(m,a),m),t);
        }
      return;
    }
    function sample(step,fn) {
      const span=rad*1.13;
      const rows=Math.ceil(span/step),x0=Math.round(dx/step),y0=Math.round(dy/step);
      for (let i=x0-rows;i<=x0+rows;i++) for (let j=y0-rows;j<=y0+rows;j++) {
        const rand=rng32(Math.imul(i,73856093)^Math.imul(j,19349663)^Math.imul(31,role.charCodeAt(0))^salt);
        const jitter=step>2 ? .97 : .56;
        const a=step*(i+(rand()-.5)*jitter),b=step*(j+(rand()-.5)*jitter);
        if ((a-dx)**2+(b-dy)**2>span*span) continue;
        const [p,m]=surface.project(add(origin,add(scl(u,a),scl(v,b))));
        if (len(sub(c,p))>rad || !accept(p)) continue;
        fn(p,m,rand);
      }
    }
    const bridge=role==='chlBridge', grana=role==='thylakoid' || role==='thylakoidEnd';
    const step=bridge?33:grana?8:role==='outer'?5.7:role==='surface' && s.json.environment==='plant'?7.8:6.4;
    // Small antenna trimers would otherwise take the available space
    // before a much wider photosystem could fit between them.
    const candidates=[];
    // Reproject a packed tangent plane. The plant surface is a mixed-species
    // comparison. Keep its four authored examples in each local patch by
    // substituting at existing sites, never by adding another layer.
    const packed=s.json._tplBufs?.[role], size=s.json.templates?.[role]?.tile_nm;
    if (packed && size) {
      const tile=new Float32Array(packed),span=rad*1.13;
      const first=(x,d)=>x+Math.ceil((d-span-x)/size)*size;
      for (let i=0;i<tile.length;i+=8)
        for (let a=first(tile[i],dx);a<=dx+span;a+=size)
        for (let b=first(tile[i+1],dy);b<=dy+span;b+=size) {
          if ((a-dx)**2+(b-dy)**2>span**2) continue;
          const [p,m]=surface.project(add(origin,add(scl(u,a),scl(v,b))));
          if (len(sub(c,p))>rad || !accept(p)) continue;
          const gallery=s.json.environment==='plant' && role==='surface';
          const t=gallery ? choose(role,rng32(Math.imul(i+131,73856093))()) : tile[i+7];
          candidates.push({p,m,t,r:Math.max(1.4,s.info[t].foot),angle:2*Math.atan2(tile[i+5],tile[i+6])});
        }
    } else sample(step,(p,m,rand)=>{
      // Protein-poor regions share the same world coordinates as the
      // envelope sampler in pack_compartments.py, including the end caps.
      if (role==='outer' && Math.sin(p[0]/26+p[2]/37)+Math.cos(p[1]/32-p[2]/22)+Math.sin((p[0]-p[1])/19)<-1.52) return;
      const t=choose(role,rand()), r=bridge?10.5:Math.max(1.4,s.info[t].foot);
      candidates.push({p,m,t,r,angle:rand()*Math.PI*2});
    });
    if (grana) candidates.sort((a,b)=>b.r-a.r);
    function seat(p,m,angle,t) {
      const normal=scl(m,sign), [a,b]=basis(normal);
      const x=add(scl(a,Math.cos(angle)),scl(b,Math.sin(angle)));
      extra.push(...p,...qFromBasis(x,cross(normal,x),normal),t);
    }
    const guest=s.guest;
    if (guest?.role===role && !guest.placed && candidates.length) {
      // The molecule a pathway step is about can be too rare for this patch. Seat one copy first.
      const r=Math.max(1.4,s.info[guest.t].foot);
      const free=candidates.filter(({p})=>!nearby.some(([x,y,z,h])=>len(sub(p,[x,y,z]))<h+r))
        .sort((a,b)=>len(sub(a.p,c))-len(sub(b.p,c)));
      for (const {p,m,angle} of free) {
        if (!reserve(p,r,grana?String(salt):'')) continue;
        seat(p,m,angle,guest.t);
        guest.placed=true;
        break;
      }
    }
    for (const {p,m,t,r,angle} of candidates) {
      if (nearby.some(([x,y,z,h])=>len(sub(p,[x,y,z]))<h+r) || !reserve(p,r,grana?String(salt):'')) continue;
      seat(p,m,angle,t);
      if (bridge) nearby.push([...sub(p,scl(m,s.json.envelopeGap)),r]);
    }
    if (bridge) return; // carve this one rigid model into both leaflets of both membranes
    patches.push(carve=>sample(.86,(p,m)=>{
      if (carve(...p,.32)) return;
      for (const side of [-1,1]) {
        const h=add(p,scl(m,2*side));
        if (!carve(...h,.32) && !carve(...add(p,scl(m,side)),.22))
          lipids.push(...h,...scl(m,side),shade);
      }
    }));
  }
  const anchors=[];
  function anchor(index) {
    const row=s.inst.subarray(index*8,index*8+8);
    reserve(Array.from(row.subarray(0,3)),s.info[row[7]].foot);
    anchors.push(...row);
  }
  function finish() {
    if (!patches.length) return null;
    const flags=s.types.map(t=>t.kind==='membrane_protein' || t.structure?.id==='6WLB');
    const proteins=extra.concat(anchors);
    const carve=sphereHash(membraneSpheres(proteins,proteins.length/8,flags,s.info,s.shapes));
    for (const fill of patches) fill(carve);
    if (lipids.length) {
      const data=new Float32Array(lipids);
      s.shaft={...uploadLipids(data,palette,.9),data};
    }
    return carve;
  }
  return {choose,patch,finish,reserve,anchor};
}

function cisternae(body,c,rad,pack) {
  const er=body.name==='ER', [cx,cy,cz]=body.center;
  const [nx,ny]=body.normal||[0,1];
  const local=([x,y,z])=>[ny*(x-cx)-nx*(y-cy), nx*(x-cx)+ny*(y-cy), z-cz];
  const rotate=([u,v,w])=>[ny*u+nx*v,-nx*u+ny*v,w];
  const mid=(x,z,i)=>er
    ? -190+i*123+58*Math.sin(x/174+i*.39)+24*Math.cos(z/94+x/238)
    : -250+i*80+98*(x/(436-17*Math.abs(i-3)))**2+19*Math.cos(z/81+i*.3);
  const count=er?4:6, h=er?21:11;
  const width=i=>er?550:436-17*Math.abs(i-3);
  const depth=er?242:190;
  for (let i=0;i<count;i++) for (const side of [-1,1]) {
    const level=p=>{const [u,v,w]=local(p);return mid(u,w,i)+side*h-v;};
    function project(p) {
      const [u,,w]=local(p);
      const n=[mid(u-.5,w,i)-mid(u+.5,w,i),1,mid(u,w-.5,i)-mid(u,w+.5,i)];
      return [add(body.center,rotate([u,mid(u,w,i)+side*h,w])),nrm(rotate(n))];
    }
    pack.patch(er?'er':'golgi',er?[.39,.73,.67]:[.89,.67,.33],{project,depth:level},
      p=>Math.abs(local(p)[0])<=width(i) && Math.abs(p[2]-cz)<=depth,-side);
  }
  return (x,y,z)=>{
    const [u,v,w]=local([x,y,z]);
    if (Math.abs(w)>depth+5) return '';
    for (let i=0;i<count;i++) {
      if (Math.abs(u)>width(i)+5) continue;
      const offset=Math.abs(v-mid(u,w,i));
      if (offset<h-5) return er?'erFluid':'golgiFluid';
      if (offset<h+5) return 'blocked';
    }
    return '';
  };
}

function clearLocalLipids(s) {
  if (!s.shaft) return;
  gl.deleteBuffer(s.shaft.vbo);
  gl.deleteVertexArray(s.shaft.vao);
  s.shaft=null;
}

function plantWallPatch(s,c,rad,extra) {
  const t=s.types.findIndex(t=>t.localRole==='wallFiber');
  if (t<0 || Math.abs(plantSurface(s).depth(c))>rad+26) return;
  const [o,n]=plantSurface(s).project(s.patchOrigin), [u,v]=basis(n);
  for (const [height,angle] of [[12,.80],[23,-.74],[34,.86]]) {
    const dir=add(scl(u,Math.cos(angle)),scl(v,Math.sin(angle))),side=cross(n,dir);
    const delta=sub(c,o),x=dot(delta,dir),y=dot(delta,side);
    for (let j=Math.floor((y-rad)/19);j<=(y+rad)/19;j++) {
      const offset=j*19+5*Math.sin(71*j+height);
      for (let i=Math.floor((x-rad)/8.48);i<=(x+rad)/8.48;i++) {
        const a=.27*i+j;
        const [q,m]=plantSurface(s).project(add(o,add(scl(dir,i*8.48),scl(side,offset+3*Math.sin(a)))));
        if (len(sub(q,c))>rad || (q[1]>-200 && Math.abs(q[0])<580 && q[2]>-210 && q[2]<100)) continue;
        const b=nrm(cross(m,add(dir,scl(side,.095*Math.cos(a)))));
        extra.push(...add(q,scl(m,height)),...qFromBasis(cross(b,m),b,m),t);
      }
    }
  }
}
function localLimit() { return S.quality==='cinema' ? 460 : 320; }
function updateLocalRegion(s) {
  const key = s.json.environment;
  if (!s.json.lods?.length || ptrs.size || DYN.on) return;
  const limit=localLimit();
  // Build the destination once on the approach. Sampling every frame
  // along a long flight makes the wall jump between unrelated patches.
  const flight=cam.anim || ANIM.flight;
  const arriving=flight && flight.t>.5 && localScale()<limit && localScale(flight.to.dist)<limit;
  if (flight && !arriving) {
    if (localScale()>limit && (s.crowd || s.overviewPlane!=null)) {
      clearLocalLipids(s);
      s.crowd=s.patchOrigin=s.overviewPlane=null;
      setInstances(s,[]);
    }
    return;
  }
  const c=arriving?flight.to.target:cam.target, dist=arriving?flight.to.dist:cam.dist;
  if ((key==='ecoli' || key==='neuron') && !s.polymerMask) {
    const id=s.types.findIndex(t=>t.name===(key==='ecoli'?'Chromosome':'Actin network')), points=[];
    if (id>=0) {
      const {off,count}=s.info[id], [x,y,z]=instPos(s.typeStart[id]);
      for (let i=off*5;i<(off+count)*5;i+=5)
        points.push(x+s.shapes[i],y+s.shapes[i+1],z+s.shapes[i+2],key==='ecoli'?2:s.shapes[i+3]);
    }
    s.polymerMask=sphereHash(points);
  }
  const [cx,cy] = c;
  const close = localScale(dist)<limit;
  // A shallow periodic slice gives the nucleoid overview a dense cut
  // surface without instancing an entire bacterial volume at once.
  const overview=key==='ecoli' && !close && cam.dist<2450 && S.clip && S.clipAxis==='z';
  if (overview) {
    clearLocalLipids(s);
    if (s.overviewPlane===S.clipPos) return;
    s.overviewPlane=S.clipPos;
    s.crowd=null; s.patchOrigin=null;
    const meta=s.json.templates.cytosol, tile=new Float32Array(s.json._tplBufs.cytosol);
    const side=meta.tile_nm,extra=[];
    for (let i=0;i<tile.length;i+=8) {
      const z=tile[i+2]+Math.floor((S.clipPos-tile[i+2])/side)*side;
      if (z<S.clipPos-11) continue;
      for (let x=tile[i]-5*side;x<750;x+=side) for (let y=tile[i+1]-3*side;y<345;y+=side) {
        if (bacterialRadius(s,x,y,z)>340) continue;
        if (s.polymerMask(x,y,z,2)) continue;
        extra.push(x,y,z,tile[i+3],tile[i+4],tile[i+5],tile[i+6],tile[i+7]);
      }
    }
    setInstances(s,extra);
    return;
  }
  if (s.overviewPlane!=null) {
    s.overviewPlane=null;
    if (!close) setInstances(s,[]);
  }
  if (!close) {
    clearLocalLipids(s);
    if (s.crowd) { s.crowd=null; s.branch=null; s.patchOrigin=null; if (s.n>s.base?.n) setInstances(s,[]); }
    return;
  }
  const cinema=S.quality==='cinema' && !isMobile;
  const halfY=dist*Math.tan(cam.fov/2);
  const span=halfY*Math.hypot(RT.w/RT.h*(1+Math.abs(viewShift())),1)+14;
  const section=key==='ecoli' && S.clip && !S.slab && S.clipAxis==='z' &&
    Math.abs(c[2]-S.clipPos)<28 && Math.hypot(cy,c[2])<210 && Math.abs(cx)<480;
  const pore=key==='ecoli' && !S.clip && bacterialRadius(s,...c)>340;
  const rad=clamp(span*1.18,pore?104:62,section?(cinema?315:225):cinema?205:isMobile?108:S.quality==='low'?104:136);
  const tolerance=s.sapSpacing ? s.sapSpacing*3 : Math.min(rad*.19,24);
  const plane=section ? S.clipPos : null;
  const depth=cinema?106:S.quality==='low'?38:62;
  if (s.crowd && s.patchPlane===plane && s.patchDepth===depth && len(sub(s.crowd,c))<tolerance && (!s.sapSpacing || Math.abs(s.sapSpacing-clamp(cam.dist*.027,.55,1.95))<.15) && Math.abs(s.crowdRadius-rad)<8) return;
  s.patchPlane=plane;
  s.patchDepth=depth;
  s.crowdRadius=rad;
  const meta=s.json.templates?.cytosol, buf=s.json._tplBufs?.cytosol;
  if (!buf || buf.byteLength!==meta.count*32) return;
  s.crowd=c.slice();
  if (!s.patchOrigin || len(sub(s.patchOrigin,c))>64) s.patchOrigin=c.slice();
  const extra=[], size=meta.tile_nm, tile=new Float32Array(buf);
  const bodies=(s.json.bodies||[]).filter(b=>bodyContains(b,cx,cy,c[2],2*rad));
  clearLocalLipids(s);
  const nearby=[];
  for (const [t,ty] of s.types.entries()) {
    const r=({'2O97':2.3,'3KG2':7,'7EU7':7,'7MIY':6,'3SOA':8,'6QZP':13,'4YBB':13,'2OMF':4,'6WLB':8,'1TUB':3.2,'1RCX':6,'1KX5':5})[ty.structure?.id];
    if (!r) continue;
    // The baked instances come first within each type.
    for (let j=s.typeStart[t];j<s.typeStart[t]+ty.placed;j++) {
      const x=s.inst[8*j], y=s.inst[8*j+1], z=s.inst[8*j+2];
      if ((cx-x)**2+(cy-y)**2+(c[2]-z)**2<(rad+26)**2) nearby.push([x,y,z,r]);
    }
  }
  if (s.guest) s.guest.placed=false;
  const pack=localPacking(s,c,rad,extra,nearby);
  const stack=bodies.find(b=>b.box);
  const sheet=stack && cisternae(stack,c,rad,pack);
  const shaft=key==='neuron' ? neuriteAt(s,c,rad) : null;
  const soma=key==='neuron' ? somaSurface(cx<0?1:-1) : null;
  const inRegion=s.ctx && c.every((x,i)=>x+rad>=s.ctx.boxLo[i] && x-rad<=s.ctx.boxHi[i]);
  const branch=s.branch && len(sub(c,s.branch.center))<s.branch.extent && Math.abs(s.branch.depth(c))<rad+5 ? s.branch : null;
  const terminal=soma && Math.abs(cx)<450 && Math.abs(cy)<540 && Math.abs(c[2])<370;
  const vesicles=terminal ? (s.json.vesicles||[]).filter(([x,y,z,r])=>Math.hypot(cx-x,cy-y,c[2]-z)<rad+r+6):[];
  if (key==='ecoli') {
    for (const t of s.types) if (t.localRole && t.placed) {
      for (let j=s.typeStart[t.id];j<s.typeStart[t.id]+t.placed;j++)
        if (len(sub(instPos(j),c))<rad+40) {
          pack.anchor(j);
          // The efflux pump also pierces the outer membrane.
          if (t.localRole==='efflux') { const p=instPos(j), m=nrm([0,p[1],p[2]]); nearby.push([...add(p,scl(m,30)),6]); }
        }
    }
    pack.patch('mesh',[.94,.75,.5],bacterialSurface(s,362));
    pack.patch('outer',[.24,.67,.66],bacterialSurface(s,380));
    pack.patch('inner',[.41,.76,.79],bacterialSurface(s,350));
  } else if (soma) {
    const surface=branch||shaft||soma;
    if (terminal && (!s.ctx || inRegion) && Math.hypot(cx,c[2])<175+rad) {
      // The two active faces use the same undulations as nerve(). Keep
      // the receptor assembly, vesicles, matrix and cleft out of the tile.
      for (const sign of [-1,1]) {
        const height=(x,z)=>3.8*Math.sin(x/70+z/60)+2*Math.cos(z/38)-.00013*x*x+sign*(15+.000025*(x*x+z*z));
        pack.patch('surface',sign>0?[.28,.78,.67]:[.68,.52,.82],{
          depth:p=>height(p[0],p[2])-p[1],
          project:([x,,z])=>[[x,height(x,z),z],nrm([height(x-.5,z)-height(x+.5,z),1,height(x,z-.5)-height(x,z+.5)])]
        },p=>Math.hypot(p[0],p[2])<177,-sign);
      }
    }
    pack.patch('surface',cy>0?[.28,.78,.67]:[.68,.52,.82],surface);
  } else {
    const synthase=s.types.find(t=>t.structure?.id==='6WLB');
    if (synthase) for (let j=s.typeStart[synthase.id];j<s.typeStart[synthase.id]+synthase.placed;j++)
      if (len(sub(instPos(j),c))<rad+16) pack.anchor(j);
    const door=s.json.doorways, mouth=door && door.radius+door.flare;
    const open=p=>!door || Math.abs(p[0]-door.pores[0][0])>400 || door.pores.every(([a,b])=>Math.hypot(p[0]-a,p[2]-b)>mouth+6);
    pack.patch('surface',[.31,.75,.66],plantSurface(s),open);
    // The neighbor's membrane faces this cell across the shared wall.
    if (door && Math.abs(cx)<1750 && c[2]>-1650) pack.patch('surface',[.37,.71,.81],{
      depth:p=>p[1]-door.top, project:p=>[[p[0],door.top,p[2]],[0,-1,0]]},open);
    plantWallPatch(s,c,rad,extra);
  }
  const interiors=[];
  for (const b of bodies) {
    if (b.box) continue;
    const surface=bodySurface(b);
    const mito=b.name==='Mitochondria',vac=b.name==='Vacuole',chl=b.name==='Chloroplast';
    const role=mito?'mito':vac?'tonoplast':chl?'chlOuter':'er';
    const color=mito?[.88,.51,.41]:vac?[.33,.65,.8]:chl?[.31,.72,.56]:[.63,.49,.79];
    if (chl) pack.patch('chlBridge',color,surface);
    pack.patch(role,color,surface,undefined,vac?-1:1);
    if (!vac) {
      const gap=mito?14:chl?(s.json.envelopeGap||22):35;
      pack.patch(mito?'innerMito':chl?'chlInner':'er',color,{
        depth:p=>surface.depth(p)-gap,
        project:p=>{const [x,n]=surface.project(p);return [sub(x,scl(n,gap)),n];}
      },undefined,mito||chl?1:-1);
    }

    const disks=[], folds=[];
    if (chl) {
      const [half,repeat]=s.json.granaSpacing||[15,60];
      const grana=(s.json.grana||[]).filter(g=>g[0]===b.center[0]);
      for (const g of grana) {
        const [host,X,Y,Z,width,tilt,axis]=g;
        if (len(sub([X,Y,Z],c))>rad+width+65) continue;
        const F=p=>stackFrame(axis,p), [x,y,z]=F([X,Y,Z]);   // the frame is its own inverse
        const inDisk=p=>{const q=F(p);return ((q[0]-x)/width)**2+((q[2]-z)/183)**2<1;};
        const level=q=>y+tilt*(q[0]-x), height=p=>{const q=F(p);return Math.abs(q[1]-level(q));};
        disks.push({inDisk,height});
        for (const side of [-1,1]) {
          const n=F(nrm([-side*tilt,side,0]));
          const end=!grana.some(h=>{const q=F(h.slice(1,4));return Math.abs(q[0]-x)<60 && Math.abs(q[2]-z)<60 && Math.abs(q[1]-y-side*repeat)<repeat*.4;});
          pack.patch(end?'thylakoidEnd':'thylakoid',[.55,.75,.31],{
            depth:p=>{const q=F(p);return level(q)+side*half-q[1];},
            project:p=>{const q=F(p);return [F([q[0],level(q)+side*half,q[2]]),n];}
          },inDisk,-1,Math.imul(Math.round(y*10)+side,16127)); // OPM +Z faces the lumen
        }
      }
    }
    if (mito && b.axes[0]>180) {
      // Resolve inner membrane folds inside the envelope. Leave open
      // passages around the ends so neighboring matrix regions connect.
      const [x,y,z]=b.center,[rx,ry,rz]=b.axes;
      for (let i=-4;i<=4;i++) {
        const mid=p=>x+i*rx*.174+13*Math.sin((p[1]-y)/63+i)+6*Math.sin((p[2]-z)/50);
        const inside=p=>Math.abs(p[2]-z)<rz*.58 && p[1]>y-ry*(.58+.08*Math.cos(i)) &&
          p[1]<y+ry*(.86-.014*i*i) && surface.depth(p)>23;
        if (Math.abs(mid(c)-cx)>rad+36) continue;
        folds.push({mid,inside});
        for (const side of [-1,1]) {
          pack.patch('innerMito',[.96,.63,.41],{
            depth:p=>mid(p)+side*7-p[0],
            project:p=>[[mid(p)+side*7,p[1],p[2]],nrm([1,-13/63*Math.cos((p[1]-y)/63+i),-.12*Math.cos((p[2]-z)/50)])]
          },inside,-side);
        }
      }
    }
    interiors.push({surface,mito,vac,chl,disks,folds});
  }
  // A magnified optical sample of liquid. A literal full-volume solvent
  // would hide every solute. Keep the sample stable in world coordinates.
  const sap=interiors.find(v=>v.vac && v.surface.depth(c)>32);
  s.sapSpacing=null;
  if (sap) {
    const spacing=s.sapSpacing=clamp(cam.dist*.027,.55,1.95);
    const origin=c.map(x=>Math.round(x/spacing));
    const n=Math.min(28,Math.ceil(rad/spacing));
    for (let i=-n;i<=n;i++) for (let j=-n;j<=n;j++) for (let k=-n;k<=n;k++) {
      if (i*i+j*j+k*k>n*n) continue;
      const [a,b,d]=[origin[0]+i,origin[1]+j,origin[2]+k];
      const rand=rng32(Math.imul(a,73856093)^Math.imul(b,19349663)^Math.imul(d,83492791));
      const p=[a,b,d].map(x=>spacing*(x+.84*(rand()-.5)));
      if (sap.surface.depth(p)<5) continue;
      const role=pack.choose('sap',rand());
      if (role<0) continue;
      const q=rand(),u=rand()*6.283,v=rand()*6.283;
      extra.push(...p,Math.sqrt(q)*Math.sin(u),Math.sqrt(q)*Math.cos(u),Math.sqrt(1-q)*Math.sin(v),Math.sqrt(1-q)*Math.cos(v),role);
    }
  }
  const carve=pack.finish();
  organelleDetail(s,c,rad,bodies,extra,pack);
  function medium(p) {
    const [x,y,z]=p;
    if (key==='ecoli') {
      if (section && (z>S.clipPos+9 || z<S.clipPos-depth)) return 'blocked';
      const r=bacterialRadius(s,x,y,z);
      if (r>355 && r<375 && Math.abs(r-362)>3) return 'periplasm';
      if (s.polymerMask(x,y,z,1.5)) return 'blocked';
      // Preserve the path of the RNA and exposed chains without cutting
      // a fixed box out of either the survey slice or the local tile.
      if (x>-418 && x< -214 && z>-17 && z<26 &&
          (Math.abs(y-105)<18 || (y>51 && y<100 &&
            Math.min(Math.abs(x+378),Math.abs(x+315),Math.abs(x+252))<10))) return 'blocked';
      return r<344?'':'blocked';
    }
    const layer=sheet?.(x,y,z);
    if (layer) return layer;
    for (const {surface,mito,vac,chl,disks,folds} of interiors) {
      const d=surface.depth(p);
      if (d< -5) continue;
      if (d<5) return 'blocked';
      if (vac) return sap?'blocked':'sap';
      if (chl) {
        if (d<(s.json.envelopeGap||22)+6) return 'blocked';
        if (s.json.starch?.some(g=>inGrain(g,x,y,z,4))) return 'blocked';
        for (const disk of disks) if (disk.inDisk(p)) {
          const h=disk.height(p);
          const half=(s.json.granaSpacing||[15])[0];
          if (h<half-3) return 'lumen';
          if (h<half+(s.json.granaSpacing?2.6:8)) return 'blocked';
        }
        return 'stroma';
      }
      if (mito) {
        if (d<19 || folds.some(f=>Math.abs(x-f.mid(p))<12 && f.inside(p))) return 'blocked';
        return 'matrix';
      }
      return d>40?'nuclear':d<30?'erFluid':'blocked';
    }
    if (terminal && y>-420 && y<530) {
      const h=Math.abs(y);
      if (h<42 || (y<0 && s.polymerMask(x,y,z,1.5))) return 'blocked';
      if (vesicles.some(([a,b,d,r])=>(x-a)**2+(y-b)**2+(z-d)**2<(r+7)**2)) return 'blocked'; // leave room for the protein coat
      if (terminalDepth(x,y,z)>6) return '';
    }
    if (soma) {
      if (branch?.depth(p)>5 || shaft?.depth(p)>5 || soma.depth(p)>5) return '';
      return 'blocked';
    }
    const door=s.json.doorways;
    if (door && Math.abs(x+428)<240 && z>-170 && z<30) {
      // Keep the fluid out of the ER strand and the tubules that feed it.
      const h=Math.abs(y-door.top/2)-door.top/2;
      if (h>0 && door.pores.some(([a,b])=>Math.hypot(x-a,z-b)<door.tube+4+h*h*.006)) return 'blocked';
      if (Math.abs(h-68)<23 && Math.min(Math.hypot(h-68,z+12),Math.hypot(h-68,z+92))<22) return 'blocked';
    }
    if (door && y>door.top+5 && Math.abs(x)<1750 && z>-1650) return '';
    // Preserve the view up into the synthase lobes from the cytoplasmic side.
    if (Math.abs(cx+10)<24 && Math.abs(cy)<16 && Math.abs(c[2])<25 &&
        y<0 && Math.hypot(x+10,z)<32-.12*y) return 'blocked';
    return plantSurface(s).depth(p)>5?'':'blocked';
  }
  // Seat the molecule of a pathway step before the crowd around it.
  const guest=s.guest;
  if (guest && !guest.placed) for (let i=0;i<600 && !guest.placed;i++) {
    const h=1-2*(i%60+.5)/60, a=i*2.39996, d=Math.min(rad*.5,4+Math.floor(i/60)*5), w=Math.sqrt(1-h*h)*d;
    const p=[cx+w*Math.cos(a),cy+w*Math.sin(a),c[2]+h*d], size=s.types[guest.t].r_eff||s.info[guest.t].proxyR;
    if (medium(p)!==guest.role || carve?.(...p,Math.min(size,3)) || !pack.reserve(p,size)) continue;
    extra.push(...p,0,0,0,1,guest.t);
    nearby.push([...p,size]);
    guest.placed=true;
  }
  // Stream the measured volumes separately. Reuse the cytosol sampler
  // for illustrative roles only, never for a second copy of a packed pool.
  function volume(tile,size,pool) {
    for (let i=0;i<tile.length;i+=8) {
      const start=(p,o)=>p+Math.ceil((o-rad-p)/size)*size;
      for (let x=start(tile[i],cx);x<=cx+rad;x+=size)
      for (let y=start(tile[i+1],cy);y<=cy+rad;y+=size)
      for (let z=start(tile[i+2],c[2]);z<=c[2]+rad;z+=size) {
        if ((cx-x)**2+(cy-y)**2+(c[2]-z)**2>rad*rad) continue;
        const p=[x,y,z],role=medium(p);
        if (role==='blocked' || (pool ? role!==pool : role && s.json._tplBufs[role])) continue;
        const t=role && !pool?pack.choose(role,tile[i+6]*.5+.5):tile[i+7];
        if (t<0) continue;
        const r=s.types[t].r_eff||s.info[t].proxyR;
        if (nearby.some(([a,b,d,h])=>(a-x)**2+(b-y)**2+(d-z)**2<(h+r)**2)) continue;
        if (carve?.(x,y,z,Math.min(r,3)) || (role && !pack.reserve(p,r))) continue;
        extra.push(x,y,z,tile[i+3],tile[i+4],tile[i+5],tile[i+6],t);
      }
    }
  }
  volume(tile,size,null);
  if (bodies.length) for (const role of ['matrix','erFluid','golgiFluid','nuclear']) {
    const buf=s.json._tplBufs[role];
    if (buf && bodies.some(b=>role==='matrix'?b.name==='Mitochondria':
      role==='nuclear'?/nucleus/i.test(b.name):role==='golgiFluid'?b.name==='Golgi':b.name==='ER'||/nucleus/i.test(b.name)))
      volume(new Float32Array(buf),s.json.templates[role].tile_nm,role);
  }
  if (extra.length || (s.base && s.n>s.base.n)) setInstances(s,extra);
}

// A static shell can span an entire cell. Its instance origin may be
// microns from the picked point. Intersect the actual visible bead instead.
function lipidHit(px,py) {
  const points=scene.shaft?.data;
  if (!points) return null;
  const ray=nrm(screenRay(px,py).slice(0,3)),n=clipNormal(),[lo,hi]=clipRange();
  let best=Infinity,point=null;
  for (let i=0;i<points.length;i+=7) {
    const x=points[i]-F.eye[0],y=points[i+1]-F.eye[1],z=points[i+2]-F.eye[2];
    const d=x*ray[0]+y*ray[1]+z*ray[2];
    if (d<=0 || d>=best || x*x+y*y+z*z-d*d>2.3**2) continue;
    const p=Array.from(points.subarray(i,i+3));
    if (dot(p,n)>hi || dot(p,n)<lo) continue;
    point=p; best=d;
  }
  return point;
}
function resolvedPoint(name,p,center,r,k) {
  const key=scene.json.environment;
  let surface;
  if (key==='ecoli') {
    const radius={'Outer membrane':380,'Inner membrane':350,'Surface sugars':380,'Cell wall':362}[name];
    if (radius) surface=bacterialSurface(scene,radius);
  } else if (key==='plant' && ['Plasma membrane','Cell wall'].includes(name)) {
    surface=plantSurface(scene);
  } else if (name==='Sending neuron' || name==='Receiving neuron') {
    if (r===157) surface=somaSurface(name==='Sending neuron'?1:-1);
    else {
      // The distal branches are tapered centerline beads on the soma layer.
      const a=scene.shapes;
      const j=Math.abs(a[k+8]-r)<5?k+5:k-5;
      const axis=nrm(sub(a.subarray(k,k+3),a.subarray(j,j+3)));
      surface=scene.branch=tubeSurface(q=>add(center,scl(axis,dot(sub(q,center),axis))),r);
      surface.center=center; surface.extent=r+200;
    }
  } else if (name==='Axon' || name==='Dendrite') surface=neuriteAt(scene,p,180);
  else {
    const body=scene.json.bodies?.find(b=>b.name===name && !b.box && bodyContains(b,...center,6));
    if (body) surface=bodySurface(body);
  }
  if (!surface) return p;
  const q=surface.project(p)[0];
  const n=clipNormal(),[lo,hi]=clipRange();
  return add(q,scl(n,clamp(dot(n,q),lo,hi)-dot(n,q)));
}
function anatomyHit(id,px,py) {
  const i=id-1, inf=scene.info[scene.typeOf[i]];
  if (!inf.fixedLayer) return instPos(i);
  const ray=nrm(screenRay(px,py).slice(0,3));
  const [x,y,z]=sub(instPos(i),F.eye), p=scene.shapes;
  const normal=clipNormal(), [lo,hi]=scene.types[scene.typeOf[i]].attachment ? [-1e9,1e9] : clipRange(), dn=dot(ray,normal), offset=dot(F.eye,normal);
  const start=Math.abs(dn)<1e-8 ? -Infinity : (lo-offset)/dn;
  const end=Math.abs(dn)<1e-8 ? Infinity : (hi-offset)/dn;
  let hit=Infinity,index=-1;
  for (let k=inf.off*5;k<(inf.off+inf.count)*5;k+=5) {
    const a=x+p[k],b=y+p[k+1],d=z+p[k+2],r=p[k+3];
    const along=a*ray[0]+b*ray[1]+d*ray[2], h=along*along-a*a-b*b-d*d+r*r;
    if (h<0) continue;
    const half=Math.sqrt(h);
    const near=Math.max(along-half,Math.min(start,end));
    if (near>0 && near<hit && near<=Math.min(along+half,Math.max(start,end))) {
      hit=near; index=k;
    }
  }
  if (index<0) {
    // A volume sample on the cut face can lie between authored beads.
    return scene.ctx && S.clip ? rayCellHit(px,py) : null;
  }
  const center=add(instPos(i),p.subarray(index,index+3));
  scene.branch=null;
  return resolvedPoint(scene.types[scene.typeOf[i]].name,add(F.eye,scl(ray,hit)),center,p[index+3],index);
}
function rayCellHit(px, py) {
  const g = !scene.authored && scene.ctx && scene.ctx.geo;
  const r = screenRay(px, py), d = nrm([r[0], r[1], r[2]]), o = F.eye;
  let best = Infinity;
  if (S.clip) {
    const n = clipNormal(), [clo, chi] = clipRange(), dn = dot(n, d);
    if (Math.abs(dn) > 1e-6) {
      for (const lim of [clo, chi]) { if (!isFinite(lim)) continue; const t = (lim - dot(n, o)) / dn; if (t > 0) { const p = add(o, scl(d, t)); if (!g || g.SH.cellDepth(p) > 0) best = Math.min(best, t); } }
    }
  }
  if (scene.authored && S.clip && Math.abs(dot(clipNormal(),d))>1e-6) {
    const n=clipNormal(), t=(S.clipPos-dot(n,o))/dot(n,d);
    if (t>0) return add(o,scl(d,t));
  }
  if (g) { // first hit with the cell surface that is not cut away: march on the radial depth, then refine
    const kept = (p) => { if (!S.clip) return true; const sd = dot(clipNormal(), p), [clo, chi] = clipRange(); return sd >= clo && sd <= chi; };
    const inside = (t) => { const p = add(o, scl(d, t)); return g.SH.cellDepth(p) > 0 && kept(p); };
    let t = 0;
    const tMax = len(sub(o, g.cc)) + Math.max(...g.R) * 2;
    for (let i = 0; i < 400 && t < Math.min(best, tMax); i++) {
      if (i === 0 && inside(0)) { best = Math.min(best, cam.dist); break; } // inside the cell already: aim at the view distance
      if (inside(t)) { let a = t - 1, b = t; if (t > 0) { a = Math.max(0, t - 40); for (let k = 0; k < 16; k++) { const m = (a + b) / 2; if (inside(m)) b = m; else a = m; } } best = Math.min(best, b); break; }
      const dd = Math.abs(g.SH.cellDepth(add(o, scl(d, t))));
      t += Math.max(15, dd * 0.6);
    }
  }
  return isFinite(best) ? add(o, scl(d, best)) : null;
}
canvas.addEventListener('dblclick', (e) => {
  if (!scene) return;
  const rc = canvas.getBoundingClientRect();
  pickReq = { x: e.clientX - rc.left, y: e.clientY - rc.top, fly: true };
});

function flyToPoint(p,attachment=null) { // from cell scale, one jump lands at molecular scale; closer in, zoom by steps
  if (scene) scene.loopView=false;
  if (scene?.json.illustration && !CT.on) {
    if (scene.reference) { scene.reference=false; applyCompartments(); }
    if (S.labelMode==='infection' && len(sub(p,scene.center))>300) {
      lastLabelMode='auto'; setLabels(true);
    }
  }
  if (scene?.authored) {
    markView(null);
    $('landmarkNote').hidden=true;
    if (CT.on) ctEnd();
    clearFocusBox();
    S.cut=null;
    if (S.clip && !attachment) {
      S.clipPos=dot(clipNormal(),p)+3;
      S.slab=false;
      updateClipUI();
    }
  }
  const d = scene?.authored ? clamp(cam.dist*(F.aspect < .75 ? .56 : .39),12,106)
    : scene && scene.ctx && cam.dist > S_NEAR ? (scene.json.illustration ? 510 : S_NEAR * 0.7) : clamp(cam.dist * 0.3, 120, 6000);
  flyTo({ target: p, dist: d }, 1.1);
}

// ------------------------------------------------------------------------------------------------
// Compartments: show, hide or solo each part of the cell (molecules and their cell-scale painting), or fly to it.
// ------------------------------------------------------------------------------------------------
const COMP = { rows: [], hidden: new Set(), tex: null, ctxMask: 0 };
// cell-scale painting index for each molecular compartment
const CTX_OF = (cp) => cp === 'granule' ? 5 : cp === 'golgi' ? 6 : cp.startsWith('mito') ? 4 : cp.startsWith('er_') ? 9
  : cp === 'nucleus' || cp === 'chromatin' ? 2 : /plasma_membrane|gpi|pm_inner|glycolipid/.test(cp) ? 1 : cp === 'extracellular' ? 7 : 0;
// Use the model's own geometry or named landmarks. A compartment may have
// a surface and volume without any separately named protein types.
function compartmentViews(s,counts) {
  const views=new Map(), j=s.json, bodies=j.bodies || [];
  const at=(key,name,p,dist,plane=p[2],text='')=>views.set(key,{name,p,dist,plane,text});
  const landmark=(key,name,index)=>views.set(key,{name,index});
  if (s.authored) {
    landmark('cytosol','Cytosol',j.cytosolView??j.views.length-1);
    if (j.environment==='ecoli') {
      at('outer','Outer membrane',[203,380,0],104,3,'Porins and membrane domains in the curved outer membrane. Select the pore close-up for OmpF.');
      at('wall','Cell envelope',[0,365,0],79,1);
      at('inner','Inner membrane',[184,350,0],101,2,'The inner membrane contains transport proteins. Nearby models show illustrative placements.');
      at('nucleoid','Nucleoid overview',[0,0,-104],1680,-53,'E. coli has no membrane-bound nucleus. The DNA-rich region shares the cytoplasm with soluble proteins.');
      at('chromosome','Nucleoid DNA',[0,84,-55],127,-52,'Follow the purple DNA through the protein crowd. The positions of HU dimers (2O97) are illustrative.');
      landmark('plasmid','Plasmid',1);
      landmark('ribosome','Ribosome',7);
      landmark('flagella','Flagellum',8);
    } else {
      const plant=j.environment==='plant';
      const body=(key,title,tag,dist)=>{
        const b=bodies.find(b=>b.name===tag);
        if (b) at(key,title,b.center,dist,b.center[2],title+' · illustrative section');
      };
      body('nucleus','Nucleus overview',plant?'Nucleus':'Sending neuron nucleus',plant?11400:10200);
      if (!plant) {
        body('receiver','Receiving nucleus','Receiving neuron nucleus',10200);
        views.get('nucleus').name='Sending nucleus';
      }
      const n=views.get('nucleus');
      if (n) at('chromatin','Chromatin close-up',add(n.p,[0,1570,0]),145,3,'Nucleosomes use the 1KX5 histone and DNA structure. Local packing is illustrative.');
      const m=bodies.find(b=>b.name==='Mitochondria' && b.axes[0]>180);
      if (m) {
        at('mito_matrix','Mitochondrion',add(m.center,[0,m.axes[1]-19,0]),146,m.center[2]+3,
          'Look for two membranes between the cytosol and the matrix. Protein identities use human reference models.');
        at('cristae','Cristae',add(m.center,[2,0,0]),140,m.center[2]+3,
          'Cristae are folds of the inner membrane. This section illustrates their protein-rich surfaces and surrounding matrix.');
      }
      for (const [key,tag,offset] of [['er_membrane','ER',-19],['golgi','Golgi',7]]) {
        const stacks=bodies.filter(v=>v.name===tag);
        stacks.forEach((b,i)=>at(i?'receiver_'+key:key,i?'Receiving '+tag:tag,
          add(b.center,scl([...(b.normal||[0,1]),0],offset)),137,b.center[2]+2,
          'Section through the '+tag+'. Membrane and lumen models use the human T-cell pack as an illustrative proxy.'));
      }
      if (plant) {
        body('vacuole','Vacuole overview','Vacuole',34000);
        at('sap','Cell sap',[1500,-8100,0],23,1,'Water fills the vacuole. Blue represents a sparse sample of water, mint represents ions and gold represents sugars. The ratio is illustrative.');
        at('tonoplast','Vacuole membrane',bodies.find(b=>b.name==='Vacuole')?.landmark||[1900,-2870,0],106,3,'Look for TIP water channels, TPC1 ion channels and proton pumps in the boundary between cell sap and cytoplasm.');
        at('envelope','Chloroplast envelope',[0,-552,0],110,3,'The coral TOC-TIC complex spans both membranes. This green algal model (7XZI) illustrates the route for incoming proteins. Smaller channels and transporters handle metabolites.');
        const disk=j.grana?.filter(([host,x])=>host===0 && x>280)
          .sort((a,b)=>Math.abs(a[2]+1390)-Math.abs(b[2]+1390))[0];
        if (disk) at('grana','Thylakoids',disk.slice(1,4),125,disk[3]+2,'Gold antenna complexes collect light. Teal photosystem II and coral cytochrome b6f take part in electron transfer. Their positions are illustrative.');
        if (j.doorways) landmark('doorway','Doorways to the next cell',10);
        landmark('chloroplast','Chloroplast',5);
        landmark('stroma','Rubisco',6);
        landmark('wall','Cell wall',0);
        landmark('plasma_membrane','Plasma membrane',j.views[9]?9:1);
      } else {
        at('plasma_membrane','Plasma membrane',[-14500,15500,0],112,2,'Membrane proteins are a representative subset of shared human models.');
        for (const [key,title,i] of [['axon','Axon',20],['dendrite','Dendrite',500]]) {
          const t=s.types.find(t=>t.name==='Axoplasm');
          if (!t) continue;
          const k=(t.sphere_offset+i)*5;
          const p=add(instPos(s.typeStart[t.id]),s.shapes.subarray(k,k+3));
          at(key,title,p,155,p[2]+3,'Soluble proteins use a mixed cerebral cortex proxy. Their positions in this process are illustrative.');
        }
        landmark('terminal','Axon terminal',1);
        landmark('cleft','Synaptic cleft',2);
        landmark('receptor','Postsynaptic membrane',7);
      }
    }
  } else if (s.ctx) {
    const g=s.ctx.geo, red=j.context.shape?.kind==='biconcave';
    const pm=j.context.region.pm_y;
    const standard=(key,name)=>views.set(key,{name});
    if (!red && g.SH.hasNuc) {
      standard('nucleus','Nucleus overview');
      if (counts.has('chromatin')) standard('chromatin','Chromatin close-up');
      if (g.erSheets?.length) standard('er_membrane','ER');
      if (g.golgi?.length) standard('golgi','Golgi');
    }
    if (!red && g.mito?.length) standard('mito_matrix','Mitochondrion');
    if (!red && g.gran?.length) standard('granule','Granule');
    if (counts.has('cytosol')) standard('cytosol','Cytosol');
    if (counts.has('cortex')) standard('cortex',red?'Spectrin cortex':'Cortex');
    if (counts.has('plasma_membrane')) at('plasma_membrane','Plasma membrane',[0,pm,0],118,5);
    if (counts.has('extracellular')) standard('extracellular','Extracellular matrix');
  } else if (s.mem) {
    at('membrane','Membrane',[0,j.cell.radius,0],118,5);
    at('nucleoid','Nucleoid',[0,0,0],430,0);
    at('cytoplasm','Cytoplasm',[-70,50,0],125,5);
    if (counts.has('attachment_organelle')) views.set('attachment_organelle',{name:'Attachment organelle'});
  }
  return views;
}
function buildCompartmentRows() {
  const s = scene, counts = new Map();
  for (let t = 0; t < s.nt; t++) { const cp = s.types[t].compartment || 'other'; counts.set(cp, (counts.get(cp) || 0) + 1); }
  const order = ['extracellular', 'glycolipid', 'gpi_anchored', 'plasma_membrane', 'pm_inner', 'cortex', 'cytosol', 'er_membrane', 'er_lumen', 'golgi',
    'granule', 'mito_outer_membrane', 'mito_ims', 'mito_inner_membrane', 'mito_matrix', 'nucleus', 'chromatin'];
  const keys = [...counts.keys()].sort((a, b) => ((order.indexOf(a) + 1) || 99) - ((order.indexOf(b) + 1) || 99));
  const colOf = (cp) => { const c = (s.json.compartments || []).find((x) => x.id === cp); return c ? c.color : (COMPARTMENT_COLORS[cp] || [0.6, 0.6, 0.6]); };
  const NAMES = { chromatin: 'Chromatin (DNA on nucleosomes)', glycolipid: 'Glycolipids', gpi_anchored: 'GPI-anchored proteins', pm_inner: 'Membrane inner face',
    plasma_membrane: 'Plasma membrane proteins', extracellular: 'Glycocalyx and matrix', nucleus: 'Nucleoplasm', granule: 'Cytotoxic granules', golgi: 'Golgi apparatus',
    filament: 'Filaments', cortex: 'Actin cortex' };
  COMP.rows = keys.map((cp) => ({ key: cp, name: s.json.compartments?.find(x=>x.id===cp)?.name || NAMES[cp] || compName(cp), n: counts.get(cp), col: colOf(cp) }));
  if (s.mem2 || s.mem) COMP.rows.push({ key: '__lipids', name: 'Lipid bilayers', n: 0, col: [0.93, 0.87, 0.74] });
  $('compList').innerHTML = COMP.rows.map((r, i) => `<div class="comprow" data-i="${i}"><label><input type="checkbox" checked data-ci="${i}"><span class="sw" style="background:${css(r.col)}"></span><span class="nm" title="${esc(r.name)}">${esc(r.name)}</span></label><button data-solo="${i}" title="Show only this">Solo</button><button data-go="${i}" title="Fly to it">Go</button></div>`).join('');
  $('compSec').hidden = !COMP.rows.length;
  // one-tap destinations for the compartments this cell has
  s.destinations=compartmentViews(s,counts);
  const row=$('goRow');
  row.replaceChildren();
  // Order the compartment buttons independently of the numbered tour
  // stops. Bookmarks and links still use their original scene indices.
  const anatomy=['extracellular','flagella','wall','outer','inner','plasma_membrane','membrane','cortex','cytosol','cytoplasm',
    'nucleus','chromatin','nucleoid','chromosome','plasmid','ribosome','er_membrane','golgi',
    'mito_matrix','cristae','granule','doorway','chloroplast','envelope','grana','stroma','vacuole','tonoplast','sap','axon','terminal','cleft','receptor','dendrite','receiver','receiver_er_membrane','receiver_golgi'];
  const rank=key=>anatomy.includes(key)?anatomy.indexOf(key):anatomy.length;
  for (const [key,view] of [...s.destinations].sort(([a],[b])=>rank(a)-rank(b))) {
    const b=document.createElement('button');
    b.dataset.goKey=key;
    b.textContent=view.name;
    row.append(b);
  }
  row.hidden=!s.destinations.size;
  COMP.hidden.clear(); applyCompartments();
}
$('compare').onchange = () => {
  applyCompartments();
  if ($('compare').checked) scene.featureButtons[0].click();
};
$('spikes').onchange = applyCompartments;
function applyCompartments(lodOnly=false) {
  const s = scene;
  if (!s) return;
  const hide = COMP.hidden;
  s.hiddenTypes=null;
  if (!lodOnly) $('lipidsOn').checked = S.lipids = !hide.has('__lipids');
  if (!s.authored && !s.json.illustration && !s.json.contact && !s.json.overview && (!hide.size || (hide.size === 1 && hide.has('__lipids')))) { if (COMP.tex) { gl.deleteTexture(COMP.tex); COMP.tex = null; } }
  else {
    const data = new Float32Array(Math.ceil(s.nt / 2048) * 2048 * 4);
    for (let t = 0; t < s.nt; t++) {
      const type = s.types[t];
      if (type.clipOffset) data.set(type.clipOffset,t*4+1);
      if (s.skipped?.[t] || hide.has(type.compartment || 'other') || (type.reference || false) !== (s.reference || false)
          || (s.json.overview && !!type.overview !== !!s.overview)
          || (type.pairedOnly && s.environment!=='synapse')
          || (type.comparison && !$('compare').checked)
          || (type.family==='spike' && !$('spikes').checked) || (type.glycanChild && !S.glycans)) data[t*4] = 1;
    }
    // Children can have their own compartment, but cannot outlive a hidden parent.
    for (const type of s.types) {
      if (type.parentType != null && data[type.parentType*4]) data[type.id*4] = 1;
    }
    if (COMP.tex) gl.deleteTexture(COMP.tex);
    s.hiddenTypes=data;
    COMP.tex = floatTex(data, Math.max(1, s.nt), 2048);
  }
  if (lodOnly) return;
  // a cell-scale compartment disappears when every molecular compartment it stands for is hidden
  const shown = new Set(COMP.rows.filter((r) => r.key !== '__lipids' && !hide.has(r.key)).map((r) => CTX_OF(r.key)));
  const all = new Set(COMP.rows.filter((r) => r.key !== '__lipids').map((r) => CTX_OF(r.key)));
  COMP.ctxMask = 0;
  for (const k of all) if (!shown.has(k)) COMP.ctxMask |= 1 << k;
  if (hide.has('nucleus') && hide.has('chromatin')) COMP.ctxMask |= 1 << 3 | 1 << 10; // envelope and pores go with the nucleus
  if (hide.has('plasma_membrane')) COMP.ctxMask |= 1 << 8; // microvilli
  document.querySelectorAll('#compList .comprow').forEach((el) => { const r = COMP.rows[+el.dataset.i]; el.classList.toggle('off', hide.has(r.key)); el.querySelector('input').checked = !hide.has(r.key); });
  LB.timer = 1; dirty = true;
}
// Keep the tour and direct buttons in the same local coordinate frame.
function roughERCenter(g) {
  // nucDepth and streamed sheets are radial. A normal offset on an
  // elongated nucleus can miss the entire stack by hundreds of nm.
  const sh=g.erSheets[1] || g.erSheets[0];
  return add(g.SH.nucSurf(sh.u0),scl(sh.u0,sh.d));
}
// A compartment row names what a molecule sits in. The authored scenes name their stops after
// the sight itself. Without this a row fell back to the mean position of its molecules, which
// for a closed membrane is the middle of the cell.
const GO_ALIAS = { outer_membrane:'outer', inner_membrane:'inner', periplasm:'wall', flagellum:'flagella',
  thylakoid:'grana', thylakoid_lumen:'grana', chloroplast_envelope:'envelope', vacuole:'sap', cell_wall:'wall',
  mito_outer_membrane:'mito_matrix', mito_inner_membrane:'cristae', mito_ims:'mito_matrix', er_lumen:'er_membrane',
  synaptic_cleft:'cleft', vesicle:'terminal', cortex:'cleft' };
function goCompartment(key) {
  track('compartment', key);
  if (scene) scene.loopView=false;
  const s = scene, cx = s.ctx, g = cx && cx.geo;
  if (CT.on) ctEnd();
  clearFocusBox();
  S.cut = null;
  for (const b of $('landmarks').children) b.setAttribute('aria-pressed','false');
  $('landmarkNote').hidden = true;
  S.focus=null;
  if (!s.destinations?.has(key) && s.destinations?.has(GO_ALIAS[key])) key=GO_ALIAS[key];
  const v=s.destinations?.get(key);
  const button=document.querySelector('[data-go-key="'+CSS.escape(key)+'"]');
  if (v?.index!=null) { s.featureButtons[v.index].click(); markView(button); return; }
  const pairedView={'Target cell':8,'Immune synapse':7,pMHC:0}[key];
  if (s.json.contact && pairedView!=null) { s.featureButtons[pairedView].click(); return; }
  leaveContactMap();
  markView(button);
  if (v?.p) {
    S.clip=true; S.slab=false; S.clipAxis='z'; S.clipPos=v.plane;
    updateClipUI();
    $('landmarkNote').hidden=!v.text;
    $('landmarkNote').textContent=v.text;
    flyTo({target:v.p.slice(),dist:s.authored && v.dist<190?v.dist:v.dist*Math.max(1,1/Math.max(.3,F.aspect*(1-F.shift))),
      yaw:key==='golgi' ? -.21 : 0,pitch:key==='golgi' ? .105 : .035});
    return;
  }
  if (s.json.illustration==='lung' && ['viral_envelope','Binding complex'].includes(key)) {
    COMP.hidden.delete(key);
    scene.featureButtons[0].click();
    return;
  }
  if (s.reference && key!=='Membrane fusion') {
    s.reference=false; applyCompartments();
  }
  let tgt = null, dist = 350;
  if (g && key === 'nucleus') {
    $('landmarkNote').hidden = false;
    $('landmarkNote').textContent = 'Nuclear section with illustrative chromatin domains and nucleoli. Choose Chromatin close-up for molecular detail.';
    tgt = [g.N.center[0], g.N.center[1], g.planeZ ?? g.N.center[2]];
    const [rx,ry,rz] = g.N.radii, [tx,ty]=halfFov();
    dist=1.15*Math.max(Math.hypot(rx/tx,rz),Math.hypot(ry/ty,rz));
  }
  else if (g && key === 'chromatin') { const lo = cx.boxLo, hi = cx.boxHi, rc = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, 0]; const ns = g.SH.nucSurf(nrm(sub(rc, g.N.center))); tgt = add(ns, scl(nrm(sub(g.N.center, ns)), 420)); tgt[2] = 0; dist = 420; }
  else if (g && key === 'granule' && g.gran.length) {
    // Keep the membrane inside the full-detail radius even with the mobile budget.
    const score = q => Math.abs(q.p[2]) + Math.max(0,q.r-165)*10;
    const q = g.gran.reduce((a,b) => score(a)<score(b) ? a : b);
    tgt = q.p.slice(); dist = Math.max(460,4.3*q.r);
  }
  else if (g && key.startsWith('mito') && g.mito.length) {
    const m = g.mito.find(x => x.region) || g.mito.reduce((a,b)=> Math.abs(a.p[2])<Math.abs(b.p[2]) ? a : b);
    // Cut parallel to the long axis near the envelope so both membrane
    // faces and matrix material share the molecular field of view.
    const across=nrm(cross(m.d,[0,0,1]));
    tgt=add(m.p,scl(across,Math.max(0,m.r-24))); dist=195;
  }
  else if (g && key === 'golgi' && g.golgi.length) { tgt = g.golgi[2].c.slice(); dist = 137; }
  else if (g && key.startsWith('er_') && g.erSheets?.length) { tgt = roughERCenter(g); dist = 137; }
  if (!tgt) { // centroid of the compartment's molecules in the region
    const B = s.base || s; let n = 0; const m = [0, 0, 0];
    for (let i = 0; i < B.n; i++) if ((s.types[B.typeOf[i]].compartment || 'other') === key) { m[0] += B.inst[i * 8]; m[1] += B.inst[i * 8 + 1]; m[2] += B.inst[i * 8 + 2]; n++; }
    if (!n) { notice('Nothing of that compartment to fly to.'); return; }
    tgt = scl(m, 1 / n); dist = key === '__lipids' ? 300 : 260;
  }
  S.clip = true; S.slab = false; S.clipAxis = 'z'; S.clipPos = Math.round(tgt[2]); updateClipUI();
  flyTo({ target: tgt, dist, yaw: 0, pitch: 0.12 }, 1.6);
}
$('compList').addEventListener('change', (e) => { const i = e.target.dataset.ci; if (i == null) return; const r = COMP.rows[+i]; if (e.target.checked) COMP.hidden.delete(r.key); else COMP.hidden.add(r.key); applyCompartments(); });
$('compList').addEventListener('click', (e) => {
  const so = e.target.closest('[data-solo]'), go = e.target.closest('[data-go]');
  if (so) { const r = COMP.rows[+so.dataset.solo]; COMP.hidden = new Set(COMP.rows.map((x) => x.key).filter((k) => k !== r.key)); applyCompartments(); }
  else if (go) goCompartment(COMP.rows[+go.dataset.go].key);
});
$('goRow').addEventListener('click', (e) => { const b = e.target.closest('[data-go-key]'); if (b) goCompartment(b.dataset.goKey); });
$('compAll').addEventListener('click', () => {
  COMP.hidden.clear(); applyCompartments(); });

// ------------------------------------------------------------------------------------------------
// Pathways (Reactome, CC BY 4.0): pick a pathway and its proteins light up where they sit in the cell.
// The scene's pathways.json lists, per pathway, the molecule types that take part (built by
// scripts/build_pathways.py); everything else is ghosted and labels name only the members.
// ------------------------------------------------------------------------------------------------
const PW = { data: null, set: null, tex: null, active: null };
async function loadPathways(base) {
  PW.data = null; clearPathway(true);
  $('pwSec').hidden = true;
  if (!base || scene?.authored || scene?.json.illustration || scene?.json.receptor || scene?.mem) return;
  try {
    const r = await fetch(base + 'pathways.json', { cache: 'no-cache' });
    if (!r.ok) return;
    PW.data = await r.json();
  } catch (e) { return; }
  const tops = [...new Set(PW.data.pathways.map((p) => p.top))].sort();
  $('pwTop').innerHTML = '<option value="">All areas</option>' + tops.map((t) => `<option>${esc(t)}</option>`).join('');
  $('pwSec').hidden = false;
  renderPathwayList();
}
function renderPathwayList() {
  if (!PW.data) return;
  const q = $('pwSearch').value.trim().toLowerCase(), top = $('pwTop').value;
  const list = PW.data.pathways.filter((p) => (!top || p.top === top) && (!q || p.name.toLowerCase().includes(q))).sort((a, b) => b.types.length - a.types.length).slice(0, 60);
  $('pwList').innerHTML = list.map((p) => `<button class="pwitem${PW.active && PW.active.id === p.id ? ' on' : ''}" data-pw="${esc(p.id)}"><span>${esc(p.name)}</span><small>${p.types.length} here · ${p.proteins_in_pathway} in Reactome</small></button>`).join('') || '<p class="hint">No pathway matches.</p>';
}
function setupComplexes(s) {
  const meta=s.json.templates?.cytosol, note=$('packingNote');
  note.hidden=!meta?.packedDensity;
  if (!note.hidden) {
    note.textContent=`PaxDb · ${meta.label}. ${meta.selected} proteins cover ${(100*meta.coverage).toFixed(1)}% of eligible abundance. `+
      `A ${meta.tile_nm} nm cube contains ${meta.count.toLocaleString()} particles at an assumed ${meta.density} g/L. `+
      `${(100*meta.structureMassFraction).toFixed(1)}% of mass has structural models. Remaining shapes use mass estimates.`;
  }
  const models=s.types.map((t,i)=>({t,i})).filter(({t})=>t.structure?.oligomer>1 || t.structure?.source==='AlphaFold DB (complex)');
  const groups=[
    ['All complexes',models],
    ['PDB assemblies',models.filter(({t})=>t.structure.source==='PDB')],
    ['AlphaFold predictions',models.filter(({t})=>t.structure.source==='AlphaFold DB (complex)')],
    ['Mixed subunits',models.filter(({t})=>t.components?.length>1)]
  ].filter(([,types])=>types.length);
  const filter=$('complexFilter'), btn=$('complexBtn');
  btn.hidden=!models.length;
  filter.hidden=groups.length<2;
  filter.replaceChildren(...groups.map(([name,list],i)=>new Option(name+' · '+list.length,i)));
  $('complexNote').textContent=models.length ? 'Select a molecule for assembly evidence. A predicted interface does not establish its abundance or native state.' : '';
  const highlight=()=>{
    const [name,types]=groups[filter.selectedIndex];
    setPathway({types:types.map(({i})=>i),multimer:true,name});
  };
  filter.onchange=()=>{if (PW.active?.multimer) highlight();};
  btn.onclick=()=>PW.active?.multimer ? clearPathway() : highlight();
}
function lightTypes(types, owner) { // keep these molecule types in color and ghost the rest
  PW.active = owner; PW.set = new Set(types);
  const data = new Float32Array(Math.ceil(scene.nt / 2048) * 2048 * 4);
  for (const t of types) if (t < scene.nt) data[t * 4] = 1;
  if (PW.tex) gl.deleteTexture(PW.tex);
  PW.tex = floatTex(data, Math.max(scene.nt, 1), 2048);
  S.highlight = -1;
  LB.timer = 1; dirty = true;
}
function setPathway(p) {
  track('pathway', p && p.name ? p.name : '');
  $('complexBtn').textContent = p.multimer ? 'Clear complexes' : 'Highlight complexes';
  if (WALK.route) endWalk();
  lightTypes(p.types, p);
  if (p.multimer) {
    $('pwInfo').hidden = true;
    LB.timer = 1; dirty = true;
    renderPathwayList();
    return;
  }
  // members grouped by compartment, most abundant first
  const by = new Map();
  for (const t of p.types) { const ty = scene.types[t]; if (!ty) continue; const k = compName(compKeyOf(t)); if (!by.has(k)) by.set(k, []); by.get(k).push(t); }
  const groups = [...by.entries()].map(([k, ts]) => `<div class="pwgrp"><b>${esc(k)}</b> ${ts.sort((a, b) => (scene.types[b].copies || 0) - (scene.types[a].copies || 0)).map((t) => `<a href="#" data-pwt="${t}" title="${esc(scene.types[t].name)}">${esc(scene.types[t].gene || scene.types[t].name.slice(0, 18))}</a>`).join(' ')}</div>`).join('');
  $('pwInfo').innerHTML = `<h4>${esc(p.name)}</h4><p class="hint">${esc(p.top)} · ${p.types.length} of this cell's molecule kinds take part (Reactome lists ${p.proteins_in_pathway} human proteins). Highlighted where they sit; everything else is ghosted.</p>${groups}<p class="row"><a href="${esc(p.url)}" target="_blank" rel="noopener">Open in Reactome</a> ${p.steps ? '<button id="pwWalk">Walk through it</button> ' : ''}<button id="pwClear" class="ghost">Clear</button></p>`;
  $('pwInfo').hidden = false;
  LB.timer = 1; dirty = true;
  renderPathwayList();
}
function clearPathway(quiet) {
  $('complexBtn').textContent = 'Highlight complexes';
  PW.active = null; PW.set = null;
  if (PW.tex) { gl.deleteTexture(PW.tex); PW.tex = null; }
  if (!quiet) { $('pwInfo').hidden = true; renderPathwayList(); }
  LB.timer = 1; dirty = true;
}
$('pwSearch').addEventListener('input', renderPathwayList);
$('pwTop').addEventListener('change', renderPathwayList);
$('pwList').addEventListener('click', (e) => { const b = e.target.closest('[data-pw]'); if (!b) return; const p = PW.data.pathways.find((x) => x.id === b.dataset.pw); if (p) setPathway(p); });
$('pwInfo').addEventListener('click', (e) => {
  if (e.target.id === 'pwClear') { clearPathway(); return; }
  if (e.target.id === 'pwWalk') { startWalk(reactomeRoute(PW.active)); return; }
  const a = e.target.closest('[data-pwt]');
  if (a) { e.preventDefault(); selectType(+a.dataset.pwt); }
});

// ------------------------------------------------------------------------------------------------
// Guided cell tour: stops generated from the scene itself (any cell), with cinematic flights between
// them (rise, travel, descend), captions that quote the scene's own numbers, and a slow drift at each stop.
// ------------------------------------------------------------------------------------------------
const CT = { on: false, paused: false, i: 0, stops: [], t: 0, dwell: 9, phase: 'idle', legs: [] };
function ctStops(s) {
  return ctStopList(s).map(st => { const p = S.simple && plainStop(st.title); return p ? {...st, title:p[0], text:esc(p[1]), key:st.title} : st; });
}
function ctStopList(s) {
  const J = s.json, cx = s.ctx, nm = (J.organism && J.organism.name) || 'this cell';
  const nTypes = s.nt, nMol = (s.base ? s.base.n : s.n);
  const st = [];
  const view = (target, dist, yaw, pitch, clip) => ({ target, dist, yaw, pitch, clip });
  const orderedViews=s.featureOrder.map(i=>J.views?.[i]).filter(Boolean);
  if (J.receptor || s.authored) return orderedViews.map(v => ({
    loopView:v.loopView,molecular:v.molecular,
    title:v.title,text:esc(v.text),quiet:true,aspect:v.aspect,focus:v.focus,
    v:view(v.target,v.dist,v.yaw??.12,v.pitch??.08,v.cut ? {axis:v.axis || 'z',pos:v.plane} : null)}));
  if (Array.isArray(J.views)) return [
    {title:'Lung epithelium',text:esc(J.caption),v:view(cx.center.slice(),cx.R*1.32/Math.sin(Math.atan(Math.min(...halfFov()))),.35,.2,null)},
    {id:'site',title:'Infection site',text:'Cilia sweep mucus along the airway. Below them, this cutaway compares separate moments in infection. The events do not all occur at once.',v:view(s.center.slice(),620,.045,.045,null)},
    ...orderedViews.filter(v => v.reference !== 'dimer').map(v => ({title:v.title,reference:v.reference,text:esc(v.text),v:view(v.target,v.dist,.12,.08,v.cut ? {axis:'z',pos:v.plane || 0} : null)}))
  ];
  if (!cx) { // a whole small cell (Mycoplasma-like)
    const c = s.center, R = s.bR;
    st.push({ title: 'A bacterium without a cell wall', text: `<b>${fmt(nMol)}</b> modeled molecules of <b>${nTypes}</b> kinds. Mycoplasma relies on a flexible membrane instead of a rigid cell wall.`, v: view(c, R * 2.6, 0.5, 0.35, null) });
    st.push({ title: 'Cut open', text: 'A cut through the middle shows the crowded interior: ribosomes, enzymes and the chromosome in a space where molecules nearly touch.', v: view(c, R * 1.6, 0.1, 0.1, { axis: 'z', pos: 0 }) });
    st.push({ title: 'The membrane', text: 'Adhesins on the outer face help the bacterium hold on to the airway lining. Look for proteins projecting past the two rows of lipid heads.', v: view(add(c, [0, (J.cell?.radius || R*.5) - 2, 0]), R * 0.35, 0.5, 0.3, { axis: 'z', pos: 0 }) });
    st.push({ title: 'Back out', text: 'The cell has no nucleus. Its chromosome shares the same crowded space as the ribosomes that make proteins. Double-tap to explore.', v: view(c, R * 2.4, 0.35, 0.35, null) });
    return st;
  }
  const C = J.context, g = cx.geo, SH = g.SH, R = Math.max(...g.R);
  const [tx, ty] = halfFov(), wholeD = cx.R / Math.sin(Math.atan(Math.min(tx, ty))) * 1.12;
  const lo = cx.boxLo, hi = cx.boxHi, rc = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
  const pmY = C.region.pm_y != null ? C.region.pm_y : hi[1];
  if (C.shape?.kind === 'biconcave') {
    return [
      { title: 'A red blood cell', text: 'A thin center and thick rim give this disc extra surface area for exchanging gases. Its flexible skeleton lets it bend in narrow capillaries.', v: view(cx.center.slice(), wholeD, .18, .63, null) },
      { title: 'Inside the disc', text: 'This section exposes the hemoglobin-rich interior. Each hemoglobin can carry up to four oxygen molecules. A mature human red cell lacks a nucleus and mitochondria.', v: view(cx.center.slice(), wholeD, .28, .27, {axis:'z',pos:0}) },
      { title: 'At the membrane', text: 'The lipid bilayer separates the cytoplasm from the surrounding fluid. Zoom in to inspect an individual membrane protein.', v: view([rc[0], pmY, rc[2]], 175, .48, .35, {axis:'z',pos:0}) },
    ];
  }
  const mv = SH.mv.length, fibro = !!C.ecm_fibrils?.count;
  st.push({ title: nm.replace(/\s*\(.*\)$/, ''), text: fibro ? 'A fibroblast builds the matrix around it. Follow its long processes out toward the striped collagen fibers.' : 'This CD8 T cell surveys other cells for unusual peptides. Its tiny surface projections give receptors more places to make contact.', v: view(cx.center.slice(), wholeD, 0.35, fibro ? .94 : .35, { axis: 'z', pos: 0 }) });
  if (C.ecm_fibrils && C.ecm_fibrils.count) st.push({ id:'matrix', title: 'Extracellular matrix', text: 'Collagen I fibrils, banded every 67 nm, and hyaluronan give the dermis its strength and give the fibroblast something to hold.', v: view([rc[0], pmY + 260, rc[2]], 900, 0.4, 0.5, null) });
  st.push({ title: 'The cell surface', text: `${mv ? 'Microvilli reach out from the surface.' : 'The membrane bends around the cell.'} The packed patch contains <b>${fmt(nMol)}</b> molecules of <b>${nTypes}</b> kinds.`, v: view([rc[0], pmY, rc[2]], 2600, 0.7, 0.62, null) });
  st.push({ id:'coat', title: 'Glycocalyx and plasma membrane', text: 'Sugar chains (green) coat receptors that span the bilayer. Lipids are carved around every protein; underneath, actin filaments form the cortex.', v: view([rc[0], pmY + 10, rc[2]], 260, 0.55, 0.42, { axis: 'z', pos: 0 }) });
  if (J.contact) st.push(contactMapStop());
  const sites=J.receptorSites || [];
  for (const site of sites.filter(s=>s.id==='7PHR')) {
    const v=site.views[0];
    st.push({id:site.id,focus:15,map:site.id==='7PHR',title:site.id==='7PHR' ? 'TCR–CD3 + peptide–MHC I' : '6JXR + CD8α',
      text:esc(v.text), v:view(add(site.anchor,v.target),v.dist,.12,.08,{axis:'z',pos:site.anchor[2]+8})});
  }
  if (J.contact) for (const v of J.contact.views) {
    st.push({id:v===J.contact.views[0]?'contacts':null,map:true,focus:22,title:v.title,text:esc(v.text),v:view(add(J.contact.anchor,v.target),v.dist,.05,.03,
      {axis:'z',pos:J.contact.anchor[2]+v.plane})});
  }
  for (const site of sites.filter(s=>s.id!=='7PHR')) {
    const v=site.views[0];
    st.push({title:site.id+' + CD8α',text:esc(v.text),v:view(add(site.anchor,v.target),v.dist,.12,.08,{axis:'z',pos:site.anchor[2]+8})});
  }
  // hero: a docked lectin (config hero), shown at its glycan
  const heroT = s.types.findIndex((t) => t.hero);
  if (heroT >= 0 && s.typeCount && s.typeCount[heroT]) {
    const B = s.base || s, P = B.inst;
    let best = null, bd = 1e9;
    for (let i = 0; i < B.n; i++) if (B.typeOf[i] === heroT) { const d = Math.hypot(P[i * 8] - rc[0], P[i * 8 + 2] - rc[2]); if (d < bd) { bd = d; best = [P[i * 8], P[i * 8 + 1], P[i * 8 + 2]]; } }
    if (best) st.push({ title: 'A lectin reads the sugar code', text: `${s.types[heroT].name}: each dimer grips a galactose-terminated glycan with one domain and can cross-link a neighbor with the other, building the galectin lattice that tunes T-cell signaling. <b>${fmt(s.typeCount[heroT])}</b> are docked here.`, v: view(best, 70, 0.8, 1.0, null), focus: 50, highlight: heroT, quiet: true });
  }
  st.push({ title: 'Inside: the cytoplasm', text: 'Crowded to about 200 g of protein per liter. Ribosomes (pink), proteasomes and hundreds of enzymes jostle a few nanometers apart.', v: view([rc[0] + 110, pmY - 120, -90], 380, 0.35, 0.2, { axis: 'z', pos: -90 }) });
  const mito = g.mito.find((m) => m.region) || g.mito[0];
  if (mito) st.push({ title: 'A mitochondrion', text: 'Two membranes: the inner one, folded and packed with ATP synthase and respiratory complexes, encloses a protein-dense matrix.', v: view(mito.p.slice(), 900, 0.15, 0.25, { axis: 'z', pos: mito.p[2] }) });
  if (g.erSheets?.length) {
    const p=roughERCenter(g);
    st.push({id:'er',title:'Rough endoplasmic reticulum', molecular:true,
      text:'Look for ribosomes on the outside of the green membranes. Newly made proteins can enter the enclosed space between them, called the lumen.',
      v:view(p,137,0,.12,{axis:'z',pos:p[2]})});
  }
  if (g.golgi.length) {
    const p=g.golgi[2].c.slice();
    st.push({id:'golgi',title:'Golgi apparatus', molecular:true,
      text:'This slice crosses one flattened sac of the Golgi stack. Proteins arriving from the ER can have their sugars modified here before sorting and transport.',
      v:view(p,137,0,.12,{axis:'z',pos:p[2]})});
  }

  // nucleus: the envelope facing the region, then chromatin inside
  const dirN = nrm(sub(rc, g.N.center));
  const ns = SH.nucSurf(nrm([dirN[0], dirN[1], 0.0001]));
  const nIn = add(ns, scl(nrm(sub(g.N.center, ns)), 450));
  const T = J.templates && J.templates.nucleus;
  st.push({ id:'envelope', title: 'The nuclear envelope', text: 'A double membrane wraps the genome. Nuclear pores, each about 110 nm across, are the only gates between nucleus and cytoplasm.', v: view(ns, 1100, 0.2, 0.15, { axis: 'z', pos: 0 }) });
  st.push({ title: 'Chromatin', text: T ? `DNA wound on histones: nucleosomes (PDB 1KX5) in irregular clutches, <b>${fmt(T.nucleosomes)}</b> in every ${T.tile_nm} nm block, among nuclear proteins at their measured abundance.` : 'The genome fills the nucleus as chromatin.', v: view(nIn, 380, 0.4, 0.2, { axis: 'z', pos: 0 }) });
  st.push({ title: 'Your turn', text: 'Double-tap or double-click a structure to fly closer. A focus box reveals finer details where available.', v: view(cx.center.slice(), wholeD, 0.35, fibro ? .85 : .35, { axis: 'z', pos: 0 }) });
  return st;
}
function ctApplyClip(c) {
  if (c) { S.clip = true; S.slab = false; S.clipAxis = c.axis; S.clipPos = c.pos; } else S.clip = false;
  updateClipUI(); dirty = true;
}
function ctGo(i) {
  track('tour', String(i));
  cam.anim=null; // Next or Back takes effect even during a previous flight.
  CT.i = clamp(i, 0, CT.stops.length - 1);
  const st = CT.stops[CT.i], v = {...st.v};
  scene.loopView=!!st.loopView;
  if (st.map && scene.environment!=='synapse') {
    $('surroundings').value='synapse'; changeSurroundings(false);
  } else if (!st.map) leaveContactMap();
  $('ctTitle').textContent = st.title;
  $('ctText').innerHTML = st.text;
  if (S.simple) gloss($('ctText'), 3);
  const height = canvas.clientHeight;
  const room = Math.max(height*.4,height-$('ctour').offsetHeight-72);
  const aspect = canvas.clientWidth/height;
  const widthFactor = scene.authored ? (st.aspect || 1.18) : 1;
  v.dist *= st.wide ? Math.max(1,Math.min(1,aspect)*height/room)
                    : Math.max(1,height/room,widthFactor/aspect);
  if (st.molecular) v.dist=Math.min(200,v.dist);
  if (scene.json.illustration) { scene.reference = st.reference || false; applyCompartments(); }
  STREAM.idle = 0;
  if (FB.box) clearFocusBox();
  S.focus = null; S.cut = null; S.highlight = -1;
  if (CT.labelsBefore) { S.labelMode = CT.labelsBefore; CT.labelsBefore = null; LB.timer = 1; }
  // rise, travel, descend: never sweep at molecular scale through the cell
  const far = Math.max(cam.dist, v.dist), travel = len(sub(v.target, cam.target));
  CT.legs = [];
  if (travel > far * 0.8 && (scene.ctx || scene.authored)) {
    const up = clamp(travel * 1.1, far, (scene.ctx?.R || scene.bR) * 3);
    CT.legs.push({ to: { target: cam.target.slice(), dist: up, yaw: cam.yaw, pitch: cam.pitch }, dur: 1.4 });
    CT.legs.push({ to: { target: v.target, dist: up, yaw: v.yaw, pitch: v.pitch }, dur: 1.8, clip: true });
    CT.legs.push({ to: { target: v.target, dist: v.dist, yaw: v.yaw, pitch: v.pitch }, dur: 2.0 });
  } else CT.legs.push({ to: { target: v.target, dist: v.dist, yaw: v.yaw, pitch: v.pitch }, dur: 2.6, clip: true });
  CT.phase = 'fly'; CT.t = 0;
  if (!CT.legs.some((l) => l.clip)) ctApplyClip(v.clip);
  $('ctSize').textContent = sizeLine(v.dist);
  $('ctStep').textContent = `Stop ${CT.i + 1} of ${CT.stops.length}`;
  $('ctPrev').disabled = CT.i === 0;
  $('ctNext').textContent = CT.i === CT.stops.length - 1 ? 'Finish' : 'Next';
}
function ctTick(dt) {
  if (!CT.on || CT.paused) return;
  if (CT.phase === 'fly') {
    if (cam.anim) return;
    const leg = CT.legs.shift();
    if (leg) { if (leg.clip) ctApplyClip(CT.stops[CT.i].v.clip); flyTo(leg.to, leg.dur); return; }
    CT.phase = 'dwell'; CT.t = 0;
    const st = CT.stops[CT.i];
    if (st.focus && (scene.authored || st.map)) S.focus=[...st.v.target,st.focus];
    else if (st.focus) focusBoxAt(st.v.target, st.focus); // residue detail around the subject
    if (st.highlight != null) { S.highlight = st.highlight; dirty = true; } // the subject in color, the rest ghosted
    if (st.quiet && S.labelMode !== 'off') { CT.labelsBefore = S.labelMode; S.labelMode = 'off'; LB.timer = 1; } // nothing over the subject
  }
  if (CT.phase === 'dwell') {
    CT.t += dt;
    if (scene.authored) cam.yaw += dt * .022 * Math.cos(CT.t*.73);
    else if (!scene.json.contact && !scene.json.illustration) cam.yaw += dt * .024;
    dirty = true; // slow drift, like a camera on a dolly
    $('ctProg').style.width = (100 * Math.min(1, CT.t / CT.dwell)).toFixed(1) + '%';
    if (CT.t >= CT.dwell) { if (CT.i < CT.stops.length - 1) ctGo(CT.i + 1); else ctFinish(); }
  }
}
function ctPause(p) { CT.paused = p; $('ctPlay').textContent = p ? 'Resume' : 'Pause'; if (!p && CT.phase === 'dwell') CT.t = Math.min(CT.t, CT.dwell - 3); }
function ctStart() {
  if (WALK.route) endWalk();
  if (ANIM.playing) stopAnim();
  if (!scene) return;
  if (scene.reference) { scene.reference = false; applyCompartments(); }
  CT.on = true;
  document.body.classList.add('touring');
  F.shift = 0;
  F.aspect = canvas.clientWidth/canvas.clientHeight;
  CT.stops = ctStops(scene);
  for (const stop of CT.stops) stop.wide = !!scene.ctx && !scene.authored && stop.v.dist > scene.ctx.R*2;
  CT.paused = false;
  CT.prevLabels = S.labelMode; if (S.labelMode && S.labelMode !== 'off') S.labelMode = scene.json.illustration ? 'infection' : 'compartments';
  $('ctour').hidden = false; $('ctPlay').textContent = 'Pause';
  ctGo(0);
}
function ctEnd() { if (scene) scene.loopView=false; S.highlight = -1; dirty = true; if (CT.labelsBefore) { S.labelMode = CT.labelsBefore; CT.labelsBefore = null; } CT.on = false; $('ctour').hidden = true; document.body.classList.remove('touring'); if (CT.prevLabels) S.labelMode = CT.prevLabels; }
// Finishing a tour glides back to the opening view. End tour leaves the camera where it is.
function ctFinish() { ctEnd(); if (scene) homeView(); }
$('qInfo').onclick = () => {
  const counts = new Map();
  for (const t of scene?.types || []) {
    const source = t.structure?.source || 'Illustration';
    counts.set(source, (counts.get(source)||0)+1);
  }
  $('evidence').textContent = (scene?.json.organism?.name || 'Current scene')+' · molecule types by source · '+
    [...counts].map(([source,count])=>source+' '+count).join(' / ');
  for (const a of $('about').querySelectorAll('a')) { a.target='_blank'; a.rel='noopener'; }
  showShapeCredit();
  $('about').showModal();
};
$('qTour').addEventListener('click', () => (CT.on ? ctEnd() : ctStart()));
$('ctNext').addEventListener('click', () => { if (CT.i >= CT.stops.length - 1) ctFinish(); else { ctPause(false); ctGo(CT.i + 1); } });
$('ctPrev').addEventListener('click', () => { ctPause(false); ctGo(CT.i - 1); });
$('ctPlay').addEventListener('click', () => ctPause(!CT.paused));
$('ctExit').addEventListener('click', ctEnd);

// ------------------------------------------------------------------------------------------------
// Normal and Advanced. Normal uses everyday wording (plain.json) and the main controls. Advanced
// keeps the technical captions, evidence rows and every control. The choice stays in this browser.
// ------------------------------------------------------------------------------------------------
const PLAIN = { data: null };
async function loadPlain() {
  for (const [name, put] of [['plain.json', d => { PLAIN.data = d; }], ['routes.json', d => { WALK.data = d.routes; }]]) {
    try {
      const r = await fetch(name, { cache: 'no-cache' });
      if (r.ok) put(await r.json());
    } catch (e) { /* the technical wording still works */ }
  }
  if (!scene) return;
  labelLandmarks(); renderRoutes();
  const first = scene.authored && scene.json.views[scene.json.home ?? 0];
  if (first) setNote(first.title, scene.json.caption || '');
  if (S.selType != null && !$('info').hidden) showInfo(S.selType, S.selIdx);
}
function cellId() { return $('sceneSel').value || (scene?.json.environment ?? ''); }
function plainStop(title) {
  const d = PLAIN.data?.tours;
  return d ? d[cellId()]?.[title] || d.shared[title] || null : null;
}
function setNote(title, text) {
  const note = $('landmarkNote'), p = S.simple && plainStop(title);
  note.dataset.title = title; note.dataset.text = text;
  note.textContent = p ? p[1] : text;
  if (S.simple) gloss(note, 3);
}
function labelLandmarks() {
  for (const b of $('landmarks').children) {
    if (!b.dataset.title) continue;
    const p = S.simple && plainStop(b.dataset.title);
    b.textContent = p ? p[0] : b.dataset.title;
    // Repeated structure close-ups have no everyday caption, so Normal leaves them out.
    b.hidden = S.simple && !!PLAIN.data && !p;
  }
}
function setMode(simple, keep=true) {
  S.simple = simple;
  document.body.classList.toggle('simple', simple);
  for (const b of $('modeRow').children) b.setAttribute('aria-pressed', String((b.dataset.mode === 'normal') === simple));
  if (keep) { try { localStorage.setItem('holocyte-mode', simple ? 'normal' : 'advanced'); } catch (e) { /* ignore */ } }
  showStats();
  labelLandmarks();
  const note = $('landmarkNote');
  if (note.dataset.text) setNote(note.dataset.title, note.dataset.text);
  if (scene && S.selType != null && !$('info').hidden) {
    const top = $('panel').scrollTop, open = !$('panel').classList.contains('collapsed');
    const group = [...$('panelNav').children].find(b => b.getAttribute('aria-pressed') === 'true')?.getAttribute('aria-controls');
    showInfo(S.selType, S.selIdx);
    panelGroup(group); setPanel(open); $('panel').scrollTop = top;
  }
  if (scene) renderPathwayList();
  dirty = true;
}
$('modeRow').addEventListener('click', e => { const b = e.target.closest('[data-mode]'); if (b) setMode(b.dataset.mode === 'normal'); });
{
  let mode = new URLSearchParams(location.search).get('ui'); // ?ui=advanced for links and tests
  if (!mode) { try { mode = localStorage.getItem('holocyte-mode'); } catch (e) { /* storage blocked */ } }
  S.simple = mode !== 'advanced';
  document.body.classList.toggle('simple', S.simple);
}

const HAIR = 80000; // nm, a typical human hair
const round2 = n => { const k = 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1); return Math.round(n / k) * k; };
function lengthWords(nm) {
  if (nm >= 1000) return (nm >= 10000 ? Math.round(nm / 1000) : (nm / 1000).toFixed(1).replace(/\.0$/, '')) + ' µm';
  return (nm >= 10 ? Math.round(nm) : nm.toFixed(1)) + ' nm';
}
function hairWords(nm) {
  const n = HAIR / nm;
  if (n < .75) return 'wider than a human hair';
  if (n < 1.4) return 'about as wide as a human hair';
  if (n < 2.6) return 'about half as wide as a human hair';
  return `${round2(n).toLocaleString()} of them would fit across a human hair`;
}
function sizeLine(dist) { // how much of the world the current stop shows
  const nm = 2 * dist * Math.tan(cam.fov / 2) * canvas.clientWidth / canvas.clientHeight;
  const n = HAIR / nm;
  return `This view is about ${lengthWords(nm)} wide` + (n < 2.6 ? `, ${hairWords(nm)}.` : `. A human hair is ${round2(n).toLocaleString()} times wider.`);
}
function plainRows(ty, inf) {
  const st = ty.structure || {}, rows = [], place = PLAIN.data?.places?.[ty.compartment];
  rows.push(['Where', esc(place ? place[0].toUpperCase() + place.slice(1) : compName(ty.compartment || ''))]);
  const wide = 2 * inf.radius;
  if (ty.kind !== 'illustration') rows.push(['Size', `About ${lengthWords(wide)} across. ${hairWords(wide)[0].toUpperCase() + hairWords(wide).slice(1)}.`]);
  if (st.oligomer > 1) rows.push(['Built from', `${st.oligomer} protein chains that work as one`]);
  const n = scene.typeCount[S.selType ?? -1] ?? 0, tile = scene.json.templates?.cytosol?.tile_nm;
  if (ty.tileCopies && tile) rows.push(['How many', `About ${ty.tileCopies.toLocaleString()} in every cube ${tile} nm wide`]);
  else if (ty.copies > 1) rows.push(['How many', `${Math.max(1, Math.round(ty.copies)).toLocaleString()} in the part of the cell packed molecule by molecule`]);
  const src = st.source || '';
  rows.push(['Shape', src.startsWith('PDB') ? `Measured in an experiment${st.id ? ` (<a href="https://www.rcsb.org/structure/${encodeURIComponent(st.id)}" target="_blank" rel="noopener">see it</a>)` : ''}` :
    src.startsWith('AlphaFold') ? 'Predicted by a computer from its sequence (AlphaFold)' : 'Drawn as a simple stand-in']);
  return rows;
}

// Everyday definitions: the first use of a listed word in a block becomes a button.
let glossRx = null;
function gloss(el, most) {
  const words = PLAIN.data?.glossary;
  if (!words) return;
  glossRx ??= new RegExp('\\b(' + Object.keys(words).sort((a, b) => b.length - a.length).join('|') + ')(s?)\\b', 'i');
  const seen = new Set(), walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), nodes = [];
  while (walk.nextNode()) if (!walk.currentNode.parentElement.closest('a,button')) nodes.push(walk.currentNode);
  for (let node of nodes) for (;;) {
    let m = null, from = 0;
    while ((m = glossRx.exec(node.data.slice(from)))) {
      const key = Object.keys(words).find(k => k.toLowerCase() === m[1].toLowerCase());
      // Short capitals such as ER must match exactly, or ordinary words would light up.
      if (!seen.has(key) && (key === key.toLowerCase() || key === m[1])) { m.key = key; m.index += from; break; }
      from += m.index + m[0].length; m = null;
    }
    if (!m || seen.size >= most) break;
    seen.add(m.key);
    const rest = node.splitText(m.index), b = document.createElement('button');
    b.className = 'gl'; b.dataset.term = m.key; b.textContent = m[0]; b.title = words[m.key];
    node = rest.splitText(m[0].length);
    rest.replaceWith(b);
  }
}
document.addEventListener('click', e => {
  const b = e.target.closest?.('.gl'), pop = $('glPop');
  if (!b || pop.dataset.term === b.dataset.term && !pop.hidden) { pop.hidden = true; return; }
  pop.dataset.term = b.dataset.term;
  pop.innerHTML = `<b>${esc(b.dataset.term)}</b> ${esc(PLAIN.data.glossary[b.dataset.term])}`;
  pop.hidden = false;
  const r = b.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  pop.style.left = clamp(r.left + r.width / 2 - w / 2, 8, innerWidth - w - 8) + 'px';
  pop.style.top = (r.top - h - 8 > 8 ? r.top - h - 8 : r.bottom + 8) + 'px';
});

// ------------------------------------------------------------------------------------------------
// Choose a cell: a button that always names the current cell, and a sheet of cards.
// ------------------------------------------------------------------------------------------------
function showCellName() {
  const x = SCENES.find(y => y.id === $('sceneSel').value);
  $('organism').textContent = x && scenePathFor(x.id) === sceneBase ? x.name : scene?.json.organism?.name || x?.name || 'Unnamed scene';
  const img = $('cellThumb');
  if (x) { img.hidden = false; img.onerror = () => { img.hidden = true; }; img.src = `thumbs/${x.id}.webp`; } else img.hidden = true;
  for (const c of document.querySelectorAll('.cellcard')) c.setAttribute('aria-current', String(c.dataset.cell === x?.id));
}
function buildCellCards() {
  $('cellBtn').disabled = SCENES.length < 2;
  $('cellGrid').innerHTML = SCENES.map(x => `<button class="cellcard" data-cell="${esc(x.id)}">
    <img src="thumbs/${esc(x.id)}.webp" alt="" loading="lazy" onerror="this.remove()"><b>${esc(x.name)}</b><span>${esc(x.sub || '')}</span></button>`).join('');
}
function openCells() {
  if (SCENES.length < 2) return;
  $('cells').showModal();
  document.body.classList.remove('newhere');
  try { localStorage.setItem('holocyte-cells-seen', '1'); } catch (e) { /* ignore */ }
}
$('cellBtn').addEventListener('click', openCells);
$('cells').addEventListener('click', e => {
  const b = e.target.closest('.cellcard');
  if (b) {
    $('cells').close();
    if (b.dataset.cell !== $('sceneSel').value) { $('sceneSel').value = b.dataset.cell; $('sceneSel').dispatchEvent(new Event('change')); }
  } else if (e.target === $('cells') || e.target.closest('.cellclose')) $('cells').close();
});
try { if (localStorage.getItem('holocyte-cells-seen') !== '1') document.body.classList.add('newhere'); } catch (e) { /* ignore */ }

// ------------------------------------------------------------------------------------------------
// Pathway walks: step from one molecule to the next in the order a pathway uses them. routes.json
// holds plain-language walks for every cell. Human cells add Reactome's own reaction order.
// ------------------------------------------------------------------------------------------------
const WALK = { data: null, route: null, i: 0, timer: 0, serial: 0 };
function stepType(st) { // same rule as scripts/build_routes.py
  const types = scene.types, up = v => (v || '').toUpperCase();
  const pick = test => { // one gene can sit in several compartments: take a copy that is already loaded
    const all = types.map((t, i) => i).filter(i => test(types[i]));
    return all.find(i => scene.typeCount[i]) ?? all.find(i => types[i].compartment !== 'nucleus') ?? all[0] ?? -1;
  };
  for (const g of st.g || []) {
    let i = pick(t => up(t.gene) === g);
    if (i < 0) i = pick(t => (t.components || []).some(c => up(c.gene) === g));
    if (i >= 0) return i;
  }
  return st.n ? types.findIndex(t => new RegExp(st.n, 'i').test(t.name)) : -1;
}
function sceneRoutes() {
  if (!scene || !WALK.data) return [];
  if (scene.routes) return scene.routes;
  const id = cellId();
  return scene.routes = WALK.data.filter(r => !r.only || r.only.includes(id)).map(r => ({
    ...r, steps: r.steps.map(st => ({ title: st.t, text: st.x, view: st.v, type: stepType(st) })) }))
    .filter(r => { const n = r.steps.filter(x => x.type >= 0).length; return n >= 3 && n / r.steps.length >= .58; });
}
function reactomeRoute(p) {
  const names = PW.data.reactions || {};
  return { id: p.id, name: p.name, tech: p.top, url: p.url, reactome: true,
    plain: 'Steps follow the order in which Reactome lists the reactions.',
    steps: p.steps.map(([rid, ...ts]) => ({ title: names[rid] || rid, text: '', type: ts[0], also: ts.slice(1), url: `https://reactome.org/content/detail/${rid}` })) };
}
function routesWith(t) { // walks that include this molecule, curated first
  const same = i => i === t || (i >= 0 && scene.types[i].uniprot && scene.types[i].uniprot === scene.types[t].uniprot);
  const out = sceneRoutes().map(r => ({ r, i: r.steps.findIndex(st => same(st.type)) })).filter(x => x.i >= 0);
  const more = (PW.data?.pathways || []).filter(p => p.steps && p.types.includes(t))
    .map(p => ({ p, i: p.steps.findIndex(st => st.slice(1).includes(t)) })).filter(x => x.i >= 0)
    .sort((a, b) => a.p.types.length - b.p.types.length);
  return [out, more];
}
function showRoutesFor(t) {
  const el = $('infoRoutes'), [main, more] = routesWith(t);
  el.hidden = !main.length && !more.length;
  if (el.hidden) return;
  const row = (attr, name, i, n) => `<button class="rtbtn" ${attr}><b>${esc(name)}</b><small>Step ${i + 1} of ${n}</small><span>Follow</span></button>`;
  const shown = more.slice(0, S.simple ? (main.length ? 0 : 3) : 8);
  el.innerHTML = `<h3>Part of a pathway</h3>` +
    main.map(({ r, i }) => row(`data-route="${esc(r.id)}" data-step="${i}"`, S.simple ? r.name : r.tech, i, r.steps.length)).join('') +
    shown.map(({ p, i }) => row(`data-rx="${esc(p.id)}" data-step="${i}"`, p.name, i, p.steps.length)).join('');
}
$('infoRoutes').addEventListener('click', e => {
  const b = e.target.closest('.rtbtn');
  if (!b) return;
  const r = b.dataset.route ? sceneRoutes().find(x => x.id === b.dataset.route) : reactomeRoute(PW.data.pathways.find(x => x.id === b.dataset.rx));
  startWalk(r, +b.dataset.step);
});
function renderRoutes() {
  const list = sceneRoutes();
  $('routeSec').hidden = !list.length;
  $('routeList').innerHTML = list.map(r => `<button class="rtbtn" data-route="${esc(r.id)}"><b>${esc(S.simple ? r.name : r.tech)}</b><small>${esc(r.plain)}</small><span>${r.steps.filter(x => x.type >= 0).length} steps</span></button>`).join('');
}
$('routeList').addEventListener('click', e => { const b = e.target.closest('[data-route]'); if (b) startWalk(sceneRoutes().find(r => r.id === b.dataset.route), 0); });
function startWalk(route, i = 0) {
  if (CT.on) ctEnd();
  if (ANIM.playing) stopAnim();
  clearFocusBox();
  track('pathway', route.id);
  WALK.route = route;
  document.body.classList.add('walking');
  lightTypes(route.steps.flatMap(st => [st.type, ...(st.also || [])]).filter(t => t >= 0), route);
  $('route').hidden = false;
  if (route.steps[i].type < 0) i = Math.max(nextStep(i, 1), nextStep(i, -1));
  walkTo(i);
}
function nextStep(i, d) { // the closest step that has a molecule in this cell
  const st = WALK.route.steps;
  for (let k = i + d; k >= 0 && k < st.length; k += d) if (st[k].type >= 0) return k;
  return -1;
}
function walkTo(i) {
  const r = WALK.route, st = r.steps[i], ty = scene.types[st.type];
  WALK.i = i;
  $('rtName').textContent = (S.simple && !r.reactome ? r.name : r.tech === r.name || !r.reactome ? r.tech : r.name) + ` · step ${i + 1} of ${r.steps.length}`;
  $('rtTitle').textContent = st.title;
  $('rtText').textContent = st.text || functionNote(ty)?.[0]?.split(/(?<=\.)\s/)[0] || '';
  gloss($('rtText'), 3);
  delete $('rtWho').dataset.guest;
  $('rtWho').innerHTML = `You are looking at <b>${esc(ty.name)}</b>` + (st.url ? ` · <a href="${esc(st.url)}" target="_blank" rel="noopener">reaction in Reactome</a>` : '');
  $('rtDots').innerHTML = r.steps.map((x, k) => `<button data-k="${k}" ${x.type < 0 ? 'disabled' : ''} class="${k === i ? 'on' : k < i ? 'done' : ''}" title="${esc(x.title)}${x.type < 0 ? ' (no model in this cell yet)' : ''}" aria-label="Step ${k + 1}: ${esc(x.title)}">${k + 1}</button>`).join('');
  const missing = r.steps.filter(x => x.type < 0).length;
  $('rtGap').hidden = !missing;
  $('rtGap').textContent = `${missing} step${missing > 1 ? 's have' : ' has'} no model in this cell yet, so the walk skips ${missing > 1 ? 'them' : 'it'}.`;
  $('rtPrev').disabled = nextStep(i, -1) < 0;
  const next = nextStep(i, 1);
  $('rtNext').textContent = next < 0 ? 'Finish' : 'Next: ' + r.steps[next].title;
  walkFly(st.type);
}
const ROLE_PLACE = { matrix:'mito_matrix', innerMito:'mito_matrix', mito:'mito_matrix', er:'er_membrane', erFluid:'er_membrane', golgi:'golgi', golgiFluid:'golgi',
  nuclear:'chromatin', surface:'plasma_membrane', thylakoid:'grana', thylakoidEnd:'grana', lumen:'grana', stroma:'stroma', chlOuter:'envelope', chlInner:'envelope',
  chlBridge:'envelope', tonoplast:'tonoplast', inner:'inner', outer:'outer', periplasm:'wall', efflux:'wall', mesh:'wall' };
// Position of the closest copy on a vesicle that no other vesicle hides when seen from outside.
function vesicleSide(p, q) { // stay on the vesicle's side of the synapse
  const d = nrm(sub(p, q));
  return { yaw: Math.atan2(d[0], d[2]), pitch: clamp(Math.asin(d[1]), .1, 1.2) };
}
function openVesicle(s, t, from, reach) {
  const all = s.json.vesicles || [], rows = [];
  for (let i = s.typeStart[t], e = i + s.typeCount[t]; i < e; i++) rows.push([len(sub(instPos(i), from)), i]);
  rows.sort((a, b) => a[0] - b[0]);
  for (const [, i] of rows) {
    const p = instPos(i), own = all.find(q => len(sub(p, q)) < q[3] + 25);
    if (!own) continue;
    const { yaw, pitch } = vesicleSide(p, own);
    const d = [Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch)];
    const free = all.every(q => {
      const v = sub(q, p), along = clamp(dot(v, d), q === own ? 8 : 0, reach);
      return len(sub(v, scl(d, along))) > q[3] + (q === own ? 0 : 10);
    });
    if (free) return p;
  }
  return null;
}
function walkFly(t) {
  const serial = ++WALK.serial, ty = scene.types[t], s = scene;
  clearTimeout(WALK.timer);
  const view = WALK.route.steps[WALK.i].view;
  const land = (again=0) => {
    if (serial !== WALK.serial || scene !== s) return;
    if (!s.typeCount[t]) { if (again < 3) seek(); return; } // lost when the neighborhood was packed again
    S.clip = S.slab = false; updateClipUI();
    if ((s.guest?.at || s.guest?.placed) && !$('rtWho').dataset.guest) {
      $('rtWho').dataset.guest = 1;
      $('rtWho').append(' · one copy was placed here for this walk');
    }
    // Coming from the cell body, the nearest vesicle lies against the outside of the nerve ending.
    const ending = ty.compartment === 'vesicle' && s.destinations?.get('terminal');
    const middle = ending && (ending.p || s.json.views[ending.index]?.target);
    const from = middle && len(sub(middle, cam.target)) > 250 ? middle : cam.target;
    const clear = middle && openVesicle(s, t, from, 150);
    selectType(t, clear || from);
    const p = S.selIdx != null && instPos(S.selIdx), to = cam.anim?.to;
    if (p && to && !ty.clipOffset) {
      to.dist = Math.max(34, Math.min(to.dist, fitFlat(scene.info[t].radius * 2.6, scene.info[t].radius * 2.6)));
      // A protein on a vesicle is easiest to see from outside that vesicle.
      const v = ty.compartment === 'vesicle' && s.json.vesicles?.find(q => Math.hypot(p[0]-q[0], p[1]-q[1], p[2]-q[2]) < q[3] + 25)
        || s.json.vesicles?.find(q => len(sub(p, q)) < q[3] + to.dist);
      if (v) Object.assign(to, vesicleSide(p, v));
    }
    S.highlight = -1; // every member of the pathway keeps its color
    $('btnIsolate').classList.remove('on');
    if (innerWidth < 700) setPanel(false);
    dirty = true;
    // Arriving can swap in a freshly packed neighborhood. Look again for the closest copy.
    let calm = 0;
    const check = () => {
      if (serial !== WALK.serial || scene !== s) return;
      if (cam.anim || STREAM.busy) { calm = 0; WALK.timer = setTimeout(check, 200); return; }
      let near = Infinity;
      for (let i = s.typeStart[t], e = i + s.typeCount[t]; i < e; i++) near = Math.min(near, len(sub(instPos(i), cam.target)));
      // The swap also drops the selection, which holds the view of the molecule open.
      if ((near > s.info[t].radius || S.selIdx == null) && again < 3) land(again + 1);
      else if (++calm < 5) WALK.timer = setTimeout(check, 500); // streaming starts once the camera rests
    };
    WALK.timer = setTimeout(check, 1500);
  };
  if (view) { // drawn layers such as released glutamate read best from their own featured view
    const k = s.json.views?.findIndex(v => v.title === view);
    if (k >= 0) {
      s.featureButtons[k].click();
      S.selType = null; showInfo(t, null);
      if (innerWidth < 700) setPanel(false);
      return;
    }
  }
  s.guest = null;
  showInfo(t, null);
  if (innerWidth < 700) setPanel(false);
  if (s.typeCount[t]) { land(); return; }
  seek();
  function seek() {
    if (s.authored && (ty.localRole || ty.tileCopies)) { s.guest = { t, role: ty.localRole || '' }; s.crowd = null; }
    else if (!s.authored) s.guest = { t, swap: true };
    // Streamed molecules appear once the camera reaches their compartment.
    goCompartment(ty.compartment === 'nucleus' ? 'chromatin' : ty.tileCopies ? 'cytosol' : ROLE_PLACE[ty.localRole] || ty.compartment);
    if (ty.localRole === 'thylakoidEnd' && cam.anim) { // only the outermost disks of a stack carry these
      const at = cam.anim.to.target, stack = s.json.grana.filter(g => !g[6] && Math.hypot(g[1] - at[0], g[3] - at[2]) < 60);
      const g = stack.reduce((a, b) => b[2] > a[2] ? b : a);
      cam.anim.to.target = [g[1], g[2] + s.json.granaSpacing[0], g[3]];
    }
    let tries = 0;
    const wait = () => {
      if (serial !== WALK.serial || scene !== s) return;
      if (s.guest?.swap && !s.typeCount[t] && !cam.anim && !STREAM.busy && tries > 6) setInstances(s, s.streamed?.extra || [], s.streamed?.bound);
      if (s.typeCount[t] && !cam.anim) land();
      else if (++tries < 40) WALK.timer = setTimeout(wait, 250);
      else { showInfo(t, null); if (innerWidth < 700) setPanel(false); }
    };
    WALK.timer = setTimeout(wait, 700);
  }
}
function endWalk(home) {
  WALK.route = null; WALK.serial++; clearTimeout(WALK.timer);
  if (scene) scene.guest = null;
  $('route').hidden = true;
  document.body.classList.remove('walking');
  clearPathway(); clearSelection();
  if (home && scene) homeView();
}
$('rtPrev').addEventListener('click', () => { const k = nextStep(WALK.i, -1); if (k >= 0) walkTo(k); });
$('rtNext').addEventListener('click', () => { const k = nextStep(WALK.i, 1); if (k >= 0) walkTo(k); else endWalk(true); });
$('rtExit').addEventListener('click', () => endWalk());
$('rtDots').addEventListener('click', e => { const b = e.target.closest('[data-k]'); if (b) walkTo(+b.dataset.k); });

// ------------------------------------------------------------------------------------------------
// Getting-started tour: five steps, shown once per browser (reopen with the Tour button).
// ------------------------------------------------------------------------------------------------
const TOUR_KEY = 'holocyte-tour-v1';
function dots(n, col, x0, x1, y0, y1, r) { let s = '', seed = n * 9301 + Math.round(r * 97); const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647); for (let i = 0; i < n; i++) s += `<circle cx="${(x0 + rnd() * (x1 - x0)).toFixed(1)}" cy="${(y0 + rnd() * (y1 - y0)).toFixed(1)}" r="${(r * (0.7 + rnd() * 0.6)).toFixed(1)}" fill="${col}"/>`; return s; }
function ring(n, col, rx, ry) { let s = ''; for (let i = 0; i < n; i++) { const a = i / n * 6.283; s += `<circle cx="${(Math.cos(a) * rx).toFixed(1)}" cy="${(Math.sin(a) * ry).toFixed(1)}" r="5" fill="${col}"/>`; } return s; }
function swatch(x, bg, fg, label) { return `<g transform="translate(${x - 42} 34)"><rect width="84" height="96" rx="12" fill="${bg}" stroke="rgba(255,255,255,.18)"/>${dots(14, fg, 12, 72, 14, 82, 6)}<text x="42" y="118" text-anchor="middle">${label}</text></g>`; }
const TOUR = [
  { title: 'A cell, built molecule by molecule', art: `<svg viewBox="0 0 560 190"><g transform="translate(280 95) rotate(-12)"><rect x="-150" y="-62" width="300" height="124" rx="62" fill="#3a4f9e"/>${dots(70,'#7f93e0',-130,130,-48,48,3.2)}${dots(22,'#a98ce6',-130,130,-48,48,2.6)}<path d="M-110 0 C-80 -40,-50 40,-20 0 S40 -40,70 5 S110 30,125 0" fill="none" stroke="#f2c94c" stroke-width="5" stroke-linecap="round"/><circle cx="10" cy="18" r="14" fill="#e57399"/><circle cx="18" cy="12" r="8" fill="#f29bb8"/><circle cx="-60" cy="-22" r="12" fill="#e57399"/><rect x="-150" y="-62" width="300" height="124" rx="62" fill="none" stroke="#efe3c4" stroke-width="7"/>${ring(28,'#9ccf7d',162,70)}</g></svg>`,
    text: 'Explore structures from AlphaFold DB and the PDB. The lung illustration combines a measured interface with schematic surroundings. Press <b>Change cell</b> at the top left to visit any of the eight cells.' },
  { title: 'Look around and inspect', art: `<svg viewBox="0 0 560 190"><circle cx="280" cy="95" r="58" fill="#3a4f9e"/>${dots(30,'#7f93e0',236,324,51,139,4)}<path d="M180 95 a100 40 0 0 1 200 0" fill="none" stroke="#f2c94c" stroke-width="3" stroke-dasharray="6 6"/><path d="M372 86 l12 10 l-15 5z" fill="#f2c94c"/><g transform="translate(410 120)"><circle r="16" fill="none" stroke="#e8ecf6" stroke-width="2.5"/><circle r="5" fill="#e8ecf6"/></g><g transform="translate(300 70)"><rect x="0" y="-16" width="118" height="30" rx="15" fill="#0b1226" stroke="rgba(255,255,255,.3)"/><text x="14" y="4" fill="#e8ecf6" font-size="13" font-family="system-ui">GAPDH · AF 0.97</text></g><line x1="300" y1="70" x2="284" y2="88" stroke="#e8ecf6"/><circle cx="284" cy="90" r="4" fill="#f2c94c"/></svg>`,
    text: '<b>Drag</b> to orbit, <b>pinch</b> or scroll to zoom, two fingers or right-drag to pan. <b>Double-click or double-tap</b> anywhere to fly in: real molecules fill in wherever you look. <b>Tap any molecule</b> to see what it is, where its structure and location came from, and how confident the model is. Labels name what you are looking at.',
    tryLabel: 'Whole cell view', act: () => preset('whole') },
  { title: 'Cut it open, zoom into a region', art: `<svg viewBox="0 0 560 190"><g transform="translate(280 100)"><path d="M-150 0 A150 70 0 0 1 150 0 Z" fill="#3a4f9e"/>${dots(40,'#7f93e0',-130,130,-52,-6,4.2)}<circle cx="-40" cy="-18" r="13" fill="#e57399"/><circle cx="60" cy="-28" r="10" fill="#9ccf7d"/><rect x="-160" y="-2" width="320" height="4" fill="#f2c94c" opacity=".8"/><rect x="20" y="-62" width="80" height="54" fill="none" stroke="#f2c94c" stroke-width="2.5" stroke-dasharray="6 5"/>${dots(26,'#c5d0ff',26,94,-56,-12,1.8)}<text x="-150" y="34" fill="#f2c94c" font-size="13" font-family="system-ui">cut: molecules stay whole</text><text x="18" y="-70" fill="#f2c94c" font-size="13" font-family="system-ui">focus box: every residue</text></g></svg>`,
    text: '<b>Cross-section</b> slices the cell while keeping molecules whole, like a molecular illustration. <b>Focus box</b>: drag a rectangle and that region switches to one sphere per amino acid.',
    tryLabel: 'Show a cross-section', act: () => preset('section') },
  { title: 'Make it yours', art: `<svg viewBox="0 0 560 190"><g font-family="system-ui" font-size="12" fill="#e8ecf6">${swatch(70,'#0a0f22','#7f93e0','Goodsell')}${swatch(170,'#f1ebdd','#7f93e0','Watercolor')}${swatch(270,'#7b7b7b','#3c3c3c','Cryo-ET')}${swatch(370,'#0a2a5c','#e8f0ff','Blueprint')}${swatch(470,'#050812','#7fd3ff','X-ray')}</g></svg>`,
    text: 'Pick a <b>Style</b> (Goodsell-inspired, watercolor, cryo-ET, blueprint, x-ray), choose what the <b>labels</b> show, and toggle glycans. <b>Add keys</b> to fly a camera path and <b>Record</b> it as a video.',
    tryLabel: 'Try watercolor', act: () => { setStyle('watercolor'); } },
  { title: 'Watch the membrane move', art: `<svg viewBox="0 0 560 190"><rect x="40" y="96" width="480" height="16" fill="#efe3c4"/>${dots(90,'#efe3c4',40,520,84,94,2.4)}<ellipse cx="200" cy="96" rx="60" ry="10" fill="#f2a066" opacity=".85"/><g transform="translate(330 90)"><rect x="-16" y="-34" width="32" height="56" rx="12" fill="#5fbf7d"/></g><path d="M260 70 C300 60, 330 60, 360 70" fill="none" stroke="#f2c94c" stroke-width="3"/><path d="M356 64 l10 7 l-12 3z" fill="#f2c94c"/><path d="M372 122 q24 10 48 0 q24 -10 48 0" fill="none" stroke="#c5d0ff" stroke-width="2" opacity=".8"/><path d="M372 132 q24 10 48 0 q24 -10 48 0" fill="none" stroke="#c5d0ff" stroke-width="2" opacity=".5"/><g transform="translate(110 40)"><circle r="16" fill="none" stroke="#e8ecf6" stroke-width="2"/><path d="M-5 -8 l12 8 l-12 8z" fill="#e8ecf6"/></g></svg>`,
    text: 'On the human cells, <b>Membrane dynamics</b> simulates a patch of membrane: proteins diffuse, lipid rafts drift and merge, and a moving protein drags the lipids around it. Built on open science: please share what you make freely.',
    tryLabel: null },
];
let tourI = 0;
function showTourStep(i) {
  tourI = clamp(i, 0, TOUR.length - 1);
  const st = TOUR[tourI];
  $('tourStep').textContent = `Step ${tourI + 1} of ${TOUR.length}`;
  $('tourTitle').textContent = st.title;
  $('tourText').innerHTML = st.text;
  $('tourArt').innerHTML = st.art;
  $('tourDots').innerHTML = TOUR.map((_, k) => `<i class="${k === tourI ? 'on' : ''}"></i>`).join('');
  $('tourBack').hidden = tourI === 0;
  $('tourNext').textContent = tourI === TOUR.length - 1 ? 'Choose a cell' : 'Next';
  $('tourTry').hidden = !st.tryLabel;
  if (st.tryLabel) $('tourTry').textContent = st.tryLabel;
}
function openTour() { $('tour').hidden = false; showTourStep(0); $('tourNext').focus(); }
function closeTour() { $('tour').hidden = true; try { localStorage.setItem(TOUR_KEY, '1'); } catch (e) { /* storage blocked */ } }
$('tourNext').addEventListener('click', () => (tourI < TOUR.length - 1 ? showTourStep(tourI + 1) : (closeTour(), openCells())));
$('tourBack').addEventListener('click', () => showTourStep(tourI - 1));
$('tourSkip').addEventListener('click', closeTour);
$('tourTry').addEventListener('click', () => { const st = TOUR[tourI]; if (st.act && scene) { st.act(); closeTour(); } });
$('btnTour').addEventListener('click', openTour);
$('tour').addEventListener('keydown', (e) => {
  if (e.key === 'ArrowRight') { e.stopPropagation(); showTourStep(tourI + 1); }
  else if (e.key === 'ArrowLeft') { e.stopPropagation(); showTourStep(tourI - 1); }
  else if (e.key === 'Escape') { e.stopPropagation(); closeTour(); }
});
function maybeShowTour() {
  let seen = false;
  try { seen = localStorage.getItem(TOUR_KEY) === '1'; } catch (e) { /* storage blocked: show it */ }
  if (!seen && !params.get('noui') && !params.get('notour')) openTour();
}

window.addEventListener('keydown', (e) => {
  if (!$('tour').hidden) return;
  if ($('about').open) return;
  if (e.target.tagName === 'INPUT' && e.target.type !== 'checkbox' && e.target.type !== 'range') return;
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'TEXTAREA') return;
  const k = e.key, step = 18;
  if (e.target.type==='range' && k.startsWith('Arrow')) return;
  if (k === 'ArrowLeft') e.shiftKey ? pan(step, 0) : orbit(step, 0);
  else if (k === 'ArrowRight') e.shiftKey ? pan(-step, 0) : orbit(-step, 0);
  else if (k === 'ArrowUp') e.shiftKey ? pan(0, step) : orbit(0, step);
  else if (k === 'ArrowDown') e.shiftKey ? pan(0, -step) : orbit(0, -step);
  else if (k === '+' || k === '=' || k === 'w' || k === 'PageUp') zoom(0.88);
  else if (k === '-' || k === '_' || k === 's' || k === 'PageDown') zoom(1 / 0.88);
  else if (k === 'r' || k === '1') preset('whole');
  else if (k === '2') preset('section');
  else if (k === '3') preset('membrane');
  else if (k === '4') preset('split');
  else if (k === 't') { $('turntable').click(); }
  else if (k === 'm') { S.motion = !S.motion; $('motion').checked = S.motion; }
  else if (k === 'c') { S.clip = !S.clip; updateClipUI(); }
  else if (k === 'f') focusSelected();
  else if (k === 'h') document.body.classList.toggle('noui');
  else if (k === '?') { const h = $('help'); h.hidden = !h.hidden; }
  else if (k === 'b') setFocusDraw(!FB.drawing);
  else if (k === 'g') { S.glycans = !S.glycans; $('glycansOn').checked = S.glycans; if (scene?.json.illustration) applyCompartments(); }
  else if (k === 'k') addKey();
  else if (k === 'p') ANIM.playing ? stopAnim() : playAnim(false);
  else if (k === 'n') setLabels(S.labelMode === 'off');
  else if (k === 'l') { const order = ['auto', ...(scene?.json.illustration ? ['infection'] : []), 'molecules', 'compartments', 'function', 'structure', 'abundance', 'off']; S.labelMode = order[(order.indexOf(S.labelMode) + 1) % order.length]; $('labelMode').value = S.labelMode; LB.timer = 1; }
  else if (k === 'Escape') {
    if (!$('help').hidden) $('help').hidden = true;
    else if (FB.drawing) setFocusDraw(false);
    else if (FB.box) clearFocusBox();
    else clearSelection();
  }
  else if (k === '/') { e.preventDefault(); setPanel(true); panelGroup('paneInspect'); $('search').focus(); }
  else return;
  if (k.startsWith('Arrow')) e.preventDefault();
});

// ------------------------------------------------------------------------------------------------
// Panel UI
// ------------------------------------------------------------------------------------------------
function panelGroup(id) {
  for (const button of $('panelNav').children) {
    const group=button.getAttribute('aria-controls');
    button.setAttribute('aria-pressed',String(group===id));
    $(group).hidden=group!==id;
  }
  $('panel').scrollTop=0;
  dirty=true;
}
for (const button of $('panelNav').children)
  button.onclick=()=>panelGroup(button.getAttribute('aria-controls'));
function setPanel(open) {
  $('panel').classList.toggle('collapsed', !open);
  dirty = true;
  $('panelToggle').setAttribute('aria-expanded', String(open));
}
$('panelToggle').addEventListener('click', () => setPanel($('panel').classList.contains('collapsed')));
if (window.innerWidth < 700) setPanel(false);

function updateClipUI() {
  const ext = Math.max(clipExtent(),Math.abs(S.clipPos));
  const sl = $('clipPos');
  sl.min = -ext; sl.max = ext; sl.step = 0.5;
  sl.value = S.clipPos;
  $('clipOn').checked = S.clip; $('slabOn').checked = S.slab; $('wholeOn').checked = S.whole; $('clipAxis').value = S.clipAxis;
  $('clipPosVal').textContent = S.clipPos.toFixed(0) + ' nm';
  $('slabTh').max = Math.max(120, S.slabTh, scene?.ctx && cam.dist > S_FAR ? 1500 : 0);
  $('slabTh').value = S.slabTh;
  $('slabThVal').textContent = S.slabTh + ' nm';
  dirty = true;
}
$('clipOn').addEventListener('change', (e) => { S.clip = e.target.checked; updateClipUI(); });
$('slabOn').addEventListener('change', (e) => { S.slab = e.target.checked; if (S.slab) S.clip = true; updateClipUI(); });
$('clipAxis').addEventListener('change', (e) => { S.clipAxis = e.target.value; S.clip = true; updateClipUI(); });
$('clipPos').addEventListener('input', (e) => { S.clipPos = +e.target.value; S.clip = true; updateClipUI(); });
$('slabTh').addEventListener('input', (e) => { S.slabTh = +e.target.value; updateClipUI(); });
$('wholeOn').addEventListener('change', (e) => { S.whole = e.target.checked; updateClipUI(); });
$('turntable').onchange = e => {
  S.turntable = e.target.checked;
  if (S.turntable) S.rock = $('rock').checked = false;
};
$('rock').onchange = e => {
  S.rock = e.target.checked;
  S.rockPhase = 0;
  if (S.rock) S.turntable = $('turntable').checked = false;
};

$('motion').addEventListener('change', (e) => { S.motion = e.target.checked; });
$('lipidsOn').addEventListener('change', (e) => { S.lipids = e.target.checked; });
$('glycansOn').addEventListener('change', (e) => { S.glycans = e.target.checked; if (scene?.json.illustration) applyCompartments(); });
$('styleSel').addEventListener('change', (e) => { setStyle(e.target.value); });
$('lipidDensity').addEventListener('change', (e) => { S.lipidDensity = e.target.value; });
$('quality').value = S.quality;
function chooseQuality(q) {
  if (q === 'cinema' && S.quality !== q && !confirm('Cinema is for dedicated GPUs such as the RTX 3070. Supersampling, full lipids and deeper shadows can use substantial VRAM, slow the browser or cause WebGL context loss. Continue?')) q = S.quality;
  S.quality = $('quality').value = q;
  dirty = true;
}
$('quality').onchange = e => chooseQuality(e.target.value);
$('colorMode').addEventListener('change', (e) => { S.colorMode = e.target.value; updateTypeColors(); });
document.querySelectorAll('[data-preset]').forEach((b) => b.addEventListener('click', () => preset(b.dataset.preset)));
$('infoClose').addEventListener('click', clearSelection);
$('btnFocus').addEventListener('click', focusSelected);
$('btnIsolate').addEventListener('click', () => {
  if (S.selType == null) return;
  S.highlight = S.highlight === S.selType ? -1 : S.selType;
  $('btnIsolate').classList.toggle('on', S.highlight === S.selType);
});
$('statsOn').checked=window.HOLOCYTE_EDITION!=='public';
$('statsOn').addEventListener('change', showStats);
function showStats() { $('stats').hidden = S.simple || !$('statsOn').checked; }
$('btnHideUI').addEventListener('click', () => document.body.classList.add('noui'));
// tap the top-left corner to bring the UI back (phones have no H key)
canvas.addEventListener('pointerdown', (e) => {
  if (document.body.classList.contains('noui') && e.clientX < 60 && e.clientY < 60) document.body.classList.remove('noui');
});

function updateLegend() {
  const el = $('legend');
  let items = [];
  if (S.colorMode === 'type' && scene) { // by type: average color of each compartment's molecules
    const acc = new Map();
    scene.types.forEach((t, i) => {
      if (!scene.typeCount[i] || !t.color || t.comparison || (t.pairedOnly && scene.environment!=='synapse') || (!!t.overview !== !!scene.overview)) return;
      const k = compName(compKeyOf(i));
      const a = acc.get(k) || [0, 0, 0, 0];
      const w = scene.typeCount[i];
      a[0] += t.color[0] * w; a[1] += t.color[1] * w; a[2] += t.color[2] * w; a[3] += w;
      acc.set(k, a);
    });
    items = [...acc.entries()].sort((x, y) => y[1][3] - x[1][3]).slice(0, 10).map(([k, a]) => [k, [a[0] / a[3], a[1] / a[3], a[2] / a[3]]]);
  }
  const lung = scene?.json.illustration === 'lung' && (cam.dist>2400 || inIllustration());
  const map = scene?.environment==='synapse';
  if (S.colorMode==='type' && map) {
    items=cam.dist>1600 ? [['CD8 T cell',[.93,.87,.74]],['Target cell',[.42,.68,.83]]] :
      [['TCR–CD3',[1,.44,.16]],['Target membrane',[.54,.72,.95]],['CD28',[.98,.76,.23]],['CD80',[.79,.51,.91]]];
  } else if (S.colorMode==='type' && (scene?.authored || (scene?.json.illustration && !lung)) && LB.comp?.size) {
    items = [...LB.comp].sort((a,b)=>b[1].n-a[1].n).slice(0,innerWidth<701?4:8)
      .map(([key])=>[compName(key).split(' · ')[0],scene.types.find(t=>(t.crowd||t.localRole?t.gene||t.name:t.display_group||t.compartment)===key)?.color || [.6,.6,.6]]);
  } else if (S.colorMode === 'type' && lung) {
    items = [['ACE2 dimer', 'ACE2 1'], ['Spike', 'Spike trimer'],
             ['Viral RNA', 'Viral RNA'], ['Ribosome', '80S ribosome (human)'],
             ['Secretory membrane', 'Secretory membrane (ERGIC)']].map(([label,name]) =>
      [label, scene.types.find(t => t.name === name)?.color || [.6,.6,.6]]);
  } else if (S.colorMode === 'type' && scene?.receptorColors) {
    items = [['TCR–CD3', [1,.44,.16]], ['CD8α', [.13,.85,.92]]];
  }
  if (S.colorMode === 'compartment') items = scene?.json.compartments?.map(c=>[c.name,c.color]) || Object.entries(COMPARTMENT_COLORS);
  else if (S.colorMode === 'confidence') items = [['≥ 0.9', confColor(0.95)], ['0.7 to 0.9', confColor(0.8)], ['0.5 to 0.7', confColor(0.6)], ['< 0.5 (faded)', confColor(0.3)]];
  else if (S.colorMode === 'category') items = scene.categories.map((c, i) => [c, CATEGORY_PALETTE[i % CATEGORY_PALETTE.length]]);
  if (S.style==='staining') items=scene.channels.filter(([bit])=> S.stains&bit).map(([,name,col])=>[name,col]);
  el.innerHTML = items.map(([k, c]) => `<span title="${esc(k)}"><i style="background:${css(c)}"></i>${esc(k)}</span>`).join('');
  const modeName = S.style==='staining' ? (items.length ? 'Simulated channels' : 'No channels selected') : { type: map ? 'Immune synapse' : (scene?.authored || (scene?.json.illustration && !lung)) ? 'In view' : lung ? 'Infection key' : scene?.receptorColors ? 'In this view' : 'By type (compartment averages)', compartment: 'By compartment', confidence: 'Structure confidence', category: 'Function' }[S.colorMode] || '';
  $('flegend').innerHTML = `<b>${esc(modeName)}</b>` + (S.colorMode==='compartment' && items.length>7 ? items.slice(0,6).map((_,i)=>el.children[i].outerHTML).join('')+'<span>+'+(items.length-6)+' in Inspect</span>' : el.innerHTML);
}
// quick bar: labels on/off, legend on/off, scene switcher (no need to open the panel)
let lastLabelMode = 'auto';
$('infectionLabels').onclick = () => {
  lastLabelMode = S.labelMode === 'infection' ? 'auto' : 'infection';
  setLabels(true);
};
function setLabels(on) {
  if (!on && S.labelMode !== 'off') lastLabelMode = S.labelMode;
  S.labelMode = on ? lastLabelMode : 'off';
  $('labelMode').value = S.labelMode; LB.timer = 1; dirty = true;
  $('qLabels').classList.toggle('on', on); $('qLabels').setAttribute('aria-pressed', String(on));
}
function setLegend(on) {
  $('flegend').hidden = !on;
  $('qLegend').classList.toggle('on', on); $('qLegend').setAttribute('aria-pressed', String(on));
  try { localStorage.setItem('holocyte-legend', on ? '1' : '0'); } catch (e) { /* ignore */ }
}
$('qLabels').addEventListener('click', () => setLabels(S.labelMode === 'off'));
$('qLegend').addEventListener('click', () => setLegend($('flegend').hidden));
$('labelMode').addEventListener('change', () => { $('qLabels').classList.toggle('on', S.labelMode !== 'off'); });
try { setLegend(localStorage.getItem('holocyte-legend') !== '0'); } catch (e) { setLegend(true); }

let resultIdx = [];
function renderResults() {
  if (!scene) return;
  const q = $('search').value.trim().toLowerCase();
  const out = [];
  if (q) {
    for (let t = 0; t < scene.nt && out.length < 40; t++) {
      const ty = scene.types[t];
      const hay = ((ty.name || '') + ' ' + (ty.gene || '') + ' ' + (ty.uniprot || '')).toLowerCase();
      if (hay.includes(q)) out.push(t);
    }
  }
  resultIdx = out;
  $('results').innerHTML = out.map((t) => {
    const ty = scene.types[t];
    return `<button data-t="${t}" role="option"><span class="sw" style="background:${css(ty.color || [0.7, 0.7, 0.7])}"></span>${esc(ty.name)}<small>${esc(ty.gene || '')} · ${scene.typeCount[t]}</small></button>`;
  }).join('');
}
$('search').addEventListener('input', renderResults);
$('btnHelp').addEventListener('click', () => { $('help').hidden = false; });
$('helpClose').addEventListener('click', () => { $('help').hidden = true; });
$('help').addEventListener('click', (e) => { if (e.target.id === 'help') $('help').hidden = true; });
$('search').addEventListener('keydown', (e) => { if (e.key === 'Enter' && resultIdx.length) selectType(resultIdx[0]); });
$('results').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-t]');
  if (b) selectType(+b.dataset.t);
});

// drag and drop, file inputs
let dragDepth = 0;
window.addEventListener('dragenter', (e) => { e.preventDefault(); dragDepth++; $('dropHint').hidden = false; });
window.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; $('dropHint').hidden = true; } });
window.addEventListener('dragover', (e) => e.preventDefault());
window.addEventListener('drop', async (e) => {
  e.preventDefault();
  dragDepth = 0; $('dropHint').hidden = true;
  const items = e.dataTransfer.items;
  const files = [];
  if (items && items.length && items[0].webkitGetAsEntry) {
    const entries = [...items].map((it) => it.webkitGetAsEntry()).filter(Boolean);
    for (const en of entries) await readEntries(en, files);
  } else files.push(...e.dataTransfer.files);
  openScene(() => loadFromFiles(files));
});
for (const id of ['fileInput', 'dirInput']) {
  $(id).addEventListener('change', (e) => { if (e.target.files.length) openScene(() => loadFromFiles(e.target.files)); e.target.value = ''; });
}

// ------------------------------------------------------------------------------------------------
// Start
// ------------------------------------------------------------------------------------------------
resize();
updateCamera(0);
requestAnimationFrame(frame);
// debugging and scripted-capture hook (read-only use is safe; not a stable API)
window.cellviewer = { EASE, WALK, sceneRoutes, startWalk, walkTo, endWalk, setMode, homeView, cam, S, F, FB, STREAM, CT, _dbg: { ids:()=>{readLabelIds();return {w:LB.w,h:LB.h,data:LB.buf.filter((_,i)=>i%4===0),lipid:LIPID_ID};}, lipidPoints, conformer, streamFill },  ctStart: () => ctStart(), ctGo: (i) => ctGo(i), flyToPoint, rayCellHit, molScale, get sceneObj() { return scene; }, preset, selectType, focusSelected, makeFocusBox, clearFocusBox, get scene() { return scene; }, setDirty: () => { dirty = true; }, updateTypeColors };
const params = new URLSearchParams(location.search);
setMode(S.simple, false);
loadFunctions();
loadPlain();
detectRenderServer();
// Scene list (scenes.json) and hash routing: #tcell opens that scene; artifacts only pass a plain #name.
let SCENES = [], ROADMAP = [];
async function loadSceneList() {
  try {
    const r = await fetch('scenes.json', { cache: 'no-cache' });
    if (r.ok) {
      const j = await r.json(); // an array (older builds) or { scenes, roadmap }
      SCENES = (Array.isArray(j) ? j : j.scenes || []).filter((x) => x && x.id && x.path);
      ROADMAP = Array.isArray(j) ? [] : j.roadmap || [];
    }
  } catch (e) { /* single-scene hosting */ }
  const sel = $('sceneSel');
  if (SCENES.length > 1) {
    sel.innerHTML = SCENES.map((x) => `<option value="${esc(x.id)}">${esc(x.name || x.id)}</option>`).join('');
    sel.hidden = false;
  }
  buildCellCards();
  renderRoadmap();
}
function renderRoadmap() { // what is built, and what is queued: visitors can back one through Suggest a cell
  if (!ROADMAP.length) { $('roadSec').hidden = true; return; }
  $('roadSec').hidden = false;
  $('roadList').innerHTML = ROADMAP.map((c, i) => `<div class="roadrow"><div><b>${esc(c.name)}</b><small>${esc(c.why || '')}</small></div><button data-road="${i}" title="Tell us you want this one">Back this</button></div>`).join('');
}
$('roadList').addEventListener('click', (e) => {
  const b = e.target.closest('[data-road]');
  if (!b) return;
  const c = ROADMAP[+b.dataset.road];
  if ($('btnSuggest').hidden) { notice('Suggestions are open on holocyte.austinseamann.com.'); return; }
  $('suggest').hidden = false; $('sgMsg').textContent = '';
  $('sgKind').value = 'cell type'; $('sgName').value = c.name;
  $('sgDetails').value = `Backing a queued cell: ${c.name}.`;
  $('sgUse').focus();
});
function scenePathFor(id) { if (id==='tcr' || id==='tcr6') id='tcell'; const x = SCENES.find((y) => y.id === id); return x ? './' + x.path.replace(/^\.\//, '').replace(/\/?$/, '/') : null; }
function initialScenePath() {
  if (params.get('scene')) return params.get('scene').replace(/\/?$/, '/');
  if (window.HOLOCYTE_SCENE) return scenePathFor(window.HOLOCYTE_SCENE) || './' + String(window.HOLOCYTE_SCENE).replace(/\/?$/, '/');
  const h = location.hash.replace(/^#/, '');
  return scenePathFor(h) || (SCENES[0] ? scenePathFor(SCENES[0].id) : './scene/');
}
function syncSceneSel(path) {
  const norm = (q) => q.replace(/^\.\//, '').replace(/\/?$/, '/');
  const x = SCENES.find((y) => norm(y.path) === norm(path));
  if (x) $('sceneSel').value = x.id;
  showCellName();
}
$('sceneSel').addEventListener('change', (e) => {
  const path = scenePathFor(e.target.value);
  if (!path) return;
  if (CT.on) ctEnd();
  if (WALK.route) endWalk();
  try { history.replaceState(null, '', '#' + e.target.value); } catch (err) { location.hash = e.target.value; }
  clearFocusBox();
  openScene(() => loadFromUrl(path));
});
window.addEventListener('hashchange', () => {
  const path = scenePathFor(location.hash.replace(/^#/, ''));
  if (path && path !== sceneBase) { syncSceneSel(path); clearFocusBox(); openScene(() => loadFromUrl(path)); }
});
loadSceneList().then(() => { syncSceneSel(initialScenePath()); return openScene(() => loadFromUrl(initialScenePath())); }).then(() => {
  maybeShowTour();
  // test hooks via URL, e.g. ?preset=section&color=confidence&q=ultra
  if (!scene) return;
  if (!safeStart && Object.hasOwn(QUALITY,params.get('q'))) { chooseQuality(params.get('q')); }
  if (params.get('color')) { S.colorMode = params.get('color'); $('colorMode').value = S.colorMode; updateTypeColors(); }
  const env = params.get('context');
  if (env) {
    const select = $('surroundings');
    const value = env === '1' ? select.options[1]?.value : env;
    if ([...select.options].some(o => o.value === value)) { select.value = value; changeSurroundings(); }
  }
  if (params.get('labels') === 'infection' && scene.json.illustration) S.labelMode = $('labelMode').value = 'infection';
  if (params.get('preset')) preset(params.get('preset'), true);
  const alias = ['#tcr','#tcr6'].indexOf(location.hash);
  if (params.has('view') || alias>=0) {
    // Previous ACE2 dimer links now point to the combined binding view.
    const requested = Number(params.get('view') || 1)-1;
    const index = scene.json.illustration==='lung' && requested===6 && scene.json.views.length===6 ? 0 : requested;
    const button = scene.featureButtons[alias>=0 ? index*2+alias : index];
    if (button) button.click();
  }
  if (scene.destinations?.has(params.get('organ'))) goCompartment(params.get('organ'));
  if (params.get('dist')) cam.dist = +params.get('dist');
  if (STYLES.includes(params.get('style'))) setStyle(params.get('style'));
  if (params.get('rock') === '1') $('rock').click();
  if (params.has('motion')) S.motion = $('motion').checked = params.get('motion') !== '0';
  if (params.get('pick')) { const i = +params.get('pick'); S.picked = i + 1; showInfo(scene.typeOf[i], i); focusSelected(); cam.anim && (cam.anim.dur = 0.01); }
  if (params.get('noui')) document.body.classList.add('noui');
  const journey=Number(params.get('journey'))-1;
  if (ANIM.routes[journey]) {
    panelGroup('paneAnimate'); setPanel(true);
    $('moviePreset').value='route-'+journey;
    chooseShot();
  }
});

})();
