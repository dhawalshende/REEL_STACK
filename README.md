# Reel Stack

Turn saved Instagram Reels and Posts (single images & multi-slide carousels) into a searchable, structured **Obsidian Knowledge Base** that works for both you and your AI coding agents.

```
Instagram Reel or Post URL(s) (/reel/ or /p/)
  → yt-dlp (video or image/carousel slides + caption/creator metadata)
  → faster-whisper medium (skipped for image posts; translates spoken reels/video slides)
  → smart frame funnel (ffmpeg scene cuts + dHash dedup + local RapidOCR)
  → Agent Mode (inbox/<id>/ + web-verified GitHub/website lookup)
  → Obsidian Vault (<Tool Name>.md + _index.md + Reels Library.base + auto-cleanup)
```

---

## Why Reel Stack?

- **Content-named notes for Graph View:** Files are named after the tool or topic (e.g., `Modern Web Guidance.md`, `Remotion.md`), not random IDs — with safe disambiguation if two reels cover the same topic.
- **Zero raw transcript clutter:** Final Markdown notes keep only reusable knowledge (`name`, `type`, `category`, `gist`, `Summary`, `Setup & Commands`, `Full Notes & Key Points`, `website`, `github`, `links`, `products`, `search_terms`). Irrelevant empty fields are omitted.
- **Zero-waste Smart Frame Funnel:** Dynamic scene detection + `Pillow` perceptual hashing + local `RapidOCR` drops talking-head shots, duplicate slides, and animated captions — keeping `0–5` high-signal frames on reels (`0` when caption + transcript cover everything) and all unique informative slides (`up to 25`) on `/p/` image or mixed carousels.
- **100% free & local pre-processing:** Download, translation/transcription, and OCR run locally on your machine with `$0` API cost. Agent Mode uses your IDE agent (`Antigravity`, `Claude Code`, `Cursor`, `Codex`) with no external API keys needed.
- **Missing-link resolution + attachments:** If a reel names a repo or tool without printing the URL, the AI agent verifies and fetches the official GitHub/website link automatically — or flags `needs_link: true` and asks you to paste it (directly inside `Reels Library.base` or via `attach`).
- **Two Obsidian-wide dashboards (`_index.md` + `Reels Library.base`):** Browse 100+ saved reels on one screen grouped by category, filter/edit inline in Obsidian Bases, and let AI agents scan `_index.md` in one read.
- **Automatic cleanup:** Raw `.mp4`, frames, and `inbox/` bundles are deleted automatically as soon as the Obsidian note is written (`--keep-media` overrides this for debugging).

---

## Quick Setup (2 Steps)

### Windows (PowerShell)
```powershell
git clone https://github.com/dhawalshende/REEL_STACK.git
cd REEL_STACK
.\setup.ps1
```

### macOS / Linux
```bash
git clone https://github.com/dhawalshende/REEL_STACK.git
cd REEL_STACK
chmod +x setup.sh && ./setup.sh
```

The setup script checks/installs `ffmpeg`, creates `.venv`, installs `requirements.txt`, creates your gitignored `config.toml` (pointing to your Obsidian `reels/` folder) and `urls.txt`, and registers the `reel-stack` AI agent skill if supported.

<details>
<summary>Manual setup (if you prefer step-by-step)</summary>

- Requires Python 3.10+ and [`ffmpeg`](https://ffmpeg.org/download.html) (`winget install --id Gyan.FFmpeg -e` on Windows).
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
# Optional — NVIDIA GPU acceleration (CUDA 12):
# pip uninstall -y onnxruntime && pip install -r requirements-gpu.txt
cp config.example.toml config.toml
cp urls.example.txt urls.txt
```
</details>

---

## Daily Workflow

### 1. Collect Links on Phone → Batch Run on PC
Choose either method:
- **Zero-server (copy-paste):** Share reels to WhatsApp "Message Yourself" / Notes, paste into `urls.txt`, then run `python -m pipeline.run`.
- **Telegram Bot + Supabase Queue (Layer 8):** Share directly from Instagram → your private Telegram bot (`supabase/functions/telegram-webhook`). It saves links to Postgres (`pending_reels`) even when your laptop is off; whenever you're on your PC, run:
```bash
# Sync all pending reels queued via Telegram:
python -m pipeline.run --sync

# Or process all URLs in urls.txt:
python -m pipeline.run

# Or process a single reel or post:
python -m pipeline.run "https://www.instagram.com/reel/<REEL_ID>/"
python -m pipeline.run "https://www.instagram.com/p/<POST_ID>/"
```
Already-processed reels (checked by frontmatter `id:` in your Obsidian vault) and duplicates are skipped automatically before touching Instagram, consecutive downloads pause safely (`--delay 5`s), and errors log to `failures.log`.

<details>
<summary>Optional: Phone-to-PC Queue Setup (Telegram Bot + Supabase)</summary>

1. **Create a private Telegram bot:** Message `@BotFather` (`/newbot`) to get `TELEGRAM_BOT_TOKEN`, and message `@userinfobot` to get your numeric `ALLOWED_TELEGRAM_USER_ID`.
2. **Create the queue table:** Run [`supabase/migrations/001_pending_reels.sql`](supabase/migrations/001_pending_reels.sql) in your Supabase project's SQL Editor (or `supabase db push`).
3. **Deploy the webhook Edge Function:**
   ```bash
   supabase secrets set TELEGRAM_BOT_TOKEN="<token>" ALLOWED_TELEGRAM_USER_ID="<user_id>" TELEGRAM_WEBHOOK_SECRET="<random_secret>"
   supabase functions deploy telegram-webhook --no-verify-jwt
   ```
4. **Register the Telegram webhook & local config:**
   ```bash
   curl -X POST "https://api.telegram.org/bot<token>/setWebhook" \
     -H "Content-Type: application/json" \
     -d '{"url":"https://<PROJECT_REF>.supabase.co/functions/v1/telegram-webhook","secret_token":"<random_secret>"}'
   ```
   Then uncomment `[supabase]` (`url` and `service_role_key`) in `config.toml` and run `python -m pipeline.run --sync`.

</details>

### 2. Save to Obsidian (Agent Mode)
Just tell your AI agent in chat:
- **`"proceed inbox"`** / **`"proceed to the inbox"`** / **`"proceed"`**

The agent reads each bundle + frame images in `inbox/`, verifies any missing GitHub/website URLs via search, writes `extracted.json`, and runs `save-all` — writing the `.md` note, updating `_index.md` + `Reels Library.base`, and cleaning up temporary media automatically.

*(Manual CLI equivalents if ever needed:)*
```bash
python -m pipeline.note save <REEL_ID>          # save one note (auto-cleans temp media)
python -m pipeline.note save-all                # save all ready inbox/<id>/extracted.json
python -m pipeline.note save-all --keep-media   # keep temp mp4/frames/inbox for debugging
python -m pipeline.note index                   # rebuild _index.md & ensure Reels Library.base
```

### 3. Attach DM Links, Repos, Notes, or Files Later
- **From Obsidian:** Open `Reels Library.base` $\rightarrow$ **Missing Links** view $\rightarrow$ paste the URL directly into the `GitHub` or `Website` cell.
- **From CLI:**
```bash
python -m pipeline.note attach <REEL_ID_OR_NAME> --github "https://github.com/..." --website "https://..." --note "From DM" --file guide.pdf
```

### 4. Use Your Reel Knowledge Base in Any Chat
Because `AGENTS.md`, `CLAUDE.md`, and `.agent/skills/reel-stack/SKILL.md` are bundled right in the repo (and optionally installed globally by `setup`), your AI agent understands phrases like:
- *"Open my reel knowledge base"*
- *"What are the reels saved in my reel knowledge base?"*
- *"Use my saved reel knowledge"* / *"Help me find a tool from my saved reels"*
- *"Proceed inbox"*

---

## Project Structure

```
reel-stack/
├── .agent/skills/reel-stack/SKILL.md   # Bundled AI agent skill
├── AGENTS.md                           # Agent operating guide (single source of truth)
├── CLAUDE.md                           # Points Claude/agents to AGENTS.md
├── pipeline/
│   ├── download.py                     # Layer 1: yt-dlp video/post slides + clean .info.json metadata
│   ├── transcribe.py                   # Layer 2: faster-whisper (skips image posts/silent clips) + timestamps
│   ├── frames.py                       # Layer 3: dynamic scene + dHash + local RapidOCR funnel (reels & posts)
│   ├── gpu.py                          # Optional CUDA 12 DLL helper (auto-falls back to CPU)
│   ├── extract.py                      # Layer 4: Agent Mode inbox bundler + schema validator
│   ├── note.py                         # Layer 5: Obsidian note writer, attach, _index.md, .base
│   ├── run.py                          # Layer 6: single URL, urls.txt & --sync runner
│   └── sync.py                         # Layer 8: Supabase pending_reels sync
├── supabase/
│   ├── migrations/001_pending_reels.sql
│   └── functions/telegram-webhook/index.ts
├── config.example.toml                 # Copy to config.toml (gitignored)
├── urls.example.txt                    # Copy to urls.txt (gitignored)
├── LICENSE
├── requirements.txt
├── requirements-gpu.txt                # Optional NVIDIA CUDA 12 + onnxruntime-gpu wheels
├── setup.ps1                           # 1-command Windows setup
├── setup.sh                            # 1-command macOS/Linux setup
├── tests/test_pipeline.py              # Offline unit tests (python -m unittest discover -s tests)
└── README.md
```

---

## Notes

- Only process reels you saved yourself — scraping public content conflicts with Instagram's Terms of Use.
- `config.toml`, `urls.txt`, `failures.log`, `downloads/`, `frames/`, `inbox/`, `reels/`, and `cookies.txt` are gitignored.

## Stack

`Python 3.10+` · `yt-dlp` · `faster-whisper` · `ffmpeg` · `Pillow` · `RapidOCR` · `Obsidian` · `Obsidian Bases`
