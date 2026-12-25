import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_curated import (  # noqa: E402
    build_curated,
    consolidate_self_contacts,
    normalize_topic,
)
from build_index import build_sqlite_index, search_contacts  # noqa: E402
from export_data import export_contacts_payload, export_emails_payload  # noqa: E402
from export_sync import render_vcard  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from serve_local import (  # noqa: E402
    ReusableTCPServer,
    _snapshot_py_mtimes,
    apply_contact_curation_update,
    compute_workspace_stats,
    find_interactions_by_email,
    find_shared_interactions,
    merge_contacts_in_identity_map,
    reimport_and_compare,
    reset_derived_database,
    sanitize_upload_filename,
)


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
            rules_dir = base / "rules"
            rules_dir.mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            parsed_dir = base / "data" / "parsed"
            state_dir = base / "data" / "state"
            curated_dir = base / "data" / "curated"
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
                rules_dir=rules_dir,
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
                rules_dir=rules_dir,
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

    def test_identity_map_merges_multiple_emails_and_fts5_searches_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules_dir = base / "rules"
            (rules_dir / "overrides").mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )

            parsed_dir = base / "data" / "parsed"
            state_dir = base / "data" / "state"
            curated_dir = base / "data" / "curated"
            dataset_file = curated_dir / "dataset.json"

            # Synthetic mbox with handle-style address + another address for the same person
            raw_dir = base / "raw"
            raw_dir.mkdir()
            (raw_dir / "INBOX").write_text(
                "From alice-handle@example.com Mon Jan 05 09:00:00 2026\n"
                "From: alice-handle <alice-handle@example.com>\n"
                "To: Ben Chen <ben@example.org>\n"
                "Subject: Hello from old handle\n"
                "Date: Mon, 05 Jan 2026 09:00:00 +0000\n"
                "Message-ID: <m-101@example.com>\n\n"
                "Hi Ben!\n\n"
                "From alice@example.com Tue Jan 06 09:00:00 2026\n"
                "From: Alice Rivera <alice@example.com>\n"
                "To: alice-handle@example.com\n"
                "Subject: Forwarding to myself\n"
                "Date: Tue, 06 Jan 2026 09:00:00 +0000\n"
                "Message-ID: <m-102@example.com>\n\n"
                "Note to self.\n",
                encoding="utf-8",
            )

            ingest_mbox_directory(raw_dir, parsed_dir / "email", state_dir / "email-manifest.json")
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            )

            dataset = json.loads(dataset_file.read_text(encoding="utf-8"))
            alice_main = next(c for c in dataset["contacts"] if "alice@example.com" in c["emails"])
            alice_alt = next(c for c in dataset["contacts"] if "alice-handle@example.com" in c["emails"])

            # Give canonical contact proper name, nickname, photo_tag, and is_self
            apply_contact_curation_update(
                contact_id=alice_main["id"],
                payload={
                    "display_name": "Alice Rivera",
                    "given_name": "Alice",
                    "family_name": "Rivera",
                    "nickname": "Ali",
                    "photo_tag": "Alice Rivera",
                    "is_self": True,
                },
                data_file=dataset_file,
                decisions_file=state_dir / "curation-decisions.json",
            )

            # Merge old handle contact into canonical Alice
            res = merge_contacts_in_identity_map(
                target_id=alice_main["id"],
                source_id=alice_alt["id"],
                data_file=dataset_file,
                rules_dir=rules_dir,
                repo_root=base,
            )
            self.assertEqual(res["merged_person"]["emails"], ["alice-handle@example.com", "alice@example.com"])
            self.assertTrue((rules_dir / "overrides" / "identity_map.local.json").exists())

            rebuilt = json.loads(dataset_file.read_text(encoding="utf-8"))
            # Should now be 2 contacts total (Alice + Ben), not 3
            self.assertEqual(len(rebuilt["contacts"]), 2)
            alice_merged = next(c for c in rebuilt["contacts"] if c["id"] == alice_main["id"])
            self.assertEqual(alice_merged["nickname"], "Ali")
            self.assertTrue(alice_merged["is_self"])
            self.assertIn("Alice-Handle", alice_merged["aliases"])
            # No self-loop edge from Alice emailing her own secondary address
            self.assertFalse(any(e["source"] == e["target"] for e in rebuilt["edges"]))

            # FTS5 contact search finds Alice by nickname, old handle alias, and secondary email
            db_path = state_dir / "prm.sqlite"
            build_sqlite_index(parsed_dir, curated_dir, db_path)
            self.assertEqual(len(search_contacts(db_path, "Ali")), 1)
            self.assertEqual(len(search_contacts(db_path, '"Alice-Handle"')), 1)
            self.assertEqual(len(search_contacts(db_path, '"alice-handle@example.com"')), 1)

            stats = compute_workspace_stats(rebuilt, base, "local_private")
            self.assertEqual(stats["emails"]["unique_messages"], 2)
            self.assertEqual(stats["emails"]["by_year"]["2026"], 2)
            self.assertEqual(stats["contacts"]["with_nickname"], 1)
            self.assertEqual(stats["contacts"]["is_self_count"], 1)
            self.assertTrue(stats["storage"]["available"])
            self.assertGreater(stats["storage"]["total_bytes"], 0)
            self.assertEqual(len(stats["storage"]["email_archives"]), 1)

    def test_auto_promote_on_edit_and_consolidate_multiple_self_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dataset_file = base / "data" / "curated" / "dataset.json"
            decisions_file = base / "data" / "state" / "curation-decisions.json"
            dataset_file.parent.mkdir(parents=True)
            decisions_file.parent.mkdir(parents=True)

            contacts = [
                {
                    "id": "c-self-1",
                    "display_name": "Alice Rivera",
                    "given_name": "Alice",
                    "family_name": "Rivera",
                    "status": "candidate",
                    "emails": ["alice@example.com"],
                    "phones": [],
                    "sync_targets": [],
                    "sources": ["email_mbox"],
                    "last_interaction": "2026-12-20",
                    "interaction_count": 5,
                    "conflicts": [{"field": "nickname", "message": "old", "values": ["A", "Ali"]}],
                },
                {
                    "id": "c-self-2",
                    "display_name": "Ali-Old",
                    "given_name": "A.",
                    "family_name": "Rivera",
                    "status": "discovered",
                    "emails": ["ali-old@example.org"],
                    "phones": [],
                    "sync_targets": [],
                    "sources": ["email_mbox"],
                    "last_interaction": "2026-12-10",
                    "interaction_count": 3,
                    "conflicts": [],
                },
            ]
            dataset_file.write_text(json.dumps({"contacts": contacts, "summary": {}}), encoding="utf-8")

            # Editing candidate contact auto-promotes to curated & clears saved conflict field
            updated = apply_contact_curation_update(
                contact_id="c-self-1",
                payload={"nickname": "Ali", "is_self": True},
                data_file=dataset_file,
                decisions_file=decisions_file,
            )
            self.assertEqual(updated["status"], "curated")
            self.assertEqual(updated["conflicts"], [])

            # Consolidating multiple is_self contacts produces ONE record with both emails & conflict flags
            two_self = [
                updated,
                {**contacts[1], "is_self": True},
            ]
            edges = [{"source": "c-self-1", "target": "c-self-2", "weight": 0.5, "channels": ["email"], "last_seen": "2026-12-20"}]
            merged_contacts, merged_edges = consolidate_self_contacts(
                two_self, edges, datetime(2026, 12, 25, tzinfo=timezone.utc), 30, 120
            )
            self.assertEqual(len(merged_contacts), 1)
            self.assertEqual(merged_edges, [])  # self-loop dropped
            me = merged_contacts[0]
            self.assertEqual(me["emails"], ["ali-old@example.org", "alice@example.com"])
            self.assertEqual(me["interaction_count"], 8)
            self.assertIn("Ali-Old", me["aliases"])
            conflict_fields = {cf["field"] for cf in me["conflicts"]}
            self.assertIn("display_name", conflict_fields)
            self.assertIn("given_name", conflict_fields)

    def test_group_email_topics_source_details_and_reload_helpers(self):
        self.assertEqual(normalize_topic("Re: Fwd: AW: Kyoto Trip Planning"), "Kyoto Trip Planning")
        self.assertTrue(ReusableTCPServer.allow_reuse_address)
        self.assertTrue(len(_snapshot_py_mtimes(REPO_ROOT / "scripts")) > 0)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw_dir = base / "data" / "raw" / "email" / "legacy-group"
            raw_dir.mkdir(parents=True)
            (raw_dir / "INBOX").write_text(
                "From alice@example.com Mon Mar 02 09:00:00 2026\n"
                "From: Alice <alice@example.com>\n"
                "To: ben@example.org, clara@example.net, david@example.com, elena@example.org, felix@example.net\n"
                "Subject: Re: Annual Design Retreat\n"
                "Date: Mon, 02 Mar 2026 09:00:00 +0000\n"
                "Message-ID: <group-1@example.com>\n\n"
                "Sharing the itinerary with everyone.\n",
                encoding="utf-8",
            )
            parsed_dir = base / "data" / "parsed"
            state_dir = base / "data" / "state"
            curated_dir = base / "data" / "curated"

            rules_dir = base / "rules"
            rules_dir.mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            ingest_mbox_directory(base / "data" / "raw" / "email", parsed_dir / "email", state_dir / "email-manifest.json")
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 3, 10, tzinfo=timezone.utc),
            )

            dataset = json.loads((curated_dir / "dataset.json").read_text(encoding="utf-8"))
            # 6 participants (sender + 5 recipients) -> C(6, 2) = 15 edges
            self.assertEqual(len(dataset["edges"]), 15)
            for edge in dataset["edges"]:
                self.assertEqual(edge["via_group_count"], 1)
                self.assertIn("Annual Design Retreat", edge["topics"])
                self.assertIn("email:legacy-group", edge["source_origins"])

            # Every contact carries detailed category -> origin provenance
            for c in dataset["contacts"]:
                self.assertTrue(
                    any(d["category"] == "email" and d["origin"] == "legacy-group" for d in c["source_details"])
                )

            stats = compute_workspace_stats(dataset, base, "local_private")
            self.assertIn("email", stats["source_breakdown"])
            self.assertEqual(stats["source_breakdown"]["email"][0]["origin"], "legacy-group")
            self.assertEqual(stats["source_breakdown"]["email"][0]["contacts"], 6)

    def test_per_email_counts_and_shared_interactions_drilldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules_dir = base / "rules"
            (rules_dir / "overrides").mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            raw_dir = base / "data" / "raw" / "email" / "acct-main"
            raw_dir.mkdir(parents=True)
            (raw_dir / "INBOX").write_text(
                "From alice@example.com Mon Apr 01 09:00:00 2026\n"
                "From: Alice <alice@example.com>\n"
                "To: Ben <ben@example.org>\n"
                "Subject: One-on-one sync\n"
                "Date: Mon, 01 Apr 2026 09:00:00 +0000\n"
                "Message-ID: <s-1@example.com>\n\n"
                "Quick check-in.\n\n"
                "From alice-alt@example.net Tue Apr 02 10:00:00 2026\n"
                "From: Alice Alt <alice-alt@example.net>\n"
                "To: Ben <ben@example.org>, Clara <clara@example.com>\n"
                "Subject: Project kickoff\n"
                "Date: Tue, 02 Apr 2026 10:00:00 +0000\n"
                "Message-ID: <s-2@example.net>\n\n"
                "Kicking off together.\n\n"
                "From alice@example.com Wed Apr 03 11:00:00 2026\n"
                "From: Alice <alice@example.com>\n"
                "To: Clara <clara@example.com>\n"
                "Subject: Solo note to Clara\n"
                "Date: Wed, 03 Apr 2026 11:00:00 +0000\n"
                "Message-ID: <s-3@example.com>\n\n"
                "Separate note.\n",
                encoding="utf-8",
            )
            parsed_dir = base / "data" / "parsed"
            state_dir = base / "data" / "state"
            curated_dir = base / "data" / "curated"
            dataset_file = curated_dir / "dataset.json"

            ingest_mbox_directory(base / "data" / "raw" / "email", parsed_dir / "email", state_dir / "email-manifest.json")
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 4, 10, tzinfo=timezone.utc),
            )
            ds = json.loads(dataset_file.read_text(encoding="utf-8"))
            alice1 = next(c for c in ds["contacts"] if "alice@example.com" in c["emails"])
            alice2 = next(c for c in ds["contacts"] if "alice-alt@example.net" in c["emails"])

            merge_contacts_in_identity_map(
                target_id=alice1["id"],
                source_id=alice2["id"],
                data_file=dataset_file,
                rules_dir=rules_dir,
                repo_root=base,
            )
            ds_after = json.loads(dataset_file.read_text(encoding="utf-8"))
            alice = next(c for c in ds_after["contacts"] if c["id"] == alice1["id"])
            ben = next(c for c in ds_after["contacts"] if "ben@example.org" in c["emails"])

            self.assertEqual(alice["email_counts"]["alice@example.com"], 2)
            self.assertEqual(alice["email_counts"]["alice-alt@example.net"], 1)

            # Edge metadata tracks exact participating email addresses for per-email filtering
            edge_ab = next(
                e
                for e in ds_after["edges"]
                if {e["source"], e["target"]} == {alice["id"], ben["id"]}
            )
            self.assertIn("alice@example.com", edge_ab["via_emails"])
            self.assertIn("alice-alt@example.net", edge_ab["via_emails"])

            # Account export counts & identity map count included in stats
            stats = compute_workspace_stats(ds_after, base, "local_private")
            self.assertEqual(stats["account_export_counts"]["acct-main"]["emails"], 3)
            self.assertEqual(stats["account_export_counts"]["acct-main"]["contacts"], 3)
            self.assertEqual(stats["identity_map_people_count"], 1)
            self.assertTrue(ReusableTCPServer.daemon_threads)

            shared = find_shared_interactions(alice, ben, parsed_dir)
            self.assertEqual(shared["count"], 2)
            # Sorted newest first
            self.assertEqual(shared["interactions"][0]["subject"], "Project kickoff")
            self.assertTrue(shared["interactions"][0]["is_group"])
            self.assertEqual(shared["interactions"][0]["accounts"], ["acct-main"])
            self.assertEqual(shared["interactions"][1]["subject"], "One-on-one sync")
            self.assertFalse(shared["interactions"][1]["is_group"])

            by_addr = find_interactions_by_email("alice@example.com", parsed_dir)
            self.assertEqual(by_addr["count"], 2)
            self.assertEqual(by_addr["interactions"][0]["subject"], "Solo note to Clara")

    def test_unicode_filenames_full_email_body_reimport_and_reset(self):
        # German umlauts and Vietnamese diacritics preserved safely
        self.assertEqual(sanitize_upload_filename("Entwürfe"), "Entwürfe")
        self.assertEqual(sanitize_upload_filename("Thư-đã-gửi"), "Thư-đã-gửi")
        self.assertEqual(sanitize_upload_filename("../../bad<>:name"), "bad___name")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rules_dir = base / "rules"
            (rules_dir / "overrides").mkdir(parents=True)
            for name in ("ingestion", "curation", "contact_sync"):
                (rules_dir / f"{name}.default.json").write_text(
                    (REPO_ROOT / "rules" / f"{name}.default.json").read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            id_map_path = rules_dir / "overrides" / "identity_map.local.json"
            id_map_path.write_text(json.dumps({"version": 1, "people": []}), encoding="utf-8")

            raw_dir = base / "data" / "raw" / "email" / "acct-alpha"
            raw_dir.mkdir(parents=True)
            mbox_file = raw_dir / "Entwürfe"
            mbox_file.write_text(
                "From alice@example.com Mon May 01 09:00:00 2026\n"
                "From: Alice <alice@example.com>\n"
                "To: Ben <ben@example.org>\n"
                "Subject: Multi-line test\n"
                "Date: Mon, 01 May 2026 09:00:00 +0000\n"
                "Message-ID: <ml-1@example.com>\n\n"
                "Line one\r\nLine two\r\n\r\nParagraph two.\n",
                encoding="utf-8",
            )
            parsed_dir = base / "data" / "parsed"
            state_dir = base / "data" / "state"
            curated_dir = base / "data" / "curated"
            dataset_file = curated_dir / "dataset.json"

            ingest_mbox_directory(base / "data" / "raw" / "email", parsed_dir / "email", state_dir / "email-manifest.json")
            build_curated(
                parsed_dir=parsed_dir,
                state_dir=state_dir,
                out_dir=curated_dir,
                rules_dir=rules_dir,
                dataset_mode="local_private",
                reference_date=datetime(2026, 5, 10, tzinfo=timezone.utc),
            )

            full_res = find_interactions_by_email(
                "alice@example.com",
                parsed_dir,
                full=True,
                raw_email_dir=base / "data" / "raw" / "email",
            )
            self.assertIn("Line one\nLine two\n\nParagraph two.", full_res["interactions"][0]["body"])

            # Reimport & compare converges idempotently
            cmp_res = reimport_and_compare(base, rules_dir, dataset_file)
            self.assertEqual(cmp_res["compare"]["messages_before"], 1)
            self.assertEqual(cmp_res["compare"]["messages_after"], 1)
            self.assertEqual(cmp_res["compare"]["messages_added"], 0)
            self.assertEqual(cmp_res["compare"]["messages_removed"], 0)

            # Safe database reset deletes derived files but preserves raw mbox & identity map
            reset_res = reset_derived_database(base, clear_decisions=False)
            self.assertGreater(reset_res["removed_count"], 0)
            self.assertTrue(mbox_file.exists())
            self.assertTrue(id_map_path.exists())
            self.assertFalse(dataset_file.exists())


if __name__ == "__main__":
    unittest.main()
