# AGENTS.md — Repository Guide for Coding Agents

This file defines the canonical rules, invariants, and workflows for any AI agent or automated contributor working in `prm`.

## Mission

`prm` is a local-first Personal Relationship Manager (personal CRM) that ingests emails (`.mbox`), contact lists, photo metadata (face clusters, geolocation, timestamp), and messaging exports (WhatsApp, Zalo, Viber) into a private relationship graph managed via a localhost web UI — with a synthetic-data demo published to GitHub Pages.

## Non-Negotiable Invariants

1. **Zero Personal Data in Git**
   - Never read, copy, summarize, or commit files from `data/` (except `README.md`/`.gitkeep`) or `rules/overrides/`.
   - Never add real names, real email addresses, real phone numbers, real addresses, raw photos, `.mbox` backups (except synthetic RFC 2606 files under `examples/raw/email/`), `.vcf`, `.sqlite`, `.db`, or face embeddings.
   - All examples and test fixtures must use RFC 2606 domains (`example.com`, `example.org`, `example.net`, `example.test`, `example.invalid`) and fictional phone numbers (`+1-555-0100` to `+1-555-0199`).

2. **Immutable Raw Input & Idempotent Ingestion**
   - Importers must never modify or delete files inside `data/raw/`.
   - Re-running an importer across overlapping backups must converge to the exact same canonical records without duplicating entries or dropping provenance.

3. **Selective External Contact Sync**
   - Never design or enable automatic blind pushes from discovered email/chat contacts to external address books (e.g., iPhone/iCloud).
   - Promotion to sync targets is always explicit and opt-in, governed by `rules/contact_sync.default.json` and local overrides.

4. **Demo / Local Parity Without Leakage**
   - GitHub Pages builds (`web/` + `examples/`) must never reference or bundle `data/` or `rules/overrides/`.
   - The web UI must visibly display whether it is running on **Synthetic Demo Data** or **Local Private Data**.

5. **ADRs & Schemas Stay in Sync**
   - Architectural decisions require a numbered ADR in `docs/adr/` (copy `0000-template.md`) and an updated row in `docs/adr/README.md`.
   - Changes to parsed or curated JSON shapes must update the matching JSON Schema under `schemas/` and tests under `tests/`.

## Repository Map

- `data/` — Local private workspace (gitignored contents).
- `rules/` — Committed default rules (`*.default.json`) + gitignored `rules/overrides/`.
- `schemas/` — Canonical JSON Schema definitions.
- `examples/` — Safe synthetic backups and curated demo dataset.
- `scripts/` — `import_mbox.py`, `import_contacts.py`, `import_messaging.py`, `import_photos.py`, `rules_loader.py`, `build_curated.py`, `build_index.py`, `audit_contacts.py`, `export_sync.py`, `export_data.py`, `check_privacy.py`, `validate_repo.py`, `serve_local.py`.
- `web/` — Zero-dependency localhost + GitHub Pages web interface.
- `docs/adr/` — Architecture Decision Records (`0000`–`0008+`).
- `tests/` — Standard-library unit and integration tests.

## Required Verification Before Completing Changes

Run all three commands and fix any failure before finishing:

```bash
python3 scripts/check_privacy.py
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
```

For changes under `web/`, also verify JavaScript syntax:

```bash
node --check web/app.js
```

## Decision Status Policy

- Treat ADRs marked `Accepted` as active constraints.
- Treat ADRs marked `Proposed` as recommended defaults open to refinement with user confirmation (especially before adding heavy third-party dependencies or external databases).
