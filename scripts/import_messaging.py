#!/usr/bin/env python3
"""Adapter-per-platform messaging importer for WhatsApp, Viber, and Zalo (ADR-0007).

Reads unmodified exports from `data/raw/messaging/<platform>/`, strips binary
attachments (recording counts only), normalizes timestamps and phone keys,
deduplicates overlapping backups via SHA-256 manifests and deterministic
canonical IDs, and emits JSONL matching `schemas/interaction.schema.json`.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from import_contacts import normalize_phone_key  # noqa: E402

# iOS style: [2026-01-08, 10:15:30] Sender: Message
# or [08/01/2026, 10:15:30] Sender: Message
WA_IOS_RE = re.compile(
    r"^\[(\d{1,4}[./-]\d{1,2}[./-]\d{1,4}),?\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APMapm]{2})?)\]\s+([^:]+?):\s?(.*)$"
)
# Android style: 08/01/2026, 10:15 - Sender: Message
WA_ANDROID_RE = re.compile(
    r"^(\d{1,4}[./-]\d{1,2}[./-]\d{1,4}),?\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APMapm]{2})?)\s+-\s+([^:]+?):\s?(.*)$"
)
WA_SYSTEM_FRAGMENTS = (
    "end-to-end encrypted",
    "created group",
    "added you",
    "changed the subject",
    "security code changed",
)
WA_ATTACHMENT_MARKERS = ("<media omitted>", "(file attached)", "image omitted", "video omitted", "audio omitted")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_timestamp(raw: str) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    # ISO-8601 first
    iso_candidate = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        pass

    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
    )
    cleaned = text.replace(",", "")
    for fmt in formats:
        try:
            dt = datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
            return dt.isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return None


def compute_message_id(
    channel: str,
    timestamp: str | None,
    sender: str,
    body_excerpt: str,
    external_id: str | None = None,
) -> str:
    if external_id:
        seed = f"{channel}:ext:{external_id.strip().lower()}"
    else:
        seed = json.dumps(
            {
                "channel": channel,
                "timestamp": timestamp or "",
                "sender": sender.strip().lower(),
                "excerpt": body_excerpt[:160].strip().lower(),
            },
            sort_keys=True,
        )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _parse_whatsapp_text(text: str) -> list[dict[str, Any]]:
    raw_messages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        match = WA_IOS_RE.match(line) or WA_ANDROID_RE.match(line)
        if match:
            if current is not None:
                raw_messages.append(current)
            date_part, time_part, sender, body = match.groups()
            current = {
                "timestamp": normalize_timestamp(f"{date_part} {time_part}"),
                "sender": sender.strip(),
                "text": body,
            }
        elif current is not None:
            current["text"] += "\n" + line

    if current is not None:
        raw_messages.append(current)

    # Collect chat-level human participants excluding system notices
    filtered: list[dict[str, Any]] = []
    participants_set: set[str] = set()
    for msg in raw_messages:
        low_text = msg["text"].strip().lower()
        if any(frag in low_text for frag in WA_SYSTEM_FRAGMENTS):
            continue
        participants_set.add(msg["sender"])
        filtered.append(msg)

    chat_participants = sorted(participants_set)
    normalized: list[dict[str, Any]] = []
    for msg in filtered:
        compact = " ".join(msg["text"].split())
        low = compact.lower()
        attachment_count = sum(1 for marker in WA_ATTACHMENT_MARKERS if marker in low)
        normalized.append(
            {
                "external_id": None,
                "timestamp": msg["timestamp"],
                "sender": msg["sender"],
                "participants": chat_participants or [msg["sender"]],
                "text": compact,
                "attachment_count": attachment_count,
            }
        )
    return normalized


def parse_whatsapp_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return _parse_whatsapp_text(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".zip":
        messages: list[dict[str, Any]] = []
        with zipfile.ZipFile(path, "r") as zf:
            # Never extract binary media; read only .txt chat transcripts inside the archive
            txt_names = sorted(n for n in zf.namelist() if n.lower().endswith(".txt"))
            for name in txt_names:
                with zf.open(name, "r") as entry:
                    raw = entry.read().decode("utf-8", errors="replace")
                    messages.extend(_parse_whatsapp_text(raw))
        return messages
    return []


def _split_participants(raw_value: str) -> list[str]:
    if not raw_value:
        return []
    parts = [p.strip() for p in re.split(r"[,;]", raw_value) if p.strip()]
    return parts


def parse_viber_file(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() != ".csv":
        return []
    messages: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return messages
        for row in reader:
            low = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            ts = normalize_timestamp(
                low.get("date") or low.get("timestamp") or low.get("time") or ""
            )
            sender = low.get("sender") or low.get("from") or low.get("name") or ""
            phone = low.get("phone") or low.get("number") or low.get("sender_phone") or ""
            text = " ".join((low.get("message") or low.get("text") or low.get("body") or "").split())
            attachment = low.get("attachment") or low.get("media") or ""
            recipients = _split_participants(low.get("recipients") or low.get("participants") or "")

            sender_id = normalize_phone_key(phone) if phone else sender
            participants = sorted({p for p in (recipients + ([sender] if sender else [])) if p})
            if not participants and sender_id:
                participants = [sender_id]
            if not (sender or phone or text):
                continue

            messages.append(
                {
                    "external_id": low.get("id") or low.get("message_id") or None,
                    "timestamp": ts,
                    "sender": sender or sender_id,
                    "sender_phone": phone,
                    "participants": participants,
                    "text": text,
                    "attachment_count": 1 if attachment else 0,
                }
            )
    return messages


def _normalize_zalo_item(item: dict[str, Any]) -> dict[str, Any] | None:
    low = {str(k).strip().lower(): v for k, v in item.items()}
    ts = normalize_timestamp(str(low.get("timestamp") or low.get("time") or low.get("sent_at") or ""))
    sender = str(low.get("sender_name") or low.get("sender") or low.get("from") or "").strip()
    sender_phone = str(low.get("sender_phone") or low.get("phone") or "").strip()
    raw_text = low.get("text") or low.get("content") or low.get("message") or ""
    text = " ".join(str(raw_text).split())

    raw_participants = low.get("participants")
    if isinstance(raw_participants, list):
        participants = sorted({str(p).strip() for p in raw_participants if str(p).strip()})
    elif isinstance(raw_participants, str):
        participants = sorted(_split_participants(raw_participants))
    else:
        participants = [sender] if sender else ([sender_phone] if sender_phone else [])

    raw_attachments = low.get("attachments")
    if isinstance(raw_attachments, list):
        attachment_count = len(raw_attachments)
    elif isinstance(raw_attachments, int):
        attachment_count = max(0, raw_attachments)
    else:
        attachment_count = 1 if raw_attachments else 0

    if not (sender or sender_phone or text):
        return None

    return {
        "external_id": str(low["id"]) if low.get("id") else None,
        "timestamp": ts,
        "sender": sender or sender_phone,
        "sender_phone": sender_phone,
        "participants": participants,
        "text": text,
        "attachment_count": attachment_count,
    }


def parse_zalo_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    items: list[dict[str, Any]] = []
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw_list = payload.get("messages", []) if isinstance(payload, dict) else payload
        if isinstance(raw_list, list):
            for entry in raw_list:
                if isinstance(entry, dict):
                    norm = _normalize_zalo_item(entry)
                    if norm:
                        items.append(norm)
    elif suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if isinstance(entry, dict):
                norm = _normalize_zalo_item(entry)
                if norm:
                    items.append(norm)
    elif suffix == ".csv":
        with io.StringIO(path.read_text(encoding="utf-8-sig")) as buf:
            for row in csv.DictReader(buf):
                norm = _normalize_zalo_item(row)
                if norm:
                    items.append(norm)
    return items


ADAPTERS = {
    "whatsapp": (parse_whatsapp_file, {".txt", ".zip"}),
    "viber": (parse_viber_file, {".csv"}),
    "zalo": (parse_zalo_file, {".json", ".jsonl", ".csv"}),
}


def _load_jsonl_map(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                obj = json.loads(line)
                records[obj["canonical_id"]] = obj
    return records


def _load_manifest(path: Path, channel: str) -> dict[str, Any]:
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return {
        "version": 1,
        "channel": channel,
        "updated_at": "",
        "total_unique_records": 0,
        "files": {},
    }


def ingest_platform(
    platform: str,
    input_dir: Path,
    output_file: Path,
    manifest_path: Path,
    snippet_max_chars: int = 240,
) -> dict[str, Any]:
    if platform not in ADAPTERS:
        raise ValueError(f"Unsupported messaging platform: {platform}")

    parser_fn, allowed_exts = ADAPTERS[platform]
    output_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    records = _load_jsonl_map(output_file)
    manifest = _load_manifest(manifest_path, platform)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    stats = {
        "platform": platform,
        "files_processed": 0,
        "files_skipped": 0,
        "new_unique_added": 0,
        "duplicates_merged": 0,
        "total_unique_records": len(records),
    }

    files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in allowed_exts
    ) if input_dir.exists() else []

    for path in files:
        file_hash = sha256_file(path)
        file_key = path.name
        existing_meta = manifest["files"].get(file_key)
        if existing_meta and existing_meta.get("sha256") == file_hash:
            stats["files_skipped"] += 1
            continue

        parsed = parser_fn(path)
        new_added = 0
        dupes_merged = 0

        for idx, msg in enumerate(parsed):
            snippet = msg["text"][:snippet_max_chars]
            canonical_id = compute_message_id(
                channel=platform,
                timestamp=msg.get("timestamp"),
                sender=msg.get("sender", ""),
                body_excerpt=msg["text"],
                external_id=msg.get("external_id"),
            )
            source_ref = {
                "file": file_key,
                "file_sha256": file_hash,
                "index": idx,
            }
            if canonical_id in records:
                existing_sources = records[canonical_id].setdefault("sources", [])
                if not any(
                    s.get("file") == file_key and s.get("file_sha256") == file_hash
                    for s in existing_sources
                ):
                    existing_sources.append(source_ref)
                dupes_merged += 1
                continue

            body_sha256 = hashlib.sha256(msg["text"].encode("utf-8")).hexdigest()
            record: dict[str, Any] = {
                "canonical_id": canonical_id,
                "channel": platform,
                "message_id": msg.get("external_id"),
                "timestamp": msg.get("timestamp"),
                "from": msg.get("sender", ""),
                "participants": msg.get("participants", []),
                "snippet": snippet,
                "body_sha256": body_sha256,
                "attachment_count": int(msg.get("attachment_count", 0)),
                "sources": [source_ref],
            }
            if msg.get("sender_phone"):
                record["sender_phone"] = msg["sender_phone"]
            records[canonical_id] = record
            new_added += 1

        manifest["files"][file_key] = {
            "sha256": file_hash,
            "size_bytes": path.stat().st_size,
            "messages_seen": len(parsed),
            "new_unique_added": new_added,
            "duplicates_merged": dupes_merged,
            "ingested_at": now_iso,
        }
        stats["files_processed"] += 1
        stats["new_unique_added"] += new_added
        stats["duplicates_merged"] += dupes_merged

    ordered = sorted(records.values(), key=lambda r: (r.get("timestamp") or "", r["canonical_id"]))
    with output_file.open("w", encoding="utf-8") as handle:
        for obj in ordered:
            handle.write(json.dumps(obj, sort_keys=True) + "\n")

    manifest["updated_at"] = now_iso
    manifest["total_unique_records"] = len(ordered)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    stats["total_unique_records"] = len(ordered)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import WhatsApp, Viber, and Zalo exports into unified interaction JSONL."
    )
    parser.add_argument(
        "--platform",
        choices=("whatsapp", "viber", "zalo", "all"),
        default="all",
    )
    parser.add_argument("--raw-base", type=Path, default=Path("data/raw/messaging"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/parsed/messaging"))
    parser.add_argument("--state-dir", type=Path, default=Path("data/state"))
    args = parser.parse_args()

    platforms = ["whatsapp", "viber", "zalo"] if args.platform == "all" else [args.platform]
    results = []
    for plat in platforms:
        results.append(
            ingest_platform(
                platform=plat,
                input_dir=args.raw_base / plat,
                output_file=args.output_dir / f"{plat}.jsonl",
                manifest_path=args.state_dir / f"messaging-{plat}-manifest.json",
            )
        )
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
