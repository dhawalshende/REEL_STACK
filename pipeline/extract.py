"""
Layer 4 — Extract (Agent Mode + Schema Validator)
prepare_inbox(video_path, inbox_dir="inbox", user_notes="") -> Path
validate_extracted(data) -> dict

In Agent Mode, no LLM API key or API cost is required:
1. Bundles metadata (caption, creator, URL), translated transcript, and
   the 0-5 smart frames into `inbox/<reel_id>/`.
2. Writes `PROMPT.md` with clear instructions + strict JSON schema.
3. An AI agent (Antigravity, Claude Code, Cursor, etc.) reads the bundle
   and writes `inbox/<reel_id>/extracted.json`.
4. `validate_extracted()` verifies the JSON shape before Layer 5 saves the note.
"""

import json
import re
import shutil
import sys
from pathlib import Path

from pipeline.download import load_metadata
from pipeline.transcribe import load_transcript

VALID_TYPES = ("tool", "product", "concept", "quote", "place", "other")

AGENT_PROMPT_TEMPLATE = """# Reel Extraction Task — `{reel_id}`

Read `bundle.json` in this folder and inspect every image inside `frames/` (if any exist).

## Your Job
The final Obsidian note will **NOT** include the raw transcript — so your extraction must capture **all complete, actionable knowledge** from the reel in clean, structured notes. Only save items that are actually useful (omit empty fluff).

1. **Inspect all local inputs:** Merge the **caption**, **transcript** (note: Whisper translated Hindi->English, so fix phonetic errors like "depots"->"repos", "levels"->"evals", "audited"->"outdated" using caption + frames), **every frame image in `frames/`** (both visually and via its OCR/spoken hints), and any **user_notes**.
2. **Resolve URLs properly:**
   - First check if `website`, `github`, or `links` appear in the caption, transcript, frames (`frames/*.jpg`), or `user_notes`.
   - If the reel names a specific tool, project, package, or GitHub repo without printing the full URL, **use your web search tool to look up and verify the real official GitHub repository / website URL**. Never guess a URL from memory — only include URLs you observed in sources or verified via search.
   - If the reel promises a specific GitHub repo, website, or link that is NOT in caption/transcript/frames AND you cannot retrieve/verify it via search, leave that list empty (`[]`), set `"needs_link": true`, list which ones are missing in `"missing"` (e.g. `["github"]`, `["website"]`, `["link"]`), and **ask the user in your reply to paste it**.
   - For pure knowledge/concept reels (no link/repo needed), leave `"needs_link": false` and `"missing": []`.
3. **Separate URLs cleanly:** `website` (official site / docs), `github` (GitHub repos), and `links` (other helpful links). Leave lists empty `[]` if not applicable.
4. **Write complete `key_points`:** Cover every useful detail: what problem it solves, how it works, key metrics/numbers, examples, comparisons, and docs/usage details shown on screen.

## Output File
Write valid JSON to `extracted.json` in this exact folder (`inbox/{reel_id}/extracted.json`) with these fields:

```json
{{
  "id": "{reel_id}",
  "name": "Exact name of the tool, product, or topic",
  "title": "Clear note title (4-9 words)",
  "type": "tool | product | concept | quote | place | other",
  "category": "Primary domain/category (e.g. AI Coding / Web Development)",
  "gist": "One crisp 8-16 word sentence explaining what it does (shown in dashboard/index).",
  "summary": "2-4 clear sentences explaining what it is, what problem it solves, and how to use it.",
  "key_points": [
    "Detailed bullet capturing every useful fact, feature, workflow step, metric, or on-screen comparison"
  ],
  "website": ["official website or documentation URLs"],
  "github": ["GitHub repository URLs"],
  "links": ["any other useful links or resources"],
  "commands": ["exact CLI commands or setup snippets shown/stated"],
  "products": ["all named tools, apps, libraries, or compatible products"],
  "quotes": ["notable verbatim highlights or stats, if helpful"],
  "tags": ["3-6 lowercase kebab-case tags for Obsidian"],
  "search_terms": ["6-12 plain phrases someone might search later to find this note"],
  "needs_link": false,
  "missing": []
}}
```
"""


def validate_extracted(data: dict) -> dict:
    """Validate and normalize extracted JSON across any backend (Agent or API)."""
    required_str = ("id", "title", "summary")
    for key in required_str:
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"Missing or empty string field: '{key}'")

    reel_type = str(data.get("type", "other")).strip().lower()
    if reel_type not in VALID_TYPES:
        reel_type = "other"

    name = str(data.get("name") or data["title"]).strip()
    category = str(data.get("category") or "General").strip()
    raw_gist = str(data.get("gist") or "").strip()
    if not raw_gist:
        first_sentence = re.split(r"(?<=[.!?])\s+", data["summary"].strip(), maxsplit=1)[0]
        raw_gist = first_sentence[:120].rstrip()

    list_fields = (
        "key_points",
        "website",
        "github",
        "links",
        "commands",
        "products",
        "quotes",
        "tags",
        "search_terms",
        "missing",
    )
    normalized = {
        "id": data["id"].strip(),
        "name": name,
        "title": data["title"].strip(),
        "type": reel_type,
        "category": category,
        "gist": raw_gist,
        "summary": data["summary"].strip(),
        "needs_link": bool(data.get("needs_link", False)),
    }
    for field in list_fields:
        val = data.get(field, [])
        if not isinstance(val, list):
            raise ValueError(f"Field '{field}' must be a list")
        normalized[field] = [str(item).strip() for item in val if str(item).strip()]

    if normalized["missing"] and not normalized["needs_link"]:
        normalized["needs_link"] = True

    return normalized


def _load_frames_meta(reel_id: str, frames_root: str | Path = "frames") -> list[dict]:
    frames_json = Path(frames_root) / reel_id / "frames.json"
    if not frames_json.exists():
        return []
    return json.loads(frames_json.read_text(encoding="utf-8"))


def prepare_inbox(
    video_path: str | Path,
    inbox_root: str | Path = "inbox",
    frames_root: str | Path = "frames",
    user_notes: str = "",
) -> Path:
    video_path = Path(video_path)
    reel_id = video_path.stem

    metadata = load_metadata(video_path)
    transcript = load_transcript(video_path)
    frames_meta = _load_frames_meta(reel_id, frames_root=frames_root)

    reel_inbox = Path(inbox_root) / reel_id
    if reel_inbox.exists():
        shutil.rmtree(reel_inbox)
    reel_inbox.mkdir(parents=True, exist_ok=True)

    copied_frames: list[dict] = []
    if frames_meta:
        inbox_frames_dir = reel_inbox / "frames"
        inbox_frames_dir.mkdir(exist_ok=True)
        for item in frames_meta:
            src = Path(item["path"])
            if src.exists():
                dest = inbox_frames_dir / src.name
                shutil.copy2(src, dest)
                copied_frames.append({
                    "file": f"frames/{dest.name}",
                    "timestamp": item["timestamp"],
                    "ocr_text": item["ocr_text"],
                    "spoken_then": item["spoken_then"],
                })

    bundle = {
        "id": reel_id,
        "url": metadata.get("url", ""),
        "creator": metadata.get("creator", ""),
        "upload_date": metadata.get("upload_date", ""),
        "caption": metadata.get("caption", ""),
        "transcript": transcript.get("text", ""),
        "source_language": transcript.get("language", ""),
        "frames": copied_frames,
        "user_notes": user_notes.strip(),
    }

    (reel_inbox / "bundle.json").write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (reel_inbox / "PROMPT.md").write_text(
        AGENT_PROMPT_TEMPLATE.format(reel_id=reel_id), encoding="utf-8"
    )

    print(f"Inbox bundle ready: {reel_inbox}/")
    print(f"  - bundle.json ({len(copied_frames)} frame(s) attached)")
    print(f"  - PROMPT.md")
    return reel_inbox


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.extract <path_to_video.mp4> [user_notes]")
        sys.exit(1)

    notes = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else ""
    prepare_inbox(sys.argv[1], user_notes=notes)
