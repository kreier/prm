#!/usr/bin/env python3
"""Incremental, idempotent contact importer (.vcf and .csv) for prm.

Reads contact exports from `data/raw/contacts/` without modifying them,
normalizes emails/phones, deduplicates overlapping exports via SHA-256 file
manifests and deterministic canonical IDs, and writes `sources.jsonl` matching
`schemas/contact-source.schema.json`.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PHONE_CLEAN_RE = re.compile(r"[^\d+]")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_email(value: str) -> str:
    return value.strip().lower()


def normalize_phone_display(value: str) -> str:
    return " ".join(value.strip().split())


def normalize_phone_key(value: str) -> str:
    cleaned = PHONE_CLEAN_RE.sub("", value.strip())
    if cleaned.startswith("00") and len(cleaned) > 4:
        cleaned = "+" + cleaned[2:]
    return cleaned


def infer_source_system(path: Path) -> str:
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix == ".vcf":
        if "iphone" in name or "icloud" in name or "apple" in name:
            return "iphone_vcard"
        return "vcard"
    if suffix == ".csv":
        if "google" in name:
            return "google_csv"
        if "iphone" in name or "icloud" in name or "apple" in name:
            return "iphone_csv"
        return "csv"
    return "other"


def unescape_vcard_value(value: str) -> str:
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def unfold_vcard_lines(raw_text: str) -> list[str]:
    unfolded: list[str] = []
    for line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def parse_vcard_file(path: Path) -> list[dict[str, Any]]:
    raw_text = path.read_text(encoding="utf-8", errors="replace")
    lines = unfold_vcard_lines(raw_text)
    cards: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper == "BEGIN:VCARD":
            current = {
                "external_uid": None,
                "display_name": "",
                "structured_name": "",
                "emails": [],
                "phones": [],
                "organization": "",
                "role": "",
                "location": "",
                "notes": "",
            }
            continue
        if upper == "END:VCARD":
            if current is not None:
                if not current["display_name"]:
                    current["display_name"] = current["structured_name"] or (
                        current["emails"][0] if current["emails"] else "Unnamed Contact"
                    )
                current.pop("structured_name", None)
                cards.append(current)
                current = None
            continue
        if current is None or ":" not in line:
            continue

        left, raw_value = line.split(":", 1)
        prop_name = left.split(";", 1)[0].strip().upper()
        # Handle Apple/item1.EMAIL style prefixes
        if "." in prop_name:
            prop_name = prop_name.split(".", 1)[1]
        value = unescape_vcard_value(raw_value)
        if not value:
            continue

        if prop_name == "UID":
            current["external_uid"] = value
        elif prop_name == "FN":
            current["display_name"] = value
        elif prop_name == "N":
            parts = [p.strip() for p in raw_value.split(";")]
            family = parts[0] if len(parts) > 0 else ""
            given = parts[1] if len(parts) > 1 else ""
            current["structured_name"] = f"{given} {family}".strip()
        elif prop_name == "EMAIL":
            email_norm = normalize_email(value)
            if email_norm and email_norm not in current["emails"]:
                current["emails"].append(email_norm)
        elif prop_name == "TEL":
            phone_disp = normalize_phone_display(value)
            key = normalize_phone_key(phone_disp)
            existing_keys = {normalize_phone_key(p) for p in current["phones"]}
            if phone_disp and key and key not in existing_keys:
                current["phones"].append(phone_disp)
        elif prop_name == "ORG":
            current["organization"] = unescape_vcard_value(raw_value.split(";", 1)[0])
        elif prop_name == "TITLE":
            current["role"] = value
        elif prop_name == "ADR":
            adr_parts = [unescape_vcard_value(p) for p in raw_value.split(";")]
            city = adr_parts[3] if len(adr_parts) > 3 else ""
            region = adr_parts[4] if len(adr_parts) > 4 else ""
            country = adr_parts[6] if len(adr_parts) > 6 else ""
            loc_parts = [p for p in (city, region, country) if p]
            if loc_parts and not current["location"]:
                current["location"] = ", ".join(loc_parts)
        elif prop_name == "NOTE":
            current["notes"] = value

    return cards


def split_multi_value(raw: str) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(":::") if item.strip()]


def parse_csv_file(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return records
        for row in reader:
            lowered = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}

            display_name = (
                lowered.get("name")
                or lowered.get("display_name")
                or f"{lowered.get('given name', '')} {lowered.get('family name', '')}".strip()
                or f"{lowered.get('first name', '')} {lowered.get('last name', '')}".strip()
            )

            emails: list[str] = []
            phones: list[str] = []
            for key, val in lowered.items():
                if not val:
                    continue
                if "e-mail" in key and "value" in key or key in {"email", "emails"}:
                    for item in split_multi_value(val):
                        norm = normalize_email(item)
                        if norm and norm not in emails:
                            emails.append(norm)
                if "phone" in key and "value" in key or key in {"phone", "phones", "tel"}:
                    for item in split_multi_value(val):
                        disp = normalize_phone_display(item)
                        pkey = normalize_phone_key(disp)
                        if disp and pkey and pkey not in {normalize_phone_key(p) for p in phones}:
                            phones.append(disp)

            organization = (
                lowered.get("organization 1 - name")
                or lowered.get("organization")
                or lowered.get("company")
                or ""
            )
            role = (
                lowered.get("organization 1 - title")
                or lowered.get("role")
                or lowered.get("title")
                or ""
            )
            location = (
                lowered.get("address 1 - city")
                or lowered.get("address 1 - formatted")
                or lowered.get("location")
                or lowered.get("city")
                or ""
            )
            notes = lowered.get("notes") or lowered.get("note") or ""
            external_uid = lowered.get("uid") or lowered.get("id") or None

            if not (display_name or emails or phones):
                continue

            records.append(
                {
                    "external_uid": external_uid,
                    "display_name": display_name or (emails[0] if emails else phones[0]),
                    "emails": emails,
                    "phones": phones,
                    "organization": organization,
                    "role": role,
                    "location": location,
                    "notes": notes,
                }
            )
    return records


def compute_contact_canonical_id(source_system: str, item: dict[str, Any]) -> str:
    uid = item.get("external_uid")
    if uid:
        seed = f"{source_system}:uid:{uid.strip().lower()}"
    else:
        seed = json.dumps(
            {
                "source_system": source_system,
                "display_name": item.get("display_name", "").strip().lower(),
                "emails": sorted(item.get("emails", [])),
                "phones": sorted(normalize_phone_key(p) for p in item.get("phones", [])),
            },
            sort_keys=True,
        )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def load_existing_sources(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            records[item["canonical_id"]] = item
    return records


def load_manifest(path: Path) -> dict[str, Any]:
    if path.exists():
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    return {
        "version": 1,
        "channel": "contacts",
        "updated_at": "",
        "total_unique_records": 0,
        "files": {},
    }


def ingest_contacts_directory(
    input_dir: Path,
    output_dir: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    sources_path = output_dir / "sources.jsonl"
    records = load_existing_sources(sources_path)
    manifest = load_manifest(manifest_path)

    candidate_files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".vcf", ".csv"}
    ) if input_dir.exists() else []

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    stats = {
        "files_processed": 0,
        "files_skipped": 0,
        "new_unique_added": 0,
        "duplicates_merged": 0,
        "total_unique_records": len(records),
    }

    for path in candidate_files:
        file_hash = sha256_file(path)
        file_key = path.name
        existing_meta = manifest["files"].get(file_key)
        if existing_meta and existing_meta.get("sha256") == file_hash:
            stats["files_skipped"] += 1
            continue

        source_system = infer_source_system(path)
        parsed = parse_vcard_file(path) if path.suffix.lower() == ".vcf" else parse_csv_file(path)
        new_added = 0
        dupes_merged = 0

        for idx, item in enumerate(parsed):
            canonical_id = compute_contact_canonical_id(source_system, item)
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

            records[canonical_id] = {
                "canonical_id": canonical_id,
                "source_system": source_system,
                "external_uid": item.get("external_uid"),
                "display_name": item.get("display_name", ""),
                "emails": item.get("emails", []),
                "phones": item.get("phones", []),
                "organization": item.get("organization", ""),
                "role": item.get("role", ""),
                "location": item.get("location", ""),
                "notes": item.get("notes", ""),
                "sources": [source_ref],
            }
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

    ordered = sorted(
        records.values(),
        key=lambda r: (r["source_system"], r["display_name"].lower(), r["canonical_id"]),
    )
    with sources_path.open("w", encoding="utf-8") as handle:
        for item in ordered:
            handle.write(json.dumps(item, sort_keys=True) + "\n")

    manifest["updated_at"] = now_iso
    manifest["total_unique_records"] = len(ordered)
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")

    stats["total_unique_records"] = len(ordered)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Incrementally import .vcf and .csv contact exports into normalized JSONL."
    )
    parser.add_argument("--input-dir", type=Path, default=Path("data/raw/contacts"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/parsed/contacts"))
    parser.add_argument("--manifest", type=Path, default=Path("data/state/contacts-manifest.json"))
    args = parser.parse_args()

    stats = ingest_contacts_directory(args.input_dir, args.output_dir, args.manifest)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
