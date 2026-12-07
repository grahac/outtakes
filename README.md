# Outtakes

> [!WARNING]
> **This is alpha software. Use it at your own risk.** It has only been tested on one Mac, and things may break or change. Back up your Photos library first, and check that the saved copies open before you delete anything.

Clean up your Apple Photos library on a Mac. Outtakes finds the videos taking up the most space, the twenty near-identical shots where you only need one, and the screenshots, blurry photos and pocket shots. You decide what goes.

**Outtakes never deletes anything from Photos.** It saves a copy of each original, checks the copy's size, and only then adds the item to an album called "Cull review". You delete from there yourself.

- [What you need](#what-you-need)
- [Install](#install)
- [Free up space: big videos](#free-up-space-big-videos)
- [Cut clutter: similar photos and junk](#cut-clutter-similar-photos-and-junk)
- [Settings](#settings)
- [Commands](#commands)
- [Privacy](#privacy)
- [How it works](#how-it-works)
- [Limits](#limits)
- [Troubleshooting](#troubleshooting)
- [Use it with Claude Code](#use-it-with-claude-code)

## What you need

- A Mac with Apple Photos. So far it has only been tested on macOS 27 with Photos 12.
- [Homebrew](https://brew.sh), to install `uv`, which runs the script.
- Free disk space for the copies.
- For the photo part only: a key for an AI provider. The video part uses no AI.

## Install

Open Terminal and run:

```
brew install uv
git clone https://github.com/grahac/outtakes.git ~/outtakes
```

To update later, run `git -C ~/outtakes pull`.

## Free up space: big videos

Start here. A few dozen big videos often take more space than thousands of photos. Nothing leaves your Mac.

1. Collect your biggest videos:

   ```
   ~/outtakes/outtakes.py videos
   ```

   macOS asks whether Terminal may control Photos. Click Allow.
2. In Photos, open the new "Big videos" album. Drag the ones you don't want into "Videos to cull".
3. Save copies of those:

   ```
   ~/outtakes/outtakes.py archive "Videos to cull"
   ```

4. In the "Cull review" album, select what you want gone and press **Cmd-Delete**. Plain Delete only takes items out of the album.

The cutoff is 250 MB. For smaller videos too, use `videos --min-mb 100`. To see the numbers without changing anything, use `videos --dry-run`.

## Cut clutter: similar photos and junk

> This part sends small (1024-pixel) copies of your photos to an AI provider. See [Privacy](#privacy).

1. **Set your key.** For Lunaroute, the default:

   ```
   export LUNAROUTE_API_KEY=your-key
   ```

   To use another provider, see [Settings](#settings).
2. **Let Terminal read your library.** Go to System Settings > Privacy & Security > Full Disk Access, turn on Terminal, then quit and reopen Terminal. Set your key again if you reopened Terminal after step 1.
3. **Read one month to start.** The `--to` date is not included.

   ```
   ~/outtakes/outtakes.py ingest november --from 2026-11-01 --to 2026-12-01
   ```

   You can turn Full Disk Access off again now.
4. **Have the AI look.**

   ```
   ~/outtakes/outtakes.py analyze november
   ```

   About 300 photos can take 45 minutes, depending on your provider. If it stops, run the same command and it continues. For a long run, put `caffeinate -i` in front so the Mac stays awake.
5. **Review the picks.**

   ```
   open ~/outtakes/runs/november/review.html
   ```

   Click any photo to compare everything from that moment side by side. Fix what's wrong, then click **Export decisions**.

   | Key | What it does |
   |---|---|
   | N / P | Next or previous moment |
   | Left / Right | Move between photos |
   | Space | Switch between keep and cull |
   | Enter | Show one photo alone |
   | Esc | Back |

6. **Save copies of what you're culling.**

   ```
   ~/outtakes/outtakes.py apply ~/Downloads/decisions-november.json
   ```

7. **Delete.** In "Cull review", select and press **Cmd-Delete**.

**Check every pick.** Early use put the AI at about 70 to 80% right. Look hardest at anything tagged "document" or "other". It is told to keep receipts and tickets, but it can miss one, and it may flag things like notes or medical close-ups.

## Settings

Each copy of Outtakes can have its own settings file:

```
cd ~/outtakes
cp config.example.toml config.toml
open -e config.toml
```

Git ignores `config.toml`, so it stays on your Mac.

| Setting | Default | What it does |
|---|---|---|
| `api_url` | Lunaroute | Full chat completions address of your AI provider |
| `api_key_env` | `LUNAROUTE_API_KEY` | Name of the environment variable holding your key, not the key itself |
| `model` | `deepseek-4.1-flash` | Model that judges the photos. It must accept images |
| `burst_gap_seconds` | `30` | Photos this close together are compared as one moment |
| `min_video_mb` | `250` | Smallest video that `videos` collects |
| `review_album` | `Cull review` | Album for items with a checked copy |
| `archive_folder` | `~/Pictures/Outtakes Archive` | Where copies go. Use another drive to free up Mac space |
| `runs_folder` | `runs`, next to the script | Where review pages and thumbnails go |

## Commands

| Command | What it does |
|---|---|
| `videos` | Puts your biggest videos in "Big videos" and creates "Videos to cull" |
| `archive "Album"` | Copies everything in an album, then adds it to "Cull review" |
| `ingest NAME --from DATE --to DATE` | Makes thumbnails of the photos in a date range |
| `analyze NAME` | Sends the thumbnails to the AI and builds the review page |
| `apply FILE` | Copies the photos you chose to cull, then adds them to "Cull review" |

Add `--help` to any command for its options.

## Privacy

- **`videos`, `archive`, `ingest` and `apply`** send nothing to an AI provider. If your originals are in iCloud, Photos downloads them.
- **`analyze`** sends 1024-pixel thumbnails to the provider in your settings. Read its terms before using it on family photos.
- **`runs/`** holds those thumbnails and the AI's descriptions. Git ignores it. Delete it when you're done.
- **Your key** is read from an environment variable and is not saved by Outtakes.

## How it works

1. `ingest` reads the library with [osxphotos](https://github.com/RhetTbull/osxphotos). It skips videos, hidden photos, shared albums, and "Shared with You" pictures you never saved.
2. Photos taken within 30 seconds of each other become one moment.
3. For each moment, the AI groups the near-identical shots and ranks them: everyone's face visible, eyes open, sharp, well framed. It is told to be generous. A group of three or more always keeps at least two.
4. Photos taken on their own are only checked for junk.
5. If the AI fails on a moment, all of its photos are kept.
6. `apply` and `archive` export each original through Photos and compare file sizes. Anything that doesn't match is reported and left out of the album.

## Limits

- Copies are originals, without crops, trims or other edits you made in Photos.
- Copies on the same Mac free up iCloud and your phone, but not the Mac.
- Photos of the same scene more than 30 seconds apart aren't compared, unless you raise `burst_gap_seconds`.
- With iCloud Photos on, deleting removes the item from all your devices. It stays in Recently Deleted for 30 days.

## Troubleshooting

| Problem | Try this |
|---|---|
| "Operation not permitted" during `ingest` | Turn on Full Disk Access for Terminal, then quit and reopen it |
| A command hangs | Look on the Mac's screen for a prompt about controlling Photos |
| "Not authorized" or error -1743 | System Settings > Privacy & Security > Automation, then turn on Photos under Terminal |
| "Set your AI provider key first" | Run the `export` line again. It only lasts for that Terminal window |
| "The AI provider refused the request" | Check your key, `api_url` and `model` |
| "Not in your Photos library" | Usually "Shared with You" pictures you never saved |
| Some items "could NOT be copied" | Run the same command again. Don't delete those until it works |

## Use it with Claude Code

Optional. Outtakes works without it.

```
mkdir -p ~/.claude/skills && ln -s ~/outtakes ~/.claude/skills/outtakes
```

Then ask Claude Code to help clean up your Photos library.

## License

[MIT](LICENSE). Use it however you like. It comes with no warranty.
