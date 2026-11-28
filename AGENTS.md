# AGENTS.md — Reel Stack Agent Operating Guide

This file tells AI coding agents (Antigravity, Claude Code, Cursor, Codex, etc.) how to operate this repository and the user's Reel Knowledge Base.

## 1. Recognized User Intents & Commands

### A. Process the Inbox (`"proceed inbox"`, `"proceed to the inbox"`, `"proceed"`, `"process inbox"`)
When the user says any of these phrases:
1. Inspect every `<reel_id>/` folder inside `inbox/`.
2. For each folder lacking `extracted.json`:
   - Read `bundle.json` and `PROMPT.md`.
   - Visually inspect every image in `frames/*.jpg` alongside its OCR/spoken hints.
   - Fix Whisper translation phonetics (e.g., `"depots"` → `"repos"`, `"levels"` → `"evals"`, `"audited"` → `"outdated"`) using caption + frames.
   - **URL resolution:** Check caption, transcript, frames, and `user_notes` first. If a specific tool, project, or GitHub repo is named without a full URL, use web search to look up and **verify** its official GitHub repository and website/docs URL. Never guess URLs from memory.
   - **Missing links:** Only if a promised repo/website/link is not in local sources AND cannot be retrieved via search, leave that list empty (`[]`), set `"needs_link": true`, list what is missing in `"missing"` (e.g. `["github"]`), and explicitly ask the user in your reply to paste it.
   - Write valid JSON to `inbox/<reel_id>/extracted.json`.
3. Save all notes to the Obsidian vault (uses `config.toml` `vault_reels_dir`, which automatically updates `_index.md`, creates `Reels Library.base`, and deletes temporary `downloads/`, `frames/`, and `inbox/` files):
   - Windows: `.\.venv\Scripts\python.exe -m pipeline.note save-all`
   - macOS/Linux: `./.venv/bin/python -m pipeline.note save-all`
4. Report what was saved (with clickable links to the `.md` notes). If any reel had `needs_link: true`, ask the user to paste the missing link.

### B. Query / Use the Reel Knowledge Base
When the user says things like:
- `"open my reel knowledge base"`
- `"open or use my reel knowledge"` / `"use my saved reel knowledge"`
- `"help me find a tool from my saved reels"` / `"used or help me find a tool from my saved reels"`
- `"what are the reels saved in my reel knowledge base?"`
- `"give me"` / `"tell me"` (about saved reels, tools, or topics)

Do this:
1. Resolve the vault reels directory from `config.toml` (`obsidian.vault_reels_dir`) or `REEL_STACK_VAULT_DIR`, falling back to `./reels`.
2. **Read `_index.md` inside that folder FIRST** (do not read every `.md` file upfront).
3. If the user wants an overview (`"what reels are saved?"`, `"open my reel knowledge base"`): summarize categories, tools, 1-line `gist` descriptions, clickable `[[Note]]` links, and GitHub/Website links from `_index.md` (mentioning any `Needs Link` items).
4. If the user wants a specific tool/topic or recommendation: match against `_index.md` (and grep `search_terms:` / `tags:` in the `.md` files if needed), open only the relevant 1–3 `.md` notes, and give them the exact commands, key points, and links.

### C. Attach a Pasted Link / File Later
When the user provides a missing URL, note, or file for a reel:
```bash
python -m pipeline.note attach <REEL_ID_OR_NOTE_NAME> --github "https://..." --website "https://..." --link "https://..." --note "..." --file path/to/file
```

## 2. Project Layout
- `pipeline/download.py` — `yt-dlp` reel video & `/p/` image/carousel slide downloader + `.info.json` metadata
- `pipeline/transcribe.py` — `faster-whisper` (`medium`, `task="translate"`, skips image-only posts & silent clips) + timestamps via `ffmpeg`
- `pipeline/frames.py` — 4-step dynamic scene + `dHash` + local `RapidOCR` funnel (0–5 frames on reels, up to 25 slides on posts)
- `pipeline/extract.py` — Agent Mode `inbox/<id>/` bundler + JSON schema validator
- `pipeline/note.py` — Content-named Obsidian `.md` writer, `attach`, `save-all`, `_index.md`, `Reels Library.base`, auto-cleanup
- `pipeline/run.py` — Single URL, `urls.txt`, and `--sync` runner
- `pipeline/sync.py` — Pulls `pending` rows from Supabase (`pending_reels`) and marks `done`/`failed`
- `supabase/` — Postgres migration + `telegram-webhook` Edge Function (Layer 8 phone capture)
