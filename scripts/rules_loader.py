#!/usr/bin/env python3
"""Load default committed rules merged with optional gitignored local overrides."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override dict into a deep copy of base dict."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(value, dict)
        ):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_rule_set(name: str, rules_dir: Path | None = None) -> dict[str, Any]:
    """Load `rules/<name>.default.json` overlaid with `rules/overrides/<name>.local.json` if present."""
    base_dir = rules_dir or Path("rules")
    default_path = base_dir / f"{name}.default.json"
    if not default_path.exists():
        raise FileNotFoundError(f"Missing default rule file: {default_path}")

    with default_path.open("r", encoding="utf-8") as handle:
        data: dict[str, Any] = json.load(handle)

    override_path = base_dir / "overrides" / f"{name}.local.json"
    if override_path.exists():
        with override_path.open("r", encoding="utf-8") as handle:
            override_data = json.load(handle)
        if isinstance(override_data, dict):
            data = deep_merge(data, override_data)

    return data


def load_all_rules(rules_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load ingestion, curation, and contact_sync rule sets."""
    return {
        "ingestion": load_rule_set("ingestion", rules_dir),
        "curation": load_rule_set("curation", rules_dir),
        "contact_sync": load_rule_set("contact_sync", rules_dir),
    }


def load_identity_map(rules_dir: Path | None = None) -> dict[str, Any]:
    """Load local-only identity map from `rules/overrides/identity_map.local.json` if present."""
    base_dir = rules_dir or Path("rules")
    path = base_dir / "overrides" / "identity_map.local.json"
    if not path.exists():
        return {"version": 1, "people": []}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("people"), list):
        return {"version": 1, "people": []}
    return data


def active_rule_summaries(rules_dir: Path | None = None) -> list[dict[str, str]]:
    """Return UI-friendly rule descriptors without exposing override contents."""
    base_dir = rules_dir or Path("rules")
    specs = [
        (
            "ingestion",
            "Message-ID primary dedup + SHA-256 fallback; snippet-only by default; no raw photos.",
        ),
        (
            "curation",
            "Filter noreply@/bulk senders; auto-merge exact email/phone only; never auto-merge fuzzy names.",
        ),
        (
            "contact_sync",
            "iPhone sync is opt-in dry-run vCard only; never push discovered MBOX senders automatically.",
        ),
    ]
    summaries: list[dict[str, str]] = []
    for name, summary in specs:
        override_exists = (base_dir / "overrides" / f"{name}.local.json").exists()
        scope = "default + local override" if override_exists else "committed default"
        summaries.append(
            {
                "file": f"rules/{name}.default.json",
                "scope": scope,
                "summary": summary,
            }
        )
    id_map_exists = (base_dir / "overrides" / "identity_map.local.json").exists()
    summaries.append(
        {
            "file": "rules/overrides/identity_map.local.json",
            "scope": "local override (active)" if id_map_exists else "template: rules/identity_map.example.json",
            "summary": "Links multiple email addresses, handles, nicknames, and canonical photo_tag to one person (ADR-0009).",
        }
    )
    return summaries
