"""
Layer 1 — Download
download_reel(url, output_dir) -> tuple[Path, dict]

Downloads an Instagram Reel via yt-dlp and saves clean metadata
(<id>.info.json) alongside <id>.mp4 so downstream stages can read
the caption, creator, and duration without extra network calls.
"""

import json
import sys
from pathlib import Path
import yt_dlp


def _extract_metadata(info: dict, source_url: str) -> dict:
    """Keep only the metadata fields downstream layers actually use."""
    return {
        "id": info.get("id", ""),
        "url": info.get("webpage_url") or source_url,
        "title": (info.get("title") or "").strip(),
        "caption": (info.get("description") or "").strip(),
        "creator": (info.get("uploader") or info.get("channel") or "").strip(),
        "creator_handle": (info.get("uploader_id") or "").strip(),
        "duration": info.get("duration"),
        "upload_date": info.get("upload_date", ""),
    }


def load_metadata(video_path: str | Path) -> dict:
    """Load saved <id>.info.json next to a downloaded video, if present."""
    info_path = Path(video_path).with_suffix(".info.json")
    if not info_path.exists():
        return {}
    return json.loads(info_path.read_text(encoding="utf-8"))


def download_reel(url: str, output_dir: str | Path = "downloads") -> tuple[Path, dict]:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    ydl_opts = {
        "outtmpl": str(out_path / "%(id)s.%(ext)s"),
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
    }

    print(f"Downloading reel from {url}...")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        mp4_path = Path(filename).with_suffix(".mp4")
        if not mp4_path.exists() and Path(filename).exists():
            mp4_path = Path(filename)

    metadata = _extract_metadata(info, url)
    info_path = mp4_path.with_suffix(".info.json")
    info_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Saved video:    {mp4_path}")
    print(f"Saved metadata: {info_path} (caption: {len(metadata['caption'])} chars)")
    return mp4_path, metadata


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.download <instagram_reel_url>")
        sys.exit(1)

    download_reel(sys.argv[1])
