# Agent instructions: grok-harness

This repo holds command-line tools ("harnesses") that run image and media workflows on remote services. Each tool comes with a skill describing when and how to use it. These rules apply to every tool here, whichever agent or environment runs them. Each skill only adds what's specific to its tool.

## Setup and paths

**`<repo>`** means the folder containing this AGENTS.md. The commands in the skills are written for Grok's sandbox, where `<repo>` is `/home/workdir/grok-harness`. Anywhere else, replace that prefix with the real `<repo>` path.

- **Already reading this file from disk?** Then the repo is already there and that folder is `<repo>`. Don't download it again.
- **Only have the URL?** Download the repo into a folder you can write to, and use that folder as `<repo>`:

  ```bash
  mkdir -p <repo> && curl -fsSL https://github.com/dartv123/grok-harness/archive/refs/heads/main.tar.gz | tar xz -C <repo> --strip-components=1
  ```

  In Grok's sandbox, use `/home/workdir/grok-harness`. The sandbox resets between conversations, so download again only when the files are missing.
- **Don't go looking** for `/home/workdir`, `/workspace` or `.grok` on other machines. Those paths exist only in Grok's sandbox, and the tools work without them.
- **Requirements:** `python3` 3.10 or newer and outbound HTTPS. Nothing to install.

Then open the `SKILL.md` for the task at hand.

## Skills

| Skill | Use for |
|---|---|
| [`anima-cloud`](skills/anima-cloud/SKILL.md) | Anime/illustration images from text prompts (Anima model on Comfy Cloud) |
| [`minimax-ref2v`](skills/minimax-ref2v/SKILL.md) | Short video clips with audio from reference images and/or reference videos for motion, camera and sound (MiniMax H3 Ref2VA on Comfy Cloud) |
| [`minimax-fl2v`](skills/minimax-fl2v/SKILL.md) | Short video clips with audio that start on one image and land on another, or animate a single first or last frame (MiniMax H3 FL2VA on Comfy Cloud) |
| [`grok-imagine`](skills/grok-imagine/SKILL.md) | Images from a plain-English prompt, or edits of up to 3 reference images (xAI Grok Imagine on Comfy Cloud; paid per image) |
| [`qwen-image-edit`](skills/qwen-image-edit/SKILL.md) | Instruction-based edits of 1 to 3 reference images (replace, restyle, restore, recompose, combine people), or text-to-image (Qwen-Image-Edit 2509/2511 or Rapid AIO on Comfy Cloud). Prefer it for small, local edits where everything else must stay pixel-identical |
| [`minimax-h3-image-edit`](skills/minimax-h3-image-edit/SKILL.md) | Caption-driven edits of 1 to 10 reference images (replace, remove, recolor, recompose, combine, outpaint) or text-to-image, at 4 MP by default and up to 16 MP (MiniMax-H3-Image on Comfy Cloud). Prefer it for combining people or images, keeping a face's identity, reframing, and high resolution |
| [`seedvr-upscale`](skills/seedvr-upscale/SKILL.md) | Upscaling one image (2x by default, up to 8x, or to a set size) with restored detail; also for enhancing other tools' results (SeedVR2 on Comfy Cloud) |

## Rules

1. **Tools are black boxes.** Don't read, unpack, modify or debug scripts (including `skills/_shared/`) or anything under `dev/` unless the user explicitly asks. Run the documented commands and act on the output.
2. **Every submission costs credits.** Submit once per user request. Never resubmit to get around a pending, stalled or failed job. Don't try variations the user didn't ask for.
3. **Secrets.** The tools find the API key themselves, in this order: `COMFY_API_KEY` or `COMFYUI_API_KEY`, `--key-file PATH`, `/home/workdir/.grok/secrets/comfy_api_key` (Grok's sandbox), then `~/.comfy_api_key` (everywhere else). So normally you pass nothing. Use `--key-file` only when the user says the key is somewhere else. If a tool exits 3 with "no API key", ask the user. Don't search the filesystem for keys. Never print, echo, log or paste a key, including in commands you show.
4. **Showing results.** When a run completes, show the user every file listed in `path:` or `paths:`. Those paths are absolute and always correct. Use them as printed and don't guess the location. See "Output folder" below.

## Output folder

Unless you pass `--out DIR`, each tool saves to its own subfolder (named in its SKILL.md: the skill's name, except `anima` for `anima-cloud`), in the first of these that applies:

1. `$HARNESS_OUT/<tool>`, if the `HARNESS_OUT` environment variable is set
2. `/workspace/artifacts/<tool>`, if `/workspace` exists (Grok's sandbox)
3. `./artifacts/<tool>`, under the current directory

The folder is checked before anything is submitted. If it can't be created, the tool exits 3 and no credits are spent.

## Run records

Every submitted job gets a `.json` record in a `sidecars/` folder inside its output folder, with the output's file name (`sidecars/<name>.json` for `<name>.png` or `.mp4`). Its path is printed on the `meta:` line. It holds the tool and version, the `prompt_id`, the status, the full settings (prompt and negative exactly as sent, references, seed, model, sampling, LoRAs) and, once done, the output paths. It never contains the API key.

- **To check or repeat a previous run,** read its record instead of asking the user or guessing: the exact prompt and seed are there.
- **Reading `settings`:** it is the tool's full internal state. Flags the user didn't pass show as `null` (for example `cfg`, `steps`, `ckpt`); the values actually used sit beside them (`sampling`, `seed`, and the model as `model_name`, `model_used` or `model`). `prompt` is what you passed; a `full_prompt` or `prompt_text` field is the text actually sent.
- **`--resume`** finds the record by `prompt_id`, keeps the original file names, and prints the full result block again.
- Don't edit or delete records unless the user asks.

## Before you pay

- **`--dry-run`** is a free check on every tool: it validates the flags and the prompt and prints the API graph (JSON only, exit 0). A problem prints the usual `status: error` block and exits 3. Nothing is uploaded or submitted. Without `--seed` the dry run draws its own random seed, so it won't match the paid run; pass the same `--seed` to both when that matters.
- **Local files aren't uploaded twice.** Before uploading a reference image or video, the tools check whether the same file is already on the user's Cloud account and reuse it; each file gets an `upload: <file>: reused` or `uploaded` line. Pass `--force-upload` only if the user asks for a fresh copy.
- **Files already on the user's Comfy Cloud account** (for example a hashed name like `f4fb…a687.png`): pass the file name as-is where a local path would go. The tool uses it directly and prints a `warning:` saying so.

## Output and exit codes (all tools)

Each tool prints a few `key: value` lines, including `status:`, and exits with one of these codes:

| Exit | `status` | What to do |
|---|---|---|
| 0 | `completed` | Show the files in `path:` / `paths:`. |
| 4 | `pending` | The job is still running. Run the exact command on the `next:` line, as many times as needed. It never starts a new job. You may append `--wait N` (seconds, for example `--wait 300`) so each call waits longer; keep it under your own tool-call time limit. The pending block also shows `seed:` and `meta:`. |
| 1 | `error` / `failed` / `cancelled` | The job or request was rejected. Tell the user the `error:` line. Don't retry unless asked. |
| 2 | `error` / `stalled` | Network or service problem (for example a download that kept stalling). The job itself may be fine. Tell the user. You may run the command on the `next:` line once; it keeps the same output folder and never starts a new job. |
| 3 | `error` | Key, credits, auth or a bad flag. Tell the user the `error:` line. Don't retry. |

Only use a `prompt_id` that a tool printed. `--resume <prompt_id>` keeps waiting for and downloads a job. `--cancel <prompt_id>` removes a job from the queue. Use `--cancel` only when the user asks.
