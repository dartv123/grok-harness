#!/usr/bin/env python3
"""seedvr_upscale - upscale one image with SeedVR2 on Comfy Cloud.

Uploads the image (or reuses it), submits the job, downloads the PNG. Python 3.10+ stdlib only
(plus skills/_shared/comfy_cloud.py from this repo). Prints a short `key: value` block.

The size is set by the shortest edge: by default the image's own shortest edge times --factor
(computed on Cloud, so it also works for files already on the account), or --resolution N.

Exit codes: 0 completed | 1 job failed/cancelled or workflow rejected (HTTP 400)
            2 network/server/stall error | 3 usage, key, credits or auth error
            4 still pending (use --resume <prompt_id>)
"""
import argparse
import json
import os
import random
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "_shared"))
import comfy_cloud as cc  # noqa: E402
from comfy_cloud import Fail, emit  # noqa: E402

VERSION = "1.0.0"
OUT_SUBDIR = "seedvr-upscale"  # default --out: see comfy_cloud.default_out()

# ---------------------------------------------------------------- baked config
# From dev/seedvr-upscale/source_workflow.json.
VAE = "ema_vae_fp16.safetensors"
VAE_TILE, VAE_OVERLAP = 1024, 128  # tiled VAE encode/decode, as in the source workflow
DEFAULT_FACTOR = 2.0
FACTOR_MIN, FACTOR_MAX = 1.0, 8.0
DEFAULT_COLOR = "lab"
COLOR_CHOICES = ("lab", "wavelet", "wavelet_adaptive", "hsv", "adain", "none")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

# Short names for the DiT files on Cloud. --model also takes a full filename.
MODELS = {
    "3b-q4": "seedvr2_ema_3b-Q4_K_M.gguf",
    "3b-q8": "seedvr2_ema_3b-Q8_0.gguf",
    "3b-fp8": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
    "3b-fp16": "seedvr2_ema_3b_fp16.safetensors",
    "7b-q4": "seedvr2_ema_7b-Q4_K_M.gguf",
    "7b-fp8": "seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors",
    "7b-fp16": "seedvr2_ema_7b_fp16.safetensors",
    "7b-sharp-q4": "seedvr2_ema_7b_sharp-Q4_K_M.gguf",
    "7b-sharp-fp8": "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
    "7b-sharp-fp16": "seedvr2_ema_7b_sharp_fp16.safetensors",
}
DEFAULT_MODEL = "3b-q4"

# kind -> [(node class, input field)], first one present in /api/object_info wins
LIST_KINDS = {"model": [("SeedVR2LoadDiTModel", "model")]}


# ---------------------------------------------------------------- graph
def build_graph(a):
    g = {
        "load": {"class_type": "LoadImage", "inputs": {"image": a.image_name}},
        "dit": {"class_type": "SeedVR2LoadDiTModel",
                "inputs": {"model": a.model_name, "device": "cuda:0", "blocks_to_swap": 0,
                           "swap_io_components": False, "offload_device": "cpu",
                           "cache_model": False, "attention_mode": "sdpa"}},
        "vae": {"class_type": "SeedVR2LoadVAEModel",
                "inputs": {"model": VAE, "device": "cuda:0",
                           "encode_tiled": True, "encode_tile_size": VAE_TILE,
                           "encode_tile_overlap": VAE_OVERLAP,
                           "decode_tiled": True, "decode_tile_size": VAE_TILE,
                           "decode_tile_overlap": VAE_OVERLAP,
                           "tile_debug": "false", "offload_device": "none",
                           "cache_model": False}},
    }
    if a.resolution:
        resolution = a.resolution
    else:
        # shortest edge x factor, worked out on Cloud (the source workflow's own chain)
        g["size"] = {"class_type": "GetImageSize", "inputs": {"image": ["load", 0]}}
        g["is_w_short"] = {"class_type": "ImpactCompare",
                           "inputs": {"cmp": "a <= b", "a": ["size", 0], "b": ["size", 1]}}
        g["short_edge"] = {"class_type": "LayerUtility: If ",
                           "inputs": {"if_condition": ["is_w_short", 0],
                                      "when_TRUE": ["size", 0], "when_FALSE": ["size", 1]}}
        g["factor"] = {"class_type": "PrimitiveFloat", "inputs": {"value": a.factor}}
        g["target"] = {"class_type": "SimpleMath+",
                       "inputs": {"value": "a*b", "a": ["short_edge", 0], "b": ["factor", 0]}}
        resolution = ["target", 0]
    g["upscale"] = {"class_type": "SeedVR2VideoUpscaler",
                    "inputs": {"seed": a.seed, "resolution": resolution,
                               "max_resolution": a.max_resolution, "batch_size": 1,
                               "uniform_batch_size": False,
                               "color_correction": a.color_correction,
                               "temporal_overlap": 0, "prepend_frames": 0,
                               "input_noise_scale": a.input_noise,
                               "latent_noise_scale": a.latent_noise,
                               "offload_device": "cpu", "enable_debug": False,
                               "image": ["load", 0], "dit": ["dit", 0], "vae": ["vae", 0]}}
    g["save"] = {"class_type": "SaveImage",
                 "inputs": {"filename_prefix": a.prefix, "images": ["upscale", 0]}}
    return g


def resolve_image(api, ref):
    """A local file is uploaded; a bare name that is not a local file is taken as already on Cloud."""
    if os.path.isfile(ref):
        return cc.upload_file(api, ref)
    if os.sep not in ref and "/" not in ref:
        print(f"warning: {ref} is not a local file; using it as a name already on Cloud")
        return ref
    raise Fail("error", f"usage: image not found: {ref}", 3)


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


# ---------------------------------------------------------------- cli
def build_parser():
    p = cc.Parser(prog="seedvr_upscale", description=__doc__,
                  formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image", metavar="IMAGE",
                   help="the image to upscale (png/jpg/webp); a local file is uploaded")
    p.add_argument("--factor", type=float, default=None,
                   help=f"scale factor for the shortest edge, {FACTOR_MIN:g}..{FACTOR_MAX:g} "
                        f"(default {DEFAULT_FACTOR:g})")
    p.add_argument("--resolution", type=int, default=None, metavar="PX",
                   help="exact target for the shortest edge in pixels, instead of --factor")
    p.add_argument("--max-resolution", type=int, default=0, metavar="PX",
                   help="cap for the longest edge; the result is scaled down to fit "
                        "(default 0 = no cap)")
    p.add_argument("--model", default=DEFAULT_MODEL,
                   help=f"DiT model: {', '.join(MODELS)} (default {DEFAULT_MODEL}), "
                        f"or a full filename (--list-models model)")
    p.add_argument("--color-correction", choices=COLOR_CHOICES, default=DEFAULT_COLOR,
                   help=f"match the result's colors to the input (default {DEFAULT_COLOR})")
    p.add_argument("--input-noise", type=float, default=0.0, metavar="X",
                   help="noise added to the input before encoding, 0..1 (default 0)")
    p.add_argument("--latent-noise", type=float, default=0.0, metavar="X",
                   help="noise added during diffusion, 0..1 (default 0)")
    p.add_argument("--seed", type=int, default=None, help="0..4294967295 (default: random)")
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
                   help="upload the local file even when the same file is already on Cloud")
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


def validate(args, parser):
    if not args.image:
        parser.error("--image is required")
    if os.path.isfile(args.image):
        if os.path.splitext(args.image)[1].lower() not in IMAGE_EXTS:
            parser.error(f"--image must be png/jpg/webp: {os.path.basename(args.image)}")
        if os.path.getsize(args.image) > MAX_UPLOAD_BYTES:
            parser.error(f"--image over {MAX_UPLOAD_BYTES >> 20} MB")
    elif os.sep in args.image or "/" in args.image:
        parser.error(f"image not found: {args.image}")
    if args.resolution is not None and args.factor is not None:
        parser.error("use --factor or --resolution, not both")
    if args.resolution is not None:
        if not 16 <= args.resolution <= 16384:
            parser.error("--resolution must be 16..16384")
        if args.resolution % 2:
            parser.error("--resolution must be even (SeedVR2 needs even sizes)")
    else:
        args.factor = DEFAULT_FACTOR if args.factor is None else args.factor
        if not FACTOR_MIN <= args.factor <= FACTOR_MAX:
            parser.error(f"--factor must be {FACTOR_MIN:g}..{FACTOR_MAX:g}")
    if not (args.max_resolution == 0 or 16 <= args.max_resolution <= 16384):
        parser.error("--max-resolution must be 0 (no cap) or 16..16384")
    for name in ("input_noise", "latent_noise"):
        if not 0.0 <= getattr(args, name) <= 1.0:
            parser.error(f"--{name.replace('_', '-')} must be 0..1")
    if args.seed is None:
        args.seed = random.randint(0, 2**32 - 1)
    if not 0 <= args.seed < 2**32:
        parser.error("--seed must be 0..4294967295")
    args.model_name = MODELS.get(args.model, args.model)
    if args.model not in MODELS and not os.path.splitext(args.model)[1]:
        parser.error(f"unknown --model '{args.model}'; use {', '.join(MODELS)} or a filename")
    args.prefix = f"seedvr_{time.strftime('%y%m%d-%H%M%S')}"
    args.local_prefix = f"{args.prefix}_s{args.seed}"
    if args.resolution is None and os.path.isfile(args.image):
        size = png_size(args.image)
        if size:
            w, h = size
            k = args.factor
            out = (round(w * k), round(h * k))
            if args.max_resolution and max(out) > args.max_resolution:
                s = args.max_resolution / max(out)
                out = (round(out[0] * s), round(out[1] * s))
            if out[0] * out[1] > 40e6:
                print(f"warning: the result would be about {out[0]}x{out[1]} "
                      f"({out[0] * out[1] / 1e6:.0f} MP); that's slow and may run out of memory")


def scale_line(args):
    how = (f"shortest edge {args.resolution}px" if args.resolution
           else f"{args.factor:g}x")
    if args.max_resolution:
        how += f", longest edge capped at {args.max_resolution}px"
    return how


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    pid = None
    try:
        if not (args.resume or args.cancel or args.list_models):
            validate(args, parser)
            if args.dry_run:
                args.image_name = cc.dry_name(args.image)
                print(json.dumps({"prompt": build_graph(args)}, indent=1))
                return 0

        api = cc.Api(args.base_url, cc.load_key(args.key_file), f"seedvr_upscale/{VERSION}")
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
            local_prefix = cc.record_resume(args, pid) or f"seedvr_job_{pid[:8]}"
        else:
            args.image_name = resolve_image(api, args.image)
            pid = cc.submit(api, build_graph(args))
            cc.record_submitted(args, VERSION, pid)
            local_prefix = args.local_prefix

        status, st = cc.wait_for_job(api, pid, args.wait, args.stall, interval=3.0)
        paths = cc.finish(api, pid, status, st, args.out, local_prefix, ".png")
        cc.emit_paths(paths)
        if not args.resume or cc.RECORD["data"]:
            got = png_size(paths[0]) if paths else None
            emit(size=f"{got[0]}x{got[1]}" if got else None,
                 scale=scale_line(args),
                 color=args.color_correction,
                 seed=args.seed,
                 model=args.model_name)
        emit(prompt_id=pid)
        return 0
    except Fail as e:
        return cc.report(e, pid)
    except KeyboardInterrupt:
        return cc.interrupted(pid)


if __name__ == "__main__":
    sys.exit(main())
