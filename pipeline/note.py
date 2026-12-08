"""
Layer 5 — Obsidian Note Writer & User Attachments
save_note(reel_id, ...) -> Path
attach_to_note(reel_id, ...) -> Path

Reads `inbox/<reel_id>/extracted.json` + `bundle.json`, validates the schema,
and writes a clean, searchable Obsidian Markdown note into `reels/<reel_id>.md`.
Never overwrites an existing note unless `overwrite=True`.

Also supports attaching DM links, notes, products, or files (PDFs/images/docs)
to an existing note via `attach_to_note()`.
"""

import argparse
import json
import os
import re
import shutil
import sys
import tomllib
from datetime import date
from pathlib import Path

from pipeline.extract import validate_extracted


def _load_config() -> dict:
    cfg_path = Path("config.toml")
    if cfg_path.exists():
        return tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    return {}


def resolve_vault_dir(vault_dir: str | Path | None = None) -> Path:
    if vault_dir:
        return Path(vault_dir)
    if env_dir := os.environ.get("REEL_STACK_VAULT_DIR"):
        return Path(env_dir)
    cfg = _load_config()
    return Path(cfg.get("obsidian", {}).get("vault_reels_dir", "reels"))


def _yaml_quote(value: str) -> str:
    escaped = value.replace('"', '\\"')
    return f'"{escaped}"'


def _yaml_list(items: list[str]) -> str:
    if not items:
        return "[]"
    return "[" + ", ".join(_yaml_quote(x) for x in items) + "]"


def _format_upload_date(raw: str) -> str:
    raw = raw.strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return raw or date.today().isoformat()


def _render_markdown(extracted: dict, bundle: dict) -> str:
    saved_date = date.today().isoformat()
    tags = ["reel"] + [t.lstrip("#") for t in extracted["tags"] if t != "reel"]

    lines = [
        "---",
        f"id: {extracted['id']}",
        f"name: {_yaml_quote(extracted['name'])}",
        f"title: {_yaml_quote(extracted['title'])}",
        f"type: {extracted['type']}",
        f"category: {_yaml_quote(extracted['category'])}",
        f"gist: {_yaml_quote(extracted['gist'])}",
    ]
    if url := bundle.get("url", "").strip():
        lines.append(f"source: {url}")
    if creator := bundle.get("creator", "").strip():
        lines.append(f"creator: {_yaml_quote(creator)}")
    if published := _format_upload_date(bundle.get("upload_date", "")):
        lines.append(f"published: {published}")
    lines.append(f"saved: {saved_date}")

    missing = {m.lower() for m in extracted.get("missing", [])}
    if extracted["needs_link"] and not missing:
        missing = {"link"}

    if extracted["needs_link"]:
        lines.append("needs_link: true")
    for key in ("website", "github", "links", "products"):
        # Keep field visibly empty in frontmatter if the reel promised it and it's missing
        if extracted[key] or (key in missing) or (key == "links" and "link" in missing):
            lines.append(f"{key}: {_yaml_list(extracted[key])}")
    lines.append(f"tags: {_yaml_list(tags)}")
    if extracted["search_terms"]:
        lines.append(f"search_terms: {_yaml_list(extracted['search_terms'])}")

    lines.extend([
        "---",
        "",
        f"# {extracted['title']}",
        "",
        f"> [!info] **{extracted['name']}** · {extracted['type'].title()} · {extracted['category']}",
        f"> **Creator:** {bundle.get('creator') or 'Unknown'} · **Source:** {bundle.get('url', '')}",
        "",
    ])

    if extracted["needs_link"]:
        missing_label = ", ".join(sorted(missing))
        lines.extend([
            "> [!todo] Missing Link — Please Paste",
            f"> This reel mentioned a {missing_label} that could not be retrieved from the video, caption, or search.",
            f"> Please paste it when you have it: `python -m pipeline.note attach {extracted['id']} --github \"https://...\" --website \"https://...\"`",
            "",
        ])

    lines.extend([
        "## Summary",
        extracted["summary"],
        "",
    ])

    has_links_section = any((
        extracted["website"], extracted["github"], extracted["links"],
        "website" in missing, "github" in missing, "link" in missing,
    ))
    if has_links_section:
        lines.append("## Links & Repositories")
        if extracted["website"]:
            lines.append(f"- **Website / Docs:** {', '.join(extracted['website'])}")
        elif "website" in missing:
            lines.append("- **Website / Docs:** _Missing — please paste_")
        if extracted["github"]:
            lines.append(f"- **GitHub Repo:** {', '.join(extracted['github'])}")
        elif "github" in missing:
            lines.append("- **GitHub Repo:** _Missing — please paste_")
        if extracted["links"]:
            lines.append(f"- **Other Links:** {', '.join(extracted['links'])}")
        elif "link" in missing:
            lines.append("- **Other Links:** _Missing — please paste_")
        lines.append("")

    if extracted["commands"]:
        lines.append("## Setup & Commands")
        lines.extend(f"- `{cmd}`" for cmd in extracted["commands"])
        lines.append("")

    if extracted["key_points"]:
        lines.append("## Full Notes & Key Points")
        lines.extend(f"- {pt}" for pt in extracted["key_points"])
        lines.append("")

    if extracted["products"]:
        lines.append("## Products & Tools Mentioned")
        lines.extend(f"- {prod}" for prod in extracted["products"])
        lines.append("")

    if extracted["quotes"]:
        lines.append("## Key Highlights & Quotes")
        lines.extend(f"> {q}" for q in extracted["quotes"])
        lines.append("")

    if user_notes := bundle.get("user_notes", "").strip():
        lines.extend(["## Attached Info", user_notes, ""])

    return "\n".join(lines)


def _cleanup_reel_artifacts(
    reel_id: str,
    downloads_root: str | Path = "downloads",
    frames_root: str | Path = "frames",
    inbox_root: str | Path = "inbox",
) -> None:
    dl_dir = Path(downloads_root) / reel_id
    if dl_dir.is_dir():
        shutil.rmtree(dl_dir)
    for path in Path(downloads_root).glob(f"{reel_id}.*"):
        if path.is_file():
            path.unlink(missing_ok=True)
    for folder in (Path(frames_root) / reel_id, Path(inbox_root) / reel_id):
        if folder.exists():
            shutil.rmtree(folder)


def _read_note_id(md_path: Path) -> str:
    """Read the `id:` field from a Markdown file's YAML frontmatter."""
    try:
        with md_path.open("r", encoding="utf-8") as f:
            head = [next(f, "") for _ in range(25)]
    except OSError:
        return ""
    text = "".join(head)
    if not text.startswith("---"):
        return ""
    m = re.search(r'^id:\s*"?([A-Za-z0-9_-]+)"?\s*$', text, re.MULTILINE)
    return m.group(1) if m else ""


def find_note_by_id(reel_id: str, vault_dir: Path) -> Path | None:
    """Locate an existing Obsidian note by its frontmatter `id:` (or legacy `<id>.md` name)."""
    if not vault_dir.exists():
        return None
    legacy = vault_dir / f"{reel_id}.md"
    if legacy.exists():
        return legacy
    for md_file in vault_dir.glob("*.md"):
        if _read_note_id(md_file) == reel_id:
            return md_file
    return None


def _safe_filename(name: str, fallback: str) -> str:
    """Sanitize a tool/topic name for Obsidian & Windows/macOS/Linux filenames."""
    cleaned = re.sub(r'[<>:"/\\|?*#^\[\]]+', " ", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if len(cleaned) > 80:
        cleaned = cleaned[:80].rsplit(" ", 1)[0].strip(" .")
    return cleaned or fallback


def _target_note_path(name: str, reel_id: str, vault_dir: Path) -> Path:
    """Choose `<name>.md`, disambiguating with `(<reel_id>)` only if a different reel owns that name."""
    stem = _safe_filename(name, reel_id)
    candidate = vault_dir / f"{stem}.md"
    if candidate.exists():
        owner_id = _read_note_id(candidate)
        if owner_id and owner_id != reel_id:
            return vault_dir / f"{stem} ({reel_id}).md"
    return candidate


def _load_bundle_fallback(reel_id: str, bundle_path: Path, existing_note: Path | None) -> dict:
    """Load bundle.json, or fall back to info.json / existing note frontmatter."""
    if bundle_path.exists():
        return json.loads(bundle_path.read_text(encoding="utf-8"))

    info_path = Path("downloads") / f"{reel_id}.info.json"
    if info_path.exists():
        return json.loads(info_path.read_text(encoding="utf-8"))

    if existing_note and existing_note.exists():
        content = existing_note.read_text(encoding="utf-8")
        parts = content.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            def _get(k: str) -> str:
                m = re.search(rf'^{k}:\s*"?(.*?)"?\s*$', fm, re.MULTILINE)
                return m.group(1).strip() if m else ""
            return {
                "url": _get("source"),
                "creator": _get("creator"),
                "upload_date": _get("published"),
            }
    return {}


def save_note(
    reel_id: str,
    inbox_root: str | Path = "inbox",
    vault_dir: str | Path | None = None,
    overwrite: bool = False,
    cleanup: bool | None = None,
    update_index: bool = True,
) -> Path:
    reel_inbox = Path(inbox_root) / reel_id
    extracted_path = reel_inbox / "extracted.json"
    bundle_path = reel_inbox / "bundle.json"

    if not extracted_path.exists():
        raise FileNotFoundError(
            f"Missing {extracted_path}. Process PROMPT.md + bundle.json first."
        )

    raw_extracted = json.loads(extracted_path.read_text(encoding="utf-8"))
    extracted = validate_extracted(raw_extracted)

    target_dir = resolve_vault_dir(vault_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    existing_note = find_note_by_id(reel_id, target_dir)
    if existing_note and not overwrite:
        raise FileExistsError(
            f"Note already exists: {existing_note} (refusing to overwrite; pass --overwrite to replace)"
        )

    note_path = _target_note_path(extracted["name"], reel_id, target_dir)
    bundle = _load_bundle_fallback(reel_id, bundle_path, existing_note)
    note_path.write_text(_render_markdown(extracted, bundle), encoding="utf-8")
    if existing_note and existing_note != note_path:
        existing_note.unlink(missing_ok=True)
    print(f"Saved Obsidian note: {note_path}")
    if extracted["needs_link"]:
        missing_str = ", ".join(extracted.get("missing") or ["link"])
        print(f"  -> Missing {missing_str}: please ask the user to paste it (attach to {reel_id}).")

    if cleanup is None:
        cfg = _load_config()
        cleanup = bool(cfg.get("lifecycle", {}).get("cleanup_after_save", True))

    if cleanup:
        _cleanup_reel_artifacts(reel_id, inbox_root=inbox_root)
        print(f"Cleaned temporary downloads/frames/inbox for {reel_id}.")

    if update_index:
        ensure_base_file(target_dir)
        rebuild_index(target_dir)

    return note_path


def _parse_frontmatter_list(fm_text: str, key: str) -> list[str]:
    m = re.search(rf"^{key}:\s*\[(.*?)\]\s*$", fm_text, re.MULTILINE)
    if not m or not m.group(1).strip():
        return []
    return re.findall(r'"([^"]*)"', m.group(1))


def _update_fm_list(fm: str, key: str, new_items: list[str]) -> str:
    if not new_items:
        return fm
    existing = _parse_frontmatter_list(fm, key)
    merged = list(dict.fromkeys(existing + new_items))
    if re.search(rf"^{key}:.*$", fm, re.MULTILINE):
        return re.sub(rf"^{key}:.*$", f"{key}: {_yaml_list(merged)}", fm, flags=re.MULTILINE)
    return fm.rstrip() + f"\n{key}: {_yaml_list(merged)}\n"


def attach_to_note(
    reel_id: str,
    vault_dir: str | Path | None = None,
    links: list[str] | None = None,
    websites: list[str] | None = None,
    githubs: list[str] | None = None,
    products: list[str] | None = None,
    note_text: str = "",
    files: list[str | Path] | None = None,
) -> Path:
    """Attach DM links, websites, GitHub repos, products, notes, or files to an existing saved reel note."""
    target_dir = resolve_vault_dir(vault_dir)
    note_path = find_note_by_id(reel_id, target_dir)
    if note_path is None:
        by_name = target_dir / f"{reel_id if reel_id.endswith('.md') else reel_id + '.md'}"
        note_path = by_name if by_name.exists() else None
    if note_path is None:
        raise FileNotFoundError(f"Note not found for '{reel_id}' in {target_dir}")
    actual_id = _read_note_id(note_path) or reel_id

    content = note_path.read_text(encoding="utf-8")
    parts = content.split("---", 2)
    if len(parts) < 3:
        raise ValueError(f"Invalid YAML frontmatter in {note_path}")

    fm, body = parts[1], parts[2]
    links = [u.strip() for u in (links or []) if u.strip()]
    websites = [u.strip() for u in (websites or []) if u.strip()]
    githubs = [u.strip() for u in (githubs or []) if u.strip()]
    products = [p.strip() for p in (products or []) if p.strip()]
    files = [Path(f) for f in (files or [])]

    fm = _update_fm_list(fm, "links", links)
    fm = _update_fm_list(fm, "website", websites)
    fm = _update_fm_list(fm, "github", githubs)
    fm = _update_fm_list(fm, "products", products)
    fm = _update_fm_list(fm, "search_terms", products + ([note_text.strip()] if note_text.strip() else []))

    if links or websites or githubs:
        fm = re.sub(r"^needs_link:\s*true\s*\n?", "", fm, flags=re.MULTILINE)
        body = re.sub(r"> \[!todo\] Missing Link[^\n]*\n(?:>.*\n)*\n?", "", body)
        if websites:
            body = body.replace("- **Website / Docs:** _Missing — please paste_", f"- **Website / Docs:** {', '.join(websites)}")
        if githubs:
            body = body.replace("- **GitHub Repo:** _Missing — please paste_", f"- **GitHub Repo:** {', '.join(githubs)}")
        if links:
            body = body.replace("- **Other Links:** _Missing — please paste_", f"- **Other Links:** {', '.join(links)}")

    # Build new attachment block
    added_lines: list[str] = []
    for url in websites:
        added_lines.append(f"- Website: {url}")
    for url in githubs:
        added_lines.append(f"- GitHub: {url}")
    for url in links:
        added_lines.append(f"- Link: {url}")
    for prod in products:
        added_lines.append(f"- Product/Tool: {prod}")
    if note_text.strip():
        added_lines.append(f"- Note: {note_text.strip()}")

    if files:
        attach_dir = target_dir / "attachments" / actual_id
        attach_dir.mkdir(parents=True, exist_ok=True)
        for src in files:
            if not src.exists():
                raise FileNotFoundError(f"Attachment file not found: {src}")
            dest = attach_dir / src.name
            shutil.copy2(src, dest)
            added_lines.append(f"- File: ![[attachments/{actual_id}/{src.name}]]")

    if added_lines:
        block = "\n".join(added_lines)
        if "## Attached Info" in body:
            body = body.rstrip() + "\n" + block + "\n"
        else:
            body = body.rstrip() + "\n\n## Attached Info\n" + block + "\n"

    note_path.write_text(f"---{fm}---{body}", encoding="utf-8")
    print(f"Updated note with attachments: {note_path}")
    ensure_base_file(target_dir)
    rebuild_index(target_dir)
    return note_path


BASE_TEMPLATE = """filters:
  and:
    - file.ext == "md"
    - file.inFolder("{folder_name}")
    - file.name != "_index.md"

properties:
  file.name:
    displayName: "Tool / Topic"
  note.category:
    displayName: "Category"
  note.type:
    displayName: "Type"
  note.gist:
    displayName: "What it does"
  note.github:
    displayName: "GitHub"
  note.website:
    displayName: "Website"
  note.links:
    displayName: "Other Links"
  note.needs_link:
    displayName: "Needs Link"
  note.saved:
    displayName: "Saved"

views:
  - type: table
    name: "All Reels"
    order:
      - file.name
      - note.category
      - note.type
      - note.gist
      - note.github
      - note.website
      - note.saved

  - type: table
    name: "By Category"
    groupBy:
      property: note.category
      direction: ASC
    order:
      - file.name
      - note.type
      - note.gist
      - note.github
      - note.website

  - type: cards
    name: "Cards View"
    order:
      - file.name
      - note.category
      - note.gist
      - note.github
      - note.website

  - type: table
    name: "Missing Links"
    filters:
      and:
        - needs_link == true
    order:
      - file.name
      - note.category
      - note.github
      - note.website
      - note.links
      - note.needs_link
"""


def _parse_fm_urls(fm: str, key: str) -> list[str]:
    """Parse a YAML property that may be an inline list, YAML bullet list, or single string."""
    inline = _parse_frontmatter_list(fm, key)
    if inline:
        return inline
    # Single scalar: `github: https://...` or `github: "https://..."`
    m_scalar = re.search(rf'^{key}:\s*"?([^\s\[\]#"\n][^"\n]*?)"?\s*$', fm, re.MULTILINE)
    if m_scalar and m_scalar.group(1) not in ("[]", "null", "~"):
        return [m_scalar.group(1).strip()]
    # YAML multiline list: `github:\n  - https://...`
    m_block = re.search(rf"^{key}:\s*\n((?:\s+-\s+.*\n?)+)", fm, re.MULTILINE)
    if m_block:
        return [
            line.strip().lstrip("-").strip().strip('"').strip("'")
            for line in m_block.group(1).splitlines()
            if line.strip().startswith("-")
        ]
    return []


def _parse_note_entry(md_path: Path) -> dict | None:
    content = md_path.read_text(encoding="utf-8")
    parts = content.split("---", 2)
    if len(parts) < 3 or not content.startswith("---"):
        return None
    fm, body = parts[1], parts[2]

    def _scalar(key: str, default: str = "") -> str:
        m = re.search(rf'^{key}:\s*"?(.*?)"?\s*$', fm, re.MULTILINE)
        return m.group(1).replace('\\"', '"').strip() if m else default

    gist = _scalar("gist")
    if not gist:
        m_sum = re.search(r"## Summary\s+([^\n]+)", body)
        if m_sum:
            gist = re.split(r"(?<=[.!?])\s+", m_sum.group(1).strip(), maxsplit=1)[0][:120]

    return {
        "stem": md_path.stem,
        "id": _scalar("id", md_path.stem),
        "name": _scalar("name", md_path.stem),
        "type": _scalar("type", "other"),
        "category": _scalar("category", "General") or "General",
        "gist": gist,
        "github": _parse_fm_urls(fm, "github"),
        "website": _parse_fm_urls(fm, "website"),
        "links": _parse_fm_urls(fm, "links"),
        "needs_link": _scalar("needs_link", "false").lower() == "true",
        "saved": _scalar("saved", ""),
    }


def ensure_base_file(vault_dir: str | Path | None = None, overwrite: bool = False) -> Path:
    """Create `Reels Library.base` inside the reels folder for Obsidian Bases."""
    target_dir = resolve_vault_dir(vault_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    base_path = target_dir / "Reels Library.base"
    if base_path.exists() and not overwrite:
        return base_path
    base_path.write_text(BASE_TEMPLATE.format(folder_name=target_dir.name), encoding="utf-8")
    print(f"Created Obsidian Base: {base_path}")
    return base_path


def rebuild_index(vault_dir: str | Path | None = None) -> Path:
    """Regenerate `reels/_index.md` catalog grouped by category."""
    target_dir = resolve_vault_dir(vault_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    index_path = target_dir / "_index.md"

    entries: list[dict] = []
    for md_file in sorted(target_dir.glob("*.md")):
        if md_file.name == "_index.md":
            continue
        if parsed := _parse_note_entry(md_file):
            entries.append(parsed)

    by_category: dict[str, list[dict]] = {}
    for item in entries:
        by_category.setdefault(item["category"], []).append(item)

    def _cell(text: str) -> str:
        return text.replace("|", "\\|").replace("\n", " ").strip()

    def _links_cell(item: dict) -> str:
        parts: list[str] = []
        for idx, url in enumerate(item["github"], start=1):
            label = "GitHub" if idx == 1 else f"GitHub {idx}"
            parts.append(f"[{label}]({url})")
        for idx, url in enumerate(item["website"], start=1):
            label = "Website" if idx == 1 else f"Website {idx}"
            parts.append(f"[{label}]({url})")
        for idx, url in enumerate(item["links"], start=1):
            label = "Link" if idx == 1 else f"Link {idx}"
            parts.append(f"[{label}]({url})")
        return " · ".join(parts) if parts else ("_Missing_" if item["needs_link"] else "—")

    def _wikilink(item: dict) -> str:
        if item["stem"] == item["name"]:
            return f"[[{item['stem']}]]"
        return f"[[{item['stem']}\\|{item['name']}]]"

    lines = [
        "# Reels Library Index",
        "",
        f"> **{len(entries)} saved reel(s)** across **{len(by_category)} categor{'y' if len(by_category) == 1 else 'ies'}** · Open [[Reels Library.base|Interactive Table View]]",
        "",
    ]

    missing_items = [e for e in entries if e["needs_link"]]
    if missing_items:
        lines.extend([
            f"## Needs Link ({len(missing_items)})",
            "> Tip: Paste missing URLs directly into the `GitHub` or `Website` cells in [[Reels Library.base]], or run `python -m pipeline.note attach <id> --github ...`.",
            "",
            "| Tool / Topic | Category | Command |",
            "| :--- | :--- | :--- |",
        ])
        for item in missing_items:
            lines.append(
                f"| {_wikilink(item)} | {_cell(item['category'])} | `python -m pipeline.note attach {item['id']} --github \"...\"` |"
            )
        lines.append("")

    for category in sorted(by_category):
        group = sorted(by_category[category], key=lambda x: (x["saved"], x["name"].lower()), reverse=True)
        lines.extend([
            f"## {category} ({len(group)})",
            "| Tool / Topic | Type | What it does | Links | Saved |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ])
        for item in group:
            lines.append(
                f"| {_wikilink(item)} | {item['type']} | {_cell(item['gist'])} | {_links_cell(item)} | {item['saved']} |"
            )
        lines.append("")

    index_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Updated index: {index_path} ({len(entries)} item(s))")
    return index_path


def save_all(
    inbox_root: str | Path = "inbox",
    vault_dir: str | Path | None = None,
    overwrite: bool = False,
    cleanup: bool | None = None,
) -> dict:
    """Save every ready reel in `inbox/` that has `extracted.json`."""
    inbox_path = Path(inbox_root)
    stats = {"saved": 0, "skipped": 0, "failed": 0}
    if not inbox_path.exists():
        print("No inbox directory found.")
        return stats

    ready = sorted(p for p in inbox_path.iterdir() if p.is_dir() and (p / "extracted.json").exists())
    if not ready:
        print("No extracted.json files ready to save in inbox/.")
        return stats

    for folder in ready:
        try:
            save_note(
                folder.name,
                inbox_root=inbox_root,
                vault_dir=vault_dir,
                overwrite=overwrite,
                cleanup=cleanup,
                update_index=False,
            )
            stats["saved"] += 1
        except FileExistsError:
            print(f"Skipped (already exists): {folder.name}")
            stats["skipped"] += 1
        except Exception as exc:
            print(f"FAILED ({folder.name}): {type(exc).__name__}: {exc}")
            stats["failed"] += 1

    if stats["saved"] > 0:
        target_dir = resolve_vault_dir(vault_dir)
        ensure_base_file(target_dir)
        rebuild_index(target_dir)

    print(f"Batch save complete — saved: {stats['saved']} | skipped: {stats['skipped']} | failed: {stats['failed']}")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Save or attach to Obsidian reel notes.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_save = sub.add_parser("save", help="Save extracted reel JSON as an Obsidian Markdown note.")
    p_save.add_argument("reel_id")
    p_save.add_argument("--vault", default=None, help="Override target reels directory.")
    p_save.add_argument("--overwrite", action="store_true")
    p_save.add_argument("--keep-media", action="store_true", help="Keep temp mp4/frames/inbox after saving.")

    p_save_all = sub.add_parser("save-all", help="Save all ready inbox bundles with extracted.json.")
    p_save_all.add_argument("--vault", default=None, help="Override target reels directory.")
    p_save_all.add_argument("--overwrite", action="store_true")
    p_save_all.add_argument("--keep-media", action="store_true", help="Keep temp mp4/frames/inbox after saving.")

    p_attach = sub.add_parser("attach", help="Attach links, repos, websites, products, notes, or files to an existing note.")
    p_attach.add_argument("reel_id")
    p_attach.add_argument("--vault", default=None)
    p_attach.add_argument("--link", action="append", default=[])
    p_attach.add_argument("--website", action="append", default=[])
    p_attach.add_argument("--github", action="append", default=[])
    p_attach.add_argument("--product", action="append", default=[])
    p_attach.add_argument("--note", default="")
    p_attach.add_argument("--file", action="append", default=[])

    p_index = sub.add_parser("index", help="Rebuild _index.md and ensure Reels Library.base exists.")
    p_index.add_argument("--vault", default=None)
    p_index.add_argument("--reset-base", action="store_true", help="Reset Reels Library.base to default views.")

    args = parser.parse_args()
    if args.cmd == "save":
        cleanup = False if args.keep_media else None
        save_note(args.reel_id, vault_dir=args.vault, overwrite=args.overwrite, cleanup=cleanup)
    elif args.cmd == "save-all":
        cleanup = False if args.keep_media else None
        save_all(vault_dir=args.vault, overwrite=args.overwrite, cleanup=cleanup)
    elif args.cmd == "attach":
        attach_to_note(
            args.reel_id,
            vault_dir=args.vault,
            links=args.link,
            websites=args.website,
            githubs=args.github,
            products=args.product,
            note_text=args.note,
            files=args.file,
        )
    elif args.cmd == "index":
        ensure_base_file(args.vault, overwrite=args.reset_base)
        rebuild_index(args.vault)


if __name__ == "__main__":
    main()
