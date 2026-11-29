#!/usr/bin/env python3
"""MiniMax-H3-Image edit runner for ComfyUI (stdlib only).

Takes the official `image_minimax_h3_image_edit` template exported in API
format ("Export (API)"), patches it by following links (not node ids),
uploads images, submits, polls, and downloads results.

Examples
  python h3_edit.py --server http://127.0.0.1:8188 --workflow workflow_api.json \
      --image src.png --prompt-file caption.txt --mode agent --seed 42 --out out
  python h3_edit.py ... --ref a.png --ref b.png --megapixels 4 --dry-run
"""
import argparse, json, mimetypes, os, random, sys, time, uuid
import urllib.request, urllib.parse, urllib.error

# ---------------------------------------------------------------- graph utils

def is_link(v):
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)

def by_class(wf, cls):
    return [nid for nid, n in wf.items() if n.get("class_type") == cls]

def one(wf, cls):
    ids = by_class(wf, cls)
    if len(ids) != 1:
        sys.exit(f"expected exactly one {cls}, found {len(ids)}: {ids}")
    return ids[0]

def src(wf, nid, key):
    v = wf[nid]["inputs"].get(key)
    return v[0] if is_link(v) else None

def image_slot_keys(inputs, prefix):
    """Return sorted (index, key) for keys like 'images.image_1' / 'images.image1'."""
    out = []
    for k in inputs:
        if k.startswith(prefix):
            tail = k[len(prefix):].lstrip("_")
            if tail.isdigit():
                out.append((int(tail), k))
    return sorted(out)

def next_key(existing, prefix, sep):
    n = max([i for i, _ in existing], default=0) + 1
    return f"{prefix}{sep}{n}" if sep else f"{prefix}{n}"

def new_id(wf):
    return str(max(int(k) for k in wf if k.isdigit()) + 1)

OUTPUT_CLASSES = {"SaveImage", "PreviewAny", "PreviewImage", "ImageCompare"}

def prune(wf):
    """Drop nodes not reachable (upstream) from output nodes."""
    keep, stack = set(), [k for k, n in wf.items() if n["class_type"] in OUTPUT_CLASSES]
    while stack:
        k = stack.pop()
        if k in keep:
            continue
        keep.add(k)
        stack += [v[0] for v in wf[k]["inputs"].values() if is_link(v)]
    for k in list(wf):
        if k not in keep:
            del wf[k]

# ---------------------------------------------------------------- http

class Comfy:
    def __init__(self, base, headers):
        self.base = base.rstrip("/")
        self.headers = headers

    def _req(self, path, data=None, ctype=None):
        req = urllib.request.Request(self.base + path, data=data, headers=dict(self.headers))
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            sys.exit(f"HTTP {e.code} on {path}: {e.read().decode(errors='replace')[:2000]}")

    def upload(self, path):
        boundary = uuid.uuid4().hex
        name = os.path.basename(path)
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            blob = f.read()
        body = b"".join([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
            f"Content-Type: {mime}\r\n\r\n".encode(), blob, b"\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n".encode(),
            f"--{boundary}--\r\n".encode()])
        r = json.loads(self._req("/upload/image", body, f"multipart/form-data; boundary={boundary}"))
        return f"{r['subfolder']}/{r['name']}" if r.get("subfolder") else r["name"]

    def submit(self, wf):
        body = json.dumps({"prompt": wf, "client_id": uuid.uuid4().hex}).encode()
        r = json.loads(self._req("/prompt", body, "application/json"))
        if r.get("node_errors"):
            sys.exit("node_errors: " + json.dumps(r["node_errors"], indent=2))
        return r["prompt_id"]

    def wait(self, pid, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            h = json.loads(self._req(f"/history/{pid}"))
            if pid in h:
                st = h[pid].get("status", {})
                if st.get("status_str") == "error":
                    sys.exit("execution error: " + json.dumps(st.get("messages", []))[:3000])
                if st.get("completed", True):
                    return h[pid]
            time.sleep(2)
        sys.exit(f"timeout after {timeout}s (prompt_id {pid})")

    def fetch(self, img):
        q = urllib.parse.urlencode({k: img.get(k, "") for k in ("filename", "subfolder", "type")})
        return self._req(f"/view?{q}")

# ---------------------------------------------------------------- patching

def patch(wf, a, uploaded_src, uploaded_refs):
    cond = one(wf, "MiniMaxH3ImageConditioning")
    ks = one(wf, "KSampler")
    sw = one(wf, "ComfySwitchNode")
    ci = wf[cond]["inputs"]

    # sanity: fixed sampler settings
    ki = wf[ks]["inputs"]
    ki.update({"steps": 6, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0})
    ki["seed"] = a.seed
    if not is_link(ci.get("vae")):
        print("WARNING: VAE not connected to conditioning; edits will preserve poorly", file=sys.stderr)

    # source image: walk back from conditioning image slot to LoadImage
    slots = image_slot_keys(ci, "images.image")
    linked = [(i, k) for i, k in slots if is_link(ci[k])]
    if not linked:
        sys.exit("no image connected to MiniMaxH3ImageConditioning")
    _, src_key = linked[0]
    node, resize_ids = ci[src_key][0], []
    while wf[node]["class_type"] != "LoadImage":
        if wf[node]["class_type"] == "ResizeImageMaskNode":
            resize_ids.append(node)
        nxt = next((v[0] for v in wf[node]["inputs"].values() if is_link(v)), None)
        if nxt is None:
            sys.exit(f"could not trace {src_key} back to LoadImage")
        node = nxt
    wf[node]["inputs"]["image"] = uploaded_src

    # megapixels on the 'scale total pixels' resize
    if a.megapixels:
        hit = False
        for rid in resize_ids:
            for k, v in wf[rid]["inputs"].items():
                if "megapixel" in k.lower() and not is_link(v):
                    wf[rid]["inputs"][k] = a.megapixels; hit = True
        if not hit:
            print("WARNING: megapixels input not found on resize nodes; inspect workflow", file=sys.stderr)

    # explicit size overrides GetImageSize links
    if a.size:
        w, h = (int(x) for x in a.size.lower().split("x"))
        if w % 32 or h % 32:
            sys.exit("--size must be multiples of 32")
        ci["width"], ci["height"] = w, h

    # references: add LoadImage nodes, wire into next free slots (cond + PE)
    pe_id = by_class(wf, "TextGenerateV2")
    pe = pe_id[0] if pe_id else None
    for ref in uploaded_refs:
        nid = new_id(wf)
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": ref},
                   "_meta": {"title": f"Ref {ref}"}}
        src_idx = int(src_key.rsplit("image", 1)[1].lstrip("_"))
        free = [k for i, k in image_slot_keys(ci, "images.image") if i > src_idx and not is_link(ci[k])]
        key = free[0] if free else next_key(image_slot_keys(ci, "images.image"), "images.image", "_")
        ci[key] = [nid, 0]
        if pe and a.mode == "pe":
            pi = wf[pe]["inputs"]
            pslots = image_slot_keys(pi, "images.image")
            pfree = [k for _, k in pslots if not is_link(pi[k])]
            pi[pfree[0] if pfree else next_key(pslots, "images.image", "")] = [nid, 0]

    # prompt routing via the Switch
    instr = src(wf, sw, "on_false")
    toggle = src(wf, sw, "switch")
    if instr is None:
        sys.exit("Switch.on_false is not linked to an instruction node")
    text = open(a.prompt_file, encoding="utf-8").read().strip() if a.prompt_file else a.prompt
    if not text:
        sys.exit("empty prompt")
    if a.mode == "pe" and a.aspect:
        text += f"\nUser Aspect Ratio Selection: {a.aspect}"
    wf[instr]["inputs"]["value"] = text
    use_pe = a.mode == "pe"
    if toggle is not None:
        wf[toggle]["inputs"]["value"] = use_pe
    else:
        wf[sw]["inputs"]["switch"] = use_pe

    if not use_pe:
        # bypass the PE branch entirely so its 9B model never loads
        wf[sw]["inputs"]["on_true"] = [instr, 0]
        prune(wf)

    for sid in by_class(wf, "SaveImage"):
        wf[sid]["inputs"]["filename_prefix"] = a.prefix
    return text

# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", default=os.environ.get("COMFY_URL", "http://127.0.0.1:8188"))
    p.add_argument("--header", action="append", default=[], help="'Name: value', repeatable")
    p.add_argument("--workflow", required=True, help="API-format export of the H3 edit template")
    p.add_argument("--image", required=True, help="<Picture 1>, the canvas being edited")
    p.add_argument("--ref", action="append", default=[], help="<Picture 2..N> in order")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--prompt"); g.add_argument("--prompt-file")
    p.add_argument("--mode", choices=["agent", "pe", "raw"], default="agent")
    p.add_argument("--aspect", help="pe mode only: e.g. 16:9 or adaptive")
    p.add_argument("--megapixels", type=float, help="4 for drafts, 16 for finals")
    p.add_argument("--size", help="WxH override, multiples of 32")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--prefix", default="h3_edit")
    p.add_argument("--out", default="./h3_out")
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    if len(a.ref) > 15:
        sys.exit("max 16 images total")
    a.seed = a.seed if a.seed is not None else random.randint(0, 2**48)

    wf = json.load(open(a.workflow))
    if "nodes" in wf:
        sys.exit("this is a UI-format workflow; use ComfyUI 'Export (API)'")
    headers = dict(h.split(":", 1) for h in a.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()}
    c = Comfy(a.server, headers)

    if a.dry_run:
        up_src, up_refs = os.path.basename(a.image), [os.path.basename(r) for r in a.ref]
    else:
        up_src, up_refs = c.upload(a.image), [c.upload(r) for r in a.ref]
    text = patch(wf, a, up_src, up_refs)

    if a.dry_run:
        print(json.dumps(wf, indent=2)); return

    pid = c.submit(wf)
    print(f"queued {pid} seed={a.seed}", file=sys.stderr)
    hist = c.wait(pid, a.timeout)
    os.makedirs(a.out, exist_ok=True)
    files, pe_text = [], None
    for nid, o in hist.get("outputs", {}).items():
        for img in o.get("images", []):
            if img.get("type") != "output":
                continue
            path = os.path.join(a.out, img["filename"])
            with open(path, "wb") as f:
                f.write(c.fetch(img))
            files.append(path)
        if "text" in o and a.mode == "pe":
            pe_text = o["text"]
    meta = {"prompt_id": pid, "seed": a.seed, "mode": a.mode, "size": a.size,
            "megapixels": a.megapixels, "image": a.image, "refs": a.ref,
            "prompt": text, "pe_output": pe_text, "files": files}
    with open(os.path.join(a.out, f"run_{pid}.json"), "w") as f:
        json.dump(meta, f, indent=2)
    print(json.dumps(meta, indent=2))

if __name__ == "__main__":
    main()
