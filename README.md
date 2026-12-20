# grok-harness

Command-line tools that let an LLM agent (Grok, in its sandbox) run image workflows on remote services. Each tool returns a short, fixed-format result, so large workflow graphs and API responses never enter the agent's context.

The agent reads **[AGENTS.md](AGENTS.md)**: setup, shared rules, the output contract and the skill index. Point Grok there.

## Layout

```
AGENTS.md                      agent entry point: setup, rules, contract, skill index
skills/<name>/SKILL.md         when and how to use one tool (tool-specific only)
skills/<name>/scripts/         the tool itself (one script, no install step)
skills/_shared/comfy_cloud.py  plumbing shared by the Comfy Cloud tools: API client, polling, download, exit codes
dev/<name>/                    maintainer material; agents are told to ignore it
```

## Skills

| Skill | Status |
|---|---|
| `anima-cloud` | `base` variant (divingAnima v9.0, 20 steps, CFG 2). `--ckpt` swaps in any other Anima model / checkpoint on the account |
| `minimax-ref2v` | MiniMax H3 reference-to-video with audio. Up to 5 reference images and up to 3 reference videos (uploaded by the tool; a video's soundtrack becomes `<Audio N>`, and `--video-audio passthrough|both` puts it into the output 1:1), 5–15 s at 24 fps, stackable `--lora`, lightning LoRA on by default (`--no-lightning` for 8 steps). No separate audio files |
| `minimax-fl2v` | MiniMax H3 first-and-last-frame to video with audio. `--first` + `--last` (fl2va), or one frame alone (i2va / l2va); 4–15 s at 24 fps, size from the first frame, 8-step turbo LoRA on by default (`--no-lightning` for 20 steps). Checks the prompt's fields, Picture labels and landing time before submitting |
| `grok-imagine` | xAI Grok Imagine images through Comfy partner nodes. Default `grok-imagine-image-2.0` at quality `low` (xAI retired `-quality` and `-pro` on 2026-11-02; both now run as 2.0-low). Text-only 2.0 uses `GrokImageNode` (no images; `auto` = 1:1); with up to 3 `--ref` images it uses `GrokImageEditNodeV2`. The older models still get blank `EmptyImage` placeholders (at least 1 image, at least 2 for a custom `--aspect`). Paid per image; the Comfy key is also sent as `extra_data.api_key_comfy_org` |
| `qwen-image-edit` | Qwen-Image-Edit with up to 3 `--ref` images, or text-to-image. Default `--model aio` (Phr00t Rapid AIO v23 checkpoint, 8 steps, CFG 1); `2511`/`2509` are the official fp8 models with an abliterated Qwen2.5-VL encoder and their Lightning 8-step LoRAs. Image 1 is scaled once (`FluxKontextImageScale`) and feeds both the encoders and the `VAEEncode` latent, so edits inherit its size (`--latent empty` forces `--aspect`/`--megapixels`). Skin-fix LoRA at 0.7, AuraFlow shift 3, CFGNorm |
| `minimax-h3-image-edit` | MiniMax-H3-Image edits with up to 10 `--ref` images (`<Picture N>` in the caption), or text-to-image. Fixed 6 steps and CFG 1, no negative (distilled); `--sampler`/`--scheduler` default to euler/simple. `--lora NAME[:STRENGTH]` (repeatable) chains `LoraLoaderModelOnly` nodes between `UNETLoader` and the `KSampler`. 4 MP by default (`--megapixels` 1–16); output follows image 1's shape unless `--aspect W:H` or `--size WxH`. Image 1 goes through `ResizeImageMaskNode` (total pixels, then multiple of 32) and `GetImageSize` feeds width/height; later refs go in unscaled. Refuses a `<Picture N>` beyond the refs passed |
| `seedvr-upscale` | SeedVR2 single-image upscale. Shortest edge = the image's own shortest edge x `--factor` (2), worked out on Cloud with the source workflow's `GetImageSize` / `ImpactCompare` / `LayerUtility: If ` / `SimpleMath+` chain so Cloud-side file names work too; or `--resolution N`. Default DiT `seedvr2_ema_3b-Q4_K_M.gguf` (`--model 3b|7b|7b-sharp`, all Q4_K_M; a full filename also works), tiled VAE 1024/128, `lab` color correction. Images only |

### Compatible models (`--ckpt`)

**anima-cloud**

| File | Notes |
|---|---|
| `divingAnima_v90.safetensors` | Default (`base` variant) |
| `silvermoonmixAnimaEvolved_v23.safetensors` | Silvermoon Mix Anima Evolved v2.3 |
| `real-dream-v5-anima-bf16.safetensors` | Photoreal-leaning Anima build |

All three load with `UNETLoader`. Partial names work (`--ckpt silvermoon`). Cloud's `/api/object_info` does not list every imported model (these three are missing from it), so `--ckpt` submits an unknown name as-is and lets the job decide; `--loader unet|ckpt` forces the loader if `auto` guesses wrong. Other models on the account may work too; check with `--list-models model --filter <text>`.

**minimax-ref2v**

| File | Notes |
|---|---|
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta6_int8.safetensors` | Default |
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta7_int8HQ.safetensors` | |
| `TenStrip__10Eros-Max__10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors` | |
| `10erosMaxInt8Ref2va_v11.safetensors` | |
| `minimax_h3_ref2va_pruned_int8_convrot.safetensors` | |

Pass the exact filename (the `.safetensors` extension may be left off). Unlike anima-cloud, no partial-name lookup is done.

Compatible LoRAs for minimax-ref2v (via `--lora`, recommended strength 0.5): `MysticXXX_MMH3-V5-ref2va.safetensors`, `MysticXXX_MMH3-V4.safetensors`.

**minimax-fl2v**

| File | Notes |
|---|---|
| `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | Default. The dedicated (vanilla) FL2VA checkpoint |
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta6_int8.safetensors` | Hybrid |
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta7_int8HQ.safetensors` | Hybrid |
| `TenStrip__10Eros-Max__10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors` | Hybrid |
| `10erosMaxInt8Ref2va_v11.safetensors` | Hybrid |

Exact filename, as for minimax-ref2v. The same MysticXXX LoRAs (V5, V4) work via `--lora` at a recommended 0.5. The source workflow applied V4 at 1.0 on every turbo run; the tool leaves it optional.

All these lists are repeated in each skill's SKILL.md for the agent; update both when they change. Sampling settings for a model that needs its own go in `MODEL_PRESETS` (next section). None are defined yet.

### Model presets (all skills)

When a model needs its own sampling settings, add it to `MODEL_PRESETS` near the top of the tool's script instead of telling the agent to pass flags. The preset applies automatically whenever that model is in use (the default model or `--ckpt`). Precedence: explicit flag > preset > baked default. `--no-preset` ignores it and `--list-presets` shows the table.

| Tool | Preset keys |
|---|---|
| `anima_cloud.py` | `steps`, `cfg`, `sampler`, `scheduler`, `note` |
| `minimax_ref2v.py` | `sampler`, `scheduler`, `lightning` (True/False), `steps_lightning`, `steps_full`, `note` |
| `minimax_fl2v.py` | same as ref2v, plus `lightning_strength` |

Keys are model filenames. Matching also accepts the name without the extension. The lookup lives in `skills/_shared/comfy_cloud.py` (`find_preset`), so a new tool can reuse it.

## Upload reuse

`upload_file()` in the shared library skips uploads of files already on the account, so repeated runs don't pile up identical copies in Cloud's input storage (every POST to `/api/upload/image` creates a new asset record, even for identical content). Order:

1. **Local cache** `~/.cache/grok-harness/uploads.json` (or `$XDG_CACHE_HOME`): content SHA-256 → Cloud file name, per base URL. A hit is used only after `HEAD /api/assets/hash/<name>` confirms the file still exists.
2. **Name and size:** `GET /api/assets?include_tags=input&name_contains=<file>`; an input with the same file name and byte size is reused. Covers a fresh sandbox with no cache.
3. Otherwise upload, and cache the result.

Cloud's own content hash isn't SHA-256 (probably BLAKE3, not in the stdlib), so the tools can't ask Cloud about a file by hash directly. `--force-upload` skips both checks. Any lookup failure falls through to a normal upload. The qwen-image-edit mock implements both endpoints and prints `UPLOAD:` per real upload.

## Adding a workflow

1. **Script:** create `skills/<name>/scripts/<tool>.py`. Use only the Python 3.10 standard library, so the agent can run it straight after download. For Comfy Cloud, import `skills/_shared/comfy_cloud.py` (API client, key loading, polling, download, error blocks) and keep only the graph, flags and result block in the tool (uploads, presets, output folder and the `next:` line are shared too); the setup tarball ships the whole repo, so the import needs no install step. Follow the output contract in AGENTS.md: `key: value` lines, exit codes 0–4, a `next:` line for pending jobs, and no automatic resubmission.
2. **Skill file:** add `skills/<name>/SKILL.md` with `name` and `description` frontmatter. Include only what's specific to the tool (when to use it, the command, flags, quirks). Don't repeat the rules from AGENTS.md.
3. **Index:** add a row to the Skills table in AGENTS.md.
4. **Tests:** put source workflows, notes and test servers in `dev/<name>/`.

A new variant of an existing workflow (for example Anima turbo) doesn't need a new skill. Add it to `VARIANTS` in the script and list it in that skill's SKILL.md.

## Testing anima-cloud locally

```bash
python3 dev/anima-cloud/mock_cloud.py 18100 18101 ok &   # modes: ok | fail | slow | badnode
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18100 \
  python3 skills/anima-cloud/scripts/anima_cloud.py --prompt test --out /tmp/anima-test
```

The mock server prints `LEAK!` to stderr if the API key is ever sent to the storage host.

## Testing minimax-ref2v locally

```bash
python3 dev/minimax-ref2v/mock_cloud.py 18120 18121 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18120 \
  python3 skills/minimax-ref2v/scripts/minimax_ref2v.py --prompt-file prompt.txt \
  --ref a.png --ref b.png --duration 5 --out /tmp/ref2v-test
```

The mock also prints `BADGRAPH:` to stderr if a submitted graph is miswired (bad frame count, dangling link, missing upload). `--dry-run` prints the API JSON without a key or network.

## Testing minimax-fl2v locally

```bash
python3 dev/minimax-fl2v/mock_cloud.py 18140 18141 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18140 \
  python3 skills/minimax-fl2v/scripts/minimax_fl2v.py --prompt-file prompt.txt \
  --first start.png --last end.png --out /tmp/fl2v-test
```

Like the ref2v mock, it prints `BADGRAPH:` for a miswired graph. The source workflow and the original prompting guide it was adapted from are in `dev/minimax-fl2v/`.

## Testing grok-imagine locally

```bash
python3 dev/grok-imagine/mock_cloud.py 18160 18161 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18160 \
  python3 skills/grok-imagine/scripts/grok_imagine.py --prompt "a red fox" --aspect 16:9 --out /tmp/grok-test
```

The mock also rejects a job without the partner key in `extra_data`. `dev/grok-imagine/` holds the source workflow, Cloud's specs for all Grok nodes (`object_info_grok.json`, including the video ones for later) and the original prompting skill.

## Testing qwen-image-edit locally

```bash
python3 dev/qwen-image-edit/mock_cloud.py 18180 18181 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18180 \
  python3 skills/qwen-image-edit/scripts/qwen_image_edit.py --prompt "make it night" --ref photo.png --out /tmp/qwen-test
```

The mock flags (`BADGRAPH:`) a latent that isn't the same scaled image 1 the encoders see, and partial denoise on an empty latent. `dev/qwen-image-edit/` holds the source workflow, Cloud's specs for the nodes used, and the original 2509 and 2511 prompting skills.

## Testing minimax-h3-image-edit locally

```bash
python3 dev/minimax-h3-image-edit/mock_cloud.py 18200 18201 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18200 \
  python3 skills/minimax-h3-image-edit/scripts/minimax_h3_image_edit.py \
  --prompt "The car in <Picture 1> is <Subject 1>. The target image shows <Subject 1> in red." \
  --ref car.png --out /tmp/h3-test
```

The mock flags (`BADGRAPH:`) steps other than 6 or CFG other than 1, a sampler model that doesn't reach `UNETLoader` (directly or through `LoraLoaderModelOnly` nodes with a name and a numeric strength), a sampler or scheduler not in its list, a negative that isn't `ConditioningZeroOut`, a missing VAE on the conditioning, image slots that aren't contiguous from `images.image_0`, and an image 1 that isn't scaled by total pixels and snapped to 32. Slots stop at 10 (`image_0`–`image_9`) because Cloud's export numbers them from 0 and two-digit names would sort out of order. `dev/minimax-h3-image-edit/` holds the source workflow, Cloud's specs for the nodes used, and the original skill (with its standalone script and the enhancer-based graph it was written for).

## Testing seedvr-upscale locally

```bash
python3 dev/seedvr-upscale/mock_cloud.py 18220 18221 ok &   # modes: ok | fail | slow | badnode | badupload
COMFY_API_KEY=sk-test-1234 COMFY_CLOUD_URL=http://127.0.0.1:18220 \
  python3 skills/seedvr-upscale/scripts/seedvr_upscale.py --image photo.png --out /tmp/seedvr-test
```

The mock flags (`BADGRAPH:`) a DiT model not in its list, a broken shortest-edge chain (it must read `GetImageSize` of the same `LoadImage` the upscaler gets), an odd `--resolution`, and a batch size other than 1. `dev/seedvr-upscale/` holds the source workflow and Cloud's specs for the nodes used.
