#!/usr/bin/env python3
"""Rebuildable local SQLite (FTS5) query index for prm (ADR-0002).

Builds a local SQLite database from canonical JSONL/JSON files under
`data/parsed/` and `data/curated/`. Safe to delete and rebuild at any time.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_sqlite_index(
    parsed_dir: Path,
    curated_dir: Path,
    db_path: Path,
) -> dict[str, int]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    messages = _read_jsonl(parsed_dir / "email" / "messages.jsonl")
    for plat in ("whatsapp", "viber", "zalo"):
        messages.extend(_read_jsonl(parsed_dir / "messaging" / f"{plat}.jsonl"))
    photo_events = _read_jsonl(parsed_dir / "photos" / "events.jsonl")
    contacts = _read_json(curated_dir / "contacts" / "master.json", [])
    network = _read_json(curated_dir / "graph" / "network.json", {"edges": []})
    edges = network.get("edges", [])

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE contacts (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                given_name TEXT,
                middle_name TEXT,
                family_name TEXT,
                nickname TEXT,
                aliases_json TEXT NOT NULL,
                photo_tag TEXT,
                is_self INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                emails_json TEXT NOT NULL,
                phones_json TEXT NOT NULL,
                organization TEXT,
                role TEXT,
                location TEXT,
                sync_targets_json TEXT NOT NULL,
                sources_json TEXT NOT NULL,
                last_interaction TEXT,
                interaction_count INTEGER NOT NULL DEFAULT 0,
                warmth TEXT,
                conflicts_json TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE contacts_fts USING fts5(
                id UNINDEXED,
                display_name,
                nickname,
                aliases,
                photo_tag,
                emails,
                phones,
                organization
            );

            CREATE TABLE interactions (
                canonical_id TEXT PRIMARY KEY,
                channel TEXT NOT NULL,
                timestamp TEXT,
                sender TEXT,
                participants_json TEXT NOT NULL,
                subject TEXT,
                snippet TEXT,
                attachment_count INTEGER NOT NULL DEFAULT 0,
                sources_json TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE interactions_fts USING fts5(
                canonical_id UNINDEXED,
                subject,
                snippet,
                participants
            );

            CREATE TABLE edges (
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                weight REAL NOT NULL,
                channels_json TEXT NOT NULL,
                label TEXT,
                last_seen TEXT,
                PRIMARY KEY (source, target)
            );

            CREATE TABLE photo_events (
                photo_id TEXT PRIMARY KEY,
                captured_at TEXT,
                location_json TEXT,
                person_clusters_json TEXT NOT NULL,
                event_group TEXT
            );
            """
        )

        for c in contacts:
            aliases = c.get("aliases", [])
            emails = c.get("emails", [])
            phones = c.get("phones", [])
            conn.execute(
                """
                INSERT INTO contacts (
                    id, display_name, given_name, middle_name, family_name,
                    nickname, aliases_json, photo_tag, is_self, status,
                    emails_json, phones_json, organization, role, location,
                    sync_targets_json, sources_json, last_interaction,
                    interaction_count, warmth, conflicts_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c["id"],
                    c["display_name"],
                    c.get("given_name", ""),
                    c.get("middle_name", ""),
                    c.get("family_name", ""),
                    c.get("nickname", ""),
                    json.dumps(aliases),
                    c.get("photo_tag", ""),
                    1 if c.get("is_self") else 0,
                    c["status"],
                    json.dumps(emails),
                    json.dumps(phones),
                    c.get("organization", ""),
                    c.get("role", ""),
                    c.get("location", ""),
                    json.dumps(c.get("sync_targets", [])),
                    json.dumps(c.get("sources", [])),
                    c.get("last_interaction", ""),
                    int(c.get("interaction_count", 0)),
                    c.get("warmth", "low"),
                    json.dumps(c.get("conflicts", [])),
                ),
            )
            conn.execute(
                """
                INSERT INTO contacts_fts (
                    id, display_name, nickname, aliases, photo_tag, emails, phones, organization
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c["id"],
                    c["display_name"],
                    c.get("nickname", ""),
                    " ".join(aliases),
                    c.get("photo_tag", ""),
                    " ".join(emails),
                    " ".join(phones),
                    c.get("organization", ""),
                ),
            )

        for m in messages:
            participants = m.get("participants", [])
            conn.execute(
                """
                INSERT INTO interactions (
                    canonical_id, channel, timestamp, sender, participants_json,
                    subject, snippet, attachment_count, sources_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    m["canonical_id"],
                    m.get("channel", "email"),
                    m.get("timestamp") or "",
                    m.get("from", ""),
                    json.dumps(participants),
                    m.get("subject", ""),
                    m.get("snippet", ""),
                    int(m.get("attachment_count", 0)),
                    json.dumps(m.get("sources", [])),
                ),
            )
            conn.execute(
                """
                INSERT INTO interactions_fts (canonical_id, subject, snippet, participants)
                VALUES (?, ?, ?, ?)
                """,
                (
                    m["canonical_id"],
                    m.get("subject", ""),
                    m.get("snippet", ""),
                    " ".join(participants),
                ),
            )

        for e in edges:
            conn.execute(
                """
                INSERT INTO edges (source, target, weight, channels_json, label, last_seen)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    e["source"],
                    e["target"],
                    float(e.get("weight", 0.0)),
                    json.dumps(e.get("channels", [])),
                    e.get("label", ""),
                    e.get("last_seen", ""),
                ),
            )

        for p in photo_events:
            conn.execute(
                """
                INSERT INTO photo_events (
                    photo_id, captured_at, location_json, person_clusters_json, event_group
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    p["photo_id"],
                    p.get("captured_at", ""),
                    json.dumps(p.get("location", {})),
                    json.dumps(p.get("person_clusters", [])),
                    p.get("event_group", ""),
                ),
            )

        conn.commit()
    finally:
        conn.close()

    return {
        "contacts_indexed": len(contacts),
        "interactions_indexed": len(messages),
        "edges_indexed": len(edges),
        "photo_events_indexed": len(photo_events),
    }


def search_interactions(db_path: Path, query: str) -> list[dict[str, str]]:
    """Run an FTS5 query against the rebuilt local SQLite index."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT i.canonical_id, i.timestamp, i.sender, i.subject, i.snippet
            FROM interactions_fts f
            JOIN interactions i ON i.canonical_id = f.canonical_id
            WHERE interactions_fts MATCH ?
            ORDER BY i.timestamp DESC
            """,
            (query,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def search_contacts(db_path: Path, query: str) -> list[dict[str, Any]]:
    """Search contacts across display name, nickname, aliases, photo_tag, emails, and phones."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT c.id, c.display_name, c.nickname, c.aliases_json, c.emails_json, c.photo_tag, c.is_self
            FROM contacts_fts f
            JOIN contacts c ON c.id = f.id
            WHERE contacts_fts MATCH ?
            ORDER BY c.interaction_count DESC
            """,
            (query,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild local SQLite (FTS5) index from canonical JSONL/JSON data."
    )
    parser.add_argument("--parsed-dir", type=Path, default=Path("data/parsed"))
    parser.add_argument("--curated-dir", type=Path, default=Path("data/curated"))
    parser.add_argument("--db", type=Path, default=Path("data/state/prm.sqlite"))
    parser.add_argument("--search", type=str, default="", help="Optional FTS5 query to run after indexing.")
    args = parser.parse_args()

    stats = build_sqlite_index(args.parsed_dir, args.curated_dir, args.db)
    print(json.dumps(stats, indent=2))
    if args.search:
        hits = search_interactions(args.db, args.search)
        print(json.dumps(hits, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
