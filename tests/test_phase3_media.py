import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_curated import build_curated  # noqa: E402
from build_index import build_sqlite_index, search_interactions  # noqa: E402
from import_contacts import ingest_contacts_directory  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from import_messaging import ingest_platform  # noqa: E402
from import_photos import ingest_photos_directory  # noqa: E402


class TestPhase3Media(unittest.TestCase):
    def test_whatsapp_zip_ignores_binary_media_and_deduplicates(self):
        wa_txt = (REPO_ROOT / "examples" / "raw" / "messaging" / "whatsapp" / "sample-chat.txt").read_text(
            encoding="utf-8"
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw_dir = base / "raw"
            raw_dir.mkdir()
            zip_path = raw_dir / "chat-export.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("_chat.txt", wa_txt)
                zf.writestr("IMG-0001.jpg", b"fake-binary-bytes")

            out_file = base / "parsed" / "whatsapp.jsonl"
            manifest = base / "state" / "wa-manifest.json"
            stats = ingest_platform("whatsapp", raw_dir, out_file, manifest)
            self.assertEqual(stats["files_processed"], 1)
            # System encryption banner excluded -> 6 human messages
            self.assertEqual(stats["total_unique_records"], 6)

            # Re-run is idempotent
            stats2 = ingest_platform("whatsapp", raw_dir, out_file, manifest)
            self.assertEqual(stats2["files_skipped"], 1)
            self.assertEqual(stats2["total_unique_records"], 6)

            rows = [json.loads(line) for line in out_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            media_rows = [r for r in rows if r["attachment_count"] > 0]
            self.assertEqual(len(media_rows), 1)
            self.assertEqual(media_rows[0]["from"], "Clara Sato")

    def test_full_multichannel_pipeline_email_contacts_messaging_photos(self):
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
            for plat in ("whatsapp", "viber", "zalo"):
                s = ingest_platform(
                    platform=plat,
                    input_dir=REPO_ROOT / "examples" / "raw" / "messaging" / plat,
                    output_file=parsed_dir / "messaging" / f"{plat}.jsonl",
                    manifest_path=state_dir / f"messaging-{plat}-manifest.json",
                )
                self.assertEqual(s["files_processed"], 1)
                self.assertGreater(s["total_unique_records"], 0)

            p_stats = ingest_photos_directory(
                REPO_ROOT / "examples" / "raw" / "photos",
                parsed_dir / "photos",
                state_dir / "photos-manifest.json",
            )
            self.assertEqual(p_stats["total_unique_records"], 5)

            # Verify GPS coordinates were coarsened to 2 decimals (~1 km)
            photo_rows = [
                json.loads(line)
                for line in (parsed_dir / "photos" / "events.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            kyoto = next(p for p in photo_rows if p["photo_id"] == "ph-kyoto-001")
            self.assertEqual(kyoto["location"]["lat_coarse"], 35.01)
            self.assertEqual(kyoto["location"]["lon_coarse"], 135.77)
            self.assertNotIn("lat", kyoto["location"])

            lisbon = next(p for p in photo_rows if p["photo_id"] == "ph-lisbon-002")
            self.assertEqual(lisbon["location"]["label"], "Lisbon, PT")
            self.assertEqual(lisbon["location"]["lat_coarse"], 38.72)

            # Re-run photos -> idempotent
            p_stats2 = ingest_photos_directory(
                REPO_ROOT / "examples" / "raw" / "photos",
                parsed_dir / "photos",
                state_dir / "photos-manifest.json",
            )
            self.assertEqual(p_stats2["files_skipped"], 1)

            # Build curated multi-channel dataset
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
                reference_date=datetime(2026, 2, 15, tzinfo=timezone.utc),
            )
            # 15 emails + 6 whatsapp + 4 viber + 5 zalo = 30 unique interactions
            self.assertEqual(summary["unique_messages"], 30)
            self.assertEqual(summary["photo_events"], 5)
            self.assertEqual(summary["backups_ingested"], 10)

            dataset = json.loads((curated_dir / "dataset.json").read_text(encoding="utf-8"))
            by_name = {c["display_name"]: c for c in dataset["contacts"]}

            # Clara appears across all channels including photos
            clara = by_name["Clara Sato"]
            for src in ("email_mbox", "google_csv", "iphone_vcard", "whatsapp", "zalo", "photos"):
                self.assertIn(src, clara["sources"])

            # Ben + David share email and viber edges
            ben_id = by_name["Ben Chen"]["id"]
            david_id = by_name["David Park"]["id"]
            edge_pair = tuple(sorted((ben_id, david_id)))
            edge = next(e for e in dataset["edges"] if (e["source"], e["target"]) == edge_pair)
            self.assertIn("viber", edge["channels"])

            # Clara + David share email, zalo, and photo co-appearance edges
            clara_id = clara["id"]
            cd_pair = tuple(sorted((clara_id, david_id)))
            cd_edge = next(e for e in dataset["edges"] if (e["source"], e["target"]) == cd_pair)
            for ch in ("email", "zalo", "photo"):
                self.assertIn(ch, cd_edge["channels"])

            # SQLite FTS5 indexes messaging + email + photo_events
            db_path = state_dir / "prm.sqlite"
            idx = build_sqlite_index(parsed_dir, curated_dir, db_path)
            self.assertEqual(idx["interactions_indexed"], 30)
            self.assertEqual(idx["photo_events_indexed"], 5)

            hits = search_interactions(db_path, "diagram")
            self.assertEqual(len(hits), 1)
            self.assertIn("summary diagram", hits[0]["snippet"].lower())

            zalo_hits = search_interactions(db_path, "station")
            self.assertEqual(len(zalo_hits), 1)


if __name__ == "__main__":
    unittest.main()
