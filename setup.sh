#!/usr/bin/env bash
set -euo pipefail

echo "=== Reel Stack Setup (macOS / Linux) ==="

# 1. Check Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: Python 3.10+ is required." >&2
  exit 1
fi
python3 --version

# 2. Check / install ffmpeg
if ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "Installing ffmpeg via Homebrew..."
    brew install ffmpeg
  else
    echo "Warning: ffmpeg not found. Install it via your package manager (e.g. sudo apt install ffmpeg)."
  fi
fi

# 3. Create venv & install dependencies
if [ ! -d ".venv" ]; then
  echo "Creating virtual environment (.venv)..."
  python3 -m venv .venv
fi
echo "Installing Python dependencies..."
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements.txt

# 4. Initialize config.toml & urls.txt if missing
if [ ! -f "config.toml" ]; then
  cp config.example.toml config.toml
  read -r -p "Enter your Obsidian reels folder path (or press Enter for local './reels'): " vault_input || true
  if [ -n "${vault_input:-}" ]; then
    python3 -c '
import pathlib, sys
p = pathlib.Path("config.toml")
p.write_text(p.read_text().replace("vault_reels_dir = \"reels\"", f"vault_reels_dir = \"{sys.argv[1]}\""))
' "$vault_input"
  fi
  echo "Created config.toml"
fi

if [ ! -f "urls.txt" ]; then
  cp urls.example.txt urls.txt
  echo "Created urls.txt"
fi

# 5. Optional: register global skill if directory exists
if [ -d "$HOME/.gemini/config/skills" ]; then
  mkdir -p "$HOME/.gemini/config/skills/reel-stack"
  cp .agent/skills/reel-stack/SKILL.md "$HOME/.gemini/config/skills/reel-stack/SKILL.md"
  echo "Installed global 'reel-stack' agent skill."
fi

echo ""
echo "Setup complete! Next:"
echo '  1. Single reel : ./.venv/bin/python -m pipeline.run "https://www.instagram.com/reel/<ID>/"'
echo '  2. Batch reels : Paste URLs in urls.txt, then run ./.venv/bin/python -m pipeline.run'
echo '  3. Save notes  : Ask your AI agent "proceed inbox"'
