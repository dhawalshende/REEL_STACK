"""Unit tests for core Reel Stack pipeline modules (offline, no GPU/network required)."""

import json
import tempfile
import unittest
from pathlib import Path

from pipeline.extract import validate_extracted
from pipeline.gpu import register_cuda_dlls
from pipeline.note import attach_to_note, save_note
from pipeline.run import extract_reel_id, wait_rate_limit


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


if __name__ == "__main__":
    unittest.main()
