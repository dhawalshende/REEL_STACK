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

SAMPLE_RATE = 16_000   # Whisper requires 16 kHz mono audio
MODEL_NAME  = "medium"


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
        raise RuntimeError(f"ffmpeg audio extraction failed:\n{result.stderr.decode()}")
    return np.frombuffer(result.stdout, dtype=np.float32)


def _pick_device() -> tuple[str, str]:
    """Return (device, compute_type) — GPU if CUDA 12 runtime is available, else CPU.

    ctranslate2 requires cublas64_12.dll (CUDA 12 Toolkit) for GPU inference.
    If those runtime libraries are not installed, we fall back to CPU + int8
    gracefully so the pipeline works on any machine without extra setup.
    To enable GPU: install CUDA 12 Toolkit from https://developer.nvidia.com/cuda-downloads
    """
    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            # Quick probe: allocate a tiny CTranslate2 storage object on CUDA
            # to verify the runtime DLLs (cublas, etc.) are actually loadable.
            ctranslate2.StorageView([1], ctranslate2.DataType.float32, ctranslate2.Device.cuda)
            return "cuda", "float16"
    except Exception:
        pass
    print("GPU runtime libraries not found — running on CPU (int8).")
    return "cpu", "int8"


def load_transcript(video_path: str | Path) -> dict:
    """Load saved <id>.transcript.json next to a video, if present."""
    tr_path = Path(video_path).with_suffix(".transcript.json")
    if not tr_path.exists():
        return {}
    return json.loads(tr_path.read_text(encoding="utf-8"))


def transcribe(video_path: str | Path, save_json: bool = True) -> dict:
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")

    # --- Audio ---
    print("Extracting audio with ffmpeg...")
    audio = _extract_audio(video_path)
    duration = len(audio) / SAMPLE_RATE
    print(f"Audio: {duration:.1f}s")

    # --- Model ---
    device, compute_type = _pick_device()
    print(f"Loading {MODEL_NAME} model on {device.upper()} ({compute_type})...")
    model = WhisperModel(MODEL_NAME, device=device, compute_type=compute_type)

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

    result = {
        "language": info.language,
        "language_probability": round(info.language_probability, 3),
        "text": full_text,
        "segments": segments,
    }

    if save_json:
        tr_path = video_path.with_suffix(".transcript.json")
        tr_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Source language: {info.language} ({info.language_probability:.0%} confidence)")
    print(f"\nTranscript ({len(full_text)} chars, {len(segments)} segments):\n{full_text}\n")
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m pipeline.transcribe <path_to_video.mp4>")
        sys.exit(1)
    transcribe(sys.argv[1])
