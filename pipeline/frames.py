"""
Layer 3 — Smart Keyframes
get_frames(video_path, out_dir, caption=None, transcript_data=None) -> list[dict]

4-step local, zero-cost funnel that keeps ONLY useful, non-redundant frames:
1. Dynamic sampling (ffmpeg scene-change detection + slow-scroll safety net)
   -> catches 1-second flashes of terminal commands/URLs; slows on static shots.
2. Visual deduplication (Pillow dHash)
   -> drops repeated talking-head angles, static backgrounds, duplicate slides.
3. Local OCR + Redundancy Gate (rapidocr-onnxruntime + transcript/caption alignment)
   -> drops animated 1-4 word subtitles and text already in caption/transcript/earlier frames;
      keeps URLs, CLI commands, code, lists, and novel terms.
4. Zero-frame exit & cap (0 to 5 frames max)
   -> returns [] if nothing new is found on screen (0 images sent to LLM).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image
from rapidocr_onnxruntime import RapidOCR

from pipeline.download import load_metadata
from pipeline.gpu import register_cuda_dlls
from pipeline.transcribe import load_transcript

MAX_FRAMES = 5
MAX_POST_FRAMES = 25
WIDTH = 720
SCENE_THRESHOLD = 0.18   # catches visual cuts & UI overlays
MIN_GAP_SEC = 0.8        # prevents burst frames during transitions
MAX_GAP_SEC = 2.0        # catches typing animations / slow reveals
DHASH_MAX_HAMMING = 6    # <=6/64 bits difference = visually identical frame
OCR_MIN_CONF = 0.72      # drops skewed/blurry background decoration text
POST_OCR_MIN_CONF = 0.60 # slightly more permissive for stylized post typography
SLIDE_OVERLAP_MAX = 0.40 # >=40% token overlap with a kept frame = duplicate slide
POST_OVERLAP_MAX = 0.85  # posts often share branding headers; only drop true duplicates
MIN_SCORE = 12           # drops decorative B-roll & low-info subtitle frames
_OCR_ENGINE: RapidOCR | None = None

# Patterns that strongly indicate actionable on-screen content
HIGH_SIGNAL_RE = re.compile(
    r"(https?://\S+|www\.\S+|"
    r"\b[a-z0-9-]+\.(?:com|io|dev|ai|org|app|net|co|in|xyz|me|gg)\b(?:/\S*)?|"
    r"\b(?:npx|npm|pnpm|yarn|bun|pip|uv|git|docker|curl|brew)\s+[a-z0-9@_./-]+|"
    r"\b[a-z0-9]+(?:-[a-z0-9]+){2,}\b|"          # kebab-case packages (e.g. modern-web-guidelines)
    r"\b[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+\b)",      # github user/repo or paths
    re.IGNORECASE,
)

# Common English + Romanized Hinglish words found in 1-4 word animated subtitles
SUBTITLE_FILLER = {
    "a", "an", "the", "and", "or", "is", "are", "was", "were", "in", "on", "at",
    "to", "for", "of", "with", "this", "that", "it", "you", "your", "i", "we",
    "me", "my", "no", "not", "yes", "so", "but", "if", "as", "by", "from", "just",
    "all", "can", "will", "be", "have", "has", "do", "does", "get", "see", "like",
    "mein", "toh", "aisa", "bilkul", "bina", "koi", "karne", "karna", "hai",
    "hain", "ho", "hota", "hoti", "yeh", "ye", "woh", "wo", "aur", "ke", "ki",
    "ka", "ko", "se", "par", "pe", "ab", "agar", "sabse", "bada", "saalon", "kya",
    "kaise", "kyu", "liya", "liye", "wala", "wale", "wali", "bhi", "hi", "na",
    "nahi", "karke", "raha", "rahi", "rahe", "gaya", "gayi", "sakta", "sakte",
    "apne", "aap", "mera", "meri", "iska", "iski", "isko", "usko", "unko", "jis",
    "jisse", "lekin", "bas", "seedha", "purane", "purana", "naya", "nayi", "saal",
    "bhai", "dosto", "kare", "karo", "mil", "kuch", "bahut", "sirf", "phir",
}

SPOKEN_VISUAL_CUES = (
    "install", "package", "repo", "link", "website", "app", "tool", "command",
    "terminal", "run", "scan", "screen", "here", "name", "called", "check", "use this",
)


def _sample_candidates(video_path: Path, tmp_dir: Path) -> list[tuple[Path, float]]:
    """Step 1: Extract dynamic scene-change candidate frames and their timestamps."""
    select_expr = (
        f"isnan(prev_selected_t)+"
        f"gte(t-prev_selected_t,{MIN_GAP_SEC})*"
        f"(gt(scene,{SCENE_THRESHOLD})+gte(t-prev_selected_t,{MAX_GAP_SEC}))"
    )
    vf = f"select='{select_expr}',showinfo,scale={WIDTH}:-1"

    result = subprocess.run(
        [
            "ffmpeg", "-i", str(video_path),
            "-vf", vf,
            "-fps_mode", "vfr",
            "-q:v", "2",
            str(tmp_dir / "cand_%04d.jpg"),
            "-y",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg frame sampling failed:\n{result.stderr}")

    timestamps = [
        float(m) for m in re.findall(r"Parsed_showinfo.*?pts_time:([0-9]+(?:\.[0-9]+)?)", result.stderr)
    ]
    files = sorted(tmp_dir.glob("cand_*.jpg"))

    if len(timestamps) != len(files):
        # Safe fallback if showinfo formatting differs
        timestamps = timestamps[:len(files)] + [0.0] * max(0, len(files) - len(timestamps))

    return list(zip(files, timestamps))


def _dhash(image_path: Path, hash_size: int = 8) -> int:
    """Compute a 64-bit difference hash (dHash) for fast visual similarity checks."""
    with Image.open(image_path) as img:
        gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
        pixels = list(gray.get_flattened_data())

    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return bits


def _dedup_visual(candidates: list[tuple[Path, float]]) -> list[tuple[Path, float]]:
    """Step 2: Drop frames visually identical to any previously kept candidate."""
    kept: list[tuple[Path, float]] = []
    seen_hashes: list[int] = []

    for path, ts in candidates:
        h = _dhash(path)
        if any((h ^ prev).bit_count() <= DHASH_MAX_HAMMING for prev in seen_hashes):
            continue
        seen_hashes.append(h)
        kept.append((path, ts))

    return kept


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9][a-z0-9._/-]*", text.lower()))


def _spoken_near(ts: float, segments: list[dict], window: float = 2.0) -> str:
    """Return spoken transcript snippet overlapping within +-window seconds of ts."""
    hits = [
        seg["text"]
        for seg in segments
        if seg.get("end", 0) >= ts - window and seg.get("start", 0) <= ts + window
    ]
    return " ".join(hits).strip()


def _get_ocr() -> RapidOCR:
    """Initialize and cache RapidOCR once per process, using CUDA when available."""
    global _OCR_ENGINE
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE

    register_cuda_dlls()
    common_opts = {
        "use_angle_cls": False,
        "det_model_path": None,
        "det_limit_side_len": 540,
        "rec_model_path": None,
    }
    try:
        import onnxruntime as ort
        if "CUDAExecutionProvider" in ort.get_available_providers():
            engine = RapidOCR(det_use_cuda=True, rec_use_cuda=True, **common_opts)
            if "CUDAExecutionProvider" in engine.text_detector.infer.session.get_providers():
                _OCR_ENGINE = engine
                print("RapidOCR running on CUDA.")
                return _OCR_ENGINE
    except Exception:
        pass

    _OCR_ENGINE = RapidOCR(**common_opts)
    return _OCR_ENGINE


def _extract_ocr_lines(ocr: RapidOCR, path: Path, min_conf: float) -> tuple[str, set[str], bool]:
    """Run local RapidOCR on one image and return (joined_text, meaningful_tokens, high_signal)."""
    result, _ = ocr(str(path))
    lines = [item[1].strip() for item in (result or []) if float(item[2]) >= min_conf and item[1].strip()]
    ocr_text = " | ".join(lines)
    if not ocr_text:
        return "", set(), False
    tokens = _tokenize(ocr_text)
    meaningful_tokens = {tok for tok in tokens if len(tok) >= 3 and tok not in SUBTITLE_FILLER}
    high_signal = bool(HIGH_SIGNAL_RE.search(ocr_text))
    return ocr_text, meaningful_tokens, high_signal


def _filter_with_ocr(
    unique_frames: list[tuple[Path, float]],
    known_text: str,
    segments: list[dict],
) -> list[dict]:
    """Step 3: Run local RapidOCR, drop subtitle filler/redundant frames, and rank."""
    ocr = _get_ocr()
    known_tokens = _tokenize(known_text)
    seen_ocr_tokens: set[str] = set()
    survivors: list[dict] = []

    for path, ts in unique_frames:
        ocr_text, meaningful_tokens, high_signal = _extract_ocr_lines(ocr, path, OCR_MIN_CONF)
        if not ocr_text:
            continue

        words = re.findall(r"[a-zA-Z0-9_-]+", ocr_text)

        # Drop duplicate slide if its readable words heavily overlap an already-kept frame
        if meaningful_tokens and seen_ocr_tokens:
            overlap = len(meaningful_tokens & seen_ocr_tokens) / len(meaningful_tokens)
            if overlap >= SLIDE_OVERLAP_MAX:
                continue

        # Novel meaningful tokens not already in caption, transcript, or earlier kept frames
        novel_tokens = meaningful_tokens - known_tokens - seen_ocr_tokens

        # Filter animated 1-4 word subtitle noise unless it contains high-signal patterns
        if not high_signal:
            if len(words) <= 4 and len(novel_tokens) <= 2:
                continue
            if len(novel_tokens) < 2:
                continue

        spoken_then = _spoken_near(ts, segments)
        has_cue = any(cue in spoken_then.lower() for cue in SPOKEN_VISUAL_CUES)

        score = (10 if high_signal else 0) + len(novel_tokens) * 2 + (2 if has_cue else 0)
        if score < MIN_SCORE:
            continue

        seen_ocr_tokens.update(meaningful_tokens)
        survivors.append({
            "src_path": path,
            "timestamp": round(ts, 2),
            "ocr_text": ocr_text,
            "spoken_then": spoken_then,
            "high_signal": high_signal,
            "novel_tokens": sorted(novel_tokens),
            "score": score,
        })

    # Keep top MAX_FRAMES by score, then restore chronological order
    top = sorted(survivors, key=lambda x: x["score"], reverse=True)[:MAX_FRAMES]
    top.sort(key=lambda x: x["timestamp"])
    return top


def _collect_post_candidates(post_dir: Path, tmp_dir: Path) -> list[tuple[Path, float]]:
    """Collect resized image slides and keyframed video-slide candidates from a post folder."""
    candidates: list[tuple[Path, float]] = []
    slides = sorted(post_dir.glob("slide_*.*"))
    for slide_path in slides:
        m = re.search(r"slide_(\d+)", slide_path.stem)
        slide_num = float(int(m.group(1))) if m else float(len(candidates) + 1)
        ext = slide_path.suffix.lower()

        if ext in (".jpg", ".jpeg", ".png", ".webp"):
            dest = tmp_dir / f"post_{int(slide_num):02d}_0000.jpg"
            with Image.open(slide_path) as img:
                rgb = img.convert("RGB")
                if rgb.width > WIDTH:
                    new_h = max(1, round(rgb.height * (WIDTH / rgb.width)))
                    rgb = rgb.resize((WIDTH, new_h), Image.Resampling.LANCZOS)
                rgb.save(dest, format="JPEG", quality=90)
            candidates.append((dest, slide_num))
        elif ext in (".mp4", ".mov", ".mkv", ".webm"):
            slide_tmp = tmp_dir / f"vid_{slide_path.stem}"
            slide_tmp.mkdir(parents=True, exist_ok=True)
            vid_cands = _dedup_visual(_sample_candidates(slide_path, slide_tmp))
            for idx, (cand_path, ts) in enumerate(vid_cands[:3], start=1):
                dest = tmp_dir / f"post_{int(slide_num):02d}_{idx:04d}.jpg"
                shutil.copy2(cand_path, dest)
                candidates.append((dest, round(slide_num + min(ts, 99.0) / 1000.0, 3)))

    return candidates


def _filter_post_with_ocr(
    unique_frames: list[tuple[Path, float]],
    segments: list[dict],
) -> list[dict]:
    """Run local RapidOCR across post slides and keep all non-duplicate informative slides."""
    ocr = _get_ocr()
    seen_ocr_tokens: set[str] = set()
    survivors: list[dict] = []
    fallback: list[dict] = []

    for path, slide_pos in unique_frames:
        slide_tag = f"slide_{int(slide_pos):02d}"
        ocr_text, meaningful_tokens, high_signal = _extract_ocr_lines(ocr, path, POST_OCR_MIN_CONF)

        slide_segs = [s for s in segments if s.get("slide") == slide_tag]
        spoken_then = " ".join(s.get("text", "") for s in slide_segs).strip()
        fallback.append({
            "src_path": path,
            "timestamp": round(slide_pos, 2),
            "ocr_text": ocr_text,
            "spoken_then": spoken_then,
            "score": 10,
        })

        if not ocr_text and not spoken_then:
            continue

        if meaningful_tokens and seen_ocr_tokens:
            overlap = len(meaningful_tokens & seen_ocr_tokens) / len(meaningful_tokens)
            if overlap >= POST_OVERLAP_MAX:
                continue

        score = (10 if high_signal else 5) + len(meaningful_tokens) * 2
        seen_ocr_tokens.update(meaningful_tokens)
        survivors.append({
            "src_path": path,
            "timestamp": round(slide_pos, 2),
            "ocr_text": ocr_text,
            "spoken_then": spoken_then,
            "score": score,
        })

    kept = survivors if survivors else fallback
    return kept[:MAX_POST_FRAMES]


def get_frames(
    video_path: str | Path,
    out_dir: str | Path = "frames",
    caption: str | None = None,
    transcript_data: dict | None = None,
) -> list[dict]:
    media_path = Path(video_path)
    if not media_path.exists():
        raise FileNotFoundError(f"Media not found: {media_path}")

    if caption is None:
        caption = load_metadata(media_path).get("caption", "")
    if transcript_data is None:
        transcript_data = load_transcript(media_path)

    transcript_text = transcript_data.get("text", "")
    segments = transcript_data.get("segments", [])

    reel_out_dir = Path(out_dir) / media_path.stem
    if reel_out_dir.exists():
        shutil.rmtree(reel_out_dir)

    with tempfile.TemporaryDirectory(prefix="reel_frames_") as tmp:
        tmp_dir = Path(tmp)
        is_post = media_path.is_dir()
        if is_post:
            candidates = _collect_post_candidates(media_path, tmp_dir)
            unique = _dedup_visual(candidates)
            survivors = _filter_post_with_ocr(unique, segments)
            print(
                f"Post frame funnel: {len(candidates)} slide frame(s) -> "
                f"{len(unique)} visually unique -> "
                f"{len(survivors)} kept"
            )
            if not survivors:
                return []
        else:
            known_text = f"{caption}\n{transcript_text}"
            candidates = _sample_candidates(media_path, tmp_dir)
            unique = _dedup_visual(candidates)
            survivors = _filter_with_ocr(unique, known_text, segments)
            print(
                f"Frame funnel: {len(candidates)} sampled -> "
                f"{len(unique)} visually unique -> "
                f"{len(survivors)} high-signal kept"
            )
            if not survivors:
                print("Zero-frame exit: caption + transcript already cover the reel. No images needed.")
                return []

        reel_out_dir.mkdir(parents=True, exist_ok=True)
        final_frames: list[dict] = []
        for idx, item in enumerate(survivors, start=1):
            dest = reel_out_dir / f"frame_{idx:02d}.jpg"
            shutil.copy2(item["src_path"], dest)
            entry = {
                "path": str(dest),
                "timestamp": item["timestamp"],
                "ocr_text": item["ocr_text"],
                "spoken_then": item["spoken_then"],
                "score": item["score"],
            }
            final_frames.append(entry)
            prefix = f"slide={entry['timestamp']:5.1f}" if is_post else f"{entry['timestamp']:5.1f}s"
            print(f"  [{prefix} | score={entry['score']:2d}] {dest.name}: {entry['ocr_text'][:90]}")

        meta_file = reel_out_dir / "frames.json"
        meta_file.write_text(json.dumps(final_frames, indent=2, ensure_ascii=False), encoding="utf-8")
        return final_frames


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.frames <path_to_video.mp4>")
        sys.exit(1)

    get_frames(sys.argv[1])
