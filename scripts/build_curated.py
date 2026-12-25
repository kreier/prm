#!/usr/bin/env python3
"""Deterministic identity resolution and curation builder for prm.

Merges parsed contact sources (`sources.jsonl`) and parsed email interactions
(`messages.jsonl`) according to `rules/*.default.json` + optional local overrides
in `rules/overrides/*.local.json`, outputting:
- `<out_dir>/contacts/master.json`
- `<out_dir>/graph/network.json`
- `<out_dir>/dataset.json` (ready for `scripts/serve_local.py --data-file`)
"""

from __future__ import annotations

import argparse
import hashlib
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
from rules_loader import active_rule_summaries, load_all_rules, load_identity_map  # noqa: E402


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def read_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"files": {}}
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_curation_decisions(path: Path) -> dict[str, dict[str, Any]]:
    """Load persisted human curation decisions (status / sync_targets overrides)."""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def apply_curation_decisions(
    contacts: list[dict[str, Any]],
    decisions: dict[str, dict[str, Any]],
) -> None:
    """Apply saved status, sync_targets, and structured name decisions onto resolved contacts."""
    valid_statuses = {"discovered", "candidate", "curated", "ignored"}
    valid_targets = {"iphone", "google", "carddav"}
    valid_name_orders = {"given_family", "family_given"}
    string_fields = ("display_name", "given_name", "middle_name", "family_name", "nickname", "photo_tag")

    for contact in contacts:
        override = decisions.get(contact["id"])
        if not isinstance(override, dict):
            continue
        new_status = override.get("status")
        if new_status in valid_statuses:
            contact["status"] = new_status
        if "sync_targets" in override and isinstance(override["sync_targets"], list):
            contact["sync_targets"] = sorted(
                {t for t in override["sync_targets"] if t in valid_targets}
            )
        # Never keep sync targets on non-curated contacts
        if contact["status"] != "curated":
            contact["sync_targets"] = []

        for field in string_fields:
            if field in override and isinstance(override[field], str):
                cleaned = override[field].strip()
                if field == "display_name" and not cleaned:
                    continue
                contact[field] = cleaned
        if override.get("name_order") in valid_name_orders:
            contact["name_order"] = override["name_order"]
        if "aliases" in override and isinstance(override["aliases"], list):
            contact["aliases"] = [str(a).strip() for a in override["aliases"] if str(a).strip()]
        if "is_self" in override and isinstance(override["is_self"], bool):
            contact["is_self"] = override["is_self"]


def consolidate_self_contacts(
    contacts: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    ref_dt: datetime,
    high_days: int,
    medium_days: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Ensure at most one canonical `is_self` contact exists, merging emails and flagging conflicts."""
    self_contacts = [c for c in contacts if c.get("is_self")]
    if len(self_contacts) <= 1:
        return contacts, edges

    # Prefer the most complete / most active record as primary
    def rank_key(c: dict[str, Any]) -> tuple[int, int, int, str]:
        has_struct = 1 if (c.get("given_name") or "").strip() or (c.get("family_name") or "").strip() else 0
        has_curated = 1 if c.get("status") == "curated" else 0
        return (has_struct, has_curated, int(c.get("interaction_count") or 0), c.get("id", ""))

    ordered_self = sorted(self_contacts, key=rank_key, reverse=True)
    primary = dict(ordered_self[0])
    primary["emails"] = list(primary.get("emails") or [])
    primary["email_counts"] = dict(primary.get("email_counts") or {})
    primary["phones"] = list(primary.get("phones") or [])
    primary["aliases"] = list(primary.get("aliases") or [])
    primary["sources"] = list(primary.get("sources") or [])
    primary["tags"] = list(primary.get("tags") or [])
    primary["sync_targets"] = list(primary.get("sync_targets") or [])
    primary["conflicts"] = list(primary.get("conflicts") or [])
    primary["status"] = "curated"
    primary["is_self"] = True

    absorbed_ids = {c["id"] for c in ordered_self[1:]}
    emails_set = {str(e).strip().lower() for e in primary["emails"] if str(e).strip()}
    phone_keys = {normalize_phone_key(str(p)) for p in primary["phones"] if str(p).strip()}
    alias_keys = {str(a).strip().lower() for a in primary["aliases"] if str(a).strip()}
    disp_low = str(primary.get("display_name") or "").strip().lower()

    def add_alias(val: Any) -> None:
        cleaned = str(val or "").strip()
        if cleaned and cleaned.lower() != disp_low and cleaned.lower() not in alias_keys:
            alias_keys.add(cleaned.lower())
            primary["aliases"].append(cleaned)

    conflict_fields = ("display_name", "given_name", "middle_name", "family_name", "nickname", "photo_tag")
    field_values: dict[str, list[str]] = {
        f: [str(primary.get(f) or "").strip()] if str(primary.get(f) or "").strip() else []
        for f in conflict_fields
    }

    for other in ordered_self[1:]:
        for em in other.get("emails") or []:
            norm = str(em).strip().lower()
            if norm and norm not in emails_set:
                emails_set.add(norm)
        for em, cnt in (other.get("email_counts") or {}).items():
            norm = str(em).strip().lower()
            if norm:
                primary["email_counts"][norm] = max(int(primary["email_counts"].get(norm, 0)), int(cnt or 0))
        for ph in other.get("phones") or []:
            s = str(ph).strip()
            k = normalize_phone_key(s)
            if s and k and k not in phone_keys:
                phone_keys.add(k)
                primary["phones"].append(s)
        add_alias(other.get("display_name"))
        add_alias(other.get("nickname"))
        for a in other.get("aliases") or []:
            add_alias(a)
        primary["sources"] = sorted(set(primary["sources"]) | set(other.get("sources") or []))
        primary["tags"] = sorted((set(primary["tags"]) | set(other.get("tags") or [])) - {"mbox-only"})
        primary["sync_targets"] = sorted(set(primary["sync_targets"]) | set(other.get("sync_targets") or []))
        primary["interaction_count"] = int(primary.get("interaction_count") or 0) + int(
            other.get("interaction_count") or 0
        )
        other_last = str(other.get("last_interaction") or "")
        if other_last > str(primary.get("last_interaction") or ""):
            primary["last_interaction"] = other_last
        primary["conflicts"].extend(other.get("conflicts") or [])

        for f in conflict_fields:
            ov = str(other.get(f) or "").strip()
            if ov and ov not in field_values[f]:
                field_values[f].append(ov)
            if not primary.get(f) and ov:
                primary[f] = ov

    primary["emails"] = sorted(emails_set)
    primary["email_counts"] = {em: int(primary["email_counts"].get(em, 0)) for em in primary["emails"]}
    primary["warmth"] = compute_warmth(primary.get("last_interaction"), ref_dt, high_days, medium_days)

    existing_conflict_fields = {cf.get("field") for cf in primary["conflicts"]}
    for f, vals in field_values.items():
        if len(vals) > 1 and f not in existing_conflict_fields:
            primary["conflicts"].append(
                {
                    "field": f,
                    "message": f"Conflicting '{f}' values across merged self records: {', '.join(vals)}.",
                    "values": vals,
                }
            )

    out_contacts: list[dict[str, Any]] = []
    for c in contacts:
        if c["id"] in absorbed_ids:
            continue
        out_contacts.append(primary if c["id"] == primary["id"] else c)

    # Remap edges pointing to absorbed self IDs and drop self-loops
    id_map = {aid: primary["id"] for aid in absorbed_ids}
    edge_agg: dict[tuple[str, str], dict[str, Any]] = {}
    for e in edges:
        src = id_map.get(e["source"], e["source"])
        dst = id_map.get(e["target"], e["target"])
        if src == dst:
            continue
        key = tuple(sorted((src, dst)))
        agg = edge_agg.setdefault(
            key,
            {
                "weight": 0.0,
                "channels": set(),
                "last_seen": "",
                "label": e.get("label", ""),
                "shared_count": 0,
                "via_group_count": 0,
                "source_origins": set(),
                "via_emails": set(),
                "topics": [],
            },
        )
        agg["weight"] = max(agg["weight"], float(e.get("weight") or 0.0))
        agg["channels"].update(e.get("channels") or [])
        agg["shared_count"] += int(e.get("shared_count") or 0)
        agg["via_group_count"] += int(e.get("via_group_count") or 0)
        agg["source_origins"].update(e.get("source_origins") or [])
        agg["via_emails"].update(e.get("via_emails") or [])
        for t in e.get("topics") or []:
            if t not in agg["topics"] and len(agg["topics"]) < 5:
                agg["topics"].append(t)
        if (e.get("last_seen") or "") > agg["last_seen"]:
            agg["last_seen"] = e.get("last_seen") or ""

    out_edges = [
        {
            "source": k[0],
            "target": k[1],
            "weight": round(v["weight"], 2),
            "channels": sorted(v["channels"]),
            "label": v["label"],
            "last_seen": v["last_seen"],
            "shared_count": v["shared_count"],
            "via_group_count": v["via_group_count"],
            "source_origins": sorted(v["source_origins"]),
            "via_emails": sorted(v["via_emails"]),
            "topics": v["topics"],
        }
        for k, v in sorted(edge_agg.items())
    ]
    return out_contacts, out_edges


TOPIC_PREFIX_RE = re.compile(r"^(?:re|fwd|fw|aw|wg)\s*:\s*", re.IGNORECASE)


def normalize_topic(raw_subject: str) -> str:
    """Strip reply/forward prefixes and normalize whitespace for topic extraction."""
    cleaned = " ".join((raw_subject or "").split()).strip()
    while cleaned:
        updated = TOPIC_PREFIX_RE.sub("", cleaned).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned[:80]


def is_noise_email(addr: str, noise_prefixes: set[str]) -> bool:
    if "@" not in addr:
        return False
    local = addr.split("@", 1)[0].strip().lower()
    return any(local == prefix or local.startswith(prefix + "+") or local.startswith(prefix + "-") for prefix in noise_prefixes)


def compute_warmth(last_iso: str | None, reference_date: datetime, high_days: int, medium_days: int) -> str:
    if not last_iso:
        return "low"
    try:
        cleaned = last_iso.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = max(0, (reference_date - dt).days)
    except ValueError:
        return "low"
    if age_days <= high_days:
        return "high"
    if age_days <= medium_days:
        return "medium"
    return "low"


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def apply_identity_map(
    contacts: list[dict[str, Any]],
    identity_map: dict[str, Any],
    email_to_contact_id: dict[str, str],
    ref_dt: datetime,
    high_days: int,
    medium_days: int,
) -> list[dict[str, Any]]:
    """Collapse duplicate records into canonical people defined in identity_map.local.json."""
    people = identity_map.get("people") or []
    if not people:
        return contacts

    remaining = list(contacts)
    merged_out: list[dict[str, Any]] = []
    consumed_ids: set[str] = set()

    for person in people:
        if not isinstance(person, dict):
            continue
        pid = str(person.get("id") or "").strip()
        disp = str(person.get("display_name") or "").strip()
        if not pid or not disp:
            continue

        map_emails = {
            str(e).strip().lower() for e in (person.get("emails") or []) if str(e).strip()
        }
        map_phone_keys = {
            normalize_phone_key(str(p)) for p in (person.get("phones") or []) if str(p).strip()
        }

        matched: list[dict[str, Any]] = []
        for c in remaining:
            if c["id"] in consumed_ids:
                continue
            c_emails = {str(e).strip().lower() for e in (c.get("emails") or [])}
            c_phone_keys = {normalize_phone_key(str(p)) for p in (c.get("phones") or [])}
            if c["id"] == pid or (map_emails & c_emails) or (map_phone_keys & c_phone_keys):
                matched.append(c)
                consumed_ids.add(c["id"])

        emails_set = set(map_emails)
        email_counts: dict[str, int] = {}
        phones: list[str] = []
        phone_keys: set[str] = set()
        for ph in person.get("phones") or []:
            s = str(ph).strip()
            k = normalize_phone_key(s)
            if s and k and k not in phone_keys:
                phone_keys.add(k)
                phones.append(s)

        aliases_list: list[str] = []
        aliases_lower: set[str] = set()

        def add_alias(val: str) -> None:
            cleaned = val.strip()
            if cleaned and cleaned.lower() != disp.lower() and cleaned.lower() not in aliases_lower:
                aliases_lower.add(cleaned.lower())
                aliases_list.append(cleaned)

        for a in person.get("aliases") or []:
            add_alias(str(a))

        sources_set: set[str] = set()
        tags_set: set[str] = set()
        sync_targets_set: set[str] = {
            str(t) for t in (person.get("sync_targets") or []) if t in {"iphone", "google", "carddav"}
        }
        conflicts: list[dict[str, Any]] = []
        interaction_count = 0
        last_interaction = ""
        organization = ""
        role = ""
        location = ""

        for m in matched:
            for em in m.get("emails") or []:
                emails_set.add(str(em).strip().lower())
            for em, cnt in (m.get("email_counts") or {}).items():
                norm = str(em).strip().lower()
                if norm:
                    email_counts[norm] = max(int(email_counts.get(norm, 0)), int(cnt or 0))
            for ph in m.get("phones") or []:
                s = str(ph).strip()
                k = normalize_phone_key(s)
                if s and k and k not in phone_keys:
                    phone_keys.add(k)
                    phones.append(s)
            if m.get("display_name"):
                add_alias(str(m["display_name"]))
            for a in m.get("aliases") or []:
                add_alias(str(a))
            sources_set.update(m.get("sources") or [])
            tags_set.update(m.get("tags") or [])
            if "iphone" in (m.get("sync_targets") or []):
                sync_targets_set.add("iphone")
            conflicts.extend(m.get("conflicts") or [])
            interaction_count += int(m.get("interaction_count") or 0)
            mi = str(m.get("last_interaction") or "")
            if mi > last_interaction:
                last_interaction = mi
            if not organization and m.get("organization"):
                organization = str(m["organization"])
            if not role and m.get("role") and m.get("role") != "Email participant":
                role = str(m["role"])
            if not location and m.get("location"):
                location = str(m["location"])

        canonical: dict[str, Any] = {
            "id": pid,
            "display_name": disp,
            "given_name": str(person.get("given_name") or "").strip(),
            "middle_name": str(person.get("middle_name") or "").strip(),
            "family_name": str(person.get("family_name") or "").strip(),
            "nickname": str(person.get("nickname") or "").strip(),
            "name_order": person.get("name_order") if person.get("name_order") in {"given_family", "family_given"} else "given_family",
            "aliases": aliases_list,
            "photo_tag": str(person.get("photo_tag") or disp).strip(),
            "is_self": bool(person.get("is_self", False)),
            "status": "curated",
            "emails": sorted(emails_set),
            "email_counts": {em: int(email_counts.get(em, 0)) for em in sorted(emails_set)},
            "phones": phones,
            "organization": organization,
            "role": role,
            "location": location,
            "tags": sorted(tags_set - {"mbox-only", "auto-filtered"}),
            "sync_targets": sorted(sync_targets_set),
            "sources": sorted(sources_set or {"identity_map"}),
            "last_interaction": last_interaction,
            "interaction_count": interaction_count,
            "warmth": compute_warmth(last_interaction, ref_dt, high_days, medium_days),
            "conflicts": conflicts,
        }
        merged_out.append(canonical)
        for em in canonical["emails"]:
            email_to_contact_id[em] = pid

    for c in remaining:
        if c["id"] not in consumed_ids:
            merged_out.append(c)

    return merged_out


def resolve_contacts(
    contact_sources: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    rules: dict[str, dict[str, Any]],
    reference_date: datetime | None = None,
    photo_events: list[dict[str, Any]] | None = None,
    identity_map: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ref_dt = reference_date or datetime.now(timezone.utc)
    curation = rules["curation"]
    noise_cfg = curation.get("noise_filters", {})
    resolution_cfg = curation.get("entity_resolution", {})
    warmth_cfg = curation.get("warmth_windows_days", {})

    noise_prefixes = {p.lower() for p in noise_cfg.get("ignore_local_part_prefixes", [])}
    min_interactions = int(noise_cfg.get("min_interactions_for_candidate", 2))
    auto_merge_email = bool(resolution_cfg.get("auto_merge_on_exact_email", True))
    auto_merge_phone = bool(resolution_cfg.get("auto_merge_on_exact_e164_phone", True))
    high_days = int(warmth_cfg.get("high", 30))
    medium_days = int(warmth_cfg.get("medium", 120))

    # Build clusters from explicit contact source records via union-find
    n = len(contact_sources)
    uf = _UnionFind(n)
    email_owner: dict[str, int] = {}
    phone_owner: dict[str, int] = {}

    for idx, src in enumerate(contact_sources):
        if auto_merge_email:
            for em in src.get("emails", []):
                key = em.strip().lower()
                if key in email_owner:
                    uf.union(idx, email_owner[key])
                else:
                    email_owner[key] = idx
        if auto_merge_phone:
            for ph in src.get("phones", []):
                key = normalize_phone_key(ph)
                if not key:
                    continue
                if key in phone_owner:
                    uf.union(idx, phone_owner[key])
                else:
                    phone_owner[key] = idx

    groups: dict[int, list[dict[str, Any]]] = {}
    for idx, src in enumerate(contact_sources):
        root = uf.find(idx)
        groups.setdefault(root, []).append(src)

    # Track email stats per address from email-channel messages only
    email_messages = [m for m in messages if m.get("channel", "email") == "email"]
    email_stats: dict[str, dict[str, Any]] = {}
    for msg in email_messages:
        ts = msg.get("timestamp")
        for addr in msg.get("participants", []):
            norm = addr.strip().lower()
            entry = email_stats.setdefault(norm, {"count": 0, "last": None})
            entry["count"] += 1
            if ts and (entry["last"] is None or ts > entry["last"]):
                entry["last"] = ts

    # Helper for picking preferred field value using sync target precedence
    iphone_precedence = (
        rules["contact_sync"]
        .get("targets", {})
        .get("iphone", {})
        .get("field_precedence", ["iphone_vcard", "google_csv", "curated_manual", "email_header"])
    )

    def pick_preferred(entries: list[dict[str, Any]], field: str) -> str:
        ranked = sorted(
            entries,
            key=lambda e: (
                iphone_precedence.index(e["source_system"])
                if e["source_system"] in iphone_precedence
                else len(iphone_precedence)
            ),
        )
        for entry in ranked:
            val = (entry.get(field) or "").strip()
            if val:
                return val
        return ""

    # Explicit opt-in overrides from contact_sync local rules (optional)
    explicit_iphone_emails = {
        em.strip().lower()
        for em in rules["contact_sync"]
        .get("targets", {})
        .get("iphone", {})
        .get("explicit_opt_in_emails", [])
    }

    contacts: list[dict[str, Any]] = []
    email_to_contact_id: dict[str, str] = {}

    for entries in groups.values():
        emails: list[str] = []
        phones: list[str] = []
        phone_keys: set[str] = set()
        sources_set: set[str] = set()
        orgs: list[str] = []

        for entry in entries:
            sources_set.add(entry["source_system"])
            for em in entry.get("emails", []):
                norm = em.strip().lower()
                if norm and norm not in emails:
                    emails.append(norm)
            for ph in entry.get("phones", []):
                pkey = normalize_phone_key(ph)
                if pkey and pkey not in phone_keys:
                    phone_keys.add(pkey)
                    phones.append(ph.strip())
            org_val = (entry.get("organization") or "").strip()
            if org_val and org_val not in orgs:
                orgs.append(org_val)

        display_name = pick_preferred(entries, "display_name") or (emails[0] if emails else "Unnamed")
        seed = sorted(emails)[0] if emails else (sorted(phone_keys)[0] if phone_keys else display_name.lower())
        contact_id = "c-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:10]

        interaction_count = 0
        last_interaction: str | None = None
        email_counts: dict[str, int] = {}
        for em in emails:
            st = email_stats.get(em)
            if st:
                email_counts[em] = int(st["count"])
                interaction_count += st["count"]
                if st["last"] and (last_interaction is None or st["last"] > last_interaction):
                    last_interaction = st["last"]
            else:
                email_counts[em] = 0
            email_to_contact_id[em] = contact_id

        if interaction_count > 0:
            sources_set.add("email_mbox")

        conflicts: list[dict[str, Any]] = []
        if len(orgs) > 1:
            conflicts.append(
                {
                    "field": "organization",
                    "message": f"Conflicting organizations across sources: {', '.join(orgs)}.",
                    "values": orgs,
                }
            )
        if len(phones) > 1:
            conflicts.append(
                {
                    "field": "phones",
                    "message": f"Multiple phone numbers detected across sources: {', '.join(phones)}.",
                    "values": phones,
                }
            )

        # Preserve iPhone sync only for contacts already in iphone_vcard or explicitly opted in
        sync_targets: list[str] = []
        if "iphone_vcard" in sources_set or any(em in explicit_iphone_emails for em in emails):
            sync_targets.append("iphone")

        contact: dict[str, Any] = {
            "id": contact_id,
            "display_name": display_name,
            "status": "curated",
            "emails": sorted(emails),
            "email_counts": {em: int(email_counts.get(em, 0)) for em in sorted(emails)},
            "phones": phones,
            "organization": pick_preferred(entries, "organization"),
            "role": pick_preferred(entries, "role"),
            "location": pick_preferred(entries, "location"),
            "tags": ["iphone-source"] if "iphone_vcard" in sources_set else [],
            "sync_targets": sync_targets,
            "sources": sorted(sources_set),
            "last_interaction": last_interaction[:10] if last_interaction else "",
            "interaction_count": interaction_count,
            "warmth": compute_warmth(last_interaction, ref_dt, high_days, medium_days),
            "conflicts": conflicts,
        }
        contacts.append(contact)

    # Add email-only addresses not matched to any contact source record
    for em, st in sorted(email_stats.items()):
        if em in email_to_contact_id:
            continue
        contact_id = "c-" + hashlib.sha256(em.encode("utf-8")).hexdigest()[:10]
        email_to_contact_id[em] = contact_id

        if is_noise_email(em, noise_prefixes):
            status = "ignored"
            tags = ["auto-filtered"]
        elif st["count"] >= min_interactions:
            status = "candidate"
            tags = ["mbox-only"]
        else:
            status = "discovered"
            tags = ["mbox-only"]

        sync_targets = ["iphone"] if status == "curated" and em in explicit_iphone_emails else []
        local_name = em.split("@", 1)[0].replace(".", " ").replace("_", " ").title()

        contacts.append(
            {
                "id": contact_id,
                "display_name": local_name,
                "status": status,
                "emails": [em],
                "email_counts": {em: int(st["count"])},
                "phones": [],
                "organization": "",
                "role": "Filtered by rule" if status == "ignored" else "Email participant",
                "location": "",
                "tags": tags,
                "sync_targets": sync_targets,
                "sources": ["email_mbox"],
                "last_interaction": st["last"][:10] if st["last"] else "",
                "interaction_count": st["count"],
                "warmth": compute_warmth(st["last"], ref_dt, high_days, medium_days),
                "conflicts": [],
            }
        )

    # Apply explicit local identity map (collapses multiple emails/handles into one canonical person)
    if identity_map:
        contacts = apply_identity_map(
            contacts=contacts,
            identity_map=identity_map,
            email_to_contact_id=email_to_contact_id,
            ref_dt=ref_dt,
            high_days=high_days,
            medium_days=medium_days,
        )

    # Link lookup tables for messaging participants and photo clusters (exact matches only)
    contact_by_id = {c["id"]: c for c in contacts}
    phone_to_contact_id: dict[str, str] = {}
    name_to_contact_id: dict[str, str] = {}
    for c in contacts:
        for ph in c.get("phones", []):
            pkey = normalize_phone_key(ph)
            if pkey:
                phone_to_contact_id[pkey] = c["id"]
        if c["status"] != "ignored":
            for label in [c.get("display_name"), c.get("nickname"), c.get("photo_tag"), *(c.get("aliases") or [])]:
                norm_name = (label or "").strip().lower()
                if norm_name:
                    name_to_contact_id[norm_name] = c["id"]

    def resolve_token_to_cid(token: str) -> str | None:
        cleaned = (token or "").strip()
        if not cleaned:
            return None
        low = cleaned.lower()
        if low in email_to_contact_id:
            return email_to_contact_id[low]
        if cleaned in contact_by_id:
            return cleaned
        pkey = normalize_phone_key(cleaned)
        if pkey and pkey in phone_to_contact_id:
            return phone_to_contact_id[pkey]
        if low in name_to_contact_id:
            return name_to_contact_id[low]
        return None

    # Build detailed provenance (category -> origin) and multi-channel co-participant edges
    ignored_ids = {c["id"] for c in contacts if c["status"] == "ignored"}
    pair_counts: dict[tuple[str, str], dict[str, Any]] = {}
    contact_source_details: dict[str, dict[tuple[str, str], int]] = {}

    def record_source_detail(cid: str, category: str, origin: str, count: int = 1) -> None:
        bucket = contact_source_details.setdefault(cid, {})
        key = (category, origin)
        bucket[key] = bucket.get(key, 0) + count

    # Seed contact-source origins already present on curated records
    for c in contacts:
        for src in c.get("sources") or []:
            if src in {"iphone_vcard", "google_csv", "vcard", "csv"}:
                record_source_detail(c["id"], "contacts", src, 1)

    for msg in messages:
        channel = msg.get("channel", "email")
        ts = msg.get("timestamp") or ""
        matched_ids: set[str] = set()
        matched_emails_by_cid: dict[str, set[str]] = {}
        tokens = list(msg.get("participants", []))
        if msg.get("sender_phone"):
            tokens.append(msg["sender_phone"])
        for tok in tokens:
            cid = resolve_token_to_cid(tok)
            if cid and cid not in ignored_ids:
                matched_ids.add(cid)
                if "@" in str(tok):
                    matched_emails_by_cid.setdefault(cid, set()).add(str(tok).strip().lower())

        # Determine detailed source origin(s) for provenance & edge tracing
        msg_origins: list[tuple[str, str]] = []
        if channel == "email":
            seen_acct: set[str] = set()
            for s in msg.get("sources") or []:
                acct = str(s.get("account") or "").strip() or "unlabeled"
                if acct not in seen_acct:
                    seen_acct.add(acct)
                    msg_origins.append(("email", acct))
            if not msg_origins:
                msg_origins.append(("email", "unlabeled"))
            for cid in matched_ids:
                for cat, orig in msg_origins:
                    record_source_detail(cid, cat, orig, 1)
        else:
            cat = "messaging" if channel in {"whatsapp", "viber", "zalo"} else channel
            msg_origins.append((cat, channel))
            for cid in matched_ids:
                contact = contact_by_id[cid]
                if channel not in contact["sources"]:
                    contact["sources"] = sorted(set(contact["sources"] + [channel]))
                contact["interaction_count"] += 1
                if ts and ts[:10] > (contact.get("last_interaction") or ""):
                    contact["last_interaction"] = ts[:10]
                    contact["warmth"] = compute_warmth(ts, ref_dt, high_days, medium_days)
                record_source_detail(cid, cat, channel, 1)

        topic = normalize_topic(msg.get("subject", "")) if channel == "email" else ""
        is_group = len(matched_ids) >= 3
        origin_tags = [f"{cat}:{orig}" for cat, orig in msg_origins]

        for a, b in itertools.combinations(sorted(matched_ids), 2):
            key = (a, b)
            entry = pair_counts.setdefault(
                key,
                {
                    "count": 0,
                    "via_group_count": 0,
                    "channels": set(),
                    "source_origins": set(),
                    "via_emails": set(),
                    "topics": [],
                    "last_seen": "",
                },
            )
            entry["count"] += 1
            if is_group:
                entry["via_group_count"] += 1
            entry["channels"].add(channel)
            entry["source_origins"].update(origin_tags)
            entry["via_emails"].update(matched_emails_by_cid.get(a, set()))
            entry["via_emails"].update(matched_emails_by_cid.get(b, set()))
            if topic and topic not in entry["topics"] and len(entry["topics"]) < 5:
                entry["topics"].append(topic)
            if ts > entry["last_seen"]:
                entry["last_seen"] = ts

    # Add photo co-appearance signals and edges
    for event in photo_events or []:
        ts = event.get("captured_at") or ""
        photo_origin = str(event.get("event_group") or "photo_sidecar").strip()
        matched_ids: set[str] = set()
        for pc in event.get("person_clusters") or []:
            cid = None
            if pc.get("contact_id") and pc["contact_id"] in contact_by_id:
                cid = pc["contact_id"]
            elif pc.get("name"):
                cid = resolve_token_to_cid(pc["name"])
            if cid and cid not in ignored_ids:
                pc["contact_id"] = cid
                matched_ids.add(cid)
                contact = contact_by_id[cid]
                if "photos" not in contact["sources"]:
                    contact["sources"] = sorted(set(contact["sources"] + ["photos"]))
                contact["interaction_count"] += 1
                if ts and ts[:10] > (contact.get("last_interaction") or ""):
                    contact["last_interaction"] = ts[:10]
                    contact["warmth"] = compute_warmth(ts, ref_dt, high_days, medium_days)
                record_source_detail(cid, "photos", photo_origin, 1)

        is_group = len(matched_ids) >= 3
        for a, b in itertools.combinations(sorted(matched_ids), 2):
            key = (a, b)
            entry = pair_counts.setdefault(
                key,
                {
                    "count": 0,
                    "via_group_count": 0,
                    "channels": set(),
                    "source_origins": set(),
                    "via_emails": set(),
                    "topics": [],
                    "last_seen": "",
                },
            )
            entry["count"] += 1
            if is_group:
                entry["via_group_count"] += 1
            entry["channels"].add("photo")
            entry["source_origins"].add(f"photos:{photo_origin}")
            if event.get("event_group"):
                grp_topic = str(event["event_group"]).strip()[:80]
                if grp_topic not in entry["topics"] and len(entry["topics"]) < 5:
                    entry["topics"].append(grp_topic)
            if ts > entry["last_seen"]:
                entry["last_seen"] = ts

    for c in contacts:
        details_map = contact_source_details.get(c["id"], {})
        c["source_details"] = [
            {"category": cat, "origin": orig, "count": cnt}
            for (cat, orig), cnt in sorted(details_map.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
        ]

    contacts.sort(key=lambda c: (c["status"] == "ignored", -c["interaction_count"], c["display_name"].lower()))

    max_count = max((v["count"] for v in pair_counts.values()), default=1)
    edges: list[dict[str, Any]] = []
    for (src, dst), info in sorted(pair_counts.items()):
        weight = round(max(0.2, info["count"] / max_count), 2)
        edges.append(
            {
                "source": src,
                "target": dst,
                "weight": weight,
                "channels": sorted(info["channels"]),
                "label": f"{info['count']} shared interaction{'s' if info['count'] != 1 else ''}",
                "last_seen": info["last_seen"][:10] if info["last_seen"] else "",
                "shared_count": info["count"],
                "via_group_count": info["via_group_count"],
                "source_origins": sorted(info["source_origins"]),
                "via_emails": sorted(info["via_emails"]),
                "topics": info["topics"],
            }
        )

    return contacts, edges


def build_curated(
    parsed_dir: Path,
    state_dir: Path,
    out_dir: Path,
    rules_dir: Path | None = None,
    dataset_mode: str = "local_private",
    reference_date: datetime | None = None,
) -> dict[str, Any]:
    rules = load_all_rules(rules_dir)
    identity_map = load_identity_map(rules_dir)
    messages = read_jsonl(parsed_dir / "email" / "messages.jsonl")
    for plat in ("whatsapp", "viber", "zalo"):
        messages.extend(read_jsonl(parsed_dir / "messaging" / f"{plat}.jsonl"))

    contact_sources = read_jsonl(parsed_dir / "contacts" / "sources.jsonl")
    photo_events = read_jsonl(parsed_dir / "photos" / "events.jsonl")

    contacts, edges = resolve_contacts(
        contact_sources,
        messages,
        rules,
        reference_date,
        photo_events=photo_events,
        identity_map=identity_map,
    )
    decisions = read_curation_decisions(state_dir / "curation-decisions.json")
    if decisions:
        apply_curation_decisions(contacts, decisions)

    ref_dt = reference_date or datetime.now(timezone.utc)
    warmth_cfg = rules["curation"].get("warmth_windows_days", {})
    contacts, edges = consolidate_self_contacts(
        contacts,
        edges,
        ref_dt=ref_dt,
        high_days=int(warmth_cfg.get("high", 30)),
        medium_days=int(warmth_cfg.get("medium", 120)),
    )

    manifest_specs = [
        ("email", "email-manifest.json"),
        ("contacts", "contacts-manifest.json"),
        ("whatsapp", "messaging-whatsapp-manifest.json"),
        ("viber", "messaging-viber-manifest.json"),
        ("zalo", "messaging-zalo-manifest.json"),
        ("photo", "photos-manifest.json"),
    ]
    ingestion_runs: list[dict[str, Any]] = []
    for channel, manifest_name in manifest_specs:
        manifest = read_manifest(state_dir / manifest_name)
        for filename, meta in sorted(manifest.get("files", {}).items()):
            dupes = meta.get("duplicates_merged", 0)
            run_entry: dict[str, Any] = {
                "file": filename,
                "channel": channel,
                "messages_seen": meta.get("messages_seen", 0),
                "new_unique_added": meta.get("new_unique_added", 0),
                "duplicates_merged": dupes,
                "status": "deduplicated" if dupes > 0 else "ingested",
            }
            if meta.get("account"):
                run_entry["account"] = meta["account"]
            ingestion_runs.append(run_entry)

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    summary = {
        "contacts_total": len(contacts),
        "curated_count": sum(1 for c in contacts if c["status"] == "curated"),
        "iphone_synced_count": sum(1 for c in contacts if "iphone" in c["sync_targets"]),
        "candidate_count": sum(1 for c in contacts if c["status"] == "candidate"),
        "conflict_count": sum(1 for c in contacts if c["conflicts"]),
        "ignored_noise_count": sum(1 for c in contacts if c["status"] == "ignored"),
        "unique_messages": len(messages),
        "photo_events": len(photo_events),
        "backups_ingested": len(ingestion_runs),
    }

    dataset = {
        "dataset_mode": dataset_mode,
        "generated_at": now_iso,
        "notice": (
            "Local private dataset generated from data/parsed/ (never commit)."
            if dataset_mode == "local_private"
            else "Synthetic dataset generated from examples/."
        ),
        "summary": summary,
        "contacts": contacts,
        "edges": edges,
        "ingestion_runs": ingestion_runs,
        "photo_events": photo_events,
        "active_rules": active_rule_summaries(rules_dir),
    }

    (out_dir / "contacts").mkdir(parents=True, exist_ok=True)
    (out_dir / "graph").mkdir(parents=True, exist_ok=True)

    (out_dir / "contacts" / "master.json").write_text(
        json.dumps(contacts, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "graph" / "network.json").write_text(
        json.dumps({"edges": edges}, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "dataset.json").write_text(
        json.dumps(dataset, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build curated master contacts, relationship graph, and UI dataset from parsed JSONL."
    )
    parser.add_argument("--parsed-dir", type=Path, default=Path("data/parsed"))
    parser.add_argument("--state-dir", type=Path, default=Path("data/state"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/curated"))
    parser.add_argument("--rules-dir", type=Path, default=Path("rules"))
    parser.add_argument(
        "--dataset-mode",
        choices=("local_private", "synthetic_demo"),
        default="local_private",
    )
    args = parser.parse_args()

    summary = build_curated(
        parsed_dir=args.parsed_dir,
        state_dir=args.state_dir,
        out_dir=args.out_dir,
        rules_dir=args.rules_dir,
        dataset_mode=args.dataset_mode,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
