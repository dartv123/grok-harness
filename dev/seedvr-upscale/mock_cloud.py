"""Mock Comfy Cloud for seedvr_upscale. Usage: mock_cloud.py API_PORT STORE_PORT MODE

MODE: ok | fail | slow | badnode | badupload
Prints `UPLOAD:` for each real upload, so a test can see when a file was reused instead.
Prints `LEAK!` to stderr if the API key is ever sent to the storage host, and
`BADGRAPH:` if a submitted graph does not wire up the way the harness promises.
"""
import hashlib, json, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

API_PORT, STORE_PORT = int(sys.argv[1]), int(sys.argv[2])
MODE = sys.argv[3]
JOBS, UPLOADS, ASSETS = {}, {}, []
DIT_MODELS = ("seedvr2_ema_3b-Q4_K_M.gguf", "seedvr2_ema_7b-Q4_K_M.gguf", "seedvr2_ema_7b_sharp-Q4_K_M.gguf", "seedvr2_ema_7b_fp16.safetensors")
COLORS = ("lab", "wavelet", "wavelet_adaptive", "hsv", "adain", "none")
PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 4096


def link(g, nid, slot):
    """(node, output) of nid's input slot, or None when it is not a link."""
    v = g.get(nid, {}).get("inputs", {}).get(slot)
    return tuple(v) if isinstance(v, list) and len(v) == 2 else None


def uploaded(g, lid):
    """The cloud name behind a LoadImage node id, or None when it is not one."""
    node = g.get(lid, {})
    if node.get("class_type") != "LoadImage":
        return None
    return node.get("inputs", {}).get("image")


def check_graph(g):
    """Return a list of problems; empty means the graph looks right."""
    bad = []
    ups = [nid for nid, n in g.items() if n["class_type"] == "SeedVR2VideoUpscaler"]
    if len(ups) != 1:
        return [f"expected exactly one SeedVR2VideoUpscaler, found {len(ups)}"]
    u = ups[0]
    ui = g[u]["inputs"]
    d = link(g, u, "dit")
    if not d or g.get(d[0], {}).get("class_type") != "SeedVR2LoadDiTModel":
        bad.append("dit is not a SeedVR2LoadDiTModel")
    elif g[d[0]]["inputs"].get("model") not in DIT_MODELS:
        bad.append(f"DiT model '{g[d[0]]['inputs'].get('model')}' is not on Cloud")
    v = link(g, u, "vae")
    if not v or g.get(v[0], {}).get("class_type") != "SeedVR2LoadVAEModel":
        bad.append("vae is not a SeedVR2LoadVAEModel")
    src = link(g, u, "image")
    node = g.get(src[0], {}) if src else {}
    name = node.get("inputs", {}).get("image") if node.get("class_type") == "LoadImage" else None
    if name is None:
        bad.append("image does not come from a LoadImage")
    elif name not in UPLOADS.values():
        bad.append(f"image '{name}' was never uploaded")
    if ui.get("batch_size") != 1:
        bad.append("batch_size must be 1 for a single image")
    if ui.get("color_correction") not in COLORS:
        bad.append(f"color_correction '{ui.get('color_correction')}' is not valid")
    if not (isinstance(ui.get("seed"), int) and 0 <= ui["seed"] <= 4294967295):
        bad.append("seed is outside 0..4294967295")
    for k in ("input_noise_scale", "latent_noise_scale"):
        if not 0 <= ui.get(k, 0) <= 1:
            bad.append(f"{k} outside 0..1")
    res = ui.get("resolution")
    if isinstance(res, int):
        if not 16 <= res <= 16384 or res % 2:
            bad.append(f"resolution {res} is not an even 16..16384")
    else:
        # shortest edge x factor chain on the same LoadImage
        t = g.get(res[0], {}) if isinstance(res, list) else {}
        if t.get("class_type") != "SimpleMath+" or t["inputs"].get("value") != "a*b":
            bad.append("resolution is neither an int nor SimpleMath+ a*b")
        else:
            f = link(g, res[0], "b")
            fv = g.get(f[0], {}).get("inputs", {}).get("value") if f else None
            if not (isinstance(fv, (int, float)) and 1 <= fv <= 8):
                bad.append("factor is not a PrimitiveFloat 1..8")
            e = link(g, res[0], "a")
            iff = g.get(e[0], {}) if e else {}
            if iff.get("class_type") != "LayerUtility: If ":
                bad.append("shortest edge is not picked by LayerUtility: If")
            else:
                c = link(g, e[0], "if_condition")
                cmpn = g.get(c[0], {}) if c else {}
                s_t, s_f = link(g, e[0], "when_TRUE"), link(g, e[0], "when_FALSE")
                gs = s_t[0] if s_t else None
                if cmpn.get("class_type") != "ImpactCompare" or cmpn["inputs"].get("cmp") != "a <= b":
                    bad.append("the edge compare is not ImpactCompare a <= b")
                if not (s_t and s_f and s_t == (gs, 0) and s_f == (gs, 1)
                        and g.get(gs, {}).get("class_type") == "GetImageSize"
                        and link(g, gs, "image") == src):
                    bad.append("shortest edge is not GetImageSize width/height of the input image")
    sv = g.get("save", {})
    if sv.get("class_type") != "SaveImage" or link(g, "save", "images") != (u, 0):
        bad.append("save is not a SaveImage of the upscaler output")
    for nid, n in g.items():  # every link must resolve
        for k, val in n["inputs"].items():
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str) and val[0] not in g:
                bad.append(f"{nid}.{k} links to missing node {val[0]}")
    return bad


def parse_multipart(ctype, raw):
    boundary = ctype.split("boundary=")[1].encode()
    fields, files = {}, {}
    for part in raw.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, _, body = part.partition(b"\r\n\r\n")
        body = body[:-2] if body.endswith(b"\r\n") else body
        head = head.decode("utf-8", "replace")
        name = head.split('name="')[1].split('"')[0]
        if 'filename="' in head:
            files[name] = (head.split('filename="')[1].split('"')[0], body)
        else:
            fields[name] = body.decode()
    return fields, files


class Api(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, obj=None, headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items(): self.send_header(k, v)
        body = json.dumps(obj).encode() if obj is not None else b""
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def auth(self):
        if self.headers.get("X-API-Key") != "sk-test-1234":
            self.send(401, {"code": "unauthorized", "message": "bad key"}); return False
        return True

    def do_POST(self):
        if not self.auth(): return
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/upload/image":
            if MODE == "badupload":
                return self.send(413, {"message": "file too large"})
            fields, files = parse_multipart(self.headers["Content-Type"], raw)
            if "image" not in files or fields.get("type") != "input":
                return self.send(400, {"message": "bad upload form"})
            fname, content = files["image"]
            name = hashlib.sha256(content).hexdigest() + "." + fname.rsplit(".", 1)[-1]
            UPLOADS[fname] = name
            ASSETS.append({"name": fname, "size": len(content), "hash": name, "loader_path": name,
                           "tags": ["input"]})
            print(f"UPLOAD: {fname} -> {name}", file=sys.stderr)
            return self.send(200, {"name": name, "subfolder": "", "type": "input"})
        body = json.loads(raw)
        if self.path == "/api/prompt":
            if MODE == "badnode":
                return self.send(400, {"error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation", "details": ""},
                    "node_errors": {"dit": {"errors": [{"type": "value_not_in_list", "message": "Value not in list", "details": "model: 'nope.gguf' not in [...]"}], "class_type": "SeedVR2LoadDiTModel"}}})
            problems = check_graph(body["prompt"])
            if problems:
                print("BADGRAPH:", "; ".join(problems), file=sys.stderr)
                return self.send(400, {"error": {"message": "mock: " + "; ".join(problems)}})
            pid = str(uuid.uuid4()); JOBS[pid] = {"t": time.time()}
            return self.send(200, {"prompt_id": pid, "number": 1, "node_errors": {}})
        if self.path == "/api/queue":
            return self.send(200, {})
        self.send(404, {"code": "nf", "message": "nf"})

    def do_HEAD(self):
        if not self.auth(): return
        u = urlsplit(self.path)
        if u.path.startswith("/api/assets/hash/"):
            name = u.path.rsplit("/", 1)[-1]
            return self.send(200 if any(x["hash"] == name for x in ASSETS) else 404)
        self.send(404)

    def do_GET(self):
        if not self.auth(): return
        u = urlsplit(self.path); q = parse_qs(u.query); parts = u.path.split("/")
        if u.path.startswith("/api/job/") and u.path.endswith("/status"):
            pid = parts[3]; j = JOBS.get(pid)
            if not j: return self.send(404, {"code": "nf", "message": "job not found"})
            age = time.time() - j["t"]
            st = "pending" if age < 1 else "in_progress" if (age < 4 or MODE == "slow") else ("error" if MODE == "fail" else "completed")
            return self.send(200, {"id": pid, "status": st, "created_at": "x", "updated_at": "x", "error_message": "CUDA OOM" if st == "error" else None})
        if u.path.startswith("/api/jobs/"):
            pid = parts[3]
            if MODE == "fail":
                return self.send(200, {"id": pid, "status": "failed", "create_time": 0, "update_time": 0,
                    "execution_error": {"node_id": "sampler", "node_type": "KSampler", "exception_type": "torch.OutOfMemoryError", "exception_message": "CUDA out of memory", "traceback": ["x"] * 50}})
            img = {"filename": "seedvr_00001_.png", "subfolder": "", "type": "output"}
            return self.send(200, {"id": pid, "status": "completed", "create_time": 0, "update_time": 0, "workflow": {"big": "x" * 50000},
                "outputs": {"save": {"images": [img], "animated": [False]}}})
        if u.path == "/api/assets":
            want = q.get("name_contains", [""])[0].lower()
            hits = [x for x in ASSETS if want in x["name"].lower()]
            return self.send(200, {"assets": hits, "total": len(hits), "has_more": False})
        if u.path == "/api/view":
            if not q.get("filename", [""])[0].endswith(".png"):
                return self.send(404, {"code": "nf", "message": "not a png"})
            return self.send(302, None, {"Location": f"http://127.0.0.1:{STORE_PORT}/bucket/{q['filename'][0]}?sig=abc"})
        if u.path == "/api/object_info":
            return self.send(200, {"SeedVR2LoadDiTModel": {"input": {"required": {
                "model": ["COMBO", {"options": list(DIT_MODELS)}]}}}})
        self.send(404, {"code": "nf", "message": "nf"})


class Store(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.headers.get("X-API-Key") or self.headers.get("Authorization"):
            print("LEAK!", file=sys.stderr)
        self.send_response(200); self.send_header("Content-Length", str(len(PNG))); self.end_headers(); self.wfile.write(PNG)


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", STORE_PORT), Store).serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", API_PORT), Api).serve_forever()
