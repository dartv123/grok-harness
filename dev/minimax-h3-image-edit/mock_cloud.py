"""Mock Comfy Cloud for minimax_h3_image_edit. Usage: mock_cloud.py API_PORT STORE_PORT MODE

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
SAMPLERS = ("euler", "euler_ancestral", "dpmpp_2m", "res_multistep")
SCHEDULERS = ("simple", "normal", "beta", "sgm_uniform")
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
    ks = [nid for nid, n in g.items() if n["class_type"] == "KSampler"]
    if len(ks) != 1:
        return [f"expected exactly one KSampler, found {len(ks)}"]
    ks = ks[0]
    inp = g[ks]["inputs"]
    want = {"steps": 6, "cfg": 1.0, "denoise": 1}
    for k, v in want.items():
        if inp.get(k) != v:
            bad.append(f"KSampler {k} is {inp.get(k)!r}, the distilled model needs {v!r}")
    if inp.get("sampler_name") not in SAMPLERS:
        bad.append(f"sampler '{inp.get('sampler_name')}' is not on Cloud")
    if inp.get("scheduler") not in SCHEDULERS:
        bad.append(f"scheduler '{inp.get('scheduler')}' is not on Cloud")

    pos = link(g, ks, "positive")
    cond = pos[0] if pos and g.get(pos[0], {}).get("class_type") == "MiniMaxH3ImageConditioning" else None
    if not cond:
        return bad + ["KSampler positive is not a MiniMaxH3ImageConditioning"]
    ci = g[cond]["inputs"]
    neg = link(g, ks, "negative")
    if not neg or g.get(neg[0], {}).get("class_type") != "ConditioningZeroOut" \
            or link(g, neg[0], "conditioning") != (cond, 0):
        bad.append("negative is not ConditioningZeroOut of the conditioning")
    if link(g, ks, "latent_image") != (cond, 1):
        bad.append("latent_image is not the conditioning's LATENT output")

    # loaders
    m = link(g, ks, "model")
    seen = 0
    while m and g.get(m[0], {}).get("class_type") == "LoraLoaderModelOnly" and seen < 20:
        lin = g[m[0]].get("inputs", {})
        if not isinstance(lin.get("strength_model"), (int, float)) or not lin.get("lora_name"):
            bad.append(f"LoRA node {m[0]} lacks lora_name/strength_model")
        m, seen = link(g, m[0], "model"), seen + 1
    if not m or g.get(m[0], {}).get("class_type") != "UNETLoader":
        bad.append("KSampler model is not a UNETLoader (directly or through LoraLoaderModelOnly)")
    cl = link(g, cond, "clip")
    cln = g.get(cl[0], {}) if cl else {}
    if cln.get("class_type") != "CLIPLoader" or cln.get("inputs", {}).get("type") != "minimax":
        bad.append("clip is not a CLIPLoader with type minimax")
    v = link(g, cond, "vae")
    if not v or g.get(v[0], {}).get("class_type") != "VAELoader":
        bad.append("conditioning has no VAELoader vae (edits would preserve poorly)")
    d = link(g, "save", "images") if g.get("save", {}).get("class_type") == "SaveImage" else None
    if not d or g.get(d[0], {}).get("class_type") != "VAEDecode":
        bad.append("save does not take a VAEDecode")
    elif link(g, d[0], "vae") != v:
        bad.append("VAEDecode vae differs from the conditioning's")

    # images: contiguous images.image_0..N; image_0 = LoadImage -> scale total px -> multiple 32
    keys = sorted((k for k in ci if k.startswith("images.")), key=lambda k: int(k.rsplit("_", 1)[1]))
    want_keys = [f"images.image_{i}" for i in range(len(keys))]
    if keys != want_keys:
        bad.append(f"image slots are not contiguous from image_0: {keys}")
    snap = None
    for i, k in enumerate(keys):
        src = link(g, cond, k)
        node = g.get(src[0], {}) if src else {}
        if i == 0:
            if node.get("class_type") != "ResizeImageMaskNode" or \
                    node["inputs"].get("resize_type") != "scale to multiple" or \
                    node["inputs"].get("resize_type.multiple") != 32:
                bad.append("image_0 is not snapped to a multiple of 32")
                continue
            snap = src[0]
            s = link(g, snap, "input")
            sn = g.get(s[0], {}) if s else {}
            if sn.get("class_type") != "ResizeImageMaskNode" or \
                    sn["inputs"].get("resize_type") != "scale total pixels" or \
                    not 1 <= sn["inputs"].get("resize_type.megapixels", 0) <= 16:
                bad.append("image_0 is not scaled by total pixels (1..16 MP) first")
                continue
            node = g.get(link(g, s[0], "input")[0], {}) if link(g, s[0], "input") else {}
        name = node.get("inputs", {}).get("image") if node.get("class_type") == "LoadImage" else None
        if name is None:
            bad.append(f"{k} does not come from a LoadImage")
        elif name not in UPLOADS.values():
            bad.append(f"{k} '{name}' was never uploaded")

    # size: GetImageSize of the snapped image 1, or ints that are multiples of 32
    w, h = ci.get("width"), ci.get("height")
    if isinstance(w, list):
        gs = g.get(w[0], {})
        if gs.get("class_type") != "GetImageSize" or link(g, w[0], "image") != (snap, 0) \
                or tuple(w) != (w[0], 0) or tuple(h or ()) != (w[0], 1):
            bad.append("width/height are not GetImageSize 0/1 of the snapped image 1")
    elif not (isinstance(w, int) and isinstance(h, int) and w % 32 == 0 and h % 32 == 0
              and w > 0 and h > 0):
        bad.append(f"width/height {w}x{h} are not positive multiples of 32")
    if not str(ci.get("prompt", "")).strip():
        bad.append("empty prompt")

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
                    "node_errors": {"unet": {"errors": [{"type": "value_not_in_list", "message": "Value not in list", "details": "unet_name: 'nope.safetensors' not in [...]"}], "class_type": "UNETLoader"}}})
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
            img = {"filename": "h3img_00001_.png", "subfolder": "", "type": "output"}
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
            return self.send(200, {
                "UNETLoader": {"input": {"required": {"unet_name": ["COMBO", {"options":
                    ["minimax_h3_image_pruned_int8_convrot.safetensors"]}]}}},
                "LoraLoaderModelOnly": {"input": {"required": {"lora_name": ["COMBO", {"options":
                    ["POV_BJ.safetensors"]}]}}},
                "KSampler": {"input": {"required": {
                    "sampler_name": ["COMBO", {"options": list(SAMPLERS)}],
                    "scheduler": ["COMBO", {"options": list(SCHEDULERS)}]}}}})
        self.send(404, {"code": "nf", "message": "nf"})


class Store(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.headers.get("X-API-Key") or self.headers.get("Authorization"):
            print("LEAK!", file=sys.stderr)
        self.send_response(200); self.send_header("Content-Length", str(len(PNG))); self.end_headers(); self.wfile.write(PNG)


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", STORE_PORT), Store).serve_forever, daemon=True).start()
ThreadingHTTPServer(("127.0.0.1", API_PORT), Api).serve_forever()
