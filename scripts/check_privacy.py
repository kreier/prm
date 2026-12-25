#!/usr/bin/env python3
"""Privacy guardrail verifying no personal data files or non-example PII enter git."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ALLOWED_DATA_BASENAMES = {"README.md", ".gitkeep"}
FORBIDDEN_EXTENSIONS = {
    ".mbox",
    ".eml",
    ".emlx",
    ".pst",
    ".ost",
    ".vcf",
    ".vcard",
    ".sqlite",
    ".sqlite3",
    ".db",
    ".duckdb",
    ".parquet",
    ".npy",
    ".npz",
    ".pkl",
    ".pickle",
    ".onnx",
    ".heic",
    ".heif",
    ".raw",
    ".dng",
}
ALLOWED_SYNTHETIC_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "example.test",
    "example.invalid",
}

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
PHONE_RE = re.compile(r"\+\d{1,3}[-.\s]?\d{2,4}[-.\s]?\d{3,4}[-.\s]?\d{3,4}")
SAFE_SYNTHETIC_PHONE_RE = re.compile(r"^\+1[-.\s]?555[-.\s]?01\d{2}$")

TEXT_SCAN_DIRS = ("examples/", "tests/", "docs/", "rules/", "web/", "scripts/")


def list_git_files(staged_only: bool) -> list[str]:
    cmd = ["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    if not staged_only:
        cmd = ["git", "-c", "core.quotepath=false", "ls-files"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_path(rel_path: str) -> list[str]:
    errors: list[str] = []
    normalized = rel_path.replace("\\", "/")
    path = Path(normalized)

    if normalized.startswith("data/"):
        if path.name not in ALLOWED_DATA_BASENAMES:
            errors.append(f"Forbidden private data file tracked: {normalized}")
    if normalized.startswith("rules/overrides/"):
        if path.name != ".gitkeep":
            errors.append(f"Forbidden personal rule override tracked: {normalized}")
    if path.name.endswith((".local.json", ".local.yaml", ".local.yml")):
        errors.append(f"Forbidden local override file tracked: {normalized}")

    suffix = path.suffix.lower()
    if suffix in FORBIDDEN_EXTENSIONS:
        if suffix == ".mbox" and normalized.startswith("examples/raw/email/"):
            pass
        elif suffix == ".vcf" and normalized.startswith("examples/raw/contacts/"):
            pass
        else:
            errors.append(f"Forbidden sensitive file extension ({suffix}): {normalized}")

    return errors


def check_text_content(rel_path: str, content: str) -> list[str]:
    errors: list[str] = []
    normalized = rel_path.replace("\\", "/")
    if not normalized.startswith(TEXT_SCAN_DIRS):
        return errors

    for match in EMAIL_RE.finditer(content):
        domain = match.group(1).lower()
        if domain not in ALLOWED_SYNTHETIC_DOMAINS:
            # Allow standard GitHub Actions / noreply placeholder strings if any
            if domain == "users.noreply.github.com":
                continue
            errors.append(
                f"Non-example email domain '{domain}' in {normalized}: {match.group(0)}"
            )

    for match in PHONE_RE.finditer(content):
        raw_phone = match.group(0)
        if not SAFE_SYNTHETIC_PHONE_RE.match(raw_phone):
            errors.append(
                f"Non-synthetic phone number in {normalized}: {raw_phone}"
            )

    return errors


def scan_paths(paths: list[str], repo_root: Path) -> list[str]:
    all_errors: list[str] = []
    for rel_path in paths:
        all_errors.extend(check_path(rel_path))
        file_path = repo_root / rel_path
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico"}:
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        all_errors.extend(check_text_content(rel_path, content))
    return all_errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Check repository for leaked personal data.")
    parser.add_argument(
        "--staged",
        action="store_true",
        help="Scan only git-staged files (used by pre-commit hook).",
    )
    parser.add_argument(
        "--include-untracked-examples",
        action="store_true",
        help="Also scan working-tree files outside git index (excluding data/).",
    )
    args = parser.parse_args()

    repo_root = Path.cwd()
    paths = list_git_files(staged_only=args.staged)
    if args.include_untracked_examples:
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            check=False,
        )
        if untracked.returncode == 0:
            for line in untracked.stdout.splitlines():
                item = line.strip()
                if item and item not in paths:
                    paths.append(item)

    errors = scan_paths(paths, repo_root)
    if errors:
        print("PRIVACY CHECK FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"Privacy check passed ({len(paths)} files scanned).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
