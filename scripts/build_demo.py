#!/usr/bin/env python3
"""Build the synthetic GitHub Pages demo dataset using the exact PRM Python pipeline.

Runs ingestion, curation, identity mapping, SQLite FTS5 indexing, and workspace stats
inside an isolated temporary directory using only committed files under `examples/`.
Never reads `data/` or `rules/overrides/`.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_curated import build_curated  # noqa: E402
from build_index import build_sqlite_index  # noqa: E402
from import_contacts import ingest_contacts_directory  # noqa: E402
from import_mbox import ingest_mbox_directory  # noqa: E402
from import_messaging import ingest_platform  # noqa: E402
from import_photos import ingest_photos_directory  # noqa: E402
from serve_local import (  # noqa: E402
    _contact_match_tokens,
    _load_full_email_body,
    _tokens_hit,
    compute_workspace_stats,
)

DEFAULT_REFERENCE_DATE = datetime(2026, 2, 15, 0, 0, 0, tzinfo=timezone.utc)


def _copy_default_rules(src_rules: Path, dst_rules: Path, identity_map_path: Path | None) -> None:
    dst_rules.mkdir(parents=True, exist_ok=True)
    for name in ("ingestion", "curation", "contact_sync"):
        shutil.copy2(src_rules / f"{name}.default.json", dst_rules / f"{name}.default.json")
    if identity_map_path and identity_map_path.is_file():
        overrides_dir = dst_rules / "overrides"
        overrides_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(identity_map_path, overrides_dir / "identity_map.local.json")


def _extract_demo_interactions(
    dataset: dict[str, Any],
    parsed_dir: Path,
    raw_email_dir: Path,
) -> list[dict[str, Any]]:
    contacts = dataset.get("contacts") or []
    token_index: list[tuple[str, set[str], set[str], set[str]]] = [
        (c["id"], *_contact_match_tokens(c)) for c in contacts if c.get("id")
    ]

    def match_participants(tokens: list[str]) -> list[str]:
        matched: list[str] = []
        for cid, emails, phones, labels in token_index:
            if _tokens_hit(tokens, emails, phones, labels):
                matched.append(cid)
        return matched

    items: list[dict[str, Any]] = []

    email_path = parsed_dir / "email" / "messages.jsonl"
    if email_path.exists():
        for line in email_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            msg = json.loads(line)
            participants = [str(p) for p in (msg.get("participants") or []) if p]
            from_addr = str(msg.get("from") or "")
            to_addrs = [str(t) for t in (msg.get("to") or []) if t]
            cc_addrs = [str(t) for t in (msg.get("cc") or []) if t]
            all_tokens = [from_addr, *to_addrs, *cc_addrs, *participants]
            full_body = _load_full_email_body(msg, raw_email_dir)
            snippet = str(msg.get("snippet") or "").strip()
            accounts = sorted(
                {str(src.get("account")).strip() for src in (msg.get("sources") or []) if src.get("account")}
            )
            items.append(
                {
                    "id": msg.get("id") or msg.get("message_id") or msg.get("record_id") or "",
                    "channel": "email",
                    "timestamp": msg.get("timestamp") or "",
                    "subject": msg.get("subject") or "(No subject)",
                    "from": from_addr,
                    "to": to_addrs + cc_addrs,
                    "participant_ids": match_participants(all_tokens),
                    "is_group": len({t.lower() for t in all_tokens if "@" in t}) >= 3,
                    "accounts": accounts,
                    "attachment_count": int(msg.get("attachment_count") or 0),
                    "snippet": snippet,
                    "body": full_body or snippet,
                }
            )

    for plat in ("whatsapp", "viber", "zalo"):
        plat_path = parsed_dir / "messaging" / f"{plat}.jsonl"
        if not plat_path.exists():
            continue
        for line in plat_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            msg = json.loads(line)
            from_val = str(msg.get("from") or "")
            to_vals = [str(t) for t in (msg.get("to") or []) if t]
            participants = [str(p) for p in (msg.get("participants") or []) if p]
            all_tokens = [from_val, *to_vals, *participants]
            snippet = str(msg.get("snippet") or "").strip()
            items.append(
                {
                    "id": msg.get("id"),
                    "channel": plat,
                    "timestamp": msg.get("timestamp") or "",
                    "subject": msg.get("subject") or f"{plat.title()} message",
                    "from": from_val,
                    "to": to_vals,
                    "participant_ids": match_participants(all_tokens),
                    "is_group": len(match_participants(all_tokens)) >= 3,
                    "accounts": [plat],
                    "attachment_count": int(msg.get("attachment_count") or 0),
                    "snippet": snippet,
                    "body": snippet,
                }
            )

    photo_path = parsed_dir / "photos" / "events.jsonl"
    if photo_path.exists():
        name_by_id = {c["id"]: c.get("display_name") or c["id"] for c in contacts if c.get("id")}
        for line in photo_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ev = json.loads(line)
            clusters = ev.get("person_clusters") or []
            tokens = [str(cl.get("name") or "") for cl in clusters if cl.get("name")]
            pids = match_participants(tokens)
            loc = ev.get("location") or {}
            loc_label = loc.get("label") or "Unknown location"
            geohash = loc.get("geohash") or ""
            event_group = ev.get("event_group") or "photo-event"
            cluster_summary = ", ".join(
                f"{name_by_id.get(cl.get('contact_id'), cl.get('name') or cl.get('cluster_id'))} ({cl.get('confidence', '')})"
                for cl in clusters
            )
            items.append(
                {
                    "id": ev.get("photo_id"),
                    "channel": "photo",
                    "timestamp": ev.get("captured_at") or "",
                    "subject": f"Photo Event: {event_group} ({ev.get('photo_id')})",
                    "from": event_group,
                    "to": [],
                    "participant_ids": pids,
                    "is_group": len(pids) >= 3,
                    "accounts": [event_group],
                    "attachment_count": 0,
                    "snippet": f"{len(clusters)} recognized face clusters at {loc_label}" + (f" (coarse geohash {geohash})." if geohash else "."),
                    "body": (
                        f"Photo ID: {ev.get('photo_id')}\n"
                        f"Captured: {ev.get('captured_at') or ''}\n"
                        f"Location: {loc_label}" + (f" (coarse, geohash {geohash})" if geohash else "") + "\n"
                        f"Clusters: {cluster_summary}"
                    ),
                }
            )

    items.sort(key=lambda x: str(x.get("timestamp") or ""), reverse=True)
    return items


def build_demo_dataset(
    repo_root: Path = REPO_ROOT,
    examples_raw_dir: Path | None = None,
    identity_map_path: Path | None = None,
    reference_date: datetime = DEFAULT_REFERENCE_DATE,
) -> dict[str, Any]:
    raw_src = examples_raw_dir or (repo_root / "examples" / "raw")
    id_map_src = identity_map_path or (repo_root / "examples" / "identity_map.demo.json")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        data_dir = tmp_root / "data"
        raw_dir = data_dir / "raw"
        parsed_dir = data_dir / "parsed"
        state_dir = data_dir / "state"
        curated_dir = data_dir / "curated"
        rules_dir = tmp_root / "rules"

        shutil.copytree(raw_src, raw_dir)
        _copy_default_rules(repo_root / "rules", rules_dir, id_map_src)

        ingest_mbox_directory(
            raw_dir / "email",
            parsed_dir / "email",
            state_dir / "email-manifest.json",
        )
        ingest_contacts_directory(
            raw_dir / "contacts",
            parsed_dir / "contacts",
            state_dir / "contacts-manifest.json",
        )
        for plat in ("whatsapp", "viber", "zalo"):
            plat_dir = raw_dir / "messaging" / plat
            if plat_dir.exists():
                ingest_platform(
                    platform=plat,
                    input_dir=plat_dir,
                    output_file=parsed_dir / "messaging" / f"{plat}.jsonl",
                    manifest_path=state_dir / f"messaging-{plat}-manifest.json",
                )
        if (raw_dir / "photos").exists():
            ingest_photos_directory(
                raw_dir / "photos",
                parsed_dir / "photos",
                state_dir / "photos-manifest.json",
            )

        build_curated(
            parsed_dir=parsed_dir,
            state_dir=state_dir,
            out_dir=curated_dir,
            rules_dir=rules_dir,
            dataset_mode="synthetic_demo",
            reference_date=reference_date,
        )

        db_path = state_dir / "prm.sqlite"
        build_sqlite_index(parsed_dir, curated_dir, db_path)

        dataset: dict[str, Any] = json.loads((curated_dir / "dataset.json").read_text(encoding="utf-8"))
        dataset["generated_at"] = reference_date.isoformat().replace("+00:00", "Z")
        dataset["notice"] = (
            "100% synthetic dataset generated from examples/raw/ by scripts/build_demo.py "
            "(RFC 2606 domains & +1-555-01xx phones)."
        )
        # Keep demo active_rules honest about the synthetic identity map template
        for rule in dataset.get("active_rules") or []:
            if rule.get("file") == "rules/overrides/identity_map.local.json":
                rule["scope"] = "synthetic demo (examples/identity_map.demo.json)"

        stats = compute_workspace_stats(dataset, tmp_root, mode="local_private")
        stats["mode"] = "synthetic_demo"
        dataset["demo_stats"] = stats
        dataset["demo_interactions"] = _extract_demo_interactions(dataset, parsed_dir, raw_dir / "email")
        return dataset


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate synthetic demo-dataset.json from examples/raw/ using the PRM Python pipeline."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "examples" / "curated" / "demo-dataset.json",
        help="Destination JSON path (default: examples/curated/demo-dataset.json).",
    )
    parser.add_argument(
        "--examples-raw-dir",
        type=Path,
        default=REPO_ROOT / "examples" / "raw",
        help="Directory holding synthetic raw inputs.",
    )
    parser.add_argument(
        "--identity-map",
        type=Path,
        default=REPO_ROOT / "examples" / "identity_map.demo.json",
        help="Synthetic identity map JSON.",
    )
    args = parser.parse_args()

    dataset = build_demo_dataset(
        repo_root=REPO_ROOT,
        examples_raw_dir=args.examples_raw_dir,
        identity_map_path=args.identity_map,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dataset, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = dataset["summary"]
    st = dataset["demo_stats"]["storage"]
    print(
        f"Built {args.out}: {s['contacts_total']} contacts, "
        f"{s['unique_messages']} unique messages, {s['photo_events']} photo events, "
        f"{len(dataset['demo_interactions'])} demo interactions, "
        f"pipeline footprint {st['total_bytes']} bytes (SQLite {st['folders'].get('sqlite_index', 0)} bytes)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
