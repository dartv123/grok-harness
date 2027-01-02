---
name: minimax-ref2v
description: Generate a short video clip with audio from reference images, and optionally a reference video for motion, camera and soundtrack, using MiniMax H3 Ref2VA on Comfy Cloud. Use when the user gives one or more pictures (a person, outfit, product, location) or a motion clip and wants them turned into a new clip, or asks to regenerate a clip with a different seed, length or aspect ratio.
---

# minimax-ref2v

Follow the setup and rules in [AGENTS.md](../../AGENTS.md) first. They cover setup, credits, secrets and how to handle each exit code.

The commands below use Grok's sandbox path `/home/workdir/grok-harness`. Anywhere else, replace it with the repo folder (`<repo>` in AGENTS.md); don't look for `/home/workdir`.

Reference images (and optionally reference videos) go in, one MP4 (24 fps, with generated audio) comes out. Separate audio files are not supported; a reference video's own soundtrack is the only audio reference.

## Generate

Write the prompt to a file, then run the tool. The prompt format is in [references/prompting.md](references/prompting.md); **read it before writing your first prompt**. Fill-in prompts for common jobs are in [references/templates.md](references/templates.md), and symptoms with fixes in [references/failures.md](references/failures.md).

```bash
cat > /tmp/ref2v_prompt.txt <<'EOF'
subject_definitions:
...
EOF
python3 /home/workdir/grok-harness/skills/minimax-ref2v/scripts/minimax_ref2v.py \
  --prompt-file /tmp/ref2v_prompt.txt --ref /workspace/a.png --ref /workspace/b.png
```

- **`--ref`** is a reference image: up to 5 (png, jpg or webp, up to 25 MB each), repeatable. Local files are uploaded for you; a bare file name that isn't a local file (such as `f4fb…a687.png`) is used as a picture already on the user's Cloud account, and the tool prints a `warning:` saying so. **Order matters:** the first `--ref` is `<Picture 1>` in the prompt, the second `<Picture 2>`, and so on. Start with 2 to 4.
- **`--video`** is a reference video for motion and camera: up to 3 (mp4, webm, mov or mkv, up to 100 MB each), repeatable, in order `<Video 1>`, `<Video 2>`. Its soundtrack is passed to the model as `<Audio N>` with the same number; `--video-audio` changes that (below). By default only the first frames matching `--duration` are loaded; `--video-skip` and `--video-frames` pick a different span.
- **At least one `--ref` or `--video` is required.**
- **The prompt is sent exactly as written.** It must be the full six-section brick. The tool refuses a prompt that mentions a `<Picture N>`, `<Video N>` or `<Audio N>` with no matching file (`--force-prompt` skips the check).
- **A clip takes minutes.** The tool returns within about 30 seconds with `status: pending` and a `next:` command; run it until it completes (see AGENTS.md).

| Flag | Default | Meaning |
|---|---|---|
| `--prompt "<text>"` / `--prompt-file FILE` | required | The prompt (`-` reads stdin). Prefer the file for anything multi-line |
| `--video-audio MODE` | `ref` | Where the `--video` soundtrack goes. `ref`: to the model as `<Audio N>`; the clip's audio is generated. `passthrough`: video 1's track goes into the output unchanged and the model never hears it (don't cite `<Audio N>`). `both`: to the model and unchanged into the output. `off` (or `--no-video-audio`): nowhere |
| `--video-fps F` | 24 | Resample each `--video` to this rate first (the model works at 24). `0` keeps the file's own rate |
| `--video-skip N` | 0 | Skip the first N frames of each `--video` (at 24 fps, 48 frames = 2 s) |
| `--video-frames N` | output length | Load at most N frames of each `--video`; `0` loads the whole file |
| `--video-width W` / `--video-height H` | 0 (keep) | Resize the `--video` frames, e.g. to stop a close-up face in the clip beating the pictures |
| `--duration S` | 10 | 3 to 15 seconds. 3 / 5 / 10 / 15 s are 73 / 124 / 243 / 362 frames. The trained band is about 5 to 15 s |
| `--aspect A` | `4:3 (Standard)` | e.g. `16:9`, `9:16`, `1:1`, `3:4`. `--list-models aspect` shows the exact options |
| `--megapixels M` | 0.2 | Frame size. Larger is slower and costs more |
| `--seed N` | random | Always reported; reuse it to reproduce or tweak a clip |
| `--no-lightning` | lightning on | Turns off the 4-step lightning LoRA and uses 8 steps. Slower; use it for a final identity-locked pass. Same as `--lightning off` (`--lightning on` forces it on) |
| `--ref-size match\|max` | `match` | `max` keeps identity best from the stills but is slower |
| `--lora "file.safetensors:0.8"` | none | Model-only LoRA. Repeat to stack; they apply in the order given. Strength defaults to 1.0 |
| `--steps N` | 4 (8 without lightning) | Override the step count |
| `--sampler NAME` / `--scheduler NAME` | `res_multistep` / `simple` | Override the sampler or scheduler. Only when the user asks |
| `--ckpt NAME` | baked model | Override the diffusion model (exact filename; `--list-models model` shows what is on the account) |
| `--out DIR` | see AGENTS.md | Output folder (default: the `minimax-ref2v` subfolder; see "Output folder" in AGENTS.md) |
| `--key-file PATH` | env var, then `~/.comfy_api_key` | File holding the Comfy Cloud API key. Only needed when the key is somewhere else (see AGENTS.md rule 3) |
| `--force-upload` | off | Upload local files even when the same file is already on Cloud. Only when the user asks |
| `--dry-run` | off | Free check: validates the flags and the prompt and prints the API graph; nothing is uploaded or submitted. A file already on the Cloud account shows by its name, a local file as `<upload:NAME>` |

**If the user wants the reference video's own sound in the result, use `--video-audio both`** (or `passthrough`). With the default `ref` the model generates new audio and does not copy the track, even when the prompt says `fully_copy`. The output keeps the track from video 1's start, so match `--duration` to the clip.

**`both` or `passthrough`?** Use `passthrough` when the clip only donates motion or camera and its sound just has to end up in the result; then don't mention `<Audio N>` in the prompt. Use `both` when mouth or body must follow the sound (dialogue, singing, lipsync, a beat the dance must hit); then cite `<Audio 1>` as `fully_copy` in the prompt.

**Clip length.** A clip just under a 5 / 10 / 15 s step is fine: a 5.0 s clip in a `--duration 5` job (124 frames, 5.17 s) works, and a passed-through soundtrack simply ends about 0.1 s before the picture.

Lightning is a fast pass and can be sloppy on identity and cadence. If the person in the clip doesn't match the references, tell the user and offer `--no-lightning` (and `--ref-size max`) instead of resubmitting on your own.

**Model presets.** Some models need their own sampler, scheduler, steps or lightning setting. Those are stored in the tool and apply automatically when `--ckpt` (or the default model) matches, so don't pass sampling flags to compensate for a model. The `sampling:` result line ends in `(preset)` when one was used. `--list-presets` shows them. Explicit flags still win, and `--no-preset` ignores the preset; use either only when the user asks.

## Model and inference notes

- **Pipeline:** MiniMax H3 Ref2VA generates video and stereo audio in one pass. The text encoder is Qwen3-VL 32B; a video VAE and an audio VAE encode the references. Sampling uses no CFG (a basic guider), so there's no CFG lever.
- **Frames:** output is locked at 24 fps, and the length snaps to a 17-frame grid (3 / 5 / 10 / 15 s = 73 / 124 / 243 / 362 frames). The trained range is about 5 to 15 s; 3 s is allowed for a short plate.
- **References:** MiniMax's official cap is 9 images, but the Comfy node takes 5; a video's soundtrack is the only audio reference. `--ref-size max` encodes stills at up to 2048 px on the short edge: the identity path, and slower.
- **Cost and time:** a reference video adds tokens to every sampler step, so expect about 2 to 3 times the wall time of a pictures-only run.
- **Lightning** (the default 4-step LoRA) is a fast draft pass. It's looser on identity and cadence; `--no-lightning` is the lock pass.
- **Models:** most listed checkpoints are hybrid H3 builds. A first/last-frame-only checkpoint won't follow the six-section format.

## Models

Use the default unless the user asks for a different model. These are confirmed to work with `--ckpt` (exact filename; the `.safetensors` extension can be left off):

| Model (`--ckpt`) | |
|---|---|
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta6_int8.safetensors` | Default |
| `TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta7_int8HQ.safetensors` | |
| `TenStrip__10Eros-Max__10Eros_Max_h3_TURBO-hybrid_beta5_int8.safetensors` | |
| `10erosMaxInt8Ref2va_v11.safetensors` | |
| `minimax_h3_ref2va_pruned_int8_convrot.safetensors` | |

Compatible LoRAs (pass with `--lora "<file>:<strength>"`; only when the user asks for one). Use the recommended strength unless the user gives another:

| LoRA (`--lora`) | Recommended strength |
|---|---|
| `MysticXXX_MMH3-V5-ref2va.safetensors` | 0.5 (`--lora "MysticXXX_MMH3-V5-ref2va.safetensors:0.5"`) |
| `MysticXXX_MMH3-V4.safetensors` | 0.5 (`--lora "MysticXXX_MMH3-V4.safetensors:0.5"`) |

## Finding LoRA and model names

```bash
python3 /home/workdir/grok-harness/skills/minimax-ref2v/scripts/minimax_ref2v.py --list-models lora --filter <text>
```

Kinds: `model`, `lora`, `aspect`, `sampler`, `scheduler`.

## Example result

```
status: completed
path: /workspace/artifacts/minimax-ref2v/ref2v_261112-221500_s4815162342.mp4
clip: 10s, 24 fps, 243 frames, 4:3 (Standard)
refs: 2
seed: 4815162342
sampling: 4 steps (lightning), res_multistep/simple
model: TenStrip__10Eros-Max__10Eros_Max_h3_8stepTURBO_beta6_int8.safetensors
prompt_id: 1234abcd-...
```
