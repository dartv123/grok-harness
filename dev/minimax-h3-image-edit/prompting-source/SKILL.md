---
name: minimax-h3-image-edit
description: Edit images with MiniMax-H3-Image through ComfyUI (local or cloud) — single-image instructional edits and multi-reference composition with numbered Picture references. Covers prompt authoring (H3's Subject/relationship caption format), the official ComfyUI edit graph, patching an exported API workflow, submitting to the ComfyUI HTTP API, and iterating on results. Use this skill whenever an agent is asked to edit, retouch, restyle, replace, remove, add, recompose or combine images with MiniMax H3 / H3-Image / "H3 edit", or when a ComfyUI tool call targets the MiniMaxH3ImageConditioning node, even if the user only says "edit this image" inside a pipeline that is configured for H3.
---

# MiniMax-H3-Image edit (ComfyUI)

One checkpoint does text-to-image and editing. A run with images connected to
`MiniMaxH3ImageConditioning` is an edit; without images it is T2I. This skill
covers the edit path.

## Hard facts (do not "tune" these)

| Item | Value | Why |
|---|---|---|
| Steps / CFG | 6 / 1.0, `euler` + `simple` | CFG-distilled, 6 per-step output heads. Other values break it (official server returns HTTP 400). |
| Negative prompt | none | Not read. Template uses `ConditioningZeroOut`. Never try to fix artifacts with negatives. |
| Prompt | ≤ 4096 tokens, English, a full description of the *target* image | Model expects a long caption, not a terse command. |
| References | `image_1` = the picture being edited (sets canvas + output size by default); further slots = references | Slot order = `<Picture 1>`, `<Picture 2>`, … in the prompt. Model supports up to 16. |
| VAE into conditioning | must be connected for edits | Without it, refs only condition the text encoder → weak preservation. |
| Resolution | native ~16 MP, usable ~4–20 MP | See size table below. |

16 MP sizes: 1:1 4096×4096 · 4:3 4736×3552 · 3:2 5024×3360 · 16:9 5472×3072 · 21:9 6272×2688 (portrait = swap).
For drafts, run at 4 MP (resize node megapixels = 4); promote to 16 MP only for the keeper seed.

Files (native ComfyUI, Comfy-Org repos): `minimax_h3_image_pruned_int8_convrot` (diffusion, ~21 GB),
`qwen3vl_32b_minimax_h3_int8_convrot` (text encoder, `CLIPLoader` type `minimax`, ~25 GB — shared with H3 video),
`minimax_h3_image_vae_fp16` (~1.2 GB), optional PE `qwen3.5_9b_w4a8_gptq` (~6.8 GB).

## The graph (official template `image_minimax_h3_image_edit`)

```
LoadImage ─► Resize(scale total pixels, 16 MP) ─► Resize(multiple of 32) ─┬─► GetImageSize ─► width/height
                                                                          ├─► Conditioning.images.image_1
                                                                          └─► TextGenerateV2.images.image1 (PE)
Instruction (PrimitiveStringMultiline) ─┬────────────────────────────► Switch.on_false
PE system prompt ─► StringReplace({input text}←instruction) ─► TextGenerateV2 ─► JsonExtractString(expanded_caption) ─► Switch.on_true
PrimitiveBoolean (Enable PE?) ─► Switch.switch ─► PreviewAny ─► Conditioning.prompt
UNETLoader ─► KSampler ◄─ positive/latent from Conditioning, negative = ConditioningZeroOut
CLIPLoader(minimax) + VAELoader ─► Conditioning ;  KSampler ─► VAEDecode ─► SaveImage
```

The Switch is the key control point: `on_false` = the raw instruction node,
`on_true` = PE output. The script finds every node by following these links,
not by node id, so it survives template re-exports.

## Workflow the agent follows

### 1. Intake
- Collect: source image (→ `<Picture 1>`), optional references in a fixed order, the user's instruction, target aspect (or "keep source"), draft vs final.
- If the instruction refers to something ambiguous ("the guy", "that color"), resolve it against the images *before* running — ask one question only if the images don't settle it.

### 2. Choose prompt mode
| Mode | When | Switch |
|---|---|---|
| **agent** (default when the agent can see images) | Agent writes the expanded caption itself per `references/prompt_guide.md`. Deterministic, inspectable, no PE VRAM, best for iteration loops. | `false`, caption goes into the instruction node |
| **pe** | Agent is text-only, or the user wants MiniMax-style expansion. In-graph Qwen3.5 PE with sampling on — not deterministic run to run. | `true` |
| **raw** | Quick test only. Short commands underperform. | `false`, raw text |

### 3. Write the prompt (agent mode)
Read `references/prompt_guide.md`. Short version — one English paragraph, three parts in order:
1. Define only the source elements that matter: `The woman in the red coat in <Picture 1> is <Subject 1>.`
2. `The target image shows …` overview, then one relationship clause **per Subject**: fully preserved / partially preserved (what stays, what changes) / attribute transfer (which property onto which carrier) / weak reference.
3. Changed and new content only, described richly (materials, light direction, shadows, contact, perspective). Never re-describe a fully preserved Subject.

### 4. Size
- Default: follow `image_1`'s aspect at the target megapixels (graph handles it).
- Explicit aspect change (outpaint, recompose): pick the matching row from the size table and pass `--size WxH`; say in the caption what the new canvas area contains.

### 5. Run
```bash
python scripts/h3_edit.py \
  --server http://127.0.0.1:8188 \
  --workflow workflow_api.json \          # template exported via "Export (API)"
  --image source.png --ref ref1.png --ref ref2.png \
  --prompt-file caption.txt --mode agent \
  --megapixels 4 --seed 1234 --out ./out
```
`--dry-run` prints the patched workflow without submitting. `--header "Name: value"` for auth on remote/cloud endpoints. See `python scripts/h3_edit.py -h`.

In `agent`/`raw` mode the script prunes the PE branch so the 9B enhancer never loads. The script uploads images, patches the graph, POSTs `/prompt`, polls `/history`, downloads outputs, and writes `run.json` (seed, size, mode, final prompt, PE text if captured).

### 6. Evaluate and iterate
- Compare output against `<Picture 1>` for everything you marked *fully preserved*. Drift there = the caption leaked description of preserved content, or a parent Subject contains the edited part (split it).
- Missing/weak change = Part 3 too thin. Add concrete visual specifics, not adjectives.
- Donor bleed (ref's background/lighting appears) = the transfer clause didn't name a single property.
- Change one thing per iteration. Fix the seed while iterating on the prompt; vary the seed only to explore.
- Escalate to 16 MP only on the accepted seed + prompt.

### 7. Report back
Return output path(s), seed, size, mode, and the exact prompt used. Never claim a preservation you haven't checked visually.

## Gotchas
- Template quirk: the PE's short system-prompt node asks for keys `expanded_caption` + `aspect_ratio`, the long one specifies `target_aspect_ratio`. The graph only extracts `expanded_caption`, so it works; if you consume the ratio, accept either key.
- The PE prompt expects reference metadata (`<Picture N>` label + aspect W:H) and a "User Aspect Ratio Selection" in the user turn; the stock template only substitutes the instruction. If you rely on PE for canvas changes, append `User Aspect Ratio Selection: 16:9` (or `adaptive`) to the instruction.
- Reference images other than `image_1` aren't pre-resized by the template. Very large refs cost time; downscale to ≤ 4 MP before upload.
- Community single-frame hacks of the H3 *video* model (FL2VA/REF2VA, patched `nodes_minimax_h3.py`) are a different pipeline. This skill targets the native H3-Image node only.
- Partner/API nodes (MiniMax cloud) do their own prompt expansion; don't double-expand an agent-written caption there unless you've confirmed expansion can be disabled.

## Files
- `references/prompt_guide.md` — caption format, relationship rules, worked examples. Read before writing any prompt.
- `references/tool_schema.json` — tool definition to expose this as an agent tool call.
- `scripts/h3_edit.py` — stdlib-only ComfyUI client (upload, patch, run, fetch).
