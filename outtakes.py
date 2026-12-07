#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["osxphotos>=0.78"]
# ///
"""Outtakes: clean up an Apple Photos library. You make every decision.

  ingest   read the Photos library (needs Full Disk Access) and copy 1024px thumbnails into runs/<run>/
  analyze  group bursts, ask the vision model for keepers and junk, write runs/<run>/review.html
  apply    copy the photos you confirmed as culls to the archive folder, then add them to the "Cull review" album
  archive  the same for everything in a Photos album, for example "Videos to cull"
  videos   put your biggest videos in the album "Big videos" and create an empty "Videos to cull"
Nothing here deletes anything from Photos.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import tomllib
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
# Change these in config.toml (see config.example.toml), not here. Command-line flags win over both.
SETTINGS = {
    "api_url": "https://gw.lunaroute.com/v1/chat/completions",
    "api_key_env": "LUNAROUTE_API_KEY",
    "model": "deepseek-4.1-flash",
    "burst_gap_seconds": 30,
    "min_video_mb": 250,
    "review_album": "Cull review",
    "archive_folder": "~/Pictures/Outtakes Archive",
    "runs_folder": str(ROOT / "runs"),
}


def load_config():
    path = ROOT / "config.toml"
    if path.exists():
        config = tomllib.loads(path.read_text())
        if unknown := config.keys() - SETTINGS.keys():
            raise SystemExit(f"Unknown setting in config.toml: {', '.join(sorted(unknown))}")
        SETTINGS.update(config)


JUNK_CATEGORIES = ["accidental", "blurry", "screenshot", "document", "other"]
RECEIPT = re.compile(r"receipt|invoice|\bbill\b|ticket", re.I)  # backstop: never cull a photo the model describes this way

BURST_PROMPT = """These {n} photos were taken within moments of each other. Each photo is preceded by its number.

1. Sort them into groups of near-duplicates: the same people and scene in essentially the same shot. A photo
   that is a genuinely different shot (different people, pose, angle, zoom, or a moment worth keeping on its
   own) gets its own group, even if it is a group of one.
2. Within each group, list the members from best to worst. Best means every face visible and unobstructed,
   eyes open, nobody blinking or looking away, good expressions, sharp focus, good exposure and framing.
   Then say how many from the top of that list to keep. Be generous: keep every photo that adds something (a
   different expression, a different person looking their best, a noticeably different framing) and cull only
   photos that are clearly worse or add nothing. Keep at least 2 in any group of more than 2.
3. Separately, list any photo that is junk whatever group it resembles: accidental (pocket, floor, finger over
   the lens), badly blurred, a screenshot, or a utility photo of a document, label, sign or whiteboard.
   A receipt, invoice, bill or ticket (any proof of a payment or charge) is never junk: group it like any photo.

Before grouping, look at each photo on its own: a badly blurred or pixelated photo is junk, never a group member.
Every photo number must appear exactly once: either in one group's members or in junk."""

SINGLES_PROMPT = """Here are {n} unrelated photos from a personal library. Each photo is preceded by its number.

Give a verdict for every photo number. Look at each photo on its own and say what it shows and how sharp it is,
then choose: "accidental" (pocket, floor, finger over the lens), "blurry" (badly blurred or pixelated),
"screenshot", "document" (utility photo of a document, label, sign or whiteboard), "other" junk, or "keep".
Ordinary photos of people, places, pets, food and events are "keep", even if imperfect. A receipt, invoice, bill
or ticket (any proof of a payment or charge) is always "keep"."""

JUNK_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "photo": {"type": "integer"},
            "category": {"type": "string", "enum": JUNK_CATEGORIES},
            "why": {"type": "string"},
        },
        "required": ["photo", "category", "why"],
        "additionalProperties": False,
    },
}
GROUPS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "label": {"type": "string"},
            "members": {"type": "array", "items": {"type": "integer"}},
            "keep": {"type": "integer"},
            "why": {"type": "string"},
        },
        "required": ["label", "members", "keep", "why"],
        "additionalProperties": False,
    },
}


SINGLES_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "photo": {"type": "integer"},
            "why": {"type": "string"},
            "verdict": {"type": "string", "enum": ["keep", *JUNK_CATEGORIES]},
        },
        "required": ["photo", "why", "verdict"],
        "additionalProperties": False,
    },
}


def schema(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def ingest(args):
    import osxphotos

    thumbs = args.run_dir / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)
    photos = osxphotos.PhotosDB().photos(
        movies=False,
        from_date=datetime.fromisoformat(args.from_date),
        to_date=datetime.fromisoformat(args.to_date),
    )
    rows, skipped = [], []
    for p in sorted(photos, key=lambda p: p.date):
        if p.hidden or p.shared or (p.syndicated and not p.saved_to_library):  # not photos you can cull
            continue
        src = next((s for s in [*p.path_derivatives, p.path_edited, p.path] if s and os.path.exists(s)), None)
        if not src:
            skipped.append({"uuid": p.uuid, "date": p.date.isoformat(), "filename": p.original_filename, "icloud_only": bool(p.iscloudasset and p.ismissing)})
            continue
        dst = thumbs / f"{p.uuid}.jpg"
        if not dst.exists():
            subprocess.run(
                ["sips", "-Z", "1024", "-s", "format", "jpeg", "-s", "formatOptions", "70", src, "--out", str(dst)],
                check=True,
                capture_output=True,
            )
        rows.append({"uuid": p.uuid, "date": p.date.isoformat(), "filename": p.original_filename})
    (args.run_dir / "photos.json").write_text(json.dumps(rows, indent=1))
    (args.run_dir / "skipped.json").write_text(json.dumps(skipped, indent=1))
    icloud = sum(s["icloud_only"] for s in skipped)
    print(f"{len(rows)} photos ingested into {args.run_dir}")
    print(f"{len(skipped)} skipped with no local image file: {icloud} are in iCloud only, {len(skipped) - icloud} unexplained (see skipped.json)")


def units(rows, gap, batch):
    """Split date-sorted photos into ("burst", [...]) and ("singles", [...]) model requests."""
    clusters, prev = [], None
    for r in rows:
        t = datetime.fromisoformat(r["date"])
        if prev is not None and (t - prev).total_seconds() <= gap:
            clusters[-1].append(r)
        else:
            clusters.append([r])
        prev = t
    bursts, singles = [], []
    for c in clusters:
        for i in range(0, len(c), batch):
            chunk = c[i : i + batch]
            (bursts if len(chunk) > 1 else singles).append(chunk)
    singles = [p for s in singles for p in s]
    return [("burst", b) for b in bursts] + [("singles", singles[i : i + batch]) for i in range(0, len(singles), batch)]


def ask(model, prompt, photos, thumbs, response_schema):
    content = [{"type": "text", "text": prompt.format(n=len(photos))}]
    for i, p in enumerate(photos, 1):
        b64 = base64.b64encode((thumbs / f"{p['uuid']}.jpg").read_bytes()).decode()
        content.append({"type": "text", "text": f"Photo {i}:"})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    body = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "response_format": {"type": "json_schema", "json_schema": {"name": "verdict", "strict": True, "schema": response_schema}},
    }
    req = urllib.request.Request(
        SETTINGS["api_url"],
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ[SETTINGS['api_key_env']]}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(json.load(resp)["choices"][0]["message"]["content"])


def check(result, n):
    """Raise ValueError unless every photo number appears exactly once."""
    seen = [j["photo"] for j in result["junk"]]
    for g in result["groups"]:
        seen += g["members"]
    if sorted(seen) != list(range(1, n + 1)):
        raise ValueError(f"expected each of 1..{n} once, got {sorted(seen)}")


def judge(kind, photos, args):
    prompt, response_schema = (
        (BURST_PROMPT, schema(groups=GROUPS_SCHEMA, junk=JUNK_SCHEMA)) if kind == "burst" else (SINGLES_PROMPT, schema(photos=SINGLES_SCHEMA))
    )
    error = None
    for _ in range(3):
        try:
            result = ask(args.model, prompt, photos, args.run_dir / "thumbs", response_schema)
            if kind == "singles":  # same shape as a burst: kept photos are groups of one
                verdicts = result["photos"]
                result = {
                    "groups": [{"label": "", "members": [v["photo"]], "keep": 1, "why": v["why"]} for v in verdicts if v["verdict"] == "keep"],
                    "junk": [{"photo": v["photo"], "category": v["verdict"], "why": v["why"]} for v in verdicts if v["verdict"] != "keep"],
                }
            check(result, len(photos))
            return {"result": result}
        except urllib.error.HTTPError as e:
            if e.code < 500:  # wrong key, model or request: stop rather than mark every set unsorted
                raise SystemExit(f"The AI provider refused the request ({e.code}): {e.read()[:300].decode(errors='replace')}")
            error = f"gateway error {e.code}: {e.read()[:200].decode(errors='replace')}"
        except (TimeoutError, urllib.error.URLError) as e:  # gateway stalled or dropped the connection
            error = f"gateway did not answer: {e}"
        except (ValueError, KeyError, TypeError) as e:  # bad model output
            error = str(e)
    return {"error": error}


def analyze(args):
    if SETTINGS["api_key_env"] not in os.environ:
        raise SystemExit(f"Set your AI provider key first: export {SETTINGS['api_key_env']}=your-key")
    rows = json.loads((args.run_dir / "photos.json").read_text())
    cache_path = args.run_dir / "verdicts.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    cache = {k: v for k, v in cache.items() if "result" in v}  # never reuse a failure
    todo = units(rows, args.gap, args.batch)
    moments, junk, failed = [], [], 0  # a moment is one burst (all its chunks); junk here is standalone photos only
    last_end = None
    for n, (kind, photos) in enumerate(todo, 1):
        prompt = BURST_PROMPT if kind == "burst" else SINGLES_PROMPT  # in the key so a prompt change re-judges
        key = hashlib.sha1((prompt + args.model + "".join(p["uuid"] for p in photos)).encode()).hexdigest()
        if key not in cache:
            print(f"[{n}/{len(todo)}] {kind} of {len(photos)}", flush=True)
            verdict = judge(kind, photos, args)
            if "result" in verdict:  # failures are not cached, so the next run tries them again
                cache[key] = verdict
                cache_path.write_text(json.dumps(cache))
        else:
            verdict = cache[key]
        if kind == "burst":
            start = datetime.fromisoformat(photos[0]["date"])
            if last_end is None or (start - last_end).total_seconds() > args.gap:  # chunks of one burst share a moment
                moments.append({"groups": [], "junk": []})
            last_end = datetime.fromisoformat(photos[-1]["date"])
            moment = moments[-1]
        if "error" in verdict:
            failed += 1
            if kind == "burst":
                moment["groups"].append({"label": "The model could not sort these, so all are kept", "note": verdict["error"], "photos": [{**p, "keep": True} for p in photos]})
            else:
                print(f"  singles batch {n} not judged: {verdict['error']}")
            continue
        result = verdict["result"]
        flagged = [{**photos[j["photo"] - 1], "keep": False, "category": j["category"], "note": j["why"]} for j in result["junk"] if not RECEIPT.search(j["why"])]
        if kind == "singles":
            junk += flagged
            continue
        rescued = [{"label": "", "members": [j["photo"]], "keep": 1, "why": j["why"]} for j in result["junk"] if RECEIPT.search(j["why"])]
        for g in result["groups"] + rescued:
            floor = min(2, len(g["members"]) - 1)  # always the top 2 of a set over 2, the top 1 of a pair
            keepers = g["members"][: max(g["keep"], floor, 1)]  # members are ordered best first
            moment["groups"].append({"label": g["label"], "note": g["why"], "photos": [{**photos[i - 1], "keep": i in keepers} for i in g["members"]]})
        moment["junk"] += flagged
    # a moment where every photo is its own kept group has nothing to decide
    moments = [m for m in moments if m["junk"] or any(len(g["photos"]) > 1 for g in m["groups"])]
    data = {"run": args.run_dir.name, "scanned": len(rows), "moments": moments, "junk": junk}
    page = (ROOT / "review_template.html").read_text().replace("/*DATA*/", json.dumps(data).replace("</", "<\\/"))
    (args.run_dir / "review.html").write_text(page)
    culls = sum(not p["keep"] for m in moments for g in m["groups"] for p in g["photos"]) + sum(len(m["junk"]) for m in moments) + len(junk)
    print(f"{len(rows)} photos scanned, {len(moments)} moments to compare, {len(junk)} standalone junk candidates, {culls} proposed culls")
    if failed:
        print(f"{failed} of {len(todo)} requests failed and their photos are all kept; run analyze again to retry them")
    print(f"Review: open '{args.run_dir / 'review.html'}'")


APPLY_SCRIPT = """
on run argv
  set found to {}
  set missing to {}
  tell application "Photos"
    repeat with u in rest of argv
      try
        set end of found to media item id ((u as text) & "/L0/001")
      on error message number code
        if code is not -1728 then error message number code -- -1728 means Photos has no such photo
        set end of missing to (u as text)
      end try
    end repeat
    if not (exists album (item 1 of argv)) then make new album named (item 1 of argv)
    if found is not {} then add found to album (item 1 of argv)
  end tell
  set AppleScript's text item delimiters to linefeed
  return missing as text
end run
"""


EXPORT_SCRIPT = """
on run argv
  set destination to POSIX file (item 2 of argv) as alias
  tell application "Photos"
    try
      set m to media item id ((item 1 of argv) & "/L0/001")
    on error message number code
      if code is -1728 then return "missing" -- Photos has no such photo
      error message number code
    end try
    with timeout of 1800 seconds
      export {m} to destination with using originals
    end timeout
    return (size of m) as text
  end tell
end run
"""

ALBUM_SCRIPT = """
on run argv
  set out to {}
  tell application "Photos"
    repeat with m in media items of album (item 1 of argv)
      set d to date of m
      set end of out to (id of m) & tab & (year of d) & "-" & ((month of d) as integer) & "-" & (day of d) & tab & (filename of m)
    end repeat
  end tell
  set AppleScript's text item delimiters to linefeed
  return out as text
end run
"""


LIBRARY_SCRIPT = """
tell application "Photos"
  with timeout of 600 seconds
    set columns to {id of media items, filename of media items, size of media items}
  end timeout
end tell
set AppleScript's text item delimiters to linefeed
return columns as text
"""
VIDEO_TYPES = (".mov", ".mp4", ".m4v", ".avi", ".3gp", ".mpg", ".mpeg", ".mts", ".wmv")


def osascript(script, *argv):
    done = subprocess.run(["osascript", "-e", script, *argv], capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"Photos refused the request: {done.stderr.strip()}")
    return done.stdout.strip()


def archive_photo(uuid, info, archive):
    """Export one original into the archive and check its size. Returns "ok", "missing", or an error message."""
    prefix = f"{info['date'][:10]}_{uuid[:8]}_"
    if any(archive.glob(prefix + "*")):  # only checked copies get this name, so an earlier run finished it
        return "ok"
    with tempfile.TemporaryDirectory(dir=archive, prefix=".exporting-", ignore_cleanup_errors=True) as staging:
        try:
            done = subprocess.run(["osascript", "-e", EXPORT_SCRIPT, uuid, staging], capture_output=True, text=True, timeout=1860)
        except subprocess.TimeoutExpired:
            return "Photos did not finish the download in 30 minutes"
        if done.returncode:
            return done.stderr.strip()
        if done.stdout.strip() == "missing":
            return "missing"
        expected = float(done.stdout)
        exported = list(Path(staging).iterdir())  # a live photo exports as an image plus a .mov
        sizes = [f.stat().st_size for f in exported]
        if not any(abs(size - expected) <= expected * 1e-6 for size in sizes):  # Photos rounds very large sizes
            return f"the copy does not match the original: expected {expected:.0f} bytes, got {sizes}"
        for f in exported:
            f.rename(archive / (prefix + f.name))
    return "ok"


def archive_then_queue(uuids, photos, args):
    """Copy originals to the archive, then put only the copied ones in the album that is safe to delete from."""
    archive = args.archive.expanduser()
    archive.mkdir(parents=True, exist_ok=True)
    archived, missing, failed = [], [], []
    for n, uuid in enumerate(uuids, 1):
        outcome = archive_photo(uuid, photos[uuid], archive)
        if outcome == "ok":
            archived.append(uuid)
        elif outcome == "missing":
            missing.append(uuid)
        else:
            failed.append((uuid, outcome))
        if n % 25 == 0:
            print(f"  {n}/{len(uuids)} done", flush=True)
    print(f"{len(archived)} of {len(uuids)} originals are copied and checked in '{archive}'.")
    if archived:
        osascript(APPLY_SCRIPT, args.album, *archived)
        print(f"Those {len(archived)} are in the Photos album '{args.album}'. Nothing was deleted.")
    if missing:
        print(f"{len(missing)} are not in your Photos library (usually 'Shared with You' pictures you never saved), so they were left out:")
        print("  " + ", ".join(photos[u]["filename"] for u in missing))
    if failed:
        print(f"{len(failed)} could NOT be copied, so do not delete them; run this again to retry:")
        for uuid, why in failed:
            print(f"  {photos[uuid]['filename']}: {why}")


def apply(args):
    decisions = json.loads(Path(args.decisions).read_text())
    photos = {r["uuid"]: r for r in json.loads((args.runs / decisions["run"] / "photos.json").read_text())}
    archive_then_queue(decisions["cull"], photos, args)


def archive_album(args):
    photos = {}
    for line in osascript(ALBUM_SCRIPT, args.source).splitlines():
        photo_id, date, filename = line.split("\t")
        year, month, day = map(int, date.split("-"))
        photos[photo_id.split("/")[0]] = {"date": f"{year:04}-{month:02}-{day:02}", "filename": filename}
    archive_then_queue(list(photos), photos, args)


def videos(args):
    cells = osascript(LIBRARY_SCRIPT).split("\n")
    count = len(cells) // 3
    items = [(float(size), photo_id.split("/")[0]) for photo_id, name, size in zip(cells[:count], cells[count : 2 * count], cells[2 * count :], strict=True) if name.lower().endswith(VIDEO_TYPES)]
    big = [item for item in items if item[0] >= args.min_mb * 1e6]
    print(f"{len(items)} videos use {sum(size for size, _ in items) / 1e9:.1f} GB; {len(big)} are {args.min_mb} MB or more and use {sum(size for size, _ in big) / 1e9:.1f} GB")
    if big and not args.dry_run:
        osascript(APPLY_SCRIPT, "Big videos", *[uuid for _, uuid in big])
        osascript('tell application "Photos" to if not (exists album "Videos to cull") then make new album named "Videos to cull"')
        print("They are in the Photos album 'Big videos'. Drag the ones you don't want into 'Videos to cull'.")


def main():
    load_config()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=Path, default=Path(SETTINGS["runs_folder"]), help="directory holding run folders")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("ingest")
    p.add_argument("run")
    p.add_argument("--from", dest="from_date", required=True, help="YYYY-MM-DD")
    p.add_argument("--to", dest="to_date", required=True, help="YYYY-MM-DD (exclusive)")
    p = sub.add_parser("analyze")
    p.add_argument("run")
    p.add_argument("--model", default=SETTINGS["model"])
    p.add_argument("--gap", type=int, default=SETTINGS["burst_gap_seconds"], help="seconds between shots that still count as one burst")
    p.add_argument("--batch", type=int, default=20, help="most photos sent in one model request")
    copying = argparse.ArgumentParser(add_help=False)
    copying.add_argument("--album", default=SETTINGS["review_album"], help="album that collects photos and videos with a checked copy")
    copying.add_argument("--archive", type=Path, default=Path(SETTINGS["archive_folder"]), help="folder for copies of the originals")
    p = sub.add_parser("apply", parents=[copying])
    p.add_argument("decisions", help="decisions JSON exported from review.html")
    p = sub.add_parser("archive", parents=[copying])
    p.add_argument("source", help="Photos album whose photos and videos should be copied and queued for deletion")
    p = sub.add_parser("videos")
    p.add_argument("--min-mb", type=int, default=SETTINGS["min_video_mb"])
    p.add_argument("--dry-run", action="store_true", help="only report the numbers")
    args = parser.parse_args()
    args.runs = args.runs.expanduser()
    if args.command in ("ingest", "analyze"):
        args.run_dir = args.runs / args.run
    {"ingest": ingest, "analyze": analyze, "apply": apply, "archive": archive_album, "videos": videos}[args.command](args)


if __name__ == "__main__":
    main()
