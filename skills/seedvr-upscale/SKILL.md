---
name: seedvr-upscale
description: Upscale an image with SeedVR2 on Comfy Cloud, by a factor (2x by default) or to a set size, restoring detail rather than just enlarging. Use when the user wants an image bigger, sharper or higher-resolution, wants to upscale or enhance a result from another tool, or to restore a small, soft or compressed picture.
---

# seedvr-upscale

Follow the setup and rules in [AGENTS.md](../../AGENTS.md) first. They cover setup, credits, secrets and how to handle each exit code.

The commands below use Grok's sandbox path `/home/workdir/grok-harness`. Anywhere else, replace it with the repo folder (`<repo>` in AGENTS.md); don't look for `/home/workdir`.

One image goes in, one larger PNG comes out. There's no prompt.

## Upscale

```bash
python3 /home/workdir/grok-harness/skills/seedvr-upscale/scripts/seedvr_upscale.py \
  --image /workspace/artifacts/qwen-image-edit/result.png
```

- **`--image`** is the picture to upscale (png, jpg or webp, up to 25 MB). A local file is uploaded, or reused if it's already on Cloud. To upscale another tool's result, pass the `path:` it printed.
- **Size** is set by the shortest edge. By default it's the image's own shortest edge times `--factor` (2), so an 832×1248 image becomes 1664×2496. `--resolution N` sets the shortest edge to N pixels instead. The aspect ratio is always kept.
- It may take longer than the 30-second wait, more so for big outputs. Then follow the `next:` line (see AGENTS.md).

| Flag | Default | Meaning |
|---|---|---|
| `--image IMAGE` | required | The image to upscale |
| `--factor F` | 2 | Scale factor, 1 to 8 |
| `--resolution PX` | none | Exact shortest edge in pixels (even), instead of `--factor` |
| `--max-resolution PX` | 0 (none) | Cap on the longest edge; the result is scaled down to fit |
| `--model M` | `3b` | `3b`, `7b` or `7b-sharp`; see Models |
| `--color-correction C` | `lab` | Matches the result's colors to the input: `lab`, `wavelet`, `wavelet_adaptive`, `hsv`, `adain`, `none` |
| `--input-noise X` | 0 | 0 to 1. A little (0.1–0.3) can help with heavily compressed or noisy sources. Only when the user asks |
| `--latent-noise X` | 0 | 0 to 1. Adds variation during the upscale. Only when the user asks |
| `--seed N` | random | 0 to 4294967295. Reported; reuse it to reproduce a result |
| `--out DIR` | see AGENTS.md | Output folder (default: the `seedvr-upscale` subfolder; see "Output folder" in AGENTS.md) |
| `--key-file PATH` | env var, then `~/.comfy_api_key` | File holding the Comfy Cloud API key. Only needed when the key is somewhere else (see AGENTS.md rule 3) |
| `--force-upload` | off | Upload the local file even when the same file is already on Cloud. Only when the user asks |

## Models

| `--model` | What it is |
|---|---|
| `3b` | **Default.** SeedVR2 3B: the strongest skin and hair texture; can look a little etched (pores, fine lines) on soft sources |
| `7b` | SeedVR2 7B: the smoothest and most natural, with less added texture |
| `7b-sharp` | SeedVR2 7B tuned for crisp edges, lashes and hair with fine, natural skin texture |

All three are the Q4_K_M GGUF builds, and each 2x run of a 1 MP image took Cloud about 10 seconds; model size barely changes the time. In a side-by-side test on a portrait, all three kept the face, expression and colors. Use the default unless the user asks for more detail or a specific model. A full filename also works; `--list-models model` lists what's on Cloud.

## Model and inference notes

- **What it is:** SeedVR2 is a diffusion-based restoration model built for video; here it runs on a single frame. It generates new fine detail (skin texture, hair, fabric, edges) instead of just interpolating pixels, so the result is sharper than a plain resize.
- **It can change small details.** Tiny text, logos and distant faces may come out slightly different. Compare with the input when those matter.
- **Color correction** pulls the result's colors back to the input's; `lab` is the reliable default. Try another method only if the user sees a color shift.
- **Bigger is slower.** Upscaling an already large image by 4x or more makes a very large file and a long job; the tool warns above about 40 MP. For a big image, 2x is usually enough.

## Example result

```
upload: result.png: reused
status: completed
path: /workspace/artifacts/seedvr-upscale/seedvr_261207-120000_s4815162.png
meta: /workspace/artifacts/seedvr-upscale/sidecars/seedvr_261207-120000_s4815162.json
size: 1664x2496
scale: 2x
color: lab
seed: 4815162
model: seedvr2_ema_3b-Q4_K_M.gguf
prompt_id: 1234abcd-...
```
