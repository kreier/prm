#!/usr/bin/env python3
"""Metadata-only photo sidecar importer for prm (ADR-0006).

Reads JSON/JSONL sidecars exported by local photo managers (PRM-normalized,
Immich, Apple Photos, digiKam) without touching raw image binaries or face
embedding vectors. Coarsens GPS coordinates to ~1 km (2 decimals) by default.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _coarse_coord(val: Any, decimals: int = 2) -> float | None:
    if val is None or val == "":
        return None
    try:
        return round(float(val), decimals)
    except (TypeError, ValueError):
        return None


def _normalize_timestamp(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        return text


def normalize_photo_item(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize PRM, Immich-style, or generic photo sidecar metadata."""
    exif = item.get("exifInfo") if isinstance(item.get("exifInfo"), dict) else {}

    photo_id = str(item.get("photo_id") or item.get("id") or item.get("filename") or "").strip()
    captured_at = _normalize_timestamp(
        item.get("captured_at")
        or item.get("fileCreatedAt")
        or exif.get("dateTimeOriginal")
        or item.get("date")
        or item.get("timestamp")
    )
    if not photo_id or not captured_at:
        return None

    loc_raw = item.get("location") if isinstance(item.get("location"), dict) else {}
    label_parts = [
        p for p in (
            loc_raw.get("label") or exif.get("city") or item.get("city"),
            exif.get("country") or item.get("country") if not loc_raw.get("label") else None,
        )
        if p
    ]
    label = ", ".join(str(p).strip() for p in label_parts if str(p).strip())
    lat_coarse = _coarse_coord(
        loc_raw.get("lat_coarse")
        if "lat_coarse" in loc_raw
        else (loc_raw.get("lat") if "lat" in loc_raw else (exif.get("latitude") if "latitude" in exif else item.get("lat")))
    )
    lon_coarse = _coarse_coord(
        loc_raw.get("lon_coarse")
        if "lon_coarse" in loc_raw
        else (loc_raw.get("lon") if "lon" in loc_raw else (exif.get("longitude") if "longitude" in exif else item.get("lon")))
    )

    location: dict[str, Any] = {}
    if label:
        location["label"] = label
    if loc_raw.get("geohash"):
        location["geohash"] = str(loc_raw["geohash"])
    if lat_coarse is not None:
        location["lat_coarse"] = lat_coarse
    if lon_coarse is not None:
        location["lon_coarse"] = lon_coarse

    raw_people = item.get("person_clusters") or item.get("people") or item.get("faces") or []
    clusters: list[dict[str, Any]] = []
    for p in raw_people:
        if not isinstance(p, dict):
            continue
        cluster_id = str(p.get("cluster_id") or p.get("id") or "").strip()
        if not cluster_id:
            continue
        entry: dict[str, Any] = {"cluster_id": cluster_id}
        if p.get("contact_id"):
            entry["contact_id"] = str(p["contact_id"])
        if p.get("name"):
            entry["name"] = str(p["name"]).strip()
        if p.get("confidence") is not None:
            try:
                conf = float(p["confidence"])
                entry["confidence"] = round(max(0.0, min(1.0, conf)), 3)
            except (TypeError, ValueError):
                pass
        clusters.append(entry)

    result: dict[str, Any] = {
        "photo_id": photo_id,
        "captured_at": captured_at,
        "person_clusters": clusters,
    }
    if location:
        result["location"] = location
    if item.get("event_group"):
        result["event_group"] = str(item["event_group"])
    return result


def _load_existing(path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            obj = json.loads(line)
            records[obj["photo_id"]] = obj
    return records


def ingest_photos_directory(
    input_dir: Path,
    output_dir: Path,
    manifest_path: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    events_path = output_dir / "events.jsonl"
    records = _load_existing(events_path)
    manifest: dict[str, Any] = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {
            "version": 1,
            "channel": "photo",
            "updated_at": "",
            "total_unique_records": 0,
            "files": {},
        }
    )

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    stats = {
        "files_processed": 0,
        "files_skipped": 0,
        "new_unique_added": 0,
        "duplicates_merged": 0,
        "total_unique_records": len(records),
    }

    files = sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".json", ".jsonl"}
    ) if input_dir.exists() else []

    for path in files:
        file_hash = sha256_file(path)
        file_key = path.name
        existing_meta = manifest["files"].get(file_key)
        if existing_meta and existing_meta.get("sha256") == file_hash:
            stats["files_skipped"] += 1
            continue

        raw_items: list[dict[str, Any]] = []
        if path.suffix.lower() == ".json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                raw_items = [x for x in payload if isinstance(x, dict)]
            elif isinstance(payload, dict):
                candidate = payload.get("events") or payload.get("photos") or [payload]
                raw_items = [x for x in candidate if isinstance(x, dict)]
        else:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        raw_items.append(obj)

        new_added = 0
        dupes_merged = 0
        for item in raw_items:
            norm = normalize_photo_item(item)
            if not norm:
                continue
            pid = norm["photo_id"]
            if pid in records:
                dupes_merged += 1
                continue
            records[pid] = norm
            new_added += 1

        manifest["files"][file_key] = {
            "sha256": file_hash,
            "size_bytes": path.stat().st_size,
            "messages_seen": len(raw_items),
            "new_unique_added": new_added,
            "duplicates_merged": dupes_merged,
            "ingested_at": now_iso,
        }
        stats["files_processed"] += 1
        stats["new_unique_added"] += new_added
        stats["duplicates_merged"] += dupes_merged

    ordered = sorted(records.values(), key=lambda r: (r.get("captured_at") or "", r["photo_id"]))
    with events_path.open("w", encoding="utf-8") as handle:
        for obj in ordered:
            handle.write(json.dumps(obj, sort_keys=True) + "\n")

    manifest["updated_at"] = now_iso
    manifest["total_unique_records"] = len(ordered)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    stats["total_unique_records"] = len(ordered)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Import metadata-only photo sidecars into normalized events.jsonl."
    )
    parser.add_argument("--input-dir", type=Path, default=Path("data/raw/photos"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/parsed/photos"))
    parser.add_argument("--manifest", type=Path, default=Path("data/state/photos-manifest.json"))
    args = parser.parse_args()

    stats = ingest_photos_directory(args.input_dir, args.output_dir, args.manifest)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
