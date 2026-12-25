import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from import_mbox import ingest_mbox_directory  # noqa: E402


class TestImportMbox(unittest.TestCase):
    def test_overlapping_backups_deduplicate_and_preserve_provenance(self):
        examples_dir = REPO_ROOT / "examples" / "raw" / "email"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "parsed"
            manifest_path = Path(tmp) / "manifest.json"

            stats1 = ingest_mbox_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats1["files_processed"], 2)
            self.assertEqual(stats1["total_unique_records"], 5)
            self.assertEqual(stats1["duplicates_merged"], 2)

            # Re-running with identical archives must be a no-op (idempotent)
            stats2 = ingest_mbox_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats2["files_processed"], 0)
            self.assertEqual(stats2["files_skipped"], 2)
            self.assertEqual(stats2["total_unique_records"], 5)

            records = [
                json.loads(line)
                for line in (out_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(records), 5)

            by_msgid = {r["message_id"]: r for r in records if r["message_id"]}
            self.assertIn("msg-001@example.com", by_msgid)
            sources = [s["file"] for s in by_msgid["msg-001@example.com"]["sources"]]
            self.assertEqual(sorted(sources), ["sample-archive-1.mbox", "sample-archive-2.mbox"])

            # Message without Message-ID must still be ingested via fallback fingerprint
            no_msgid = [r for r in records if r["message_id"] is None]
            self.assertEqual(len(no_msgid), 1)
            self.assertEqual(no_msgid[0]["subject"], "Quick phone update")

    def test_adding_backup_incrementally_updates_existing_store(self):
        examples_dir = REPO_ROOT / "examples" / "raw" / "email"
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            raw_dir.mkdir()
            out_dir = Path(tmp) / "parsed"
            manifest_path = Path(tmp) / "manifest.json"

            (raw_dir / "sample-archive-1.mbox").write_text(
                (examples_dir / "sample-archive-1.mbox").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            stats1 = ingest_mbox_directory(raw_dir, out_dir, manifest_path)
            self.assertEqual(stats1["total_unique_records"], 3)

            (raw_dir / "sample-archive-2.mbox").write_text(
                (examples_dir / "sample-archive-2.mbox").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            stats2 = ingest_mbox_directory(raw_dir, out_dir, manifest_path)
            self.assertEqual(stats2["files_processed"], 1)
            self.assertEqual(stats2["files_skipped"], 1)
            self.assertEqual(stats2["new_unique_added"], 2)
            self.assertEqual(stats2["duplicates_merged"], 2)
            self.assertEqual(stats2["total_unique_records"], 5)


if __name__ == "__main__":
    unittest.main()
