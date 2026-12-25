# ADR-0007: Adapter-Per-Platform Messaging Ingestion (WhatsApp, Zalo, Viber)

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

Personal communications span email plus messaging apps including WhatsApp, Zalo, and Viber. Each platform differs drastically in export format, stability, phone-number formatting, media handling, and access constraints (e.g., WhatsApp offers `.txt`/`.zip` chat exports; Viber offers CSV backups depending on OS; Zalo has limited open export formats and may rely on user-exported backups or manual/desktop exports).

## Options Considered

1. **Single monolithic parser with platform conditionals** — Brittle; one platform format change risks breaking all importers.
2. **Independent adapter-per-platform converting raw exports into one unified `schemas/interaction.schema.json` JSONL stream** — Isolated, testable, easy to add future platforms (Signal, Telegram, iMessage, SMS).

## Decision

Implement each messaging source as an isolated adapter reading from `data/raw/messaging/<platform>/` and writing normalized records to `data/parsed/messaging/<platform>.jsonl` matching `schemas/interaction.schema.json`:
- Normalize phone numbers to E.164 format (with configurable default region in local overrides) for cross-platform identity linking.
- Strip/skip raw binary media attachments by default; record attachment metadata only (type, count, filename hash).
- Never automate scraping or bypass platform encryption/access controls; ingest only user-authorized local exports.

## Consequences

- **Positive:** Clean separation per platform; future apps plug into the exact same schema and graph builder.
- **Negative / Trade-offs:** Platforms without native export formats (notably Zalo) may initially require a semi-manual export step.
- **Follow-up:** Ship WhatsApp `.txt`/`.zip` adapter first, followed by Viber and Zalo once sample synthetic fixtures are added.
