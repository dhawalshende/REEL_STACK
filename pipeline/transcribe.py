"""
Layer 2 — Transcribe
transcribe(video_path) -> str

Model  : faster-whisper medium
Task   : translate  (any language -> clean English text)
Device : CUDA (GPU) if available, falls back to CPU automatically

Why this setup:
- 'translate' outputs clean English regardless of spoken language.
  Hindi tech reels produce readable "GitHub", "npx", "repo" instead of
  phonetic Devanagari spellings ("गितहव्डे") — the LLM layer gets
  accurate, unambiguous text.
- 'medium' fits any laptop with >=4 GB VRAM and runs fine on CPU too,
  making this pipeline usable by anyone who clones the repo.

Audio extraction: ffmpeg subprocess -> numpy float32 array.
This bypasses the PyAV (av) library entirely, avoiding version
conflicts on Python 3.13 / Windows while adding zero extra dependencies
(ffmpeg is already required for frame extraction in Layer 3).
"""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from pipeline.gpu import register_cuda_dlls

SAMPLE_RATE = 16_000   # Whisper requires 16 kHz mono audio
MODEL_NAME  = "medium"
_MODEL_CACHE: tuple[tuple[str, str, str], WhisperModel] | None = None


def _extract_audio(video_path: Path) -> np.ndarray:
    """Decode audio from any video file using ffmpeg, return as float32 numpy array."""
    result = subprocess.run(
        [
            "ffmpeg", "-i", str(video_path),
            "-ar", str(SAMPLE_RATE),   # resample to 16 kHz
            "-ac", "1",                # mono channel
            "-f",  "f32le",            # raw 32-bit float, little-endian
            "-loglevel", "error",
            "pipe:1",                  # stream to stdout (no temp file)
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        if "does not contain any stream" in stderr:
            return np.zeros(0, dtype=np.float32)
        raise RuntimeError(f"ffmpeg audio extraction failed:\n{stderr}")
    return np.frombuffer(result.stdout, dtype=np.float32)


def _pick_device() -> tuple[str, str]:
    """Return (device, compute_type) — GPU if CUDA 12 runtime is available, else CPU."""
    register_cuda_dlls()
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            ctranslate2.StorageView.from_array(np.zeros((1,), dtype=np.float32)).to_device(
                ctranslate2.Device.cuda
            )
            return "cuda", "float16"
    except Exception:
        pass
    print("GPU runtime libraries not found — running on CPU (int8).")
    return "cpu", "int8"


def _get_model() -> tuple[WhisperModel, str, str]:
    """Load and cache WhisperModel once per process; skip HF check when cached."""
    global _MODEL_CACHE
    device, compute_type = _pick_device()
    key = (MODEL_NAME, device, compute_type)
    if _MODEL_CACHE is not None and _MODEL_CACHE[0] == key:
        return _MODEL_CACHE[1], device, compute_type

    print(f"Loading {MODEL_NAME} model on {device.upper()} ({compute_type})...")
    try:
        model = WhisperModel(MODEL_NAME, device=device, compute_type=compute_type, local_files_only=True)
    except Exception:
        model = WhisperModel(MODEL_NAME, device=device, compute_type=compute_type)
    _MODEL_CACHE = (key, model)
    return model, device, compute_type


def load_transcript(video_path: str | Path) -> dict:
    """Load saved <id>.transcript.json next to a video, if present."""
    tr_path = Path(video_path).with_suffix(".transcript.json")
    if not tr_path.exists():
        return {}
    return json.loads(tr_path.read_text(encoding="utf-8"))


def _transcribe_single_video(video_path: Path) -> dict:
    """Extract audio and translate speech to English for one video file."""
    # --- Audio ---
    print("Extracting audio with ffmpeg...")
    audio = _extract_audio(video_path)
    if audio.size == 0:
        print(f"No audio stream in {video_path.name}; skipping Whisper.")
        return {"language": "", "language_probability": 0.0, "text": "", "segments": []}
    duration = len(audio) / SAMPLE_RATE
    print(f"Audio: {duration:.1f}s")

    # --- Model ---
    model, _, _ = _get_model()

    # --- Transcribe ---
    print(f"Transcribing: {video_path.name}")
    raw_segments, info = model.transcribe(
        audio,
        task="translate",   # any language -> English
        beam_size=5,
        vad_filter=True,    # skip silent gaps, slightly faster
    )

    segments = [
        {"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip()}
        for seg in raw_segments
        if seg.text.strip()
    ]
    full_text = " ".join(seg["text"] for seg in segments).strip()

    print(f"Source language: {info.language} ({info.language_probability:.0%} confidence)")
    return {
        "language": info.language,
        "language_probability": round(info.language_probability, 3),
        "text": full_text,
        "segments": segments,
    }


def transcribe(video_path: str | Path, save_json: bool = True) -> dict:
    media_path = Path(video_path)
    if not media_path.exists():
        raise FileNotFoundError(f"Media not found: {media_path}")

    if media_path.is_dir():
        slide_videos = sorted(media_path.glob("slide_*.mp4"))
        if not slide_videos:
            result = {"language": "", "language_probability": 0.0, "text": "", "segments": []}
            print("Image-only post: skipping Whisper transcription.")
        else:
            texts: list[str] = []
            segments: list[dict] = []
            lang = ""
            prob = 0.0
            for vp in slide_videos:
                slide_res = _transcribe_single_video(vp)
                lang = lang or slide_res["language"]
                prob = max(prob, slide_res["language_probability"])
                if slide_res["text"]:
                    texts.append(f"[{vp.stem}] {slide_res['text']}")
                for seg in slide_res["segments"]:
                    segments.append({**seg, "slide": vp.stem})
            result = {
                "language": lang,
                "language_probability": prob,
                "text": "\n".join(texts).strip(),
                "segments": segments,
            }
    else:
        result = _transcribe_single_video(media_path)

    full_text = result["text"]
    if save_json:
        tr_path = media_path.with_suffix(".transcript.json")
        tr_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    if full_text:
        print(f"\nTranscript ({len(full_text)} chars, {len(result['segments'])} segments):\n{full_text}\n")
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.transcribe <path_to_video.mp4>")
        sys.exit(1)
    transcribe(sys.argv[1])
