# Reel Stack

A personal pipeline that turns saved Instagram Reels into searchable, organized Markdown notes in your Obsidian vault.

## What it does

```
Reel URL → download → transcript + keyframes → LLM extract → Obsidian note
```

Each reel becomes one `.md` note with structured frontmatter:
- `type` (tool, product, concept, quote, place, other)
- `summary`, `links`, `products`, `quotes`
- `search_terms` — written by an LLM so plain keyword search finds it

## Requirements

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/download.html) installed and on your PATH  
  Windows: `winget install --id Gyan.FFmpeg -e`

## Setup

```bash
git clone https://github.com/YOUR_USERNAME/reel-stack.git
cd reel-stack

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

## Usage (work in progress)

```bash
python -m pipeline.download <instagram_reel_url>
```

## Pipeline layers

| Layer | What it does | Status |
|-------|-------------|--------|
| 0 | Setup: Python, ffmpeg, yt-dlp, faster-whisper | ✅ Done |
| 1 | Download a reel to mp4 | 🔄 Next |
| 2 | Transcribe audio (faster-whisper) | ⏳ Pending |
| 3 | Extract keyframes (ffmpeg) | ⏳ Pending |
| 4 | LLM extraction to structured JSON | ⏳ Pending |
| 5 | Write Obsidian note | ⏳ Pending |
| 6 | Batch mode + safety (skip done, log failures) | ⏳ Pending |
| 7 | Swappable model backends (Groq, Claude, Ollama) | ⏳ Pending |
| 8 | Phone capture via Telegram bot + Supabase queue | ⏳ Pending |

## Notes

- Only process reels you have saved yourself — scraping public content conflicts with Instagram's ToS.
- Cookie files (`cookies.txt`) are gitignored — they are live session tokens, never commit them.
- LLM extraction is the only step that costs API credits. All other steps run locally for free.

## Stack

`yt-dlp` · `faster-whisper` · `ffmpeg` · Python 3.10+
