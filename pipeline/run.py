"""
Layer 6 — Single Runner & Batch Mode
run_pipeline(targets, ...) -> dict

Processes one Instagram Reel URL or a batch file (e.g. `urls.txt`) through:
  download -> transcribe -> frames -> prepare_inbox (Agent Mode)

Safety features:
- Extracts reel ID from URL and skips already-processed reels BEFORE hitting Instagram.
- Pauses between consecutive downloads to avoid Instagram rate limits.
- Isolates errors per reel, logs failures to `failures.log`, and continues the batch.
"""

import argparse
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from pipeline.download import download_reel
from pipeline.extract import prepare_inbox
from pipeline.frames import get_frames
from pipeline.note import find_note_by_id, resolve_vault_dir
from pipeline.transcribe import transcribe

REEL_ID_RE = re.compile(r"instagram\.com/(reel|reels|p)/([A-Za-z0-9_-]+)", re.IGNORECASE)
SHARE_URL_RE = re.compile(r"instagram\.com/share/(?:(?:reel|p)/)?([A-Za-z0-9_-]+)", re.IGNORECASE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _canonical_instagram_url(url: str) -> str | None:
    m = REEL_ID_RE.search(url)
    if not m:
        return None
    kind = "p" if m.group(1).lower() == "p" else "reel"
    return f"https://www.instagram.com/{kind}/{m.group(2)}/"


def resolve_instagram_url(url: str, timeout: int = 15, max_hops: int = 5) -> str:
    """Resolve Instagram /share/... redirect URLs to canonical /reel/<id>/ or /p/<id>/."""
    if not SHARE_URL_RE.search(url):
        return url

    opener = urllib.request.build_opener(_NoRedirect())
    current = url
    for _ in range(max_hops):
        req = urllib.request.Request(current, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with opener.open(req, timeout=timeout) as resp:
                if canonical := _canonical_instagram_url(resp.geturl()):
                    return canonical
                return url
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308) and (loc := exc.headers.get("Location")):
                current = urllib.parse.urljoin(current, loc)
                if canonical := _canonical_instagram_url(current):
                    return canonical
                continue
            return url
        except Exception:
            return url
    return url


def extract_reel_id(url: str) -> str | None:
    """Extract the Instagram shortcode/ID from a reel or post URL."""
    m = REEL_ID_RE.search(url)
    return m.group(2) if m else None


def is_already_done(
    reel_id: str,
    vault_dir: Path,
    inbox_root: Path = Path("inbox"),
) -> str | None:
    """Return reason string if reel is already saved or queued, else None."""
    if existing := find_note_by_id(reel_id, vault_dir):
        return f"note exists in {existing}"
    if (inbox_root / reel_id / "bundle.json").exists():
        return f"bundle already queued in {inbox_root / reel_id}"
    return None


def parse_urls_file(file_path: Path) -> list[tuple[str, str]]:
    """Read `urls.txt`, ignoring blanks and # comments. Supports optional `url | note`."""
    items: list[tuple[str, str]] = []
    for raw_line in file_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            url, note = line.split("|", 1)
            items.append((url.strip(), note.strip()))
        else:
            items.append((line, ""))
    return items


def _log_failure(log_path: Path, url: str, err: Exception) -> None:
    ts = datetime.now().isoformat(timespec="seconds")
    entry = f"[{ts}] {url} -> {type(err).__name__}: {err}\n"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(entry)


def wait_rate_limit(last_download_at: float | None, delay_sec: float) -> None:
    """Sleep only the remaining time since last Instagram fetch (skip if already elapsed)."""
    if last_download_at is None or delay_sec <= 0:
        return
    remaining = delay_sec - (time.monotonic() - last_download_at)
    if remaining > 0:
        print(f"  Pausing {remaining:.1f}s before next download...")
        time.sleep(remaining)


def process_one(url: str, user_notes: str = "") -> Path:
    """Run Layers 1-4 for a single reel URL and return the inbox folder path."""
    url = resolve_instagram_url(url)
    mp4_path, metadata = download_reel(url)
    transcript_data = transcribe(mp4_path)
    get_frames(
        mp4_path,
        caption=metadata.get("caption", ""),
        transcript_data=transcript_data,
    )
    return prepare_inbox(mp4_path, user_notes=user_notes)


def run_batch(
    items: list[tuple[str, str]],
    vault_dir: Path | None = None,
    delay_sec: float = 5.0,
    force: bool = False,
    log_path: Path = Path("failures.log"),
) -> dict:
    """Process a list of (url, user_notes) safely with skip-done, pauses, and logging."""
    target_vault = resolve_vault_dir(vault_dir)
    inbox_root = Path("inbox")
    seen_ids: set[str] = set()

    stats = {"processed": 0, "skipped": 0, "failed": 0}
    last_download_at: float | None = None

    for idx, (url, note) in enumerate(items, start=1):
        print(f"\n[{idx}/{len(items)}] {url}")
        resolved_url = resolve_instagram_url(url)
        if resolved_url != url:
            print(f"  Resolved share URL -> {resolved_url}")
            url = resolved_url
        reel_id = extract_reel_id(url)

        if reel_id:
            if reel_id in seen_ids:
                print(f"  Skipped (duplicate in batch): {reel_id}")
                stats["skipped"] += 1
                continue
            seen_ids.add(reel_id)

            if not force:
                reason = is_already_done(reel_id, target_vault, inbox_root=inbox_root)
                if reason:
                    print(f"  Skipped ({reason})")
                    stats["skipped"] += 1
                    continue

        wait_rate_limit(last_download_at, delay_sec)

        try:
            last_download_at = time.monotonic()
            process_one(url, user_notes=note)
            stats["processed"] += 1
        except Exception as exc:
            stats["failed"] += 1
            _log_failure(log_path, url, exc)
            print(f"  FAILED: {type(exc).__name__}: {exc} (logged to {log_path})")

    print(
        f"\nBatch complete — processed: {stats['processed']} | "
        f"skipped: {stats['skipped']} | failed: {stats['failed']}"
    )
    if stats["processed"] > 0:
        print("Next: ask your AI agent to process inbox/ and save notes to Obsidian.")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Reel Stack pipeline on a URL or a urls.txt batch file."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="urls.txt",
        help="Instagram reel URL or path to a urls.txt file (default: urls.txt)",
    )
    parser.add_argument("--note", default="", help="Optional note/DM context (single URL mode).")
    parser.add_argument("--sync", action="store_true", help="Pull pending reels queued in Supabase (Layer 8).")
    parser.add_argument("--vault", default=None, help="Override Obsidian reels directory.")
    parser.add_argument("--delay", type=float, default=5.0, help="Seconds to pause between downloads.")
    parser.add_argument("--force", action="store_true", help="Re-process even if already done.")
    args = parser.parse_args()

    if args.sync:
        from pipeline.sync import sync_from_supabase
        sync_from_supabase(vault_dir=args.vault, delay_sec=args.delay, force=args.force)
        return

    target_path = Path(args.target)
    if target_path.exists() and target_path.is_file():
        items = parse_urls_file(target_path)
        if not items:
            print(f"No URLs found in {target_path}.")
            return
    elif args.target.startswith(("http://", "https://")):
        items = [(args.target, args.note)]
    else:
        print(f"Target not found or not a URL: {args.target}")
        sys.exit(1)

    run_batch(items, vault_dir=args.vault, delay_sec=args.delay, force=args.force)


if __name__ == "__main__":
    main()
