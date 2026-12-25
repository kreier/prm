# Local Parsed Data Directory (Gitignored)

Normalized JSON outputs generated deterministically from `data/raw/` by importers in `scripts/`.
Everything in this directory can be safely regenerated from `data/raw/` and `rules/`.

- `email/` — Deduplicated message JSONL/JSON records and ingestion manifest.
- `contacts/` — Normalized contact source records preserving origin system metadata.
- `photos/` — Normalized photo-event records (timestamp, coarse location, cluster/person tags).
- `messaging/` — Normalized message records from WhatsApp, Zalo, Viber, and future adapters.
