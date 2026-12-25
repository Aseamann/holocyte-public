"""Holocyte PC server: serves the viewer and renders views in Blender Cycles on request.

Full edition only (the public site has no render API). Run on the PC:
    python3 scripts/render_server.py            # http://localhost:8765 and the tailnet

API (JSON):
    GET  /api/ping                 -> {"ok": true, "blender": bool, "queue": n}
    POST /api/render  {view}       -> {"job": id}
    POST /api/render/<id>/delete   -> forget a finished job and delete its files
    POST /api/jobs/clear           -> forget all finished jobs and delete their files
    GET  /api/render/<id>          -> {"status": queued|running|done|error, "progress": 0..1,
                                       "message": str, "image": "/renders/<id>.png"}
    GET  /renders/<id>.png         -> the finished image
The view payload is documented in viewer/README.md ("Render API"); the Blender side is
scripts/blender_render.py --job.
"""
from __future__ import annotations

import base64
import json
import math
import struct
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "viewer"
sys.path.insert(0, str(ROOT / "deploy" / "site"))
from board import Board  # noqa: E402

BOARD = Board(ROOT / "data", VIEWER / "scenes.json")
OUT = ROOT / "renders" / "jobs"
BLENDER = os.environ.get("HOLOCYTE_BLENDER", "/mnt/c/Program Files/Blender Foundation/Blender 5.3/blender.exe")
PORT = int(os.environ.get("PORT", "8765"))
MAX_PIXELS = 3840 * 2160
JOBS: dict[str, dict] = {}
Q: "queue.Queue[str]" = queue.Queue()


def winpath(p: Path) -> str:
    """Blender runs on Windows: give it a \\\\wsl.localhost path when it is a Windows build."""
    if BLENDER.endswith(".exe"):
        return subprocess.run(["wslpath", "-w", str(p)], capture_output=True, text=True).stdout.strip()
    return str(p)


def kill_blender(jid: str):
    """Stop the Blender process of one job (found by the job id in its command line)."""
    if BLENDER.endswith(".exe"):
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='blender.exe'\" | "
              f"Where-Object {{ $_.CommandLine -like '*{jid}*' }} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }}")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, timeout=30, cwd="/mnt/c")
    proc = JOBS.get(jid, {}).get("_proc")
    if proc and proc.poll() is None:
        proc.kill()


def worker():
    while True:
        jid = Q.get()
        job = JOBS[jid]
        if job["status"] == "cancelled":
            Q.task_done()
            continue
        job.update(status="running", message="starting Blender", started=time.time())
        jf = OUT / f"{jid}.json"
        frames = job.get("frames", 0)
        out = OUT / (f"{jid}_movie.mp4" if frames else f"{jid}.png")
        prev = OUT / f"{jid}_preview.png"
        cmd = [BLENDER, "-b", "--factory-startup", "--python-exit-code", "1", "-P", winpath(ROOT / "scripts" / "blender_render.py"), "--",
               "--job", winpath(jf), "--out", winpath(out), "--preview", winpath(prev)]
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 cwd="/mnt/c" if BLENDER.endswith(".exe") else None)
            job["_proc"] = p
            log = []
            final = False
            for line in p.stdout:
                log.append(line)
                if len(log)>24:
                    del log[:12]
                m = re.search(r"Sample (\d+)/(\d+)", line)
                if frames and line.startswith("HOLOCYTE frame "):
                    frame = int(line.split()[-1])
                    job.update(progress=.3+.7*(frame-1)/frames, message=f"frame {frame} of {frames}")
                elif m and final:
                    job["progress"] = 0.3 + 0.7 * int(m.group(1)) / max(1, int(m.group(2)))
                    job["message"] = f"rendering, sample {m.group(1)}/{m.group(2)}"
                elif line.startswith("HOLOCYTE "):
                    msg = line[9:].strip()
                    job["message"] = msg
                    job["progress"] = max(job["progress"], 0.1)
                    if msg == "preview ready" and prev.exists():
                        job["preview"] = f"/renders/{jid}_preview.png"
                        job["progress"] = 0.3
                    if msg == "rendering":
                        final = True
            p.wait()
            if job["status"] == "cancelled":
                pass
            elif frames and p.returncode == 0:
                movie = next(OUT.glob(f"{jid}_movie*.mp4"))
                if movie.stat().st_size < 100:
                    raise ValueError("Blender did not encode a movie")
                movie.replace(OUT / f"{jid}.mp4")
                job.update(status="done", progress=1.0, message="movie ready", video=f"/renders/{jid}.mp4")
            elif not frames and p.returncode == 0 and out.exists():
                job.update(status="done", progress=1.0, message=f"done in {time.time() - job['started']:.0f} s",
                           image=f"/renders/{jid}.png")
            else:
                tail = "".join(log[-12:])
                job.update(status="error", message=f"Blender exited with {p.returncode}: {tail[-600:]}")
        except Exception as e:  # Blender missing, etc.
            job.update(status="error", message=str(e))
        Q.task_done()


def validate(v: dict) -> dict:
    """Keep only known keys with sane values."""
    cam = v.get("camera") or {}
    def vec(x, n=3):
        if not (isinstance(x, list) and len(x) == n and all(isinstance(a, (int, float)) and math.isfinite(a) for a in x)):
            raise ValueError("bad vector")
        return [float(a) for a in x]
    w, h = int(v.get("width", 1920)), int(v.get("height", 1080))
    if w < 64 or h < 64 or w * h > MAX_PIXELS:
        raise ValueError("resolution out of range")
    clip = v.get("clip") or {}
    fb = v.get("focus_box")
    out = {
        "camera": {"position": vec(cam["position"]), "target": vec(cam["target"]), "up": vec(cam["up"]),
                   "fov_deg": float(cam.get("fov_deg", 38.0)), "shift_x": float(cam.get("shift_x", 0.0)),
                   "shift_y": float(cam.get("shift_y", 0.0))},
        "width": w, "height": h,
        "samples": max(8, min(1024, int(v.get("samples", 64)))),
        "lipids": bool(v.get("lipids", True)),
        "style": "goodsell" if v.get("style") == "goodsell" else "realistic",
        "hidden": [int(t) for t in v["hidden"][:4096]] if isinstance(v.get("hidden"), list) else None,
        "clip": {"enabled": bool(clip.get("enabled")), "normal": vec(clip.get("normal", [0, 0, 1])),
                 "range": vec(clip.get("range", [-1e9, 1e9]), 2), "whole_molecules": bool(clip.get("whole_molecules", True))},
        "focus_box": None,
    }
    if fb:
        out["focus_box"] = {"center": vec(fb["center"]), "axes": [vec(a) for a in fb["axes"]],
                            "half": vec(fb["half"]), "detail": "atom" if fb.get("detail", "atom") == "atom" else "residue"}
    scene = str(v.get("scene", "scene")).strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_\-/]{1,80}", scene) or ".." in scene:
        raise ValueError("bad scene")
    sd = (VIEWER / scene).resolve()
    if VIEWER not in sd.parents or not (sd / "scene.json").exists():
        raise ValueError("unknown scene")
    snap = v.get("snapshot")
    if snap:
        # Only known local scene types. Bound the input and the cost of
        # expanding repeated instances before accepting a job into the queue.
        types = json.loads((sd / "scene.json").read_text())["types"]
        def rows(name, fmt, cap):
            raw = base64.b64decode(snap[name], validate=True)
            if len(raw) > struct.calcsize(fmt) * cap:
                raise ValueError("snapshot too large")
            for row in struct.iter_unpack(fmt, raw):
                if not all(math.isfinite(x) for x in row) or max(map(abs, row[:3])) > 1e6:
                    raise ValueError("invalid snapshot coordinates")
                yield row
        cost = 0
        for row in rows("instances", "<8f", 90000):
            t = int(row[7])
            if t != row[7] or not 0 <= t < len(types) or abs(sum(x*x for x in row[3:7])-1) > .01:
                raise ValueError("invalid snapshot transform")
            cost += types[t]["sphere_count"]
            if cost > 10000000:
                raise ValueError("too many spheres, try a closer view")
        for row in rows("heads", "<4f", 400000):
            if not 0 <= row[3] <= 0xffffff:
                raise ValueError("invalid lipid color")
        radius = float(snap["radius"])
        cut = snap["cut"]
        if not 0 < radius <= 2000 or not isinstance(cut, list) or len(cut) > len(types) or not all(
                isinstance(t, int) and 0 <= t < len(types) for t in cut):
            raise ValueError("invalid snapshot bounds")
        out["snapshot"] = dict(instances=snap["instances"], heads=snap["heads"], center=vec(snap["center"]),
                               radius=radius, cut=cut, loop=bool(snap.get("loop")))
    if "frames" in v:
        frames = v["frames"]
        if not isinstance(frames, list) or not 2 <= len(frames) <= 360 or w%2 or h%2:
            raise ValueError("Expected 2 to 360 camera frames and even dimensions")
        if not 1 <= out["camera"]["fov_deg"] < 175 or out["samples"]>256:
            raise ValueError("Invalid movie settings")
        out["frames"] = []
        for frame in frames:
            eye, target = vec(frame["position"]), vec(frame["target"])
            if max(map(abs,eye+target))>1e7 or math.hypot(eye[0]-target[0],eye[2]-target[2])<.001:
                raise ValueError("Invalid movie camera")
            out["frames"].append(dict(position=eye,target=target,up=[0,1,0]))
    out["scene_dir"] = winpath(sd)
    return out


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(VIEWER), **k)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def json(self, code: int, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/ping":
            return self.json(200, {"ok": True, "blender": Path(BLENDER).exists(), "queue": Q.qsize(),
                                   "edition": "full", "snapshot": True, "movies": True})
        m = re.fullmatch(r"/api/render/([a-f0-9]{12})", path)
        if m:
            j = JOBS.get(m.group(1))
            return self.json(200, {k: j[k] for k in ("status", "progress", "message", "image", "preview") if k in j}) if j \
                else self.json(404, {"error": "no such job"})
        if path == "/api/jobs":
            jobs = sorted(JOBS.items(), key=lambda kv: -kv[1].get("created", 0))[:20]
            return self.json(200, [{"job": k, **{f: v[f] for f in ("status", "progress", "message", "image", "video", "frames", "preview", "scene", "created", "size")
                                                if f in v}} for k, v in jobs])
        m = re.fullmatch(r"/renders/([a-f0-9]{12}\.mp4|[a-f0-9]{12}(?:_preview)?\.png)", path)
        if m:
            f = OUT / m.group(1)
            if not f.exists():
                return self.json(404, {"error": "not ready"})
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4" if f.suffix==".mp4" else "image/png")
            self.send_header("Content-Length", str(f.stat().st_size))
            self.end_headers()
            with f.open("rb") as stream:
                shutil.copyfileobj(stream,self.wfile)
            return
        if path == "/api/board":
            return self.json(200, BOARD.public(self.client_address[0]))
        part = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
        f = Path(self.translate_path(self.path)) if part else None
        if part and f.is_file() and int(part[1]) <= int(part[2]) and int(part[1]) < f.stat().st_size:
            size = f.stat().st_size      # one protein's backbone is a small slice of a large file
            a, b = int(part[1]), min(int(part[2]), size - 1)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(str(f)))
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.send_header("Content-Length", str(b - a + 1))
            self.end_headers()
            with f.open("rb") as stream:
                stream.seek(a)
                self.wfile.write(stream.read(b - a + 1))
            return
        return super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/requests":
            n = min(int(self.headers.get("Content-Length") or 0), 8192)
            ip = self.client_address[0]
            code, msg = store_request(ROOT / "data" / "requests.jsonl", ip, self.rfile.read(n), BOARD)
            return self.json(code, {"message": msg, **BOARD.public(ip)})
        if path == "/api/back":
            n = min(int(self.headers.get("Content-Length") or 0), 512)
            return self.json(*BOARD.back(self.client_address[0], self.rfile.read(n)))
        if path == "/api/jobs/clear":  # forget finished jobs and delete their files (PNGs, view JSON) from this PC
            keep = {k for k, v in JOBS.items() if v["status"] in ("queued", "running")}
            for k in [k for k in JOBS if k not in keep]:
                JOBS.pop(k, None)
            n = 0
            if OUT.exists():
                for f in OUT.iterdir():
                    jid = f.name[:12]
                    if f.is_file() and re.fullmatch(r"[a-f0-9]{12}", jid) and jid not in keep:
                        try:
                            f.unlink()
                            n += 1
                        except OSError:
                            pass
            return self.json(200, {"cleared_files": n, "active": len(keep)})
        m = re.fullmatch(r"/api/render/([a-f0-9]{12})/delete", path)
        if m:
            j = JOBS.get(m.group(1))
            if j and j["status"] in ("queued", "running"):
                return self.json(409, {"error": "cancel it first"})
            JOBS.pop(m.group(1), None)
            for f in OUT.glob(f"{m.group(1)}*"):
                try:
                    f.unlink()
                except OSError:
                    pass
            return self.json(200, {"deleted": m.group(1)})
        m = re.fullmatch(r"/api/render/([a-f0-9]{12})/cancel", path)
        if m:
            j = JOBS.get(m.group(1))
            if not j:
                return self.json(404, {"error": "no such job"})
            if j["status"] in ("queued", "running"):
                was = j["status"]
                j.update(status="cancelled", message="cancelled")
                if was == "running":
                    threading.Thread(target=kill_blender, args=(m.group(1),), daemon=True).start()
            return self.json(200, {"status": j["status"]})
        if path != "/api/render":
            return self.json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 1 or n > 12 * 1024 * 1024:
                return self.json(413, {"error": "render request exceeds 12 MiB"})
            view = validate(json.loads(self.rfile.read(n)))
        except Exception as e:
            return self.json(400, {"error": f"bad request: {e}"})
        if Q.qsize() >= 8:
            return self.json(429, {"error": "render queue is full"})
        jid = secrets.token_hex(6)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{jid}.json").write_text(json.dumps(view))
        JOBS[jid] = {"status": "queued", "progress": 0.0, "message": f"queued ({Q.qsize()} ahead)",
                     "created": time.time(), "scene": view["scene_dir"].replace("\\", "/").rstrip("/").split("/")[-1],
                     "size": f"{view['width']}x{view['height']}"}
        JOBS[jid]["frames"]=len(view.get("frames",[]))
        Q.put(jid)
        return self.json(200, {"job": jid})

    def log_message(self, fmt, *args):
        if "/api/render/" not in (args[0] if args else ""):
            sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))


# ---------------------------------------------------------------- requests ("suggest a cell")
REQ_KINDS = {"organism", "cell type", "tissue", "structure", "feature", "other"}
REQ_LOG: dict[str, list] = {}


def store_request(path, ip: str, raw: bytes, board=None):
    """Validate one suggestion and append it to a JSONL file. Returns (status, message)."""
    now = time.time()
    hits = [t for t in REQ_LOG.get(ip, []) if now - t < 3600]
    day = sum(1 for v in REQ_LOG.values() for t in v if now - t < 86400)
    if len(hits) >= 6 or day >= 300:
        return 429, "Thanks! That is plenty for now; try again later."
    try:
        d = json.loads(raw.decode("utf-8"))
        assert isinstance(d, dict)
    except Exception:
        return 400, "Could not read the request."
    if d.get("website"):  # honeypot field, invisible to people
        return 200, "Thanks!"
    kind = str(d.get("kind", "other")).strip().lower()
    name = " ".join(str(d.get("name", "")).split())[:120]
    if kind not in REQ_KINDS or len(name) < 2:
        return 400, "Please name what you would like to see."
    rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "kind": kind, "name": name,
           "details": str(d.get("details", ""))[:2000], "use": str(d.get("use", ""))[:600],
           "contact": str(d.get("contact", ""))[:200], "scene": str(d.get("scene", ""))[:80],
           "viewer": str(d.get("viewer", ""))[:20], **({"by": board.key(ip)} if board else {})}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 5_000_000:
        return 507, "The suggestion box is full; please tell Austin directly."
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    REQ_LOG.setdefault(ip, []).append(now)
    return 200, board.said(name, kind) if board else "Thanks! Your suggestion was saved."


def load_past_jobs():
    """Jobs from earlier runs of this server stay listed (and clearable) after a restart."""
    if not OUT.exists():
        return
    for f in OUT.glob("*.json"):
        jid = f.stem
        if not re.fullmatch(r"[a-f0-9]{12}", jid) or jid in JOBS:
            continue
        try:
            view = json.loads(f.read_text())
        except Exception:
            continue
        frames=len(view.get("frames",[]))
        done = (OUT / (f"{jid}.mp4" if frames else f"{jid}.png")).exists()
        prev = (OUT / f"{jid}_preview.png").exists()
        JOBS[jid] = {"status": "done" if done else "cancelled", "progress": 1.0 if done else 0.0,
                     "message": "done" if done else "interrupted", "created": f.stat().st_mtime,
                     "scene": str(view.get("scene_dir", "scene")).replace("\\", "/").rstrip("/").split("/")[-1],
                     "size": f"{view.get('width')}x{view.get('height')}"}
        JOBS[jid]["frames"]=frames
        if done and frames:
            JOBS[jid]["video"] = f"/renders/{jid}.mp4"
        elif done:
            JOBS[jid]["image"] = f"/renders/{jid}.png"
        if prev:
            JOBS[jid]["preview"] = f"/renders/{jid}_preview.png"


def main():
    load_past_jobs()
    threading.Thread(target=worker, daemon=True).start()
    print(f"Holocyte PC server on :{PORT} (viewer {VIEWER}, Blender {'found' if Path(BLENDER).exists() else 'MISSING'})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
