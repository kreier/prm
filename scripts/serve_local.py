#!/usr/bin/env python3
"""Serve the PRM web interface strictly on localhost (127.0.0.1).

In `synthetic_demo` mode (default), all endpoints are read-only.
In `local_private` mode (`--local` or `--data-file data/curated/dataset.json`),
safe local curation, mbox import (including extensionless files), and dry-run
sync endpoints are enabled strictly on 127.0.0.1.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import mailbox
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_contacts import audit_contacts  # noqa: E402
from build_curated import build_curated  # noqa: E402
from build_index import build_sqlite_index  # noqa: E402
from export_data import export_contacts_payload, export_emails_payload  # noqa: E402
from export_sync import export_dry_run_sync  # noqa: E402
from import_mbox import extract_body_and_attachments, ingest_mbox_directory, is_mbox_file  # noqa: E402
from rules_loader import active_rule_summaries, load_identity_map, load_rule_set  # noqa: E402

APP_VERSION = "0.7.0"
VALID_STATUSES = {"discovered", "candidate", "curated", "ignored"}
VALID_SYNC_TARGETS = {"iphone", "google", "carddav"}
VALID_NAME_ORDERS = {"given_family", "family_given"}
NAME_STRING_FIELDS = ("display_name", "given_name", "middle_name", "family_name", "nickname", "photo_tag")
CURATION_ROUTE_RE = re.compile(r"^/api/contacts/([A-Za-z0-9_-]+)/curation$")
MERGE_ROUTE_RE = re.compile(r"^/api/contacts/([A-Za-z0-9_-]+)/merge$")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
MAX_UPLOAD_BYTES = 512 * 1024 * 1024  # 512 MiB per uploaded mbox file
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
ILLEGAL_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_upload_filename(raw_name: str) -> str:
    """Return a safe single-segment filename preserving Unicode letters (e.g. umlauts) and extensionless names."""
    decoded = unquote(raw_name or "").replace("\\", "/").split("/")[-1]
    base = unicodedata.normalize("NFC", decoded).strip()
    base = ILLEGAL_FILENAME_CHARS_RE.sub("_", base)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base or base in {".", ".."}:
        raise ValueError("Invalid or empty filename.")
    return base[:128]


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def _is_loopback_host(host_header: str) -> bool:
    if not host_header:
        return False
    host = host_header.split(":", 1)[0].strip().lower()
    return host in ALLOWED_HOSTS


def _load_full_email_body(msg: dict[str, Any], raw_email_dir: Path) -> str:
    """Return full plain-text body with preserved line breaks from record or raw mbox."""
    if msg.get("body"):
        return str(msg["body"]).replace("\r\n", "\n").replace("\r", "\n").strip()

    for src in msg.get("sources") or []:
        rel = str(src.get("file") or "").strip()
        idx = src.get("index")
        if not rel or idx is None:
            continue
        candidate = (raw_email_dir / rel).resolve()
        try:
            candidate.relative_to(raw_email_dir.resolve())
        except ValueError:
            continue
        if not candidate.is_file():
            continue
        try:
            box = mailbox.mbox(str(candidate))
            try:
                raw_msg = box.get(int(idx))
                if raw_msg is None:
                    continue
                body, _ = extract_body_and_attachments(raw_msg)
                return body.replace("\r\n", "\n").replace("\r", "\n").strip()
            finally:
                box.close()
        except Exception:
            continue

    return str(msg.get("snippet") or "")


def reset_derived_database(
    repo_root: Path,
    clear_decisions: bool = False,
) -> dict[str, Any]:
    """Delete derived parsed/curated/index files while keeping raw backups and identity_map safe."""
    removed: list[str] = []
    data_root = repo_root / "data"

    for subdir in ("parsed", "curated"):
        base = data_root / subdir
        if not base.exists():
            continue
        for item in sorted(base.rglob("*"), reverse=True):
            if item.is_file() and item.name not in {".gitkeep", "README.md"}:
                item.unlink()
                removed.append(item.relative_to(repo_root).as_posix())

    state_dir = data_root / "state"
    if state_dir.exists():
        for item in sorted(state_dir.iterdir()):
            if not item.is_file() or item.name in {".gitkeep", "README.md"}:
                continue
            if item.name == "curation-decisions.json" and not clear_decisions:
                continue
            item.unlink()
            removed.append(item.relative_to(repo_root).as_posix())

    return {
        "removed_count": len(removed),
        "raw_preserved": True,
        "identity_map_preserved": True,
        "decisions_cleared": clear_decisions,
    }


def _snapshot_metrics(repo_root: Path, data_file: Path) -> dict[str, Any]:
    messages_path = repo_root / "data" / "parsed" / "email" / "messages.jsonl"
    manifest_path = repo_root / "data" / "state" / "email-manifest.json"
    msg_ids: set[str] = set()
    by_account: dict[str, int] = {}
    if messages_path.exists():
        for line in messages_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            msg_ids.add(obj["canonical_id"])
            for s in obj.get("sources") or []:
                acct = str(s.get("account") or "").strip() or "(unlabeled)"
                by_account[acct] = by_account.get(acct, 0) + 1
    contacts_count = 0
    if data_file.exists():
        ds = json.loads(data_file.read_text(encoding="utf-8"))
        contacts_count = len(ds.get("contacts") or [])
    dupes = 0
    if manifest_path.exists():
        man = json.loads(manifest_path.read_text(encoding="utf-8"))
        dupes = sum(int(m.get("duplicates_merged") or 0) for m in (man.get("files") or {}).values())
    return {
        "msg_ids": msg_ids,
        "unique_messages": len(msg_ids),
        "contacts_total": contacts_count,
        "duplicates_merged": dupes,
        "by_account": by_account,
    }


def reimport_and_compare(
    repo_root: Path,
    rules_dir: Path,
    data_file: Path,
) -> dict[str, Any]:
    """Freshly re-ingest data/raw/email/, rebuild curated + SQLite, and return before/after diff."""
    before = _snapshot_metrics(repo_root, data_file)
    parsed_dir = repo_root / "data" / "parsed"
    state_dir = repo_root / "data" / "state"
    raw_email_dir = repo_root / "data" / "raw" / "email"
    curated_dir = data_file.parent

    # Clear ONLY email parsed outputs + email manifest so raw files and decisions stay intact
    msg_file = parsed_dir / "email" / "messages.jsonl"
    if msg_file.exists():
        msg_file.unlink()
    man_file = state_dir / "email-manifest.json"
    if man_file.exists():
        man_file.unlink()

    raw_email_dir.mkdir(parents=True, exist_ok=True)
    imp_stats = ingest_mbox_directory(
        input_dir=raw_email_dir,
        output_dir=parsed_dir / "email",
        manifest_path=man_file,
    )
    summary = build_curated(
        parsed_dir=parsed_dir,
        state_dir=state_dir,
        out_dir=curated_dir,
        rules_dir=rules_dir,
        dataset_mode="local_private",
    )
    index_stats = build_sqlite_index(parsed_dir, curated_dir, state_dir / "prm.sqlite")
    after = _snapshot_metrics(repo_root, data_file)

    added_ids = after["msg_ids"] - before["msg_ids"]
    removed_ids = before["msg_ids"] - after["msg_ids"]
    return {
        "import": imp_stats,
        "summary": summary,
        "index": index_stats,
        "compare": {
            "messages_before": before["unique_messages"],
            "messages_after": after["unique_messages"],
            "messages_added": len(added_ids),
            "messages_removed": len(removed_ids),
            "contacts_before": before["contacts_total"],
            "contacts_after": after["contacts_total"],
            "duplicates_before": before["duplicates_merged"],
            "duplicates_after": after["duplicates_merged"],
            "by_account_before": before["by_account"],
            "by_account_after": after["by_account"],
        },
    }


def sanitize_account_subdir(account: str) -> str:
    """Return a safe folder name for grouping uploaded backups by email account."""
    cleaned = SAFE_NAME_RE.sub("-", account.strip().lower().replace("@", "-at-")).strip("-._")
    return cleaned[:80]


def empty_local_dataset(rules_dir: Path) -> dict[str, Any]:
    """Return a valid empty dataset payload when local_private workspace has no imports yet."""
    return {
        "dataset_mode": "local_private",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "notice": "Local private workspace (no backups imported yet — never commit data/).",
        "summary": {
            "contacts_total": 0,
            "curated_count": 0,
            "iphone_synced_count": 0,
            "candidate_count": 0,
            "conflict_count": 0,
            "ignored_noise_count": 0,
            "unique_messages": 0,
            "photo_events": 0,
            "backups_ingested": 0,
        },
        "contacts": [],
        "edges": [],
        "ingestion_runs": [],
        "photo_events": [],
        "active_rules": active_rule_summaries(rules_dir),
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def store_raw_mbox_file(
    temp_path: Path,
    raw_filename: str,
    raw_email_dir: Path,
    account: str = "",
) -> tuple[Path, bool]:
    """Validate and immutably store an uploaded mbox file under raw_email_dir.

    Returns `(saved_path, already_existed_with_same_hash)`.
    Never overwrites an existing file with different content.
    """
    if not is_mbox_file(temp_path, allow_header_sniff=True):
        # Also reject empty or non-mbox payloads even if named *.mbox
        raise ValueError(
            "File does not appear to be an mbox archive (expected first line starting with 'From ')."
        )
    # Extra header guard even when filename ends in .mbox
    with temp_path.open("rb") as handle:
        first_non_empty = b""
        for _ in range(8):
            line = handle.readline(4096)
            if not line:
                break
            if line.strip():
                first_non_empty = line
                break
    if not first_non_empty.startswith(b"From "):
        raise ValueError(
            "File does not appear to be an mbox archive (expected first line starting with 'From ')."
        )

    safe_name = sanitize_upload_filename(raw_filename)
    target_dir = raw_email_dir
    if account.strip():
        slug = sanitize_account_subdir(account)
        if slug:
            target_dir = raw_email_dir / slug
    target_dir.mkdir(parents=True, exist_ok=True)

    file_hash = _sha256_file(temp_path)
    dest = target_dir / safe_name

    if dest.exists():
        if _sha256_file(dest) == file_hash:
            return dest, True
        stem = dest.stem
        suffix = dest.suffix
        dest = target_dir / f"{stem}-{file_hash[:8]}{suffix}"
        if dest.exists() and _sha256_file(dest) == file_hash:
            return dest, True

    shutil.move(str(temp_path), str(dest))
    return dest, False


def run_mbox_import_and_rebuild(
    repo_root: Path,
    rules_dir: Path,
    data_file: Path,
    account: str = "",
    only_files: list[Path] | None = None,
) -> dict[str, Any]:
    """Run incremental mbox ingestion, rebuild curated dataset, and refresh SQLite index."""
    raw_email_dir = repo_root / "data" / "raw" / "email"
    parsed_dir = repo_root / "data" / "parsed"
    state_dir = repo_root / "data" / "state"
    curated_dir = data_file.parent

    raw_email_dir.mkdir(parents=True, exist_ok=True)
    stats = ingest_mbox_directory(
        input_dir=raw_email_dir,
        output_dir=parsed_dir / "email",
        manifest_path=state_dir / "email-manifest.json",
        account=account or None,
        only_files=only_files,
    )
    summary = build_curated(
        parsed_dir=parsed_dir,
        state_dir=state_dir,
        out_dir=curated_dir,
        rules_dir=rules_dir,
        dataset_mode="local_private",
    )
    db_path = state_dir / "prm.sqlite"
    index_stats = build_sqlite_index(parsed_dir, curated_dir, db_path)
    return {
        "import": stats,
        "summary": summary,
        "index": index_stats,
    }


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob("*"):
        if item.is_file() and item.name not in {".gitkeep", "README.md"}:
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def _contact_match_tokens(contact: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    emails = {str(e).strip().lower() for e in (contact.get("emails") or []) if str(e).strip()}
    phones = {re.sub(r"[^\d+]", "", str(p)) for p in (contact.get("phones") or []) if str(p).strip()}
    labels = {
        str(val).strip().lower()
        for val in [
            contact.get("display_name"),
            contact.get("nickname"),
            contact.get("photo_tag"),
            *(contact.get("aliases") or []),
        ]
        if str(val or "").strip()
    }
    return emails, phones, labels


def _tokens_hit(tokens: list[str], emails: set[str], phones: set[str], labels: set[str]) -> bool:
    for raw in tokens:
        s = str(raw or "").strip()
        if not s:
            continue
        low = s.lower()
        if low in emails or low in labels:
            return True
        pkey = re.sub(r"[^\d+]", "", s)
        if pkey and pkey in phones:
            return True
    return False


def find_shared_interactions(
    contact_a: dict[str, Any],
    contact_b: dict[str, Any],
    parsed_dir: Path,
    *,
    full: bool = False,
    raw_email_dir: Path | None = None,
) -> dict[str, Any]:
    """Return shared emails, messaging records, and photo events linking two contacts."""
    ea, pa, la = _contact_match_tokens(contact_a)
    eb, pb, lb = _contact_match_tokens(contact_b)

    shared: list[dict[str, Any]] = []
    sources: list[Path] = [parsed_dir / "email" / "messages.jsonl"]
    for plat in ("whatsapp", "viber", "zalo"):
        sources.append(parsed_dir / "messaging" / f"{plat}.jsonl")

    for path in sources:
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                participants = list(msg.get("participants") or [])
                if msg.get("sender_phone"):
                    participants.append(msg["sender_phone"])
                if not (
                    _tokens_hit(participants, ea, pa, la)
                    and _tokens_hit(participants, eb, pb, lb)
                ):
                    continue
                accounts = sorted(
                    {
                        str(s.get("account") or "").strip()
                        for s in (msg.get("sources") or [])
                        if str(s.get("account") or "").strip()
                    }
                )
                snippet_val = msg.get("snippet") or ""
                if full and msg.get("channel", "email") == "email" and raw_email_dir is not None:
                    body_text = _load_full_email_body(msg, raw_email_dir)
                else:
                    body_text = snippet_val
                shared.append(
                    {
                        "canonical_id": msg.get("canonical_id"),
                        "channel": msg.get("channel", "email"),
                        "timestamp": msg.get("timestamp") or "",
                        "from": msg.get("from", ""),
                        "to": msg.get("to") or [],
                        "cc": msg.get("cc") or [],
                        "participants": participants,
                        "subject": msg.get("subject") or "",
                        "snippet": snippet_val,
                        "body": body_text,
                        "accounts": accounts,
                        "is_group": len(set(p.lower() for p in participants if p)) >= 3,
                        "attachment_count": int(msg.get("attachment_count") or 0),
                    }
                )

    photos_path = parsed_dir / "photos" / "events.jsonl"
    if photos_path.exists():
        with photos_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                ev = json.loads(line)
                clusters = ev.get("person_clusters") or []
                cids = {str(p.get("contact_id") or "") for p in clusters}
                names = [str(p.get("name") or "") for p in clusters if p.get("name")]
                hit_a = contact_a.get("id") in cids or _tokens_hit(names, ea, pa, la)
                hit_b = contact_b.get("id") in cids or _tokens_hit(names, eb, pb, lb)
                if not (hit_a and hit_b):
                    continue
                loc_label = (ev.get("location") or {}).get("label") or ""
                shared.append(
                    {
                        "canonical_id": ev.get("photo_id"),
                        "channel": "photo",
                        "timestamp": ev.get("captured_at") or "",
                        "from": "",
                        "to": [],
                        "cc": [],
                        "participants": names,
                        "subject": ev.get("event_group") or "Shared photo",
                        "snippet": loc_label or "Co-appearance in photo sidecar",
                        "accounts": [],
                        "is_group": len(clusters) >= 3,
                        "attachment_count": 0,
                    }
                )

    shared.sort(key=lambda r: r.get("timestamp") or "", reverse=True)
    return {
        "contact_a": {"id": contact_a.get("id"), "display_name": contact_a.get("display_name")},
        "contact_b": {"id": contact_b.get("id"), "display_name": contact_b.get("display_name")},
        "count": len(shared),
        "interactions": shared,
    }


def find_interactions_by_email(
    email_addr: str,
    parsed_dir: Path,
    *,
    full: bool = False,
    raw_email_dir: Path | None = None,
) -> dict[str, Any]:
    """Return all email interactions involving a specific email address (newest first)."""
    target = email_addr.strip().lower()
    items: list[dict[str, Any]] = []
    messages_path = parsed_dir / "email" / "messages.jsonl"
    if messages_path.exists() and target:
        with messages_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                participants = [str(p).strip().lower() for p in (msg.get("participants") or [])]
                if target not in participants:
                    continue
                accounts = sorted(
                    {
                        str(s.get("account") or "").strip()
                        for s in (msg.get("sources") or [])
                        if str(s.get("account") or "").strip()
                    }
                )
                snippet_val = msg.get("snippet") or ""
                body_text = (
                    _load_full_email_body(msg, raw_email_dir)
                    if full and raw_email_dir is not None
                    else snippet_val
                )
                items.append(
                    {
                        "canonical_id": msg.get("canonical_id"),
                        "channel": msg.get("channel", "email"),
                        "timestamp": msg.get("timestamp") or "",
                        "from": msg.get("from", ""),
                        "to": msg.get("to") or [],
                        "cc": msg.get("cc") or [],
                        "participants": msg.get("participants") or [],
                        "subject": msg.get("subject") or "",
                        "snippet": snippet_val,
                        "body": body_text,
                        "accounts": accounts,
                        "is_group": len(set(participants)) >= 3,
                        "attachment_count": int(msg.get("attachment_count") or 0),
                    }
                )
    items.sort(key=lambda r: r.get("timestamp") or "", reverse=True)
    return {
        "email": target,
        "count": len(items),
        "interactions": items,
    }


def compute_workspace_stats(
    dataset: dict[str, Any],
    repo_root: Path,
    mode: str,
) -> dict[str, Any]:
    """Compute source, name-completeness, archive-size, and email statistics."""
    contacts = dataset.get("contacts") or []
    sources_counter: dict[str, int] = {}
    unique_emails: set[str] = set()
    unique_phones: set[str] = set()
    total_aliases = 0

    for c in contacts:
        for src in c.get("sources") or []:
            sources_counter[src] = sources_counter.get(src, 0) + 1
        for em in c.get("emails") or []:
            unique_emails.add(str(em).strip().lower())
        for ph in c.get("phones") or []:
            cleaned = re.sub(r"[^\d+]", "", str(ph))
            if cleaned:
                unique_phones.add(cleaned)
        total_aliases += len(c.get("aliases") or [])

    contact_stats = {
        "total": len(contacts),
        "curated": sum(1 for c in contacts if c.get("status") == "curated"),
        "candidate": sum(1 for c in contacts if c.get("status") == "candidate"),
        "discovered": sum(1 for c in contacts if c.get("status") == "discovered"),
        "ignored": sum(1 for c in contacts if c.get("status") == "ignored"),
        "is_self_count": sum(1 for c in contacts if c.get("is_self")),
        "with_structured_name": sum(
            1 for c in contacts if (c.get("given_name") or "").strip() or (c.get("family_name") or "").strip()
        ),
        "with_nickname": sum(1 for c in contacts if (c.get("nickname") or "").strip()),
        "with_aliases": sum(1 for c in contacts if c.get("aliases")),
        "with_photo_tag": sum(1 for c in contacts if (c.get("photo_tag") or "").strip()),
        "with_phone": sum(1 for c in contacts if c.get("phones")),
        "with_multiple_emails": sum(1 for c in contacts if len(c.get("emails") or []) > 1),
        "iphone_synced": sum(1 for c in contacts if "iphone" in (c.get("sync_targets") or [])),
        "with_conflicts": sum(1 for c in contacts if c.get("conflicts")),
        "unique_email_addresses": len(unique_emails),
        "unique_phone_numbers": len(unique_phones),
        "total_aliases": total_aliases,
    }

    top_contacts = sorted(
        [c for c in contacts if c.get("status") != "ignored"],
        key=lambda c: (-int(c.get("interaction_count") or 0), str(c.get("display_name") or "").lower()),
    )[:10]

    email_stats: dict[str, Any] = {
        "unique_messages": int((dataset.get("summary") or {}).get("unique_messages") or 0),
        "with_attachments": 0,
        "total_attachments": 0,
        "by_year": {},
        "by_account": {},
        "top_domains": [],
    }
    storage_stats: dict[str, Any] = {
        "available": False,
        "folders": {},
        "email_archives": [],
        "total_bytes": 0,
    }

    if mode == "local_private":
        messages_path = repo_root / "data" / "parsed" / "email" / "messages.jsonl"
        by_year: dict[str, int] = {}
        by_account: dict[str, int] = {}
        domains: dict[str, int] = {}
        unique_msgs = 0
        with_att = 0
        total_att = 0

        if messages_path.exists():
            with messages_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    unique_msgs += 1
                    att_count = int(msg.get("attachment_count") or 0)
                    if att_count > 0:
                        with_att += 1
                        total_att += att_count
                    ts = str(msg.get("timestamp") or "")
                    if len(ts) >= 4 and ts[:4].isdigit():
                        yr = ts[:4]
                        by_year[yr] = by_year.get(yr, 0) + 1
                    seen_accts: set[str] = set()
                    for src in msg.get("sources") or []:
                        acct = str(src.get("account") or "").strip() or "(unlabeled)"
                        if acct not in seen_accts:
                            seen_accts.add(acct)
                            by_account[acct] = by_account.get(acct, 0) + 1
                    seen_domains: set[str] = set()
                    for p in msg.get("participants") or []:
                        if "@" in p:
                            dom = p.split("@", 1)[1].strip().lower()
                            if dom and dom not in seen_domains:
                                seen_domains.add(dom)
                                domains[dom] = domains.get(dom, 0) + 1

        email_stats = {
            "unique_messages": unique_msgs,
            "with_attachments": with_att,
            "total_attachments": total_att,
            "by_year": dict(sorted(by_year.items())),
            "by_account": dict(sorted(by_account.items(), key=lambda kv: (-kv[1], kv[0]))),
            "top_domains": [
                {"domain": dom, "count": cnt}
                for dom, cnt in sorted(domains.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
            ],
        }

        folders = {
            "raw_email": _dir_size_bytes(repo_root / "data" / "raw" / "email"),
            "raw_contacts": _dir_size_bytes(repo_root / "data" / "raw" / "contacts"),
            "raw_messaging": _dir_size_bytes(repo_root / "data" / "raw" / "messaging"),
            "raw_photos": _dir_size_bytes(repo_root / "data" / "raw" / "photos"),
            "parsed": _dir_size_bytes(repo_root / "data" / "parsed"),
            "curated": _dir_size_bytes(repo_root / "data" / "curated"),
            "sqlite_index": _dir_size_bytes(repo_root / "data" / "state" / "prm.sqlite"),
        }
        email_archives: list[dict[str, Any]] = []
        manifest_path = repo_root / "data" / "state" / "email-manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for fname, meta in sorted((manifest.get("files") or {}).items()):
                email_archives.append(
                    {
                        "file": fname,
                        "account": meta.get("account") or "",
                        "size_bytes": int(meta.get("size_bytes") or 0),
                        "messages_seen": int(meta.get("messages_seen") or 0),
                        "new_unique_added": int(meta.get("new_unique_added") or 0),
                        "duplicates_merged": int(meta.get("duplicates_merged") or 0),
                    }
                )
        storage_stats = {
            "available": True,
            "folders": folders,
            "email_archives": email_archives,
            "total_bytes": sum(folders.values()),
        }

    # Build two-level source breakdown: category -> origin -> stats
    source_breakdown: dict[str, dict[str, dict[str, int]]] = {}
    for c in contacts:
        for det in c.get("source_details") or []:
            cat = str(det.get("category") or "other")
            orig = str(det.get("origin") or "unknown")
            bucket = source_breakdown.setdefault(cat, {}).setdefault(
                orig, {"contacts": 0, "interactions": 0}
            )
            bucket["contacts"] += 1
            bucket["interactions"] += int(det.get("count") or 0)

    account_export_counts: dict[str, dict[str, int]] = {}
    if mode == "local_private":
        messages_path = repo_root / "data" / "parsed" / "email" / "messages.jsonl"
        acct_participants: dict[str, set[str]] = {}
        if messages_path.exists():
            with messages_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    seen_accts: set[str] = set()
                    for src in msg.get("sources") or []:
                        acct = str(src.get("account") or "").strip()
                        if acct and acct not in seen_accts:
                            seen_accts.add(acct)
                            rec = account_export_counts.setdefault(acct, {"emails": 0, "contacts": 0})
                            rec["emails"] += 1
                            pset = acct_participants.setdefault(acct, set())
                            for p in msg.get("participants") or []:
                                if "@" in str(p):
                                    pset.add(str(p).strip().lower())
        for acct, pset in acct_participants.items():
            account_export_counts[acct]["contacts"] = sum(
                1
                for c in contacts
                if any(str(em).strip().lower() in pset for em in (c.get("emails") or []))
            )

    id_map_count = len((load_identity_map(repo_root / "rules").get("people") or []))

    return {
        "mode": mode,
        "contacts": contact_stats,
        "channels": dict(sorted(sources_counter.items(), key=lambda kv: (-kv[1], kv[0]))),
        "account_export_counts": account_export_counts,
        "identity_map_people_count": id_map_count,
        "source_breakdown": {
            cat: [
                {"origin": orig, **vals}
                for orig, vals in sorted(origins.items(), key=lambda kv: (-kv[1]["interactions"], -kv[1]["contacts"], kv[0]))
            ]
            for cat, origins in sorted(source_breakdown.items())
        },
        "emails": email_stats,
        "storage": storage_stats,
        "top_contacts": [
            {
                "id": c.get("id"),
                "display_name": c.get("display_name"),
                "interaction_count": int(c.get("interaction_count") or 0),
                "email_count": len(c.get("emails") or []),
                "sources": c.get("sources") or [],
                "is_self": bool(c.get("is_self")),
            }
            for c in top_contacts
        ],
    }


def apply_contact_curation_update(
    contact_id: str,
    payload: dict[str, Any],
    data_file: Path,
    decisions_file: Path,
) -> dict[str, Any]:
    """Validate and atomically persist a human curation decision locally."""
    if not data_file.exists():
        raise FileNotFoundError(f"Dataset file not found: {data_file}")

    dataset = json.loads(data_file.read_text(encoding="utf-8"))
    contacts = dataset.get("contacts", [])
    target_contact = next((c for c in contacts if c.get("id") == contact_id), None)
    if target_contact is None:
        raise KeyError(f"Unknown contact id: {contact_id}")

    # Auto-promote candidate/discovered -> curated when editing contact details
    edited_info_fields = set(NAME_STRING_FIELDS) | {"name_order", "aliases", "is_self"}
    has_info_edit = any(k in payload for k in edited_info_fields)
    explicit_status = "status" in payload and payload.get("status") != target_contact.get("status")

    new_status = payload.get("status", target_contact.get("status"))
    if has_info_edit and not explicit_status and new_status in {"candidate", "discovered"}:
        new_status = "curated"
    if new_status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{new_status}'")

    if "sync_targets" in payload:
        raw_targets = payload["sync_targets"]
        if not isinstance(raw_targets, list):
            raise ValueError("sync_targets must be a list")
        cleaned_targets = sorted({str(t) for t in raw_targets if str(t) in VALID_SYNC_TARGETS})
    else:
        cleaned_targets = list(target_contact.get("sync_targets", []))

    # Enforce ADR-0005: non-curated contacts can never stay opted in for external sync
    if new_status != "curated":
        cleaned_targets = []

    target_contact["status"] = new_status
    target_contact["sync_targets"] = cleaned_targets

    decision_entry: dict[str, Any] = {
        "status": new_status,
        "sync_targets": cleaned_targets,
    }

    for field in NAME_STRING_FIELDS:
        if field in payload:
            if not isinstance(payload[field], str):
                raise ValueError(f"{field} must be a string")
            cleaned = payload[field].strip()
            if field == "display_name" and not cleaned:
                raise ValueError("display_name cannot be empty")
            target_contact[field] = cleaned
            decision_entry[field] = cleaned

    if "name_order" in payload:
        order = str(payload["name_order"]).strip()
        if order not in VALID_NAME_ORDERS:
            raise ValueError(f"Invalid name_order '{order}'")
        target_contact["name_order"] = order
        decision_entry["name_order"] = order

    if "aliases" in payload:
        raw_aliases = payload["aliases"]
        if not isinstance(raw_aliases, list):
            raise ValueError("aliases must be a list")
        cleaned_aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
        target_contact["aliases"] = cleaned_aliases
        decision_entry["aliases"] = cleaned_aliases

    if "is_self" in payload:
        if not isinstance(payload["is_self"], bool):
            raise ValueError("is_self must be a boolean")
        target_contact["is_self"] = payload["is_self"]
        decision_entry["is_self"] = payload["is_self"]

    # Clear resolved field conflicts when the user explicitly saves a canonical value
    saved_fields = {f for f in NAME_STRING_FIELDS if f in payload}
    if saved_fields and target_contact.get("conflicts"):
        target_contact["conflicts"] = [
            cf for cf in target_contact["conflicts"] if cf.get("field") not in saved_fields
        ]

    summary = dataset.setdefault("summary", {})
    summary["contacts_total"] = len(contacts)
    summary["curated_count"] = sum(1 for c in contacts if c.get("status") == "curated")
    summary["iphone_synced_count"] = sum(
        1 for c in contacts if "iphone" in (c.get("sync_targets") or [])
    )
    summary["candidate_count"] = sum(1 for c in contacts if c.get("status") == "candidate")
    summary["conflict_count"] = sum(1 for c in contacts if c.get("conflicts"))
    summary["ignored_noise_count"] = sum(1 for c in contacts if c.get("status") == "ignored")

    _atomic_write_json(data_file, dataset)

    master_file = data_file.parent / "contacts" / "master.json"
    if master_file.exists():
        _atomic_write_json(master_file, contacts)

    decisions: dict[str, Any] = {}
    if decisions_file.exists():
        decisions = json.loads(decisions_file.read_text(encoding="utf-8"))
        if not isinstance(decisions, dict):
            decisions = {}
    existing = decisions.get(contact_id, {})
    if isinstance(existing, dict):
        merged_decision = dict(existing)
        merged_decision.update(decision_entry)
    else:
        merged_decision = decision_entry
    decisions[contact_id] = merged_decision
    _atomic_write_json(decisions_file, decisions)
    return target_contact


def merge_contacts_in_identity_map(
    target_id: str,
    source_id: str,
    data_file: Path,
    rules_dir: Path,
    repo_root: Path,
) -> dict[str, Any]:
    """Merge `source_id` into `target_id` inside rules/overrides/identity_map.local.json and rebuild."""
    if target_id == source_id:
        raise ValueError("Cannot merge a contact into itself.")
    if not data_file.exists():
        raise FileNotFoundError(f"Dataset file not found: {data_file}")

    dataset = json.loads(data_file.read_text(encoding="utf-8"))
    contacts = dataset.get("contacts", [])
    target = next((c for c in contacts if c.get("id") == target_id), None)
    source = next((c for c in contacts if c.get("id") == source_id), None)
    if target is None:
        raise KeyError(f"Unknown target contact id: {target_id}")
    if source is None:
        raise KeyError(f"Unknown source contact id: {source_id}")

    id_map = load_identity_map(rules_dir)
    people = list(id_map.get("people") or [])

    target_emails = {str(e).strip().lower() for e in (target.get("emails") or []) if str(e).strip()}
    source_emails = {str(e).strip().lower() for e in (source.get("emails") or []) if str(e).strip()}

    def find_person(cid: str, emails: set[str]) -> dict[str, Any] | None:
        for p in people:
            if p.get("id") == cid:
                return p
            pe = {str(e).strip().lower() for e in (p.get("emails") or [])}
            if emails & pe:
                return p
        return None

    target_entry = find_person(target_id, target_emails)
    source_entry = find_person(source_id, source_emails)

    if target_entry is None:
        target_entry = {
            "id": target["id"],
            "display_name": target["display_name"],
            "given_name": target.get("given_name", ""),
            "middle_name": target.get("middle_name", ""),
            "family_name": target.get("family_name", ""),
            "nickname": target.get("nickname", ""),
            "name_order": target.get("name_order", "given_family"),
            "photo_tag": target.get("photo_tag") or target["display_name"],
            "is_self": bool(target.get("is_self", False)),
            "emails": sorted(target_emails),
            "phones": list(target.get("phones") or []),
            "aliases": list(target.get("aliases") or []),
            "sync_targets": list(target.get("sync_targets") or []),
        }
        people.append(target_entry)

    # Absorb emails, phones, old display name, and aliases from source (and any existing source entry)
    merged_emails = {str(e).strip().lower() for e in (target_entry.get("emails") or []) if str(e).strip()}
    merged_emails.update(target_emails)
    merged_emails.update(source_emails)

    merged_phones: list[str] = []
    seen_phones: set[str] = set()
    for ph in [*(target_entry.get("phones") or []), *(target.get("phones") or []), *(source.get("phones") or [])]:
        s = str(ph).strip()
        k = re.sub(r"[^\d+]", "", s)
        if s and k and k not in seen_phones:
            seen_phones.add(k)
            merged_phones.append(s)

    disp_low = str(target_entry.get("display_name") or "").strip().lower()
    merged_aliases: list[str] = []
    seen_aliases: set[str] = set()

    def add_alias(val: Any) -> None:
        cleaned = str(val or "").strip()
        if cleaned and cleaned.lower() != disp_low and cleaned.lower() not in seen_aliases:
            seen_aliases.add(cleaned.lower())
            merged_aliases.append(cleaned)

    for a in [
        *(target_entry.get("aliases") or []),
        *(target.get("aliases") or []),
        source.get("display_name"),
        source.get("nickname"),
        *(source.get("aliases") or []),
    ]:
        add_alias(a)

    merged_targets = sorted(
        set(target_entry.get("sync_targets") or []) | set(target.get("sync_targets") or [])
    )

    if source_entry is not None and source_entry is not target_entry:
        for e in source_entry.get("emails") or []:
            if str(e).strip():
                merged_emails.add(str(e).strip().lower())
        for a in [source_entry.get("display_name"), source_entry.get("nickname"), *(source_entry.get("aliases") or [])]:
            add_alias(a)
        people = [p for p in people if p is not source_entry]

    target_entry["emails"] = sorted(merged_emails)
    target_entry["phones"] = merged_phones
    target_entry["aliases"] = merged_aliases
    target_entry["sync_targets"] = merged_targets

    out_map = {
        "version": 1,
        "description": "Local-only identity map (gitignored). Linked via Web UI or manual editing.",
        "people": people,
    }
    id_map_path = rules_dir / "overrides" / "identity_map.local.json"
    _atomic_write_json(id_map_path, out_map)

    parsed_dir = repo_root / "data" / "parsed"
    state_dir = repo_root / "data" / "state"
    curated_dir = data_file.parent
    summary = build_curated(
        parsed_dir=parsed_dir,
        state_dir=state_dir,
        out_dir=curated_dir,
        rules_dir=rules_dir,
        dataset_mode="local_private",
    )
    index_stats = build_sqlite_index(parsed_dir, curated_dir, state_dir / "prm.sqlite")
    return {
        "merged_person": target_entry,
        "summary": summary,
        "index": index_stats,
        "identity_map_path": "rules/overrides/identity_map.local.json",
    }


class PRMRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(
        self,
        *args,
        data_file: Path,
        mode: str,
        repo_root: Path,
        rules_dir: Path,
        **kwargs,
    ):
        self._data_file = data_file
        self._mode = mode
        self._repo_root = repo_root
        self._rules_dir = rules_dir
        super().__init__(*args, **kwargs)

    def end_headers(self) -> None:
        # Prevent stale HTML/CSS/JS mismatches in local browsers after updates
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def _send_json(self, status_code: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 65536:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object")
        return data

    def _load_active_dataset(self) -> dict[str, Any]:
        if self._data_file.exists():
            return json.loads(self._data_file.read_text(encoding="utf-8"))
        if self._mode == "local_private":
            return empty_local_dataset(self._rules_dir)
        raise FileNotFoundError(f"Dataset file not found: {self._data_file}")

    def _send_json_download(self, payload: Any, filename: str) -> None:
        body = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        safe_file = SAFE_NAME_RE.sub("-", filename).strip("-._") or "export.json"
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{safe_file}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        parsed_path = parsed_url.path
        query_params = parse_qs(parsed_url.query)

        if parsed_path == "/api/dataset":
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self.send_error(404, "Dataset file not found")
                return
            self._send_json(200, data)
            return

        if parsed_path == "/api/meta":
            self._send_json(
                200,
                {
                    "version": APP_VERSION,
                    "mode": self._mode,
                    "source": self._data_file.name,
                    "writable": self._mode == "local_private",
                    "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
                },
            )
            return

        if parsed_path == "/api/audit":
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self._send_json(404, {"error": "Dataset file not found"})
                return
            curation_rules = load_rule_set("curation", self._rules_dir)
            report = audit_contacts(data.get("contacts", []), curation_rules)
            self._send_json(200, report)
            return

        if parsed_path == "/api/stats":
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self._send_json(404, {"error": "Dataset file not found"})
                return
            stats = compute_workspace_stats(data, self._repo_root, self._mode)
            self._send_json(200, stats)
            return

        if parsed_path == "/api/export/emails":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Email export endpoint is disabled in synthetic_demo mode."})
                return
            try:
                account = (query_params.get("account", [""])[0] or "").strip() or None
                messages_path = self._repo_root / "data" / "parsed" / "email" / "messages.jsonl"
                payload = export_emails_payload(messages_path, account=account)
                slug = sanitize_account_subdir(account) if account else "all"
                self._send_json_download(payload, f"prm-emails-{slug}.json")
            except Exception as exc:
                self._send_json(500, {"error": f"Email export failed: {exc}"})
            return

        if parsed_path == "/api/export/contacts":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Contact export endpoint is disabled in synthetic_demo mode."})
                return
            try:
                account = (query_params.get("account", [""])[0] or "").strip() or None
                data = self._load_active_dataset()
                messages_path = self._repo_root / "data" / "parsed" / "email" / "messages.jsonl"
                payload = export_contacts_payload(data.get("contacts", []), messages_path, account=account)
                slug = sanitize_account_subdir(account) if account else "all"
                self._send_json_download(payload, f"prm-contacts-{slug}.json")
            except Exception as exc:
                self._send_json(500, {"error": f"Contact export failed: {exc}"})
            return

        if parsed_path == "/api/interactions/shared":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Shared interaction drill-down requires --local mode."})
                return
            id_a = (query_params.get("a", [""])[0] or "").strip()
            id_b = (query_params.get("b", [""])[0] or "").strip()
            if not id_a or not id_b:
                self._send_json(400, {"error": "Query parameters 'a' and 'b' are required."})
                return
            try:
                data = self._load_active_dataset()
            except FileNotFoundError:
                self._send_json(404, {"error": "Dataset file not found"})
                return
            contacts = data.get("contacts") or []
            ca = next((c for c in contacts if c.get("id") == id_a), None)
            cb = next((c for c in contacts if c.get("id") == id_b), None)
            if ca is None or cb is None:
                self._send_json(404, {"error": "One or both contacts were not found."})
                return
            full_flag = query_params.get("full", ["0"])[0] in {"1", "true", "yes"}
            result = find_shared_interactions(
                ca,
                cb,
                self._repo_root / "data" / "parsed",
                full=full_flag,
                raw_email_dir=self._repo_root / "data" / "raw" / "email",
            )
            self._send_json(200, result)
            return

        if parsed_path == "/api/interactions/by-email":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Email interaction drill-down requires --local mode."})
                return
            email_addr = (query_params.get("email", [""])[0] or "").strip()
            if not email_addr:
                self._send_json(400, {"error": "Query parameter 'email' is required."})
                return
            full_flag = query_params.get("full", ["0"])[0] in {"1", "true", "yes"}
            result = find_interactions_by_email(
                email_addr,
                self._repo_root / "data" / "parsed",
                full=full_flag,
                raw_email_dir=self._repo_root / "data" / "raw" / "email",
            )
            self._send_json(200, result)
            return

        if parsed_path == "/api/export/identity-map":
            if self._mode != "local_private":
                self._send_json(403, {"error": "Identity map export is disabled in synthetic_demo mode."})
                return
            try:
                payload = load_identity_map(self._rules_dir)
                self._send_json_download(payload, "prm-identity-map.json")
            except Exception as exc:
                self._send_json(500, {"error": f"Identity map export failed: {exc}"})
            return

        super().do_GET()

    def do_POST(self) -> None:
        if self._mode != "local_private":
            self._send_json(403, {"error": "Write endpoints are disabled in synthetic_demo mode."})
            return
        if not _is_loopback_host(self.headers.get("Host", "")):
            self._send_json(403, {"error": "Invalid Host header for local write endpoint."})
            return

        parsed_path = urlparse(self.path).path
        match = CURATION_ROUTE_RE.match(parsed_path)
        if match:
            contact_id = match.group(1)
            try:
                body = self._read_json_body()
                decisions_file = self._repo_root / "data" / "state" / "curation-decisions.json"
                # Check if another contact is already marked is_self before updating
                existing_self_id = None
                if body.get("is_self") is True and self._data_file.exists():
                    ds = json.loads(self._data_file.read_text(encoding="utf-8"))
                    other_self = next(
                        (
                            c
                            for c in ds.get("contacts", [])
                            if c.get("is_self") and c.get("id") != contact_id
                        ),
                        None,
                    )
                    if other_self is not None:
                        existing_self_id = other_self["id"]

                updated = apply_contact_curation_update(
                    contact_id=contact_id,
                    payload=body,
                    data_file=self._data_file,
                    decisions_file=decisions_file,
                )

                if existing_self_id is not None:
                    merged_res = merge_contacts_in_identity_map(
                        target_id=existing_self_id,
                        source_id=contact_id,
                        data_file=self._data_file,
                        rules_dir=self._rules_dir,
                        repo_root=self._repo_root,
                    )
                    ds_after = json.loads(self._data_file.read_text(encoding="utf-8"))
                    primary_after = next(
                        (c for c in ds_after.get("contacts", []) if c.get("id") == existing_self_id),
                        updated,
                    )
                    self._send_json(
                        200,
                        {
                            "contact": primary_after,
                            "merged_into_self": True,
                            "graph_rebuilt": True,
                            "merged_summary": merged_res["summary"],
                        },
                    )
                    return

                # Automatically rebuild curated graph & index when status/is_self/name changes
                should_rebuild = any(
                    k in body for k in ("is_self", "status", "display_name", "nickname", "aliases", "photo_tag")
                )
                if should_rebuild:
                    parsed_dir = self._repo_root / "data" / "parsed"
                    state_dir = self._repo_root / "data" / "state"
                    curated_dir = self._data_file.parent
                    build_curated(
                        parsed_dir=parsed_dir,
                        state_dir=state_dir,
                        out_dir=curated_dir,
                        rules_dir=self._rules_dir,
                        dataset_mode="local_private",
                    )
                    build_sqlite_index(parsed_dir, curated_dir, state_dir / "prm.sqlite")
                    ds_after = json.loads(self._data_file.read_text(encoding="utf-8"))
                    updated = next(
                        (c for c in ds_after.get("contacts", []) if c.get("id") == contact_id),
                        updated,
                    )
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, {"contact": updated, "merged_into_self": False, "graph_rebuilt": True})
            return

        merge_match = MERGE_ROUTE_RE.match(parsed_path)
        if merge_match:
            target_id = merge_match.group(1)
            try:
                body = self._read_json_body()
                source_id = str(body.get("source_contact_id") or "").strip()
                if not source_id:
                    raise ValueError("source_contact_id is required.")
                result = merge_contacts_in_identity_map(
                    target_id=target_id,
                    source_id=source_id,
                    data_file=self._data_file,
                    rules_dir=self._rules_dir,
                    repo_root=self._repo_root,
                )
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, result)
            return

        if parsed_path == "/api/import/mbox/upload":
            raw_name = self.headers.get("X-PRM-Filename", "")
            account = unquote(self.headers.get("X-PRM-Account", "")).strip()
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header."})
                return
            if length <= 0:
                self._send_json(400, {"error": "Empty upload body."})
                return
            if length > MAX_UPLOAD_BYTES:
                self._send_json(
                    413,
                    {
                        "error": (
                            f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB upload limit. "
                            "Copy it directly into data/raw/email/ and use Scan Folder."
                        )
                    },
                )
                return

            tmp_path: Path | None = None
            try:
                raw_email_dir = self._repo_root / "data" / "raw" / "email"
                raw_email_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(delete=False, dir=str(self._repo_root / "data" / "state")) as tmp:
                    tmp_path = Path(tmp.name)
                    remaining = length
                    while remaining > 0:
                        chunk = self.rfile.read(min(65536, remaining))
                        if not chunk:
                            break
                        tmp.write(chunk)
                        remaining -= len(chunk)
                if remaining > 0:
                    raise ValueError("Upload interrupted before all bytes were received.")

                saved_path, already_existed = store_raw_mbox_file(
                    temp_path=tmp_path,
                    raw_filename=raw_name,
                    raw_email_dir=raw_email_dir,
                    account=account,
                )
                tmp_path = None  # moved or reused

                result = run_mbox_import_and_rebuild(
                    repo_root=self._repo_root,
                    rules_dir=self._rules_dir,
                    data_file=self._data_file,
                    account=account,
                    only_files=[saved_path],
                )
                result["saved_as"] = saved_path.relative_to(raw_email_dir).as_posix()
                result["already_present"] = already_existed
                self._send_json(200, result)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            finally:
                if tmp_path is not None and tmp_path.exists():
                    tmp_path.unlink()
            return

        if parsed_path == "/api/import/mbox/scan":
            try:
                body = self._read_json_body()
                account = str(body.get("account", "")).strip()
                result = run_mbox_import_and_rebuild(
                    repo_root=self._repo_root,
                    rules_dir=self._rules_dir,
                    data_file=self._data_file,
                    account=account,
                )
                self._send_json(200, result)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if parsed_path == "/api/import/mbox/reimport-compare":
            try:
                result = reimport_and_compare(
                    repo_root=self._repo_root,
                    rules_dir=self._rules_dir,
                    data_file=self._data_file,
                )
                self._send_json(200, result)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if parsed_path == "/api/database/reset":
            try:
                body = self._read_json_body()
                if str(body.get("confirm") or "").strip().upper() != "RESET":
                    raise ValueError('Type "RESET" in the confirmation field to delete derived database files.')
                clear_decisions = bool(body.get("clear_decisions", False))
                result = reset_derived_database(
                    repo_root=self._repo_root,
                    clear_decisions=clear_decisions,
                )
                self._send_json(200, result)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if parsed_path == "/api/graph/rebuild":
            try:
                parsed_dir = self._repo_root / "data" / "parsed"
                state_dir = self._repo_root / "data" / "state"
                curated_dir = self._data_file.parent
                summary = build_curated(
                    parsed_dir=parsed_dir,
                    state_dir=state_dir,
                    out_dir=curated_dir,
                    rules_dir=self._rules_dir,
                    dataset_mode="local_private",
                )
                index_stats = build_sqlite_index(parsed_dir, curated_dir, state_dir / "prm.sqlite")
                self._send_json(200, {"summary": summary, "index": index_stats})
            except Exception as exc:
                self._send_json(500, {"error": f"Graph rebuild failed: {exc}"})
            return

        if parsed_path == "/api/sync/dry-run":
            try:
                body = self._read_json_body()
                target = str(body.get("target", "iphone"))
                if target not in {"iphone", "google"}:
                    raise ValueError(f"Unsupported sync target: {target}")
                contacts_path = self._data_file.parent / "contacts" / "master.json"
                if not contacts_path.exists():
                    contacts_path = self._data_file
                sources_path = self._repo_root / "data" / "parsed" / "contacts" / "sources.jsonl"
                out_dir = self._data_file.parent / "sync"
                report = export_dry_run_sync(
                    contacts_path=contacts_path,
                    sources_path=sources_path,
                    out_dir=out_dir,
                    rules_dir=self._rules_dir,
                    target=target,
                )
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            except FileNotFoundError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            self._send_json(200, report)
            return

        self._send_json(404, {"error": "Unknown API endpoint"})


class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _snapshot_py_mtimes(scripts_dir: Path) -> dict[str, float]:
    snap: dict[str, float] = {}
    for path in sorted(scripts_dir.glob("*.py")):
        try:
            snap[str(path)] = path.stat().st_mtime
        except OSError:
            continue
    return snap


def run_with_reload(child_args: list[str], scripts_dir: Path) -> int:
    """Supervise serve_local.py and restart the child cleanly when any scripts/*.py changes."""
    env = dict(os.environ)
    env["PRM_RELOAD_WORKER"] = "1"
    last_mtimes = _snapshot_py_mtimes(scripts_dir)

    print(f"[reload] Watching {scripts_dir}/*.py for changes (Ctrl+C to stop).")
    proc = subprocess.Popen([sys.executable, *child_args], env=env)
    try:
        while True:
            time.sleep(0.5)
            current = _snapshot_py_mtimes(scripts_dir)
            if current != last_mtimes:
                changed = [
                    Path(k).name
                    for k, v in current.items()
                    if last_mtimes.get(k) != v
                ]
                last_mtimes = current
                print(f"[reload] Change detected ({', '.join(changed) or 'files'}) — restarting server…")
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                proc = subprocess.Popen([sys.executable, *child_args], env=env)
            elif proc.poll() is not None:
                return proc.returncode or 0
    except KeyboardInterrupt:
        print("\n[reload] Stopping server…")
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PRM web UI on localhost.")
    parser.add_argument("--port", type=int, default=8080, help="Port on 127.0.0.1.")
    parser.add_argument(
        "--local",
        action="store_true",
        help="Shorthand for --data-file data/curated/dataset.json (enables local curation & import).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Auto-restart the backend whenever scripts/*.py changes (pure stdlib watcher).",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=Path("examples/curated/demo-dataset.json"),
        help="Path to dataset JSON (defaults to synthetic demo data).",
    )
    args = parser.parse_args()

    if args.reload and os.environ.get("PRM_RELOAD_WORKER") != "1":
        forwarded = [arg for arg in sys.argv if arg != "--reload"]
        return run_with_reload(forwarded, SCRIPT_DIR)

    repo_root = Path.cwd()
    web_dir = repo_root / "web"
    chosen_data = Path("data/curated/dataset.json") if args.local else args.data_file
    data_file = chosen_data if chosen_data.is_absolute() else (repo_root / chosen_data)
    mode = "synthetic_demo" if "examples" in data_file.parts else "local_private"

    handler = functools.partial(
        PRMRequestHandler,
        directory=str(web_dir),
        data_file=data_file,
        mode=mode,
        repo_root=repo_root,
        rules_dir=repo_root / "rules",
    )

    with ReusableTCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(
            f"PRM UI running at http://127.0.0.1:{args.port} "
            f"(mode: {mode}, writable: {mode == 'local_private'})"
        )
        print("Press Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
