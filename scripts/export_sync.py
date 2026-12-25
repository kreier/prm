#!/usr/bin/env python3
"""Dry-run selective contact sync exporter for prm (ADR-0005).

Reads curated master contacts and baseline `iphone_vcard` source records,
enforces strict opt-in target gating (`status == "curated"` AND `"iphone"` in
`sync_targets`), protects `never_overwrite_fields`, and writes:
- `<out_dir>/<target>-diff.json` (matches `schemas/sync-report.schema.json`)
- `<out_dir>/<target>-export.vcf` (clean vCard 3.0 export for opted-in contacts)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from import_contacts import normalize_phone_key  # noqa: E402
from rules_loader import load_rule_set  # noqa: E402


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def _escape_vcard(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _format_n_field(contact: dict[str, Any]) -> str:
    family = (contact.get("family_name") or "").strip()
    given = (contact.get("given_name") or "").strip()
    middle = (contact.get("middle_name") or "").strip()
    if family or given or middle:
        return f"{_escape_vcard(family)};{_escape_vcard(given)};{_escape_vcard(middle)};;"

    display_name = contact.get("display_name", "")
    parts = display_name.strip().split()
    if len(parts) >= 2:
        given = " ".join(parts[:-1])
        family = parts[-1]
    elif len(parts) == 1:
        given = parts[0]
        family = ""
    else:
        given, family = "", ""
    return f"{_escape_vcard(family)};{_escape_vcard(given)};;;"


def render_vcard(contact: dict[str, Any], uid: str | None = None, preserved_notes: str = "") -> str:
    lines = ["BEGIN:VCARD", "VERSION:3.0"]
    if uid:
        lines.append(f"UID:{_escape_vcard(uid)}")
    name = contact.get("display_name", "Unnamed Contact")
    lines.append(f"FN:{_escape_vcard(name)}")
    lines.append(f"N:{_format_n_field(contact)}")
    if contact.get("nickname"):
        lines.append(f"NICKNAME:{_escape_vcard(contact['nickname'])}")

    for em in contact.get("emails") or []:
        lines.append(f"EMAIL;TYPE=INTERNET:{em.strip()}")
    for ph in contact.get("phones") or []:
        lines.append(f"TEL;TYPE=CELL:{ph.strip()}")
    if contact.get("organization"):
        lines.append(f"ORG:{_escape_vcard(contact['organization'])}")
    if contact.get("role"):
        lines.append(f"TITLE:{_escape_vcard(contact['role'])}")
    if contact.get("location"):
        lines.append(f"ADR;TYPE=HOME:;;;{_escape_vcard(contact['location'])};;;")
    if preserved_notes:
        lines.append(f"NOTE:{_escape_vcard(preserved_notes)}")
    lines.append("END:VCARD")
    return "\n".join(lines) + "\n"


def _match_baseline_record(
    contact: dict[str, Any],
    baseline_by_email: dict[str, dict[str, Any]],
    baseline_by_phone: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    for em in contact.get("emails") or []:
        hit = baseline_by_email.get(em.strip().lower())
        if hit is not None:
            return hit
    for ph in contact.get("phones") or []:
        key = normalize_phone_key(ph)
        if key and key in baseline_by_phone:
            return baseline_by_phone[key]
    return None


def compute_sync_diff(
    contacts: list[dict[str, Any]],
    source_records: list[dict[str, Any]],
    sync_rules: dict[str, Any],
    target: str = "iphone",
) -> tuple[dict[str, Any], str]:
    target_cfg = sync_rules.get("targets", {}).get(target, {})
    require_status = target_cfg.get("require_status", "curated")
    opt_in_tag = target_cfg.get("require_explicit_opt_in_tag", target)
    never_overwrite = list(target_cfg.get("never_overwrite_fields", ["notes", "birthday", "nickname"]))
    mode = target_cfg.get("mode", "dry_run_vcard")
    baseline_system = "iphone_vcard" if target == "iphone" else "google_csv"

    baseline_by_email: dict[str, dict[str, Any]] = {}
    baseline_by_phone: dict[str, dict[str, Any]] = {}
    for rec in source_records:
        if rec.get("source_system") != baseline_system:
            continue
        for em in rec.get("emails") or []:
            baseline_by_email[em.strip().lower()] = rec
        for ph in rec.get("phones") or []:
            key = normalize_phone_key(ph)
            if key:
                baseline_by_phone[key] = rec

    to_add: list[dict[str, Any]] = []
    to_update: list[dict[str, Any]] = []
    unchanged: list[dict[str, Any]] = []
    held_back: list[dict[str, Any]] = []
    blocked_conflicts: list[dict[str, Any]] = []
    vcard_chunks: list[str] = []

    for c in contacts:
        cid = c.get("id", "")
        name = c.get("display_name", cid)
        status = c.get("status", "discovered")
        targets = c.get("sync_targets") or []

        if status == "ignored":
            continue

        opted_in = status == require_status and opt_in_tag in targets
        if not opted_in:
            reason = (
                f"Status is '{status}' (requires '{require_status}')"
                if status != require_status
                else f"Not explicitly opted in to '{opt_in_tag}'"
            )
            held_back.append(
                {
                    "contact_id": cid,
                    "display_name": name,
                    "status": status,
                    "reason": reason,
                }
            )
            continue

        conflicts = c.get("conflicts") or []
        baseline = _match_baseline_record(c, baseline_by_email, baseline_by_phone)

        if conflicts:
            blocked_conflicts.append(
                {
                    "contact_id": cid,
                    "display_name": name,
                    "conflicts": conflicts,
                }
            )
            continue

        if baseline is None:
            to_add.append(
                {
                    "contact_id": cid,
                    "display_name": name,
                    "emails": sorted(c.get("emails") or []),
                    "phones": list(c.get("phones") or []),
                }
            )
            vcard_chunks.append(render_vcard(c, uid=f"prm-{cid}"))
            continue

        # Compute field-level diff against baseline iPhone vCard
        base_emails = {em.strip().lower() for em in baseline.get("emails") or []}
        cur_emails = {em.strip().lower() for em in c.get("emails") or []}
        added_emails = sorted(cur_emails - base_emails)

        base_phone_keys = {normalize_phone_key(ph) for ph in baseline.get("phones") or [] if ph}
        added_phones = [
            ph for ph in (c.get("phones") or []) if normalize_phone_key(ph) not in base_phone_keys
        ]

        changes: dict[str, Any] = {}
        if added_emails:
            changes["added_emails"] = added_emails
        if added_phones:
            changes["added_phones"] = added_phones

        for field in ("organization", "role", "location"):
            old_val = (baseline.get(field) or "").strip()
            new_val = (c.get(field) or "").strip()
            if new_val and new_val != old_val:
                changes[field] = {"from": old_val, "to": new_val}

        skipped_protected = [
            f for f in never_overwrite if (baseline.get(f) or "").strip()
        ]

        if changes:
            to_update.append(
                {
                    "contact_id": cid,
                    "display_name": name,
                    "changes": changes,
                    "skipped_protected_fields": skipped_protected,
                }
            )
        else:
            unchanged.append({"contact_id": cid, "display_name": name})

        vcard_chunks.append(
            render_vcard(
                c,
                uid=baseline.get("external_uid") or f"prm-{cid}",
                preserved_notes=(baseline.get("notes") or "").strip(),
            )
        )

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    report = {
        "version": 1,
        "target": target,
        "mode": mode,
        "generated_at": now_iso,
        "export_file": f"{target}-export.vcf",
        "never_overwrite_fields": never_overwrite,
        "counts": {
            "to_add": len(to_add),
            "to_update": len(to_update),
            "unchanged": len(unchanged),
            "held_back": len(held_back),
            "blocked_conflicts": len(blocked_conflicts),
        },
        "to_add": to_add,
        "to_update": to_update,
        "unchanged": unchanged,
        "held_back": held_back,
        "blocked_conflicts": blocked_conflicts,
    }
    return report, "\n".join(vcard_chunks)


def export_dry_run_sync(
    contacts_path: Path,
    sources_path: Path,
    out_dir: Path,
    rules_dir: Path | None = None,
    target: str = "iphone",
) -> dict[str, Any]:
    raw_contacts = json.loads(contacts_path.read_text(encoding="utf-8"))
    contacts = raw_contacts.get("contacts", []) if isinstance(raw_contacts, dict) else raw_contacts
    sources = _read_jsonl(sources_path)
    sync_rules = load_rule_set("contact_sync", rules_dir)

    report, vcard_text = compute_sync_diff(contacts, sources, sync_rules, target=target)
    out_dir.mkdir(parents=True, exist_ok=True)
    diff_path = out_dir / f"{target}-diff.json"
    vcf_path = out_dir / f"{target}-export.vcf"

    diff_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    vcf_path.write_text(vcard_text, encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a dry-run selective sync diff and clean vCard export."
    )
    parser.add_argument("--contacts", type=Path, default=Path("data/curated/contacts/master.json"))
    parser.add_argument("--sources", type=Path, default=Path("data/parsed/contacts/sources.jsonl"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/curated/sync"))
    parser.add_argument("--rules-dir", type=Path, default=Path("rules"))
    parser.add_argument("--target", choices=("iphone", "google"), default="iphone")
    args = parser.parse_args()

    if not args.contacts.exists():
        print(f"Contacts file not found: {args.contacts}", file=sys.stderr)
        return 1

    report = export_dry_run_sync(
        contacts_path=args.contacts,
        sources_path=args.sources,
        out_dir=args.out_dir,
        rules_dir=args.rules_dir,
        target=args.target,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
