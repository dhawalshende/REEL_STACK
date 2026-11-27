"""
Layer 8 — Supabase Queue Sync
fetch_pending_reels() -> list[dict]
mark_reel_status(row_id, status, error_message="") -> None
sync_from_supabase(...) -> dict

Pulls `pending` rows queued by the Telegram bot webhook, processes them via
the standard Reel Stack pipeline (skipping reels already in Obsidian), and
updates each row's status to `done` or `failed` in Supabase.

Uses Python standard library (`urllib.request`) — zero extra dependencies.
"""

import json
import os
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from pipeline.note import resolve_vault_dir
from pipeline.run import extract_reel_id, is_already_done, process_one


def load_supabase_config() -> tuple[str, str]:
    """Read (supabase_url, service_role_key) from env vars or `config.toml`."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    cfg_path = Path("config.toml")
    if cfg_path.exists():
        cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8")).get("supabase", {})
        url = url or str(cfg.get("url", "")).strip()
        key = key or str(cfg.get("service_role_key", "")).strip()

    if not url or not key:
        raise RuntimeError(
            "Missing Supabase config. Set [supabase] url & service_role_key in config.toml "
            "(or SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY env vars)."
        )
    return url.rstrip("/"), key


def _rest_request(
    base_url: str,
    api_key: str,
    method: str,
    path_and_query: str,
    payload: dict | None = None,
) -> list | dict | None:
    headers = {
        "apikey": api_key,
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{base_url}/rest/v1/{path_and_query.lstrip('/')}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read().decode("utf-8").strip()
            return json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase REST {exc.code}: {detail}") from exc


def fetch_pending_reels(base_url: str, api_key: str) -> list[dict]:
    rows = _rest_request(
        base_url,
        api_key,
        "GET",
        "pending_reels?status=eq.pending&order=created_at.asc&select=id,reel_id,url,user_notes",
    )
    return rows if isinstance(rows, list) else []


def mark_reel_status(
    base_url: str,
    api_key: str,
    row_id: str,
    status: str,
    error_message: str = "",
) -> None:
    payload: dict = {"status": status}
    if status == "done":
        payload["processed_at"] = datetime.now(timezone.utc).isoformat()
        payload["error_message"] = None
    elif error_message:
        payload["error_message"] = error_message[:500]

    _rest_request(base_url, api_key, "PATCH", f"pending_reels?id=eq.{row_id}", payload=payload)


def sync_from_supabase(
    vault_dir: Path | None = None,
    delay_sec: float = 5.0,
    force: bool = False,
) -> dict:
    """Pull pending reels from Supabase, run Layers 1-4, and mark rows done/failed."""
    import time

    base_url, api_key = load_supabase_config()
    rows = fetch_pending_reels(base_url, api_key)
    if not rows:
        print("Supabase queue is empty (0 pending reels).")
        return {"processed": 0, "skipped": 0, "failed": 0}

    print(f"Found {len(rows)} pending reel(s) in Supabase.")
    target_vault = resolve_vault_dir(vault_dir)
    inbox_root = Path("inbox")
    stats = {"processed": 0, "skipped": 0, "failed": 0}
    downloaded_count = 0

    for idx, row in enumerate(rows, start=1):
        row_id = row["id"]
        url = row["url"]
        notes = row.get("user_notes", "") or ""
        reel_id = row.get("reel_id") or extract_reel_id(url)

        print(f"\n[{idx}/{len(rows)}] {url}")
        if reel_id and not force:
            if reason := is_already_done(reel_id, target_vault, inbox_root=inbox_root):
                print(f"  Skipped ({reason}) — marking queue row done.")
                mark_reel_status(base_url, api_key, row_id, "done")
                stats["skipped"] += 1
                continue

        if downloaded_count > 0 and delay_sec > 0:
            print(f"  Pausing {delay_sec:.1f}s before next download...")
            time.sleep(delay_sec)

        try:
            process_one(url, user_notes=notes)
            downloaded_count += 1
            mark_reel_status(base_url, api_key, row_id, "done")
            stats["processed"] += 1
        except Exception as exc:
            downloaded_count += 1
            stats["failed"] += 1
            err_msg = f"{type(exc).__name__}: {exc}"
            print(f"  FAILED: {err_msg}")
            mark_reel_status(base_url, api_key, row_id, "failed", error_message=err_msg)

    print(
        f"\nSync complete — processed: {stats['processed']} | "
        f"skipped: {stats['skipped']} | failed: {stats['failed']}"
    )
    if stats["processed"] > 0:
        print('Next: tell your AI agent "proceed inbox" to save notes to Obsidian.')
    return stats
