#!/usr/bin/env python3
"""Export deduplicated emails and contact lists as JSON (all or per email account)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def message_matches_account(message: dict[str, Any], account: str) -> bool:
    target = account.strip().lower()
    if not target:
        return True
    for src in message.get("sources") or []:
        if str(src.get("account") or "").strip().lower() == target:
            return True
    return False


def list_known_accounts(messages_path: Path, manifest_path: Path | None = None) -> list[str]:
    accounts: set[str] = set()
    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for meta in (manifest.get("files") or {}).values():
            acct = str(meta.get("account") or "").strip()
            if acct:
                accounts.add(acct)
    for msg in read_jsonl(messages_path):
        for src in msg.get("sources") or []:
            acct = str(src.get("account") or "").strip()
            if acct:
                accounts.add(acct)
    return sorted(accounts)


def export_emails_payload(messages_path: Path, account: str | None = None) -> dict[str, Any]:
    clean_account = (account or "").strip()
    messages = read_jsonl(messages_path)
    if clean_account:
        messages = [m for m in messages if message_matches_account(m, clean_account)]
    return {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "scope": "account" if clean_account else "all",
        "account": clean_account or None,
        "count": len(messages),
        "messages": messages,
    }


def export_contacts_payload(
    contacts: list[dict[str, Any]],
    messages_path: Path,
    account: str | None = None,
) -> dict[str, Any]:
    clean_account = (account or "").strip()
    if not clean_account:
        selected = list(contacts)
    else:
        acct_emails: set[str] = set()
        for msg in read_jsonl(messages_path):
            if not message_matches_account(msg, clean_account):
                continue
            for participant in msg.get("participants") or []:
                norm = str(participant).strip().lower()
                if norm:
                    acct_emails.add(norm)
        selected = [
            c
            for c in contacts
            if any(str(em).strip().lower() in acct_emails for em in (c.get("emails") or []))
        ]
    return {
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "scope": "account" if clean_account else "all",
        "account": clean_account or None,
        "count": len(selected),
        "contacts": selected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Export PRM emails or contacts as JSON.")
    parser.add_argument("kind", choices=("emails", "contacts"))
    parser.add_argument("--messages", type=Path, default=Path("data/parsed/email/messages.jsonl"))
    parser.add_argument("--contacts", type=Path, default=Path("data/curated/contacts/master.json"))
    parser.add_argument("--account", type=str, default=None, help="Optional email account label filter.")
    parser.add_argument("--out", type=Path, default=None, help="Write JSON to file instead of stdout.")
    args = parser.parse_args()

    if args.kind == "emails":
        payload = export_emails_payload(args.messages, account=args.account)
    else:
        if not args.contacts.exists():
            print(f"Contacts file not found: {args.contacts}", file=sys.stderr)
            return 1
        raw = json.loads(args.contacts.read_text(encoding="utf-8"))
        contacts = raw.get("contacts", []) if isinstance(raw, dict) else raw
        payload = export_contacts_payload(contacts, args.messages, account=args.account)

    text = json.dumps(payload, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"Wrote {payload['count']} record(s) to {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
