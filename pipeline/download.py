import sys
from pathlib import Path
import yt_dlp

def download_reel(url: str, output_dir: str = "downloads") -> Path:
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    
    # Template saves as <id>.mp4
    outtmpl = str(out_path / "%(id)s.%(ext)s")
    
    ydl_opts = {
        "outtmpl": outtmpl,
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "quiet": False,
        "no_warnings": False,
    }
    
    print(f"Downloading reel from {url}...")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filename = ydl.prepare_filename(info)
        # Ensure mp4 extension if merged
        mp4_path = Path(filename).with_suffix(".mp4")
        if not mp4_path.exists() and Path(filename).exists():
            mp4_path = Path(filename)
            
    print(f"Successfully downloaded to: {mp4_path}")
    return mp4_path

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python download.py <instagram_reel_url>")
        sys.exit(1)
    
    url = sys.argv[1]
    download_reel(url)
