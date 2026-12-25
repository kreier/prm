#!/usr/bin/env python3
"""Validate JSON schemas, rule defaults, synthetic demo data, ADRs, and markdown links."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REQUIRED_ADR_SECTIONS = ("## Context", "## Options Considered", "## Decision", "## Consequences")
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]*)?\)")
ADR_FILE_RE = re.compile(r"^(\d{4})-[a-z0-9-]+\.md$")
ADR_INDEX_RE = re.compile(r"\|\s*\[(\d{4})\]\(([^)]+)\)")


def validate_json_files(root: Path) -> list[str]:
    errors: list[str] = []
    targets = list((root / "schemas").glob("*.json"))
    targets.extend((root / "rules").glob("*.default.json"))
    demo_path = root / "examples" / "curated" / "demo-dataset.json"
    if demo_path.exists():
        targets.append(demo_path)

    for path in sorted(targets):
        try:
            with path.open("r", encoding="utf-8") as handle:
                json.load(handle)
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON in {path.relative_to(root)}: {exc}")
    return errors


def validate_demo_dataset(root: Path) -> list[str]:
    errors: list[str] = []
    demo_path = root / "examples" / "curated" / "demo-dataset.json"
    if not demo_path.exists():
        return ["Missing examples/curated/demo-dataset.json"]

    with demo_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    if data.get("dataset_mode") != "synthetic_demo":
        errors.append("demo-dataset.json must set dataset_mode='synthetic_demo'")

    valid_statuses = {"discovered", "candidate", "curated", "ignored"}
    valid_targets = {"iphone", "google", "carddav"}
    valid_channels = {"email", "whatsapp", "zalo", "viber", "photo", "other"}

    contact_ids: set[str] = set()
    for contact in data.get("contacts", []):
        cid = contact.get("id")
        if not cid:
            errors.append("Demo contact missing 'id'")
            continue
        if cid in contact_ids:
            errors.append(f"Duplicate demo contact id: {cid}")
        contact_ids.add(cid)

        for key in ("display_name", "status", "emails", "phones", "sync_targets", "sources"):
            if key not in contact:
                errors.append(f"Demo contact '{cid}' missing required field '{key}'")

        if contact.get("status") not in valid_statuses:
            errors.append(f"Demo contact '{cid}' has invalid status '{contact.get('status')}'")
        for target in contact.get("sync_targets", []):
            if target not in valid_targets:
                errors.append(f"Demo contact '{cid}' has invalid sync_target '{target}'")

    for edge in data.get("edges", []):
        src = edge.get("source")
        dst = edge.get("target")
        if src not in contact_ids or dst not in contact_ids:
            errors.append(f"Demo edge references unknown contact: {src} -> {dst}")
        for ch in edge.get("channels", []):
            if ch not in valid_channels:
                errors.append(f"Demo edge {src}->{dst} has invalid channel '{ch}'")

    for photo in data.get("photo_events", []):
        for key in ("photo_id", "captured_at", "person_clusters"):
            if key not in photo:
                errors.append(f"Demo photo event missing '{key}'")

    return errors


def validate_adrs(root: Path) -> list[str]:
    errors: list[str] = []
    adr_dir = root / "docs" / "adr"
    readme_path = adr_dir / "README.md"
    if not readme_path.exists():
        return ["Missing docs/adr/README.md"]

    readme_text = readme_path.read_text(encoding="utf-8")
    indexed: dict[str, str] = {}
    for match in ADR_INDEX_RE.finditer(readme_text):
        indexed[match.group(1)] = match.group(2)

    adr_files: list[tuple[int, str, Path]] = []
    for path in sorted(adr_dir.glob("*.md")):
        if path.name == "README.md":
            continue
        match = ADR_FILE_RE.match(path.name)
        if not match:
            errors.append(f"ADR filename does not match NNNN-kebab-title.md: {path.name}")
            continue
        num_str = match.group(1)
        if num_str == "0000":
            continue
        adr_files.append((int(num_str), num_str, path))

    expected_num = 1
    for num, num_str, path in adr_files:
        if num != expected_num:
            errors.append(
                f"ADR numbering gap or duplicate: expected {expected_num:04d}, found {path.name}"
            )
        expected_num = num + 1

        content = path.read_text(encoding="utf-8")
        if "**Status:**" not in content:
            errors.append(f"ADR missing '**Status:**' metadata: {path.name}")
        for section in REQUIRED_ADR_SECTIONS:
            if section not in content:
                errors.append(f"ADR missing required section '{section}': {path.name}")

        if indexed.get(num_str) != path.name:
            errors.append(f"ADR {path.name} is not accurately listed in docs/adr/README.md")

    present_nums = {num_str for _, num_str, _ in adr_files}
    for num_str, filename in indexed.items():
        if num_str not in present_nums:
            errors.append(f"ADR index references missing file: {num_str} -> {filename}")

    return errors


def validate_markdown_links(root: Path) -> list[str]:
    errors: list[str] = []
    md_files = list(root.glob("*.md"))
    md_files.extend((root / "docs").rglob("*.md"))
    md_files.extend((root / "examples").rglob("*.md"))
    md_files.extend((root / "rules").glob("*.md"))
    md_files.extend((root / "data").rglob("README.md"))
    copilot = root / ".github" / "copilot-instructions.md"
    if copilot.exists():
        md_files.append(copilot)

    for md_path in sorted(set(md_files)):
        text = md_path.read_text(encoding="utf-8")
        for match in LINK_RE.finditer(text):
            target = match.group(1).strip()
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (md_path.parent / target).resolve()
            if not resolved.exists():
                errors.append(
                    f"Broken link in {md_path.relative_to(root)}: '{target}'"
                )
    return errors


def run_all_checks(root: Path) -> list[str]:
    errors: list[str] = []
    errors.extend(validate_json_files(root))
    errors.extend(validate_demo_dataset(root))
    errors.extend(validate_adrs(root))
    errors.extend(validate_markdown_links(root))
    return errors


def main() -> int:
    root = Path.cwd()
    errors = run_all_checks(root)
    if errors:
        print("REPOSITORY VALIDATION FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("Repository validation passed (JSON, demo dataset, ADRs, markdown links).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
