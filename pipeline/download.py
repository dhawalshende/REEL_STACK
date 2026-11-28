"""
Layer 1 — Download
download_reel(url, output_dir) -> tuple[Path, dict]

Downloads an Instagram Reel or Post (/p/ single image, image carousel, or
mixed image+video carousel) via yt-dlp and saves clean metadata (<id>.info.json)
alongside <id>.mp4 (for video reels) or <id>/slide_XX.{jpg,mp4} (for posts).
"""

import json
import sys
import urllib.request
from pathlib import Path
from PIL import Image
import yt_dlp


def _extract_metadata(info: dict, source_url: str) -> dict:
    """Keep only the metadata fields downstream layers actually use."""
    return {
        "id": info.get("id", ""),
        "url": info.get("webpage_url") or source_url,
        "title": (info.get("title") or "").strip(),
        "caption": (info.get("description") or "").strip(),
        "creator": (info.get("uploader") or info.get("channel") or "").strip(),
        "creator_handle": (info.get("uploader_id") or info.get("channel") or "").strip(),
        "duration": info.get("duration"),
        "upload_date": info.get("upload_date", ""),
    }


def load_metadata(media_path: str | Path) -> dict:
    """Load saved <id>.info.json next to a downloaded video or post folder."""
    info_path = Path(media_path).with_suffix(".info.json")
    if not info_path.exists():
        return {}
    return json.loads(info_path.read_text(encoding="utf-8"))


def _pick_best_thumbnail(entry: dict) -> str | None:
    """Return the highest-resolution thumbnail/image URL for an entry."""
    thumbs = entry.get("thumbnails") or []
    valid = [t for t in thumbs if t.get("url")]
    if valid:
        best = max(valid, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
        return best["url"]
    return entry.get("thumbnail")


def _download_image_jpg(img_url: str, dest_path: Path, headers: dict | None = None) -> Path:
    """Download an image URL and save it cleanly as a JPEG file."""
    req_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.instagram.com/",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(img_url, headers=req_headers)
    tmp_path = dest_path.with_suffix(".tmp_img")
    with urllib.request.urlopen(req, timeout=20) as resp:
        tmp_path.write_bytes(resp.read())
    try:
        with Image.open(tmp_path) as im:
            im.convert("RGB").save(dest_path, format="JPEG", quality=92)
    finally:
        tmp_path.unlink(missing_ok=True)
    return dest_path


def _download_post_slides(info: dict, post_dir: Path, base_opts: dict) -> Path:
    """Download all image and video slides of an Instagram post/carousel."""
    post_dir.mkdir(parents=True, exist_ok=True)
    entries = [e for e in (info.get("entries") or [info]) if e]
    headers = info.get("http_headers") or {}

    for idx, entry in enumerate(entries, start=1):
        slide_stem = post_dir / f"slide_{idx:02d}"
        if entry.get("formats"):
            slide_opts = {
                **base_opts,
                "outtmpl": str(slide_stem) + ".%(ext)s",
            }
            try:
                with yt_dlp.YoutubeDL(slide_opts) as slide_ydl:
                    slide_entry = dict(entry)
                    slide_entry.setdefault("title", f"slide_{idx:02d}")
                    slide_ydl.process_video_result(slide_entry, download=True)
                mp4_file = slide_stem.with_suffix(".mp4")
                if mp4_file.exists():
                    print(f"  Slide {idx}/{len(entries)} (video): {mp4_file.name}")
                    continue
            except Exception as exc:
                print(f"  Slide {idx} video download failed ({exc}), falling back to image...")

        img_url = _pick_best_thumbnail(entry)
        if not img_url:
            continue
        jpg_file = _download_image_jpg(img_url, slide_stem.with_suffix(".jpg"), headers=headers)
        print(f"  Slide {idx}/{len(entries)} (image): {jpg_file.name}")

    if not any(post_dir.glob("slide_*")):
        raise RuntimeError(f"No downloadable images or videos found in post {info.get('id', '')}")
    return post_dir


def download_reel(url: str, output_dir: str | Path = "downloads") -> tuple[Path, dict]:
    """Download an Instagram Reel (video) or Post (images/carousel) and save metadata."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    base_opts = {
        "outtmpl": str(out_path / "%(id)s.%(ext)s"),
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": False,
        "no_warnings": "/p/" in url,
        "ignore_no_formats_error": True,
    }

    print(f"Downloading reel from {url}...")
    with yt_dlp.YoutubeDL(base_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if not info:
            raise RuntimeError(f"Failed to extract metadata from {url}")

        is_playlist = info.get("_type") == "playlist"
        has_video = bool(info.get("formats"))

        if not is_playlist and has_video:
            # Single video reel/post: download resolved streams without re-fetching metadata
            info = ydl.process_video_result(info, download=True)
            filename = ydl.prepare_filename(info)
            mp4_path = Path(filename).with_suffix(".mp4")
            if not mp4_path.exists() and Path(filename).exists():
                mp4_path = Path(filename)
            media_path = mp4_path
            print(f"Saved video:    {media_path}")
        else:
            # Carousel post or single-image post
            post_id = info.get("id")
            if not post_id:
                raise RuntimeError(f"Could not determine post ID for {url}")
            media_path = _download_post_slides(info, out_path / post_id, base_opts)
            print(f"Saved post dir: {media_path} ({len(list(media_path.glob('slide_*')))} slide(s))")

    metadata = _extract_metadata(info, url)
    info_path = media_path.with_suffix(".info.json")
    info_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved metadata: {info_path} (caption: {len(metadata['caption'])} chars)")
    return media_path, metadata


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.download <instagram_reel_or_post_url>")
        sys.exit(1)

    download_reel(sys.argv[1])
