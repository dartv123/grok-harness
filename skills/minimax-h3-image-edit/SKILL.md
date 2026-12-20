---
name: minimax-h3-image-edit
description: Edit images with MiniMax-H3-Image on Comfy Cloud from a target-image caption and 1 to 10 reference images, or generate from text alone, at 4 MP by default and up to 16 MP. Use when the user wants to change, replace, remove, add, restyle, recompose, outpaint or combine pictures with MiniMax H3 ("H3 edit", "H3 image"), especially for high-resolution results or many references.
---

# minimax-h3-image-edit

Follow the setup and rules in [AGENTS.md](../../AGENTS.md) first. They cover setup, credits, secrets and how to handle each exit code.

The commands below use Grok's sandbox path `/home/workdir/grok-harness`. Anywhere else, replace it with the repo folder (`<repo>` in AGENTS.md); don't look for `/home/workdir`.

Up to 10 reference images and a caption go in; one PNG comes out. Without references it generates from text.

## Generate

H3 doesn't take short instructions. The prompt is one English paragraph describing the **finished target image**, with the images named `<Picture 1>`, `<Picture 2>`, ... The format is in [references/prompting.md](references/prompting.md); **read it before writing your first prompt**.

```bash
python3 /home/workdir/grok-harness/skills/minimax-h3-image-edit/scripts/minimax_h3_image_edit.py \
  --prompt-file /workspace/caption.txt \
  --ref /workspace/street.png
```

- **`--ref`** is a reference image: up to 10 (png, jpg or webp, up to 25 MB). The first is `<Picture 1>`, the image being edited; the rest are `<Picture 2>`, `<Picture 3>`, ... in order. Local files are uploaded for you (or reused if already on Cloud).
- **Output size:** by default the result takes `<Picture 1>`'s shape at 4 MP. `--aspect W:H` (any ratio, such as `16:9` or `4:5`) or `--size WxH` sets another shape, for outpainting or recomposing; say in the caption what fills the new area.
- **Without `--ref`** it's text-to-image at `--aspect` (default `1:1`) and `--megapixels`.
- Write the caption to a file and pass `--prompt-file`: captions are long and full of `<` `>`.
- The tool refuses a prompt that names a `<Picture N>` you didn't pass, before anything is paid.
- Jobs often take longer than the 30-second wait, more so at higher megapixels. Then follow the `next:` line (see AGENTS.md).

| Flag | Default | Meaning |
|---|---|---|
| `--prompt "<text>"` / `--prompt-file FILE` | required | The target-image caption (`-` reads stdin); under about 16,000 characters |
| `--ref IMAGE` | none | Reference image; repeatable, up to 10 |
| `--megapixels M` | 4 | Output size, 1 to 16. `<Picture 1>` is scaled to it too |
| `--aspect A` | `auto` | `auto` = `<Picture 1>`'s shape (`1:1` without `--ref`), or any `W:H` |
| `--size WxH` | none | Exact output size instead (multiples of 32, for example `5472x3072`) |
| `--seed N` | random | Reported; reuse it to reproduce or iterate on a caption |
| `--sampler`, `--scheduler` | `euler` / `simple` | KSampler names (`--list-models sampler` / `scheduler` shows Cloud's). Only when the user asks |
| `--ckpt NAME` | H3-Image int8 | Override the diffusion model file (exact filename; `--list-models model`) |
| `--lora "file.safetensors:0.8"` | none | Model-only LoRA between the model and the sampler. Repeat to stack; they apply in the order given. Strength defaults to 1.0 (range -4..4); the `.safetensors` extension can be left off. `--list-models lora` shows what's on the account. Only when the user asks for one |
| `--out DIR` | see AGENTS.md | Output folder (default: the `minimax-h3-image-edit` subfolder; see "Output folder" in AGENTS.md) |
| `--key-file PATH` | env var, then `~/.comfy_api_key` | File holding the Comfy Cloud API key. Only needed when the key is somewhere else (see AGENTS.md rule 3) |
| `--force-upload` | off | Upload local files even when the same file is already on Cloud. Only when the user asks |

Steps (6) and CFG (1) are fixed and there's no negative prompt: the model is distilled for exactly that, and other values break it. LoRAs trained for H3-Image work on top of that (see "LoRAs" below). The sampler and scheduler can change; `euler`/`simple` is what the official template uses.

## Size and cost

| Use | `--megapixels` | Example 16:9 size |
|---|---|---|
| Drafts, iterating on a caption | 4 (default) | 2720×1536 |
| Final | 8 | 3872×2176 |
| Maximum detail | 16 | 5472×3072 |

Bigger is slower and costs more Cloud time. Iterate at 4 MP with a fixed `--seed`, and go up only for the version the user keeps, and only when they ask. References after `<Picture 1>` are sent as they are; very large ones (phone photos over about 4 MP) add time, so downscale them first if you can.

## Model and inference notes

- **What it is:** MiniMax-H3-Image, one checkpoint for text-to-image and editing, guided by a Qwen3-VL 32B vision-language text encoder (shared with the H3 video models). With images attached it edits; without, it generates.
- **How the references reach it:** each picture goes to the encoder (as a description it can read), and through the VAE as a reference latent (as pixels to copy from). That second path is what keeps preserved areas faithful.
- **Long captions, not commands:** it was trained on long, reference-aware descriptions of the finished image. Imperatives ("make it…", "change…") and terse prompts underperform. The prompting guide shows the three-part format.
- **No negative prompt:** the graph zeroes it. Fix artifacts in the caption, never with negatives.
- **Native resolution** is high: about 4 MP is its tuned size and it holds up to 16 MP.

## LoRAs

LoRAs must be trained for **MiniMax H3 Image**; the H3 video (ref2v/fl2v) LoRAs are a different base. Pass them only when the user asks. The result line `loras:` and the run record list what was applied.

- **Strength moves proportions, not just style.** A pose LoRA trained on one body type pulls the subject toward it: at 1.0 it can noticeably enlarge or reshape a body part that `<Picture 1>` shows smaller, even when the caption says to keep its exact size. Lower the strength (0.2–0.6) when `<Picture 1>`'s proportions must win; the pose usually survives at low strength.
- **Triggers and order:** a LoRA's trigger words go at the very start of the caption. Pose/position LoRAs follow the caption best when the positioning sentence comes first, before the subject definitions.
- **Reframing:** with a person added to a wide plate, H3 recomposes around the face and crops the plate. Shrinking the plate's content ("zooming out") does not reliably keep a prop small once a LoRA is on; strength is the reliable control.
- Tested (2026-12, POV edits on a photo plate, 2 MP, euler/simple): a POV oral-pose LoRA held the pose and sealed contact at 1.0, 0.6 and 0.2, with the prop's size following the plate only at 0.2–0.6; a deepthroat LoRA gave strong, wet results at 1.0, and at 0.6 kept a small prop small.

## Example result

```
upload: street.png: reused
status: completed
path: /workspace/artifacts/minimax-h3-image-edit/h3img_261129-120000_s4815162342.png
meta: /workspace/artifacts/minimax-h3-image-edit/sidecars/h3img_261129-120000_s4815162342.json
image: 1 ref(s)
size: 2720x1536 (image 1's shape at 4 MP)
sampling: 6 steps, CFG 1, euler/simple
seed: 4815162342
model: minimax_h3_image_pruned_int8_convrot.safetensors
prompt_id: 1234abcd-...
```
