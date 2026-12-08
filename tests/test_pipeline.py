"""Unit tests for core Reel Stack pipeline modules (offline, no GPU/network required)."""

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from pipeline.download import _pick_best_thumbnail
from pipeline.extract import prepare_inbox, validate_extracted
from pipeline.frames import get_frames
from pipeline.gpu import register_cuda_dlls
from pipeline.note import _cleanup_reel_artifacts, attach_to_note, save_note
from pipeline.run import extract_reel_id, resolve_instagram_url, wait_rate_limit
from pipeline.transcribe import _transcribe_single_video, transcribe


class TestRunHelpers(unittest.TestCase):
    def test_extract_reel_id_variants(self) -> None:
        self.assertEqual(
            extract_reel_id("https://www.instagram.com/reel/Df4sF44Bbo0/?igsh=abc"),
            "Df4sF44Bbo0",
        )
        self.assertEqual(
            extract_reel_id("https://instagram.com/reels/DgC-oQPhs_n/"),
            "DgC-oQPhs_n",
        )
        self.assertEqual(
            extract_reel_id("https://www.instagram.com/p/ABC123xyz/"),
            "ABC123xyz",
        )
        self.assertIsNone(extract_reel_id("https://example.com/not-a-reel"))

    def test_wait_rate_limit_noop_when_none_or_zero(self) -> None:
        wait_rate_limit(None, 5.0)
        wait_rate_limit(0.0, 0.0)

    def test_resolve_instagram_url_noop_for_canonical(self) -> None:
        url = "https://www.instagram.com/reel/DgaZzXjTnT6/?bqrl=abc"
        self.assertEqual(resolve_instagram_url(url), url)

    def test_resolve_instagram_url_follows_share_redirect(self) -> None:
        err = urllib.error.HTTPError(
            "https://www.instagram.com/share/BAgTRFEctp",
            302,
            "Found",
            {"Location": "https://www.instagram.com/reel/De6GHbIMi8u/?evlk=abc"},
            io.BytesIO(b""),
        )
        with patch("urllib.request.OpenerDirector.open", side_effect=err):
            resolved = resolve_instagram_url("https://www.instagram.com/share/BAgTRFEctp")
        self.assertEqual(resolved, "https://www.instagram.com/reel/De6GHbIMi8u/")

    def test_resolve_instagram_url_fallback_on_error(self) -> None:
        share_url = "https://www.instagram.com/share/BAgTRFEctp"
        with patch("urllib.request.OpenerDirector.open", side_effect=OSError("network down")):
            self.assertEqual(resolve_instagram_url(share_url), share_url)


class TestExtractValidation(unittest.TestCase):
    def test_validate_extracted_normalizes_and_derives_gist(self) -> None:
        raw = {
            "id": "TestReel1",
            "title": "Sample Tool Overview",
            "type": "unknown_kind",
            "summary": "First sentence explains the tool. Second sentence adds detail.",
            "key_points": ["Point A"],
            "tags": ["ai", "tools"],
        }
        out = validate_extracted(raw)
        self.assertEqual(out["id"], "TestReel1")
        self.assertEqual(out["type"], "other")
        self.assertEqual(out["name"], "Sample Tool Overview")
        self.assertEqual(out["gist"], "First sentence explains the tool.")
        self.assertEqual(out["github"], [])
        self.assertFalse(out["needs_link"])

    def test_validate_extracted_rejects_missing_required_fields(self) -> None:
        with self.assertRaises(ValueError):
            validate_extracted({"id": "TestReel1", "title": "", "summary": "ok"})


class TestNoteLifecycle(unittest.TestCase):
    def test_save_and_attach_creates_note_index_and_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox_dir = root / "inbox"
            vault_dir = root / "reels"
            reel_dir = inbox_dir / "DemoReel1"
            reel_dir.mkdir(parents=True)

            (reel_dir / "bundle.json").write_text(
                json.dumps(
                    {
                        "id": "DemoReel1",
                        "url": "https://www.instagram.com/reel/DemoReel1/",
                        "creator": "Demo Creator",
                        "upload_date": "20261128",
                    }
                ),
                encoding="utf-8",
            )
            (reel_dir / "extracted.json").write_text(
                json.dumps(
                    {
                        "id": "DemoReel1",
                        "name": "Demo Tool",
                        "title": "Demo Tool For Testing",
                        "type": "tool",
                        "category": "Developer Tools",
                        "gist": "A sample developer tool for verifying Reel Stack.",
                        "summary": "Demo Tool is used in unit tests.",
                        "key_points": ["Fast local execution"],
                        "website": [],
                        "github": [],
                        "links": [],
                        "commands": ["pip install demo-tool"],
                        "products": ["Demo Tool"],
                        "quotes": [],
                        "tags": ["demo", "testing"],
                        "search_terms": ["demo tool"],
                        "needs_link": True,
                        "missing": ["github"],
                    }
                ),
                encoding="utf-8",
            )

            note_path = save_note(
                "DemoReel1",
                inbox_root=inbox_dir,
                vault_dir=vault_dir,
                cleanup=False,
            )
            self.assertTrue(note_path.exists())
            self.assertTrue((vault_dir / "_index.md").exists())
            self.assertTrue((vault_dir / "Reels Library.base").exists())
            content = note_path.read_text(encoding="utf-8")
            self.assertIn("needs_link: true", content)

            attach_to_note(
                "DemoReel1",
                vault_dir=vault_dir,
                githubs=["https://github.com/example/demo-tool"],
            )
            updated = note_path.read_text(encoding="utf-8")
            self.assertIn("https://github.com/example/demo-tool", updated)
            self.assertNotIn("needs_link: true", updated)


class TestGpuHelper(unittest.TestCase):
    def test_register_cuda_dlls_is_safe_and_idempotent(self) -> None:
        register_cuda_dlls()
        register_cuda_dlls()


class TestPostSupport(unittest.TestCase):
    def test_pick_best_thumbnail_selects_highest_resolution(self) -> None:
        entry = {
            "thumbnails": [
                {"url": "https://cdn.example/small.jpg", "width": 320, "height": 320},
                {"url": "https://cdn.example/full.jpg", "width": 1080, "height": 1350},
                {"url": "https://cdn.example/med.jpg", "width": 640, "height": 800},
            ]
        }
        self.assertEqual(_pick_best_thumbnail(entry), "https://cdn.example/full.jpg")

    def test_post_directory_pipeline_and_cleanup(self) -> None:
        from PIL import Image, ImageDraw

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dl_dir = root / "downloads"
            frames_dir = root / "frames"
            inbox_dir = root / "inbox"
            post_dir = dl_dir / "PostTest1"
            post_dir.mkdir(parents=True)

            (dl_dir / "PostTest1.info.json").write_text(
                json.dumps(
                    {
                        "id": "PostTest1",
                        "url": "https://www.instagram.com/p/PostTest1/",
                        "media_type": "post",
                        "creator": "Test Author",
                        "caption": "Carousel post summary",
                        "upload_date": "20261128",
                    }
                ),
                encoding="utf-8",
            )

            for idx, color in enumerate([(240, 240, 240), (30, 30, 60)], start=1):
                img = Image.new("RGB", (800, 1000), color=color)
                draw = ImageDraw.Draw(img)
                draw.rectangle([50, 50 + idx * 100, 750, 200 + idx * 100], fill=(20, 180, 120))
                img.save(post_dir / f"slide_{idx:02d}.jpg", format="JPEG")

            tr = transcribe(post_dir, save_json=True)
            self.assertEqual(tr["text"], "")
            self.assertTrue((dl_dir / "PostTest1.transcript.json").exists())

            frames = get_frames(post_dir, out_dir=frames_dir, caption="Carousel post summary", transcript_data=tr)
            self.assertGreaterEqual(len(frames), 1)
            self.assertTrue((frames_dir / "PostTest1" / "frames.json").exists())

            bundle_dir = prepare_inbox(post_dir, inbox_root=inbox_dir, frames_root=frames_dir)
            bundle = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
            self.assertEqual(bundle["id"], "PostTest1")
            self.assertGreaterEqual(len(bundle["frames"]), 1)

            _cleanup_reel_artifacts("PostTest1", downloads_root=dl_dir, frames_root=frames_dir, inbox_root=inbox_dir)
            self.assertFalse(post_dir.exists())
            self.assertFalse((dl_dir / "PostTest1.info.json").exists())
            self.assertFalse((frames_dir / "PostTest1").exists())
            self.assertFalse((inbox_dir / "PostTest1").exists())

    def test_silent_video_skips_whisper(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            silent_mp4 = Path(tmp) / "silent.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.5",
                    "-c:v", "libx264", "-t", "0.5", str(silent_mp4), "-y", "-loglevel", "error",
                ],
                check=True,
            )
            res = _transcribe_single_video(silent_mp4)
            self.assertEqual(res["text"], "")
            self.assertEqual(res["segments"], [])


if __name__ == "__main__":
    unittest.main()
