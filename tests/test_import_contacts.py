import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from import_contacts import ingest_contacts_directory, normalize_phone_key  # noqa: E402


class TestImportContacts(unittest.TestCase):
    def test_imports_vcard_and_csv_idempotently(self):
        examples_dir = REPO_ROOT / "examples" / "raw" / "contacts"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "parsed"
            manifest_path = Path(tmp) / "contacts-manifest.json"

            stats1 = ingest_contacts_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats1["files_processed"], 2)
            self.assertEqual(stats1["total_unique_records"], 5)

            # Re-run must be a clean no-op
            stats2 = ingest_contacts_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats2["files_processed"], 0)
            self.assertEqual(stats2["files_skipped"], 2)
            self.assertEqual(stats2["total_unique_records"], 5)

            rows = [
                json.loads(line)
                for line in (out_dir / "sources.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(rows), 5)

            clara_rows = [r for r in rows if r["display_name"] == "Clara Sato"]
            self.assertEqual(len(clara_rows), 2)
            systems = sorted(r["source_system"] for r in clara_rows)
            self.assertEqual(systems, ["google_csv", "iphone_vcard"])

            # Verify RFC 6350 folded NOTE line was unfolded cleanly
            clara_vcf = [r for r in clara_rows if r["source_system"] == "iphone_vcard"][0]
            self.assertIn("Lisbon", clara_vcf["notes"])

    def test_phone_normalization_handles_spacing_and_dashes(self):
        self.assertEqual(
            normalize_phone_key("+1-555-0114"),
            normalize_phone_key("+1 555 0114"),
        )


if __name__ == "__main__":
    unittest.main()
