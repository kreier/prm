import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from audit_contacts import audit_contacts  # noqa: E402
from build_curated import build_curated  # noqa: E402
from export_sync import export_dry_run_sync  # noqa: E402
from import_contacts import ingest_contacts_directory  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from rules_loader import load_rule_set  # noqa: E402
from serve_local import _is_loopback_host, apply_contact_curation_update  # noqa: E402


class TestPhase2SyncAndAudit(unittest.TestCase):
    def test_audit_detects_mistakes_duplicates_fuzzy_and_staleness(self):
        contacts = [
            {
                "id": "c-1",
                "display_name": "Alex Rivera",
                "status": "curated",
                "emails": ["bad-email-format"],
                "phones": ["5550111"],
                "last_interaction": "2025-01-10",
                "conflicts": [{"field": "organization", "message": "Mismatch"}],
            },
            {
                "id": "c-2",
                "display_name": "Alex Rivra",
                "status": "curated",
                "emails": ["alex@example.com"],
                "phones": ["+1-555-0142"],
                "last_interaction": "2026-12-20",
                "conflicts": [],
            },
            {
                "id": "c-3",
                "display_name": "Jordan Lee",
                "status": "curated",
                "emails": ["alex@example.com"],
                "phones": ["+1 555 0142"],
                "last_interaction": "2026-12-20",
                "conflicts": [],
            },
            {
                "id": "c-4",
                "display_name": "No Reach",
                "status": "curated",
                "emails": [],
                "phones": [],
                "last_interaction": "",
                "conflicts": [],
            },
        ]
        rules = load_rule_set("curation", REPO_ROOT / "rules")
        report = audit_contacts(contacts, rules, reference_date=datetime(2026, 12, 25, tzinfo=timezone.utc))
        codes = {f["code"] for f in report["findings"]}

        self.assertIn("malformed_email", codes)
        self.assertIn("missing_country_code", codes)
        self.assertIn("duplicate_email", codes)
        self.assertIn("duplicate_phone", codes)
        self.assertIn("fuzzy_duplicate_proposal", codes)
        self.assertIn("stale_contact", codes)
        self.assertIn("conflict_organization", codes)
        self.assertIn("missing_contact_info", codes)

    def test_selective_sync_export_and_decision_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            parsed_dir = base / "parsed"
            state_dir = base / "state"
            curated_dir = base / "curated"

            ingest_mbox_directory(
                REPO_ROOT / "examples" / "raw" / "email",
                parsed_dir / "email",
                state_dir / "email-manifest.json",
            )
            ingest_contacts_directory(
                REPO_ROOT / "examples" / "raw" / "contacts",
                parsed_dir / "contacts",
                state_dir / "contacts-manifest.json",
            )
            rules_dir = base / "rules"
            rules_dir.mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )

            master_path = curated_dir / "contacts" / "master.json"
            dataset_path = curated_dir / "dataset.json"
            decisions_path = state_dir / "curation-decisions.json"
            sources_path = parsed_dir / "contacts" / "sources.jsonl"
            sync_dir = curated_dir / "sync"

            # Initial dry-run: Ben unchanged, Clara blocked by org conflict, Elena/David held back
            report1 = export_dry_run_sync(master_path, sources_path, sync_dir, rules_dir, "iphone")
            self.assertEqual(report1["counts"]["unchanged"], 1)
            self.assertEqual(report1["counts"]["blocked_conflicts"], 1)
            self.assertEqual(report1["counts"]["to_add"], 0)
            self.assertGreaterEqual(report1["counts"]["held_back"], 2)

            vcf_text1 = (sync_dir / "iphone-export.vcf").read_text(encoding="utf-8")
            self.assertIn("Ben Chen", vcf_text1)
            self.assertNotIn("Clara Sato", vcf_text1)
            self.assertNotIn("David Park", vcf_text1)
            self.assertNotIn("Elena Novak", vcf_text1)
            self.assertNotIn("noreply@example.net", vcf_text1)

            # Explicitly opt Elena into iPhone sync via local curation update helper
            master = json.loads(master_path.read_text(encoding="utf-8"))
            elena = next(c for c in master if c["display_name"] == "Elena Novak")
            updated = apply_contact_curation_update(
                contact_id=elena["id"],
                payload={"status": "curated", "sync_targets": ["iphone"]},
                data_file=dataset_path,
                decisions_file=decisions_path,
            )
            self.assertEqual(updated["sync_targets"], ["iphone"])

            # Rebuild curated dataset from parsed data -> decision MUST survive!
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )
            report2 = export_dry_run_sync(master_path, sources_path, sync_dir, rules_dir, "iphone")
            self.assertEqual(report2["counts"]["to_add"], 1)
            self.assertEqual(report2["to_add"][0]["display_name"], "Elena Novak")

            vcf_text2 = (sync_dir / "iphone-export.vcf").read_text(encoding="utf-8")
            self.assertIn("Elena Novak", vcf_text2)
            self.assertIn("UID:uid-ben-001", vcf_text2)

            # Demoting a contact must automatically strip sync_targets
            demoted = apply_contact_curation_update(
                contact_id=elena["id"],
                payload={"status": "candidate", "sync_targets": ["iphone"]},
                data_file=dataset_path,
                decisions_file=decisions_path,
            )
            self.assertEqual(demoted["status"], "candidate")
            self.assertEqual(demoted["sync_targets"], [])

    def test_loopback_host_guard(self):
        self.assertTrue(_is_loopback_host("127.0.0.1:8080"))
        self.assertTrue(_is_loopback_host("localhost:8080"))
        self.assertFalse(_is_loopback_host("evil.example.invalid:8080"))


if __name__ == "__main__":
    unittest.main()
