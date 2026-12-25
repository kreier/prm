# ADR-0004: Incremental, Idempotent MBOX and Backup Ingestion

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

Email backups (e.g., Google Takeout, Thunderbird, Apple Mail `.mbox` exports) are frequently taken multiple times over months or years, resulting in overlapping backups. The user needs to drop a newer `.mbox` archive alongside an older one in `data/raw/email/` and update the database without duplicating messages, losing earlier records that were deleted later, or mutating raw backups.

## Options Considered

1. **Overwrite old archive with new archive** — Loses emails deleted between backups and breaks auditability.
2. **Timestamp-only watermark filtering** — Fails on missing/malformed `Date` headers, timezone shifts, and overlapping exports from multiple mail clients.
3. **Append-only raw files + content-addressed manifest + deterministic canonical message IDs** — Deduplicates cleanly across arbitrary overlapping backups while tracking every source file where a message appeared.

## Decision

Treat `data/raw/email/` as immutable and append-only. For every message ingested by `scripts/import_mbox.py`:
- Record source file SHA-256 checksum, size, and ingest timestamp in `manifest.json`.
- Compute `canonical_id` from the normalized `Message-ID` header (lowercase, trimmed, angle brackets stripped) hashed with SHA-256; if absent, compute a fallback SHA-256 fingerprint from `(date_iso, from, sorted(to), subject, body_excerpt)`.
- Upsert into the canonical message store: never create duplicate rows for matching `canonical_id`, and append the new source reference to `sources[]`.
- Default to storing headers plus a sanitized snippet (up to 240 chars) and body SHA-256 hash; support `--include-body` only as an explicit local option.

## Consequences

- **Positive:** Fully idempotent re-runs, resilient to overlapping or partially overlapping backups, and preserves provenance.
- **Negative / Trade-offs:** Messages with identical missing `Message-ID` headers and identical headers/excerpt could collide unless body hash is included in the fallback fingerprint (mitigated by hashing the excerpt/body).
- **Follow-up:** Apply the same manifest + provenance contract to contact, photo, and messaging importers.
