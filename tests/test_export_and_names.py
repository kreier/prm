import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_curated import build_curated  # noqa: E402
from export_data import export_contacts_payload, export_emails_payload  # noqa: E402
from export_sync import render_vcard  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from serve_local import apply_contact_curation_update  # noqa: E402


class TestExportAndNames(unittest.TestCase):
    def test_export_emails_and_contacts_scoped_by_account(self):
        sample1 = (REPO_ROOT / "examples" / "raw" / "email" / "sample-archive-1.mbox").read_text(
            encoding="utf-8"
        )
        sample2 = (REPO_ROOT / "examples" / "raw" / "email" / "sample-archive-2.mbox").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            acct_a = base / "raw" / "alpha"
            acct_b = base / "raw" / "beta"
            acct_a.mkdir(parents=True)
            acct_b.mkdir(parents=True)
            (acct_a / "INBOX").write_text(sample1, encoding="utf-8")
            (acct_b / "Sent").write_text(sample2, encoding="utf-8")

            parsed_dir = base / "parsed"
            state_dir = base / "state"
            curated_dir = base / "curated"

            ingest_mbox_directory(base / "raw", parsed_dir / "email", state_dir / "email-manifest.json")
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=REPO_ROOT / "rules",
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )

            messages_path = parsed_dir / "email" / "messages.jsonl"
            all_emails = export_emails_payload(messages_path)
            alpha_emails = export_emails_payload(messages_path, account="alpha")
            beta_emails = export_emails_payload(messages_path, account="beta")

            self.assertEqual(all_emails["count"], 5)
            self.assertEqual(alpha_emails["count"], 3)
            self.assertEqual(beta_emails["count"], 4)  # 2 shared + 2 unique

            master = json.loads((curated_dir / "contacts" / "master.json").read_text(encoding="utf-8"))
            all_contacts = export_contacts_payload(master, messages_path)
            alpha_contacts = export_contacts_payload(master, messages_path, account="alpha")

            self.assertEqual(all_contacts["scope"], "all")
            self.assertEqual(alpha_contacts["scope"], "account")
            alpha_emails_flat = {
                em for c in alpha_contacts["contacts"] for em in c.get("emails", [])
            }
            self.assertIn("alice@example.com", alpha_emails_flat)
            self.assertNotIn("david@example.com", alpha_emails_flat)

    def test_structured_name_aliases_and_is_self_persist_across_rebuild(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            parsed_dir = base / "parsed"
            state_dir = base / "state"
            curated_dir = base / "curated"
            dataset_file = curated_dir / "dataset.json"
            decisions_file = state_dir / "curation-decisions.json"

            ingest_mbox_directory(
                REPO_ROOT / "examples" / "raw" / "email",
                parsed_dir / "email",
                state_dir / "email-manifest.json",
            )
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=REPO_ROOT / "rules",
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )

            dataset = json.loads(dataset_file.read_text(encoding="utf-8"))
            alice = next(c for c in dataset["contacts"] if "alice@example.com" in c["emails"])

            updated = apply_contact_curation_update(
                contact_id=alice["id"],
                payload={
                    "display_name": "Alice Rivera",
                    "given_name": "Alice",
                    "middle_name": "Marie",
                    "family_name": "Rivera",
                    "nickname": "Ali",
                    "name_order": "given_family",
                    "aliases": ["Rivera", "A. Rivera"],
                    "photo_tag": "Alice Rivera",
                    "is_self": True,
                },
                data_file=dataset_file,
                decisions_file=decisions_file,
            )
            self.assertTrue(updated["is_self"])
            self.assertEqual(updated["family_name"], "Rivera")

            # Rebuild from scratch -> structured name fields and is_self MUST persist
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=REPO_ROOT / "rules",
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )
            rebuilt_master = json.loads((curated_dir / "contacts" / "master.json").read_text(encoding="utf-8"))
            rebuilt_alice = next(c for c in rebuilt_master if c["id"] == alice["id"])
            self.assertEqual(rebuilt_alice["display_name"], "Alice Rivera")
            self.assertEqual(rebuilt_alice["given_name"], "Alice")
            self.assertEqual(rebuilt_alice["middle_name"], "Marie")
            self.assertEqual(rebuilt_alice["family_name"], "Rivera")
            self.assertEqual(rebuilt_alice["aliases"], ["Rivera", "A. Rivera"])
            self.assertEqual(rebuilt_alice["photo_tag"], "Alice Rivera")
            self.assertTrue(rebuilt_alice["is_self"])

            vcard = render_vcard(rebuilt_alice, uid="test-uid")
            self.assertIn("N:Rivera;Alice;Marie;;", vcard)
            self.assertIn("NICKNAME:Ali", vcard)


if __name__ == "__main__":
    unittest.main()
