---
name: reel-stack
description: "Process saved Instagram Reels inbox into Obsidian notes and search/use the user's Saved Reels Knowledge Base across any conversation."
---

# Reel Stack — Saved Reels Knowledge Base & Inbox Processor

## When to Use This Skill
Trigger this skill whenever the user says any of the following (or close variations):
- **Process Inbox:** `"proceed inbox"`, `"proceed to the inbox"`, `"proceed"`, `"process inbox"`, `"save inbox to obsidian"`
- **Browse / Open Knowledge Base:** `"open my reel knowledge base"`, `"what are the reels saved in my reel knowledge base?"`, `"show my saved reels"`
- **Find / Use Saved Reel Knowledge:** `"open or use my reel knowledge"`, `"use my saved reel knowledge"`, `"help me find a tool from my saved reels"`, `"used or help me find a tool from my saved reels"`, `"give me ... from saved reels"`, `"tell me ... from saved reels"`

## Locating the Workspace & Vault
1. **Repo path:** Check the current workspace first; if operating from another project, check `D:\Reel_Stack` (or check `config.toml` inside it).
2. **Obsidian Reels Folder (`vault_reels_dir`):** Read `config.toml` (`[obsidian] vault_reels_dir`) or `REEL_STACK_VAULT_DIR`. For this workspace setup, it resolves to `D:\Second_Brain\Second_Brain\reels` (or `./reels` in fresh clones).

---

## Workflow 1: `"proceed inbox"` / `"proceed to the inbox"` / `"proceed"`
1. Inspect every `<reel_id>/` subfolder in `inbox/`.
2. For each folder missing `extracted.json`:
   - Read `bundle.json` and `PROMPT.md`.
   - Visually inspect every image in `frames/*.jpg` alongside its OCR/spoken hints.
   - Fix Whisper phonetic slips (e.g., `"depots"` → `"repos"`, `"levels"` → `"evals"`, `"audited"` → `"outdated"`).
   - **URL resolution:** First check caption, transcript, frames, and `user_notes`. If a named tool, package, or repo lacks a full URL, use web search to look up and **verify** the official GitHub repo and website/docs URL. Never guess URLs from memory.
   - **Unretrievable links:** Only if a promised URL cannot be found locally or via search, leave its list empty (`[]`), set `"needs_link": true` + `"missing": ["github" | "website" | "link"]`, and **explicitly ask the user to paste it** in your final reply.
   - Write valid JSON to `inbox/<reel_id>/extracted.json`.
3. Save all notes to Obsidian (automatically updates `_index.md`, `Reels Library.base`, and deletes temp `downloads/`, `frames/`, `inbox/` artifacts):
   - Windows: `.\.venv\Scripts\python.exe -m pipeline.note save-all`
   - macOS/Linux: `./.venv/bin/python -m pipeline.note save-all`
4. Summarize saved notes with clickable links (and ask for any `missing` links).

---

## Workflow 2: Querying / Using Saved Reel Knowledge
1. **Always read `<vault_reels_dir>/_index.md` FIRST** (never scan every `.md` file upfront).
2. **If asked what's saved / to open the knowledge base:** Present the categorized summary from `_index.md` with clickable file links, 1-line `gist` descriptions, and GitHub/Website URLs (and note `Reels Library.base` for interactive filtering in Obsidian).
3. **If asked to find/use a tool or concept:** Match against `_index.md` (or search `search_terms:` / `tags:` in `<vault_reels_dir>/*.md` if needed), read only the relevant 1–3 `.md` notes, and provide the exact CLI commands, links, and full notes so the user can apply them immediately in their current task.

---

## Workflow 3: Attaching a Missing Link / File
When the user pastes a missing URL, note, or file:
```bash
python -m pipeline.note attach <REEL_ID_OR_NOTE_NAME> --github "..." --website "..." --link "..." --note "..." --file "..."
```
