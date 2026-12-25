#!/usr/bin/env python3
"""Incremental, idempotent MBOX -> JSONL importer for prm.

Reads one or more `.mbox` archives from an input directory without modifying
them, deduplicates overlapping backups using normalized Message-ID (with a
SHA-256 content-fingerprint fallback), tracks every source archive in a
`sources[]` provenance list, and writes normalized JSONL plus an ingestion
manifest.
"""

from __future__ import annotations

import argparse
import email.header
import email.utils
import hashlib
import json
import mailbox
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SKIP_NON_MBOX_SUFFIXES = {
    ".msf",
    ".md",
    ".json",
    ".jsonl",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".db-wal",
    ".db-shm",
    ".duckdb",
    ".zip",
    ".gz",
    ".tar",
    ".idx",
    ".plist",
    ".csv",
    ".vcf",
    ".vcard",
    ".eml",
    ".emlx",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".heic",
    ".pdf",
    ".py",
    ".js",
    ".html",
    ".css",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_mbox_file(path: Path, *, allow_header_sniff: bool = True) -> bool:
    """Return True if path is a .mbox archive or starts with an mbox `From ` line."""
    if not path.is_file():
        return False
    if path.name.startswith("."):
        return False
    suffix = path.suffix.lower()
    if suffix == ".mbox":
        return True
    if not allow_header_sniff or suffix in SKIP_NON_MBOX_SUFFIXES:
        return False
    try:
        with path.open("rb") as handle:
            for _ in range(8):
                line = handle.readline(4096)
                if not line:
                    return False
                if line.strip() == b"":
                    continue
                return line.startswith(b"From ")
    except OSError:
        return False
    return False


def discover_mbox_files(input_dir: Path) -> list[Path]:
    """Recursively discover `.mbox` and extensionless mbox archives without modifying them."""
    return sorted(p for p in input_dir.rglob("*") if is_mbox_file(p))


def decode_header_value(raw: Any) -> str:
    if raw is None:
        return ""
    parts = email.header.decode_header(str(raw))
    decoded: list[str] = []
    for chunk, charset in parts:
        if isinstance(chunk, bytes):
            encoding = charset or "utf-8"
            try:
                decoded.append(chunk.decode(encoding, errors="replace"))
            except LookupError:
                decoded.append(chunk.decode("utf-8", errors="replace"))
        else:
            decoded.append(chunk)
    return "".join(decoded).strip()


def normalize_addresses(raw_values: list[str]) -> list[str]:
    addresses = email.utils.getaddresses(raw_values)
    normalized: list[str] = []
    for _, addr in addresses:
        cleaned = addr.strip().lower()
        if cleaned and cleaned not in normalized:
            normalized.append(cleaned)
    return normalized


def normalize_message_id(raw_msg_id: str) -> str | None:
    cleaned = raw_msg_id.strip().lower()
    if cleaned.startswith("<") and cleaned.endswith(">"):
        cleaned = cleaned[1:-1].strip()
    return cleaned or None


def extract_body_and_attachments(message: mailbox.mboxMessage) -> tuple[str, int]:
    body_parts: list[str] = []
    attachment_count = 0

    if message.is_multipart():
        for part in message.walk():
            disposition = (part.get_content_disposition() or "").lower()
            content_type = part.get_content_type()
            if disposition == "attachment":
                attachment_count += 1
                continue
            if content_type == "text/plain" and disposition != "attachment":
                payload = part.get_payload(decode=True)
                if isinstance(payload, bytes):
                    charset = part.get_content_charset() or "utf-8"
                    try:
                        body_parts.append(payload.decode(charset, errors="replace"))
                    except LookupError:
                        body_parts.append(payload.decode("utf-8", errors="replace"))
    else:
        payload = message.get_payload(decode=True)
        if isinstance(payload, bytes):
            charset = message.get_content_charset() or "utf-8"
            try:
                body_parts.append(payload.decode(charset, errors="replace"))
            except LookupError:
                body_parts.append(payload.decode("utf-8", errors="replace"))
        elif isinstance(payload, str):
            body_parts.append(payload)

    body = "\n".join(body_parts).strip()
    return body, attachment_count


def parse_timestamp(raw_date: str) -> str | None:
    if not raw_date:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
    except (TypeError, ValueError, IndexError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def compute_canonical_id(
    message_id: str | None,
    timestamp: str | None,
    from_addrs: list[str],
    to_addrs: list[str],
    subject: str,
    body_excerpt: str,
) -> str:
    if message_id:
        seed = f"msgid:{message_id}"
    else:
        seed = json.dumps(
            {
                "timestamp": timestamp or "",
                "from": sorted(from_addrs),
                "to": sorted(to_addrs),
                "subject": subject.strip().lower(),
                "excerpt": body_excerpt[:160].strip().lower(),
            },
            sort_keys=True,
        )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def load_existing_records(messages_path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not messages_path.exists():
        return records
    with messages_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            records[item["canonical_id"]] = item
    return records


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return {
        "version": 1,
        "channel": "email",
        "updated_at": "",
        "total_unique_records": 0,
        "files": {},
    }


def ingest_mbox_directory(
    input_dir: Path,
    output_dir: Path,
    manifest_path: Path,
    snippet_max_chars: int = 240,
    include_body: bool = False,
    account: str | None = None,
    only_files: list[Path] | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    messages_path = output_dir / "messages.jsonl"
    records = load_existing_records(messages_path)
    manifest = load_manifest(manifest_path)

    if only_files is not None:
        mbox_files = sorted(p for p in only_files if is_mbox_file(p))
    else:
        mbox_files = discover_mbox_files(input_dir)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    stats = {
        "files_processed": 0,
        "files_skipped": 0,
        "new_unique_added": 0,
        "duplicates_merged": 0,
        "total_unique_records": len(records),
        "processed_files": [],
        "skipped_files": [],
    }

    for mbox_path in mbox_files:
        file_hash = sha256_file(mbox_path)
        try:
            file_key = mbox_path.relative_to(input_dir).as_posix()
        except ValueError:
            file_key = mbox_path.name
        existing_file_meta = manifest["files"].get(file_key)

        if existing_file_meta and existing_file_meta.get("sha256") == file_hash:
            stats["files_skipped"] += 1
            stats["skipped_files"].append(file_key)
            continue

        file_account = (account or "").strip()
        if not file_account and mbox_path.parent != input_dir:
            try:
                file_account = mbox_path.parent.relative_to(input_dir).as_posix()
            except ValueError:
                file_account = ""

        messages_seen = 0
        new_added = 0
        dupes_merged = 0

        box = mailbox.mbox(str(mbox_path))
        try:
            for idx, msg in enumerate(box):
                messages_seen += 1
                raw_msg_id = decode_header_value(msg.get("Message-ID"))
                norm_msg_id = normalize_message_id(raw_msg_id)
                from_addrs = normalize_addresses(msg.get_all("From", []))
                to_addrs = normalize_addresses(msg.get_all("To", []))
                cc_addrs = normalize_addresses(msg.get_all("Cc", []))
                subject = decode_header_value(msg.get("Subject"))
                timestamp = parse_timestamp(decode_header_value(msg.get("Date")))
                body, attachment_count = extract_body_and_attachments(msg)
                compact_body = " ".join(body.split())
                snippet = compact_body[:snippet_max_chars]
                body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()

                canonical_id = compute_canonical_id(
                    norm_msg_id,
                    timestamp,
                    from_addrs,
                    to_addrs,
                    subject,
                    compact_body,
                )

                source_ref: dict[str, Any] = {
                    "file": file_key,
                    "file_sha256": file_hash,
                    "index": idx,
                }
                if file_account:
                    source_ref["account"] = file_account

                if canonical_id in records:
                    existing_sources = records[canonical_id].setdefault("sources", [])
                    already_recorded = any(
                        s.get("file") == file_key and s.get("file_sha256") == file_hash
                        for s in existing_sources
                    )
                    if not already_recorded:
                        existing_sources.append(source_ref)
                    dupes_merged += 1
                    continue

                participants = sorted(set(from_addrs + to_addrs + cc_addrs))
                record: dict[str, Any] = {
                    "canonical_id": canonical_id,
                    "channel": "email",
                    "message_id": norm_msg_id,
                    "timestamp": timestamp,
                    "from": from_addrs[0] if from_addrs else "",
                    "to": to_addrs,
                    "cc": cc_addrs,
                    "participants": participants,
                    "subject": subject,
                    "snippet": snippet,
                    "body_sha256": body_hash,
                    "attachment_count": attachment_count,
                    "sources": [source_ref],
                }
                if include_body:
                    record["body"] = body

                records[canonical_id] = record
                new_added += 1
        finally:
            box.close()

        manifest_entry: dict[str, Any] = {
            "sha256": file_hash,
            "size_bytes": mbox_path.stat().st_size,
            "messages_seen": messages_seen,
            "new_unique_added": new_added,
            "duplicates_merged": dupes_merged,
            "ingested_at": now_iso,
        }
        if file_account:
            manifest_entry["account"] = file_account
        manifest["files"][file_key] = manifest_entry
        stats["files_processed"] += 1
        stats["processed_files"].append(file_key)
        stats["new_unique_added"] += new_added
        stats["duplicates_merged"] += dupes_merged

    ordered_records = sorted(
        records.values(),
        key=lambda r: (r.get("timestamp") or "", r["canonical_id"]),
    )
    with messages_path.open("w", encoding="utf-8") as handle:
        for record in ordered_records:
            handle.write(json.dumps(record, sort_keys=True) + "\n")

    manifest["updated_at"] = now_iso
    manifest["total_unique_records"] = len(ordered_records)
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")

    stats["total_unique_records"] = len(ordered_records)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Incrementally convert one or more .mbox backups to deduplicated JSONL."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/raw/email"),
        help="Directory containing immutable .mbox backup files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/parsed/email"),
        help="Directory to write messages.jsonl.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/state/email-manifest.json"),
        help="Path to the incremental ingestion manifest JSON.",
    )
    parser.add_argument(
        "--snippet-max-chars",
        type=int,
        default=240,
        help="Maximum characters to keep in the message snippet.",
    )
    parser.add_argument(
        "--include-body",
        action="store_true",
        help="Store full plain-text body locally in messages.jsonl.",
    )
    parser.add_argument(
        "--account",
        type=str,
        default=None,
        help="Optional account label or legacy email tag stored as provenance.",
    )
    args = parser.parse_args()

    if not args.input_dir.exists():
        print(f"Input directory does not exist: {args.input_dir}")
        return 1

    stats = ingest_mbox_directory(
        input_dir=args.input_dir,
        output_dir=args.output_dir,
        manifest_path=args.manifest,
        snippet_max_chars=args.snippet_max_chars,
        include_body=args.include_body,
        account=args.account,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
