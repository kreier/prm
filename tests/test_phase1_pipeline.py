import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_curated import build_curated  # noqa: E402
from build_index import build_sqlite_index, search_interactions  # noqa: E402
from import_contacts import ingest_contacts_directory  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from rules_loader import deep_merge, load_all_rules  # noqa: E402


class TestPhase1Pipeline(unittest.TestCase):
    def test_rules_deep_merge_and_override(self):
        merged = deep_merge(
            {"a": {"x": 1, "y": 2}, "b": [1]},
            {"a": {"y": 9, "z": 3}},
        )
        self.assertEqual(merged, {"a": {"x": 1, "y": 9, "z": 3}, "b": [1]})

        with tempfile.TemporaryDirectory() as tmp:
            rules_dir = Path(tmp) / "rules"
            (rules_dir / "overrides").mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            (rules_dir / "overrides" / "curation.local.json").write_text(
                json.dumps({"noise_filters": {"min_interactions_for_candidate": 5}}),
                encoding="utf-8",
            )
            loaded = load_all_rules(rules_dir)
            self.assertEqual(loaded["curation"]["noise_filters"]["min_interactions_for_candidate"], 5)
            # Unrelated defaults must remain intact
            self.assertTrue(loaded["curation"]["entity_resolution"]["auto_merge_on_exact_email"])

    def test_end_to_end_ingest_curate_and_sqlite_fts5_search(self):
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

            summary = build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="synthetic_demo",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )
            self.assertEqual(summary["unique_messages"], 15)
            self.assertEqual(summary["curated_count"], 5)
            self.assertEqual(summary["iphone_synced_count"], 2)
            self.assertEqual(summary["ignored_noise_count"], 1)
            self.assertEqual(summary["conflict_count"], 2)

            master = json.loads((curated_dir / "contacts" / "master.json").read_text(encoding="utf-8"))
            by_name = {c["display_name"]: c for c in master}

            # Clara merged from iPhone + Google with organization conflict flagged and iPhone precedence applied
            clara = by_name["Clara Sato"]
            self.assertEqual(sorted(clara["sources"]), ["email_mbox", "google_csv", "iphone_vcard"])
            self.assertEqual(clara["organization"], "Kyoto Collective")
            self.assertEqual(clara["sync_targets"], ["iphone"])
            self.assertTrue(any(cf["field"] == "organization" for cf in clara["conflicts"]))

            # David came from Google + email only -> must NOT be auto-pushed to iPhone
            david = by_name["David Park"]
            self.assertEqual(david["sync_targets"], [])
            self.assertTrue(any(cf["field"] == "phones" for cf in david["conflicts"]))

            # Automated digest sender filtered out (noreply@example.net & automated newsletters)
            ignored = [c for c in master if c["status"] == "ignored"]
            self.assertGreaterEqual(len(ignored), 1)
            self.assertTrue(any(c["emails"] == ["noreply@example.net"] for c in ignored))

            # Rebuildable SQLite FTS5 index
            db_path = state_dir / "prm.sqlite"
            idx_stats = build_sqlite_index(parsed_dir, curated_dir, db_path)
            self.assertEqual(idx_stats["interactions_indexed"], 15)
            self.assertEqual(idx_stats["contacts_indexed"], summary["contacts_total"])
            self.assertGreater(idx_stats["edges_indexed"], 0)

            hits = search_interactions(db_path, "Kyoto")
            self.assertGreaterEqual(len(hits), 2)
            self.assertTrue(any("Kyoto" in h["subject"] for h in hits))


if __name__ == "__main__":
    unittest.main()
