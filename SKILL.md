---
name: outtakes
description: Declutter a Mac Photos library and free up space. Finds near-duplicate bursts, screenshots, blurry and accidental shots with a vision model, shows them on a local review page, surfaces the biggest videos, and downloads a checked copy of every original before anything is queued for deletion. Use when someone on a Mac wants to clean up, cull, dedupe or shrink their Apple Photos library, pick the best shot from bursts, or find videos that take up space.
---

# Outtakes

`outtakes.py`, next to this file, does the work; the person makes every decision. It never deletes anything from Photos.

## Rules

- Never delete from Photos or from the archive. The person deletes, in Photos, from the "Cull review" album.
- Everything in "Cull review" must have a checked copy first. Only `apply` and `archive` may add to it.
- Before the first `analyze`, tell the person that 1024px thumbnails of their photos go to the model provider, name the provider, and get a yes. `videos` and `archive` send nothing anywhere.
- Do not open their photos yourself; work from counts and the model's text reasons.

## Setup

1. Needs macOS with Photos, and `uv` (`brew install uv`).
2. These commands assume the repository is cloned at `~/outtakes`. Run data, including thumbnails, goes in `~/outtakes/runs/`, which git ignores. Never commit or share it.
3. For photos only, a vision model behind an OpenAI-style chat completions endpoint with `json_schema` support:
   - Lunaroute (default): set `LUNAROUTE_API_KEY`. The default model is `deepseek-4.1-flash`.
   - Anything else: `cp config.example.toml config.toml`, then set `api_url`, `api_key_env` and `model` there.
   - The person sets keys in their own shell; never ask them to paste a key into chat.

## Start with videos

A few big videos usually free far more space than hundreds of photos, and this needs no model.

1. `~/outtakes/outtakes.py videos --dry-run`, then without `--dry-run`. Change the cutoff with `--min-mb`.
2. The person drags unwanted videos from "Big videos" into "Videos to cull".
3. `~/outtakes/outtakes.py archive "Videos to cull"`

The first command that talks to Photos raises a macOS prompt to control Photos. It appears on the Mac's own screen, and commands hang until it is answered.

## Photos

1. **Ingest one month first.** This reads the library file, so it needs Full Disk Access. Have the person grant that to Terminal only (System Settings > Privacy & Security > Full Disk Access), reopen Terminal, run it themselves, and turn the access off afterwards:
   `~/outtakes/outtakes.py ingest 2026-11 --from 2026-11-01 --to 2026-12-01` (`--to` is exclusive)
2. **Analyze:** `~/outtakes/outtakes.py analyze 2026-11`. Expect 5 seconds to several minutes per request. For long runs, have them run it in Terminal under `caffeinate -i`. Rerunning resumes and retries failures; photos from failed requests are kept.
3. **Review:** `open ~/outtakes/runs/2026-11/review.html`. Click a photo to compare its whole moment, use N/P to move between moments and space to flip keep or cull, then click Export decisions.
4. **Apply:** `~/outtakes/outtakes.py apply ~/Downloads/decisions-2026-11.json`. Use the newest file if the browser saved several.

Tell the person to expect mistakes: early use put the picks at 70 to 80% right. Point them to the "document" and "other" junk first. Receipts and tickets are meant to be kept, but medical close-ups, notes and similar can be flagged.

## Deleting

In "Cull review", select and press Cmd-Delete. Plain Delete only removes items from the album. Deleted items stay in Recently Deleted for 30 days, and with iCloud Photos on they disappear from every device.

Copies go to `~/Pictures/Outtakes Archive` (change with `--archive`). They are originals, without edits or trims made in Photos. A copy on the same Mac frees iCloud and phone space but not Mac space; move the archive to another drive for that.

## Troubleshooting

- "Operation not permitted" during ingest: the app running the command lacks Full Disk Access.
- Hanging, or error -1743: check for the prompt on the Mac, then System Settings > Privacy & Security > Automation.
- "not in your Photos library": usually "Shared with You" pictures that were never saved.
- Similar photos in separate moments: shots more than 30 seconds apart are not compared. Raise `--gap`, which re-judges the affected groups.
