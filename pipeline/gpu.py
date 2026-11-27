"""
Shared GPU runtime helper.
Registers pip-installed NVIDIA CUDA 12 DLL directories (nvidia-cublas-cu12,
nvidia-cudnn-cu12) inside `.venv` so ctranslate2 and onnxruntime-gpu load
without needing a 3+ GB system-wide CUDA Toolkit installation.
"""

import os
import sys
from pathlib import Path

_REGISTERED = False
_DLL_HANDLES: list = []


def register_cuda_dlls() -> None:
    """Add venv `nvidia/*/bin` folders to Windows DLL search path once."""
    global _REGISTERED
    if _REGISTERED:
        return
    _REGISTERED = True

    if sys.platform != "win32":
        return

    nvidia_root = Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    if not nvidia_root.exists():
        return

    bin_dirs = [str(p) for p in nvidia_root.glob("*/bin") if p.is_dir()]
    if not bin_dirs:
        return

    for d in bin_dirs:
        if hasattr(os, "add_dll_directory"):
            _DLL_HANDLES.append(os.add_dll_directory(d))

    current_path = os.environ.get("PATH", "")
    missing = [d for d in bin_dirs if d not in current_path]
    if missing:
        os.environ["PATH"] = os.pathsep.join(missing) + os.pathsep + current_path
