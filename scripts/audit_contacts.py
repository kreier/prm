#!/usr/bin/env python3
"""Duplicate, stale-field, and mistake detector for curated PRM contacts.

Inspects curated master contacts without modifying any files and reports:
- malformed email addresses
- missing country code / invalid-length phone numbers
- exact duplicate email or phone across separate records
- fuzzy duplicate name proposals (never auto-merged)
- unresolved cross-source conflicts
- stale or contact-info-missing curated records
"""

from __future__ import annotations

import argparse
import difflib
import itertools
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from import_contacts import normalize_phone_key  # noqa: E402
from rules_loader import load_rule_set  # noqa: E402

EMAIL_VALID_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _digits_only(phone: str) -> str:
    return re.sub(r"\D", "", phone)


def audit_contacts(
    contacts: list[dict[str, Any]],
    curation_rules: dict[str, Any] | None = None,
    reference_date: datetime | None = None,
) -> dict[str, Any]:
    rules = curation_rules or {}
    res_cfg = rules.get("entity_resolution", {})
    warmth_cfg = rules.get("warmth_windows_days", {})

    fuzzy_threshold = float(res_cfg.get("fuzzy_name_threshold_for_suggestion", 0.86))
    stale_days = int(warmth_cfg.get("medium", 120))
    ref_dt = reference_date or datetime.now(timezone.utc)

    findings: list[dict[str, Any]] = []
    email_seen: dict[str, list[dict[str, Any]]] = {}
    phone_seen: dict[str, list[dict[str, Any]]] = {}

    active_contacts = [c for c in contacts if c.get("status") != "ignored"]

    for c in active_contacts:
        cid = c.get("id", "")
        name = c.get("display_name", cid)
        status = c.get("status", "")
        emails = c.get("emails") or []
        phones = c.get("phones") or []

        # Missing reachability on curated contacts
        if status == "curated" and not emails and not phones:
            findings.append(
                {
                    "severity": "warning",
                    "code": "missing_contact_info",
                    "contact_ids": [cid],
                    "message": f"{name} is curated but has no email or phone number.",
                }
            )

        # Email format checks + duplicate tracking
        for em in emails:
            cleaned = str(em).strip()
            if not EMAIL_VALID_RE.match(cleaned) or ".." in cleaned:
                findings.append(
                    {
                        "severity": "error",
                        "code": "malformed_email",
                        "contact_ids": [cid],
                        "message": f"{name} has a malformed email address: '{cleaned}'.",
                    }
                )
            else:
                email_seen.setdefault(cleaned.lower(), []).append(c)

        # Phone country-code & length checks + duplicate tracking
        for ph in phones:
            cleaned = str(ph).strip()
            key = normalize_phone_key(cleaned)
            digits = _digits_only(key)
            if not cleaned.startswith("+") and not key.startswith("+"):
                findings.append(
                    {
                        "severity": "warning",
                        "code": "missing_country_code",
                        "contact_ids": [cid],
                        "message": f"{name} has phone '{cleaned}' without an E.164 country code (+...).",
                    }
                )
            if len(digits) < 7 or len(digits) > 15:
                findings.append(
                    {
                        "severity": "error",
                        "code": "invalid_phone_length",
                        "contact_ids": [cid],
                        "message": f"{name} has phone '{cleaned}' with unexpected digit count ({len(digits)}).",
                    }
                )
            if key:
                phone_seen.setdefault(key, []).append(c)

        # Existing cross-source conflict flags
        for conflict in c.get("conflicts") or []:
            findings.append(
                {
                    "severity": "warning",
                    "code": f"conflict_{conflict.get('field', 'field')}",
                    "contact_ids": [cid],
                    "message": f"{name}: {conflict.get('message', 'Unresolved cross-source conflict.')}",
                }
            )

        # Stale curated contacts
        if status == "curated":
            last_str = (c.get("last_interaction") or "").strip()
            if last_str:
                try:
                    dt = datetime.fromisoformat(last_str.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    age_days = (ref_dt - dt).days
                    if age_days > stale_days:
                        findings.append(
                            {
                                "severity": "info",
                                "code": "stale_contact",
                                "contact_ids": [cid],
                                "message": f"{name} has no recorded interaction in {age_days} days (since {last_str[:10]}).",
                            }
                        )
                except ValueError:
                    findings.append(
                        {
                            "severity": "warning",
                            "code": "invalid_date",
                            "contact_ids": [cid],
                            "message": f"{name} has an unparseable last_interaction value: '{last_str}'.",
                        }
                    )

    # Exact duplicate emails across distinct records
    for em, owners in sorted(email_seen.items()):
        unique_ids = sorted({o["id"] for o in owners})
        if len(unique_ids) > 1:
            names = ", ".join(o["display_name"] for o in owners)
            findings.append(
                {
                    "severity": "error",
                    "code": "duplicate_email",
                    "contact_ids": unique_ids,
                    "message": f"Email '{em}' appears on multiple contacts: {names}.",
                }
            )

    # Exact duplicate normalized phones across distinct records
    for pkey, owners in sorted(phone_seen.items()):
        unique_ids = sorted({o["id"] for o in owners})
        if len(unique_ids) > 1:
            names = ", ".join(o["display_name"] for o in owners)
            findings.append(
                {
                    "severity": "error",
                    "code": "duplicate_phone",
                    "contact_ids": unique_ids,
                    "message": f"Normalized phone '{pkey}' appears on multiple contacts: {names}.",
                }
            )

    # Fuzzy duplicate name proposals (never auto-merge)
    for a, b in itertools.combinations(active_contacts, 2):
        na = (a.get("display_name") or "").strip().lower()
        nb = (b.get("display_name") or "").strip().lower()
        if not na or not nb or a.get("id") == b.get("id"):
            continue
        if len(na) < 4 or len(nb) < 4:
            continue
        ratio = difflib.SequenceMatcher(None, na, nb).ratio()
        if ratio >= fuzzy_threshold:
            findings.append(
                {
                    "severity": "info",
                    "code": "fuzzy_duplicate_proposal",
                    "contact_ids": [a["id"], b["id"]],
                    "similarity": round(ratio, 3),
                    "message": (
                        f"Possible duplicate names (review only, never auto-merged): "
                        f"'{a['display_name']}' and '{b['display_name']}' ({round(ratio * 100)}%)."
                    ),
                }
            )

    severity_order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (severity_order.get(f["severity"], 9), f["code"], f["message"]))

    counts = {
        "error": sum(1 for f in findings if f["severity"] == "error"),
        "warning": sum(1 for f in findings if f["severity"] == "warning"),
        "info": sum(1 for f in findings if f["severity"] == "info"),
        "total": len(findings),
    }
    return {
        "checked_contacts": len(active_contacts),
        "counts": counts,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit curated contacts for mistakes, duplicates, conflicts, and staleness."
    )
    parser.add_argument(
        "--contacts",
        type=Path,
        default=Path("data/curated/contacts/master.json"),
        help="Path to curated master.json (or dataset.json).",
    )
    parser.add_argument("--rules-dir", type=Path, default=Path("rules"))
    parser.add_argument("--out", type=Path, default=None, help="Optional path to save audit JSON.")
    args = parser.parse_args()

    if not args.contacts.exists():
        print(f"Contacts file not found: {args.contacts}", file=sys.stderr)
        return 1

    payload = json.loads(args.contacts.read_text(encoding="utf-8"))
    contacts = payload.get("contacts", []) if isinstance(payload, dict) else payload
    curation_rules = load_rule_set("curation", args.rules_dir)
    report = audit_contacts(contacts, curation_rules)

    text = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
