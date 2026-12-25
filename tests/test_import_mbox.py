import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from import_mbox import ingest_mbox_directory, is_mbox_file  # noqa: E402
from serve_local import (  # noqa: E402
    empty_local_dataset,
    run_mbox_import_and_rebuild,
    sanitize_upload_filename,
    store_raw_mbox_file,
)


class TestImportMbox(unittest.TestCase):
    def test_overlapping_backups_deduplicate_and_preserve_provenance(self):
        examples_dir = REPO_ROOT / "examples" / "raw" / "email"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "parsed"
            manifest_path = Path(tmp) / "manifest.json"

            stats1 = ingest_mbox_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats1["files_processed"], 4)
            self.assertEqual(stats1["total_unique_records"], 15)
            self.assertEqual(stats1["duplicates_merged"], 3)

            # Re-running with identical archives must be a no-op (idempotent)
            stats2 = ingest_mbox_directory(examples_dir, out_dir, manifest_path)
            self.assertEqual(stats2["files_processed"], 0)
            self.assertEqual(stats2["files_skipped"], 4)
            self.assertEqual(stats2["total_unique_records"], 15)

            records = [
                json.loads(line)
                for line in (out_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(records), 15)

            by_msgid = {r["message_id"]: r for r in records if r["message_id"]}
            self.assertIn("msg-001@example.com", by_msgid)
            sources = [s["file"] for s in by_msgid["msg-001@example.com"]["sources"]]
            self.assertEqual(
                sorted(sources),
                ["personal-archive/INBOX", "sample-archive-1.mbox", "sample-archive-2.mbox"],
            )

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

    def test_extensionless_mbox_and_account_provenance(self):
        sample_mbox = (REPO_ROOT / "examples" / "raw" / "email" / "sample-archive-1.mbox").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            acct_dir = raw_dir / "legacy-account"
            acct_dir.mkdir(parents=True)
            # Extensionless Thunderbird-style mail folder
            (acct_dir / "INBOX").write_text(sample_mbox, encoding="utf-8")
            # Non-mbox sidecars that MUST be ignored
            (acct_dir / "INBOX.msf").write_text("// index file\n", encoding="utf-8")
            (acct_dir / ".gitkeep").write_text("", encoding="utf-8")
            (acct_dir / "notes").write_text("just a plain note without mbox header\n", encoding="utf-8")

            self.assertTrue(is_mbox_file(acct_dir / "INBOX"))
            self.assertFalse(is_mbox_file(acct_dir / "INBOX.msf"))
            self.assertFalse(is_mbox_file(acct_dir / ".gitkeep"))
            self.assertFalse(is_mbox_file(acct_dir / "notes"))

            out_dir = Path(tmp) / "parsed"
            manifest_path = Path(tmp) / "manifest.json"
            stats = ingest_mbox_directory(raw_dir, out_dir, manifest_path)
            self.assertEqual(stats["files_processed"], 1)
            self.assertEqual(stats["total_unique_records"], 3)

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertIn("legacy-account/INBOX", manifest["files"])
            self.assertEqual(manifest["files"]["legacy-account/INBOX"]["account"], "legacy-account")

            records = [
                json.loads(line)
                for line in (out_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(records[0]["sources"][0]["account"], "legacy-account")

    def test_upload_storage_sanitization_non_overwrite_and_rebuild(self):
        sample1 = (REPO_ROOT / "examples" / "raw" / "email" / "sample-archive-1.mbox").read_text(
            encoding="utf-8"
        )
        sample2 = (REPO_ROOT / "examples" / "raw" / "email" / "sample-archive-2.mbox").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo_root = Path(tmp)
            raw_email_dir = repo_root / "data" / "raw" / "email"
            state_dir = repo_root / "data" / "state"
            data_file = repo_root / "data" / "curated" / "dataset.json"
            state_dir.mkdir(parents=True)

            self.assertEqual(sanitize_upload_filename("../../INBOX"), "INBOX")

            # Reject non-mbox content even with .mbox name
            bad_tmp = state_dir / "bad.mbox"
            bad_tmp.write_text("not an mbox archive\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                store_raw_mbox_file(bad_tmp, "bad.mbox", raw_email_dir, account="old@example.com")

            # Upload extensionless file with account label
            up1 = state_dir / "up1"
            up1.write_text(sample1, encoding="utf-8")
            saved1, existed1 = store_raw_mbox_file(up1, "INBOX", raw_email_dir, account="old@example.com")
            self.assertFalse(existed1)
            self.assertEqual(saved1.name, "INBOX")

            # Same filename + same content -> reused, not duplicated
            up1_dup = state_dir / "up1_dup"
            up1_dup.write_text(sample1, encoding="utf-8")
            saved1_dup, existed1_dup = store_raw_mbox_file(up1_dup, "INBOX", raw_email_dir, account="old@example.com")
            self.assertTrue(existed1_dup)
            self.assertEqual(saved1_dup, saved1)
            up1_dup.unlink()

            # Same filename + different content -> saved with hash suffix (never overwrites!)
            up2 = state_dir / "up2"
            up2.write_text(sample2, encoding="utf-8")
            saved2, existed2 = store_raw_mbox_file(up2, "INBOX", raw_email_dir, account="old@example.com")
            self.assertFalse(existed2)
            self.assertNotEqual(saved2, saved1)
            self.assertTrue(saved1.exists())

            rules_dir = repo_root / "rules"
            rules_dir.mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            res = run_mbox_import_and_rebuild(
                repo_root=repo_root,
                rules_dir=rules_dir,
                data_file=data_file,
                account="old@example.com",
            )
            self.assertEqual(res["import"]["total_unique_records"], 5)
            self.assertEqual(res["import"]["duplicates_merged"], 2)
            self.assertTrue(data_file.exists())

            dataset = json.loads(data_file.read_text(encoding="utf-8"))
            self.assertEqual(dataset["summary"]["unique_messages"], 5)
            self.assertTrue(all(r.get("account") == "old@example.com" for r in dataset["ingestion_runs"]))

            empty = empty_local_dataset(rules_dir)
            self.assertEqual(empty["dataset_mode"], "local_private")
            self.assertEqual(empty["summary"]["unique_messages"], 0)


if __name__ == "__main__":
    unittest.main()
