#!/usr/bin/env python3
"""minimax_h3_image_edit - submit a MiniMax-H3-Image edit (or text-to-image) to Comfy Cloud.

Uploads up to 10 reference images (<Picture 1> is the image being edited), submits the job,
downloads the PNG. Python 3.10+ stdlib only (plus skills/_shared/comfy_cloud.py from this
repo). Prints a short `key: value` block.

The model is CFG-distilled: 6 steps, CFG 1 and no negative prompt are fixed. The sampler and
scheduler default to euler/simple and can be changed. --lora stacks model-only LoRAs.

Exit codes: 0 completed | 1 job failed/cancelled or workflow rejected (HTTP 400)
            2 network/server/stall error | 3 usage, key, credits or auth error
            4 still pending (use --resume <prompt_id>)
"""
import argparse
import json
import math
import os
import random
import re
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "_shared"))
import comfy_cloud as cc  # noqa: E402
from comfy_cloud import Fail, emit  # noqa: E402

VERSION = "1.2.0"
OUT_SUBDIR = "minimax-h3-image-edit"  # default --out: see comfy_cloud.default_out()

# ---------------------------------------------------------------- baked config
# From dev/minimax-h3-image-edit/source_workflow.json (Comfy's image_minimax_h3_image_edit).
UNET = "minimax_h3_image_pruned_int8_convrot.safetensors"
TEXT_ENCODER = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"  # CLIPLoader type minimax
VAE = "minimax_h3_image_vae_fp16.safetensors"
STEPS, CFG = 6, 1.0  # distilled: don't change
DEFAULT_SAMPLER, DEFAULT_SCHEDULER = "euler", "simple"
DEFAULT_MEGAPIXELS = 4.0     # the model is tuned around 2048x2048
MP_MIN, MP_MAX = 1.0, 16.0   # Cloud's resize nodes stop at 16 MP
MP_UNIT = 1024 * 1024        # 1 MP = 1024x1024, as ResolutionSelector counts it
MULTIPLE = 32                # the conditioning node's width/height step
MAX_REFS = 10                # image_0..image_9 (two-digit slot names would sort ambiguously)
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_PROMPT_CHARS = 16000     # about the model's 4096-token limit
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

# kind -> [(node class, input field)], first one present in /api/object_info wins
LIST_KINDS = {
    "model": [("UNETLoader", "unet_name")],
    "lora": [("LoraLoaderModelOnly", "lora_name"), ("LoraLoader", "lora_name")],
    "sampler": [("KSampler", "sampler_name")],
    "scheduler": [("KSampler", "scheduler")],
}


# ---------------------------------------------------------------- graph
def build_graph(a):
    g = {
        "unet": {"class_type": "UNETLoader",
                 "inputs": {"unet_name": a.model_name, "weight_dtype": "default"}},
        "clip": {"class_type": "CLIPLoader",
                 "inputs": {"clip_name": TEXT_ENCODER, "type": "minimax", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
    }
    images = {}
    for i, name in enumerate(a.ref_names):
        g[f"ref_{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        images[f"images.image_{i}"] = [f"ref_{i}", 0]
    if images:
        # <Picture 1> is scaled to the target size and snapped to the node's 32-px grid,
        # like the official template. Later pictures go in as they are.
        g["scale_0"] = {"class_type": "ResizeImageMaskNode",
                        "inputs": {"input": ["ref_0", 0], "resize_type": "scale total pixels",
                                   "resize_type.megapixels": round(a.ref_megapixels, 2),
                                   "scale_method": "area"}}
        g["snap_0"] = {"class_type": "ResizeImageMaskNode",
                       "inputs": {"input": ["scale_0", 0], "resize_type": "scale to multiple",
                                  "resize_type.multiple": MULTIPLE, "scale_method": "area"}}
        images["images.image_0"] = ["snap_0", 0]
    if a.size_mode == "image":
        g["size"] = {"class_type": "GetImageSize", "inputs": {"image": ["snap_0", 0]}}
        width, height = ["size", 0], ["size", 1]
    else:
        width, height = a.width, a.height

    g["cond"] = {"class_type": "MiniMaxH3ImageConditioning",
                 "inputs": {"clip": ["clip", 0], "vae": ["vae", 0], "prompt": a.prompt_text,
                            "width": width, "height": height, **images}}
    g["neg"] = {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["cond", 0]}}
    # --lora stacks model-only LoRAs between the UNET and the sampler, in the order given.
    model = ["unet", 0]
    for i, (name, strength) in enumerate(a.loras):
        g[f"lora_{i}"] = {"class_type": "LoraLoaderModelOnly",
                          "inputs": {"lora_name": name, "strength_model": strength,
                                     "model": model}}
        model = [f"lora_{i}", 0]
    g["sampler"] = {"class_type": "KSampler",
                    "inputs": {"seed": a.seed, "steps": STEPS, "cfg": CFG,
                               "sampler_name": a.sampler, "scheduler": a.scheduler, "denoise": 1,
                               "model": model, "positive": ["cond", 0],
                               "negative": ["neg", 0], "latent_image": ["cond", 1]}}
    g["decode"] = {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0],
                                                         "vae": ["vae", 0]}}
    g["save"] = {"class_type": "SaveImage",
                 "inputs": {"filename_prefix": a.prefix, "images": ["decode", 0]}}
    return g


def resolve_ref(api, ref):
    """A local file is uploaded; a bare name that is not a local file is taken as already on Cloud."""
    if os.path.isfile(ref):
        return cc.upload_file(api, ref)
    if os.sep not in ref and "/" not in ref:
        print(f"warning: {ref} is not a local file; using it as a name already on Cloud")
        return ref
    raise Fail("error", f"usage: reference image not found: {ref}", 3)


def png_size(path):
    """(width, height) from a PNG header, or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def snap(x):
    return max(MULTIPLE, int(round(x / MULTIPLE)) * MULTIPLE)


def size_for_aspect(w_ratio, h_ratio, megapixels):
    area = megapixels * MP_UNIT
    w = math.sqrt(area * w_ratio / h_ratio)
    return snap(w), snap(w * h_ratio / w_ratio)


# ---------------------------------------------------------------- cli
def build_parser():
    p = cc.Parser(prog="minimax_h3_image_edit", description=__doc__,
                  formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prompt", help="caption of the target image, with <Picture N> labels")
    p.add_argument("--prompt-file", metavar="FILE", help="read the prompt from FILE ('-' = stdin)")
    p.add_argument("--ref", dest="refs", action="append", default=[], metavar="IMAGE",
                   help=f"reference image, up to {MAX_REFS}; the first is <Picture 1> (the image "
                        f"being edited), then <Picture 2>, ... A local file is uploaded")
    p.add_argument("--aspect", default="auto", metavar="A",
                   help="output shape: auto = image 1's (1:1 without --ref), or any W:H such as "
                        "16:9, 4:5, 21:9")
    p.add_argument("--megapixels", type=float, default=DEFAULT_MEGAPIXELS,
                   help=f"output size, {MP_MIN:g}..{MP_MAX:g} (default {DEFAULT_MEGAPIXELS:g}); "
                        f"image 1 is scaled to it too")
    p.add_argument("--size", metavar="WxH",
                   help="exact output size instead of --aspect/--megapixels, multiples of 32 "
                        "(for example 5472x3072)")
    p.add_argument("--sampler", default=DEFAULT_SAMPLER,
                   help=f"KSampler sampler (default {DEFAULT_SAMPLER}; --list-models sampler)")
    p.add_argument("--scheduler", default=DEFAULT_SCHEDULER,
                   help=f"KSampler scheduler (default {DEFAULT_SCHEDULER}; --list-models scheduler)")
    p.add_argument("--seed", type=int, default=None, help="default: random")
    p.add_argument("--ckpt", metavar="NAME", default=None,
                   help=f"override the diffusion model file (default {UNET})")
    p.add_argument("--lora", dest="loras", type=cc.parse_lora, action="append", default=[],
                   metavar="NAME[:STRENGTH]",
                   help="model-only LoRA; repeat to stack, applied in the order given "
                        "(strength defaults to 1.0; --list-models lora)")
    p.add_argument("--out", default=None,
                   help=f"output folder (default: $HARNESS_OUT/{OUT_SUBDIR}, else "
                        f"/workspace/artifacts/{OUT_SUBDIR} if /workspace exists, else "
                        f"./artifacts/{OUT_SUBDIR})")
    p.add_argument("--wait", type=float, default=30,
                   help="seconds to wait before returning 'pending' (default 30)")
    p.add_argument("--stall", type=float, default=900,
                   help="fail if status unchanged this long (default 900)")
    p.add_argument("--key-file", default=None)
    p.add_argument("--force-upload", action="store_true",
                   help="upload local files even when the same file is already on Cloud")
    p.add_argument("--base-url", default=os.environ.get("COMFY_CLOUD_URL", cc.DEFAULT_BASE_URL))
    g = p.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true",
                   help="print API JSON, upload and submit nothing (no key needed)")
    g.add_argument("--resume", metavar="PROMPT_ID", help="wait for / download an existing job")
    g.add_argument("--cancel", metavar="PROMPT_ID", help="remove a job from the queue")
    g.add_argument("--list-models", choices=sorted(LIST_KINDS), metavar="KIND",
                   help=f"list Cloud options: {', '.join(sorted(LIST_KINDS))}")
    p.add_argument("--filter", default="", help="substring filter for --list-models")
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return p


def read_prompt(args, parser):
    if args.prompt and args.prompt_file:
        parser.error("use --prompt or --prompt-file, not both")
    if args.prompt_file:
        try:
            text = sys.stdin.read() if args.prompt_file == "-" else open(args.prompt_file).read()
        except OSError as e:
            parser.error(f"cannot read --prompt-file: {e.strerror}")
    else:
        text = args.prompt or ""
    text = text.strip()
    if not text:
        parser.error("--prompt or --prompt-file is required")
    if len(text) > MAX_PROMPT_CHARS:
        parser.error(f"prompt is {len(text)} characters; keep it under {MAX_PROMPT_CHARS} "
                     f"(about the model's 4096-token limit)")
    return text


def check_labels(text, nrefs, parser):
    """Every <Picture N> must name an image that is passed; say so before paying."""
    used = sorted({int(n) for n in re.findall(r"<\s*Picture\s+(\d+)\s*>", text, re.I)})
    over = [n for n in used if n < 1 or n > nrefs]
    if over:
        have = f"only {nrefs} --ref image(s)" if nrefs else "no --ref images"
        parser.error(f"prompt mentions <Picture {over[0]}> but there are {have}")
    if nrefs and not used:
        print("warning: the prompt names no <Picture N>; H3 follows the images far better "
              "when the caption says what to take from each (see the prompting guide)")


def validate(args, parser):
    args.prompt_text = read_prompt(args, parser)
    if len(args.refs) > MAX_REFS:
        parser.error(f"at most {MAX_REFS} --ref images")
    for ref in args.refs:
        if os.path.isfile(ref):
            if os.path.splitext(ref)[1].lower() not in IMAGE_EXTS:
                parser.error(f"--ref must be png/jpg/webp: {os.path.basename(ref)}")
            if os.path.getsize(ref) > MAX_UPLOAD_BYTES:
                parser.error(f"--ref over {MAX_UPLOAD_BYTES >> 20} MB: {os.path.basename(ref)}")
    check_labels(args.prompt_text, len(args.refs), parser)

    if not MP_MIN <= args.megapixels <= MP_MAX:
        parser.error(f"--megapixels must be {MP_MIN:g}..{MP_MAX:g}")
    if args.size:
        m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", args.size)
        if not m:
            parser.error("--size must look like 2048x2048")
        w, h = int(m.group(1)), int(m.group(2))
        if w % MULTIPLE or h % MULTIPLE:
            parser.error(f"--size width and height must be multiples of {MULTIPLE}")
        if not (256 <= w <= 16384 and 256 <= h <= 16384) or w * h > MP_MAX * MP_UNIT * 1.25:
            parser.error(f"--size must be 256..16384 per side and at most about "
                         f"{MP_MAX * 1.25:g} MP in total")
        if args.aspect != "auto":
            parser.error("use --size or --aspect, not both")
        args.size_mode, args.width, args.height = "size", w, h
        args.ref_megapixels = min(MP_MAX, w * h / MP_UNIT)
    elif args.aspect == "auto" and args.refs:
        args.size_mode, args.width, args.height = "image", None, None
        args.ref_megapixels = args.megapixels
    else:
        ratio = "1:1" if args.aspect == "auto" else args.aspect
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*", ratio)
        if not m or float(m.group(1)) <= 0 or float(m.group(2)) <= 0:
            parser.error(f"unknown --aspect '{args.aspect}'; use auto or W:H such as 16:9")
        rw, rh = float(m.group(1)), float(m.group(2))
        if max(rw / rh, rh / rw) > 4:
            parser.error("--aspect wider than 4:1 is outside what the model handles")
        args.size_mode = "aspect"
        args.width, args.height = size_for_aspect(rw, rh, args.megapixels)
        args.ref_megapixels = args.megapixels

    if args.seed is None:
        args.seed = random.randint(0, 2**50)
    if not 0 <= args.seed < 2**64:
        parser.error("--seed must be 0..2^64-1")
    args.model_name = args.ckpt or UNET
    if args.ckpt and not os.path.splitext(args.ckpt)[1]:
        args.model_name = args.ckpt + ".safetensors"
    args.loras = [(n if os.path.splitext(n)[1] else n + ".safetensors", st)
                  for n, st in args.loras]
    for _, st in args.loras:
        if not -4.0 <= st <= 4.0:
            parser.error("--lora strength must be -4..4")
    args.prefix = f"h3img_{time.strftime('%y%m%d-%H%M%S')}"
    args.local_prefix = f"{args.prefix}_s{args.seed}"


def size_line(args, path):
    got = png_size(path) if path else None
    got = f"{got[0]}x{got[1]}" if got else None
    if args.size_mode == "image":
        how = f"image 1's shape at {args.megapixels:g} MP"
    elif args.size_mode == "size":
        how = "--size"
    else:
        how = f"{'1:1' if args.aspect == 'auto' else args.aspect} at {args.megapixels:g} MP"
    planned = None if args.size_mode == "image" else f"{args.width}x{args.height}"
    return f"{got or planned} ({how})" if (got or planned) else how


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    pid = None
    try:
        if not (args.resume or args.cancel or args.list_models):
            validate(args, parser)
            if args.dry_run:
                args.ref_names = [cc.dry_name(r) for r in args.refs]
                print(json.dumps({"prompt": build_graph(args)}, indent=1))
                return 0

        api = cc.Api(args.base_url, cc.load_key(args.key_file),
                     f"minimax_h3_image_edit/{VERSION}")
        if args.list_models:
            cc.print_names(args.list_models,
                           cc.names_from_info(cc.object_info(api), LIST_KINDS[args.list_models]),
                           args.filter)
            return 0
        if args.cancel:
            cc.cancel(api, args.cancel)
            return 0

        args.out = cc.ensure_out_dir(args.out or cc.default_out(OUT_SUBDIR))
        cc.FORCE_UPLOAD = args.force_upload
        cc.resume_args(args.out, args.key_file)
        if args.resume:
            pid = args.resume
            local_prefix = cc.record_resume(args, pid) or f"h3img_job_{pid[:8]}"
        else:
            args.ref_names = [resolve_ref(api, r) for r in args.refs]
            pid = cc.submit(api, build_graph(args))
            cc.record_submitted(args, VERSION, pid)
            local_prefix = args.local_prefix

        status, st = cc.wait_for_job(api, pid, args.wait, args.stall, interval=3.0)
        paths = cc.finish(api, pid, status, st, args.out, local_prefix, ".png")
        cc.emit_paths(paths)
        if not args.resume or cc.RECORD["data"]:
            emit(image=f"{len(args.refs)} ref(s)" if args.refs else "text-to-image",
                 size=size_line(args, paths[0] if paths else None),
                 sampling=f"{STEPS} steps, CFG {CFG:g}, {args.sampler}/{args.scheduler}",
                 seed=args.seed,
                 model=args.model_name)
            if args.loras:
                emit(loras=", ".join(f"{n}:{st:g}" for n, st in args.loras))
        emit(prompt_id=pid)
        return 0
    except Fail as e:
        return cc.report(e, pid)
    except KeyboardInterrupt:
        return cc.interrupted(pid)


if __name__ == "__main__":
    sys.exit(main())
