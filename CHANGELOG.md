# Changelog

All notable changes to `prm` (Personal Relationship Manager) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-25

Initial public release of `prm` — a local-first, privacy-hardened Personal Relationship Manager with a synthetic-data GitHub Pages demo.

### Added

- **Architecture & Privacy Foundation (Phase 0)**
  - Strict code/data separation: gitignored `data/` and `rules/overrides/` with placeholder-only tracking, `.githooks/pre-commit`, `scripts/check_privacy.py`, and `.github/workflows/privacy-guard.yml`.
  - Complete ADR suite (`0001`–`0009`, all **Accepted**) plus [docs/DECISIONS.md](docs/DECISIONS.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [PRIVACY.md](PRIVACY.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [AGENTS.md](AGENTS.md).
  - Canonical JSON Schemas under `schemas/` for contacts, contact sources, interactions, photo events, relationship edges, ingestion manifests, sync reports, and identity maps.
  - Five GitHub Actions workflows upgraded to latest Node 24/ESM major tags for full Git **SHA-256** repository compatibility (`checkout@v7`, `setup-python@v7`, `setup-node@v7`, `configure-pages@v6`, `upload-pages-artifact@v5`, `deploy-pages@v5`), plus `/api/v1/status.json` generation during Pages deployment.
  - Synthetic RFC 2606 (`example.com`, `example.org`, `example.net`) and `+1-555-01xx` fixtures under `examples/`.

- **Core Ingestion, Resolution & Index (Phase 1)**
  - `scripts/import_mbox.py`: incremental, idempotent MBOX → JSONL importer supporting overlapping backups, `Message-ID` primary deduplication with SHA-256 content-fingerprint fallback, extensionless Thunderbird-style mail folders (header sniffing for `From `), nested account folders, and `--account` provenance tags.
  - `scripts/import_contacts.py`: incremental `.vcf` (vCard 3.0/4.0 with line unfolding) and `.csv` (Google/generic) contact importer.
  - `scripts/rules_loader.py`: deep-merges committed `rules/*.default.json` with gitignored `rules/overrides/*.local.json` and loads `rules/overrides/identity_map.local.json`.
  - `scripts/build_curated.py`: deterministic union-find identity resolution (exact email/phone auto-merge, never fuzzy auto-merge), `noreply@` noise filtering, cross-source conflict detection, and relationship graph generation.
  - `scripts/build_index.py`: rebuildable local SQLite database (`data/state/prm.sqlite`) with **FTS5** full-text search across both `interactions_fts` and `contacts_fts` (including nicknames, aliases, `photo_tag`, and linked emails).

- **Contact Curation, Identity Mapping & Selective Sync (Phase 2)**
  - `scripts/audit_contacts.py`: detects malformed emails, missing E.164 country codes, duplicate emails/phones, fuzzy duplicate name proposals (review-only), unresolved conflicts, missing contact info, and stale curated records.
  - `scripts/export_sync.py`: dry-run selective sync diff (`iphone-diff.json`) and clean vCard 3.0 export (`iphone-export.vcf`) enforcing explicit opt-in (`status == "curated"` + `"iphone"` in `sync_targets`) and `never_overwrite_fields`.
  - `scripts/export_data.py`: exports deduplicated emails and contact lists as JSON (either globally or scoped to one email account label).
  - Persistent human curation decisions (`data/state/curation-decisions.json`) and local identity map (`rules/overrides/identity_map.local.json` + synthetic template `rules/identity_map.example.json`) supporting structured multilingual names (`given_name`, `middle_name`, `family_name`, `nickname`, `name_order`), `aliases[]`, `photo_tag`, and `is_self` (ADR-0009).

- **Messaging & Photo Networks (Phase 3)**
  - `scripts/import_messaging.py`: isolated adapters for WhatsApp (`.txt` / `.zip` without extracting binary media), Viber (`.csv`), and Zalo (`.json` / `.jsonl` / `.csv`).
  - `scripts/import_photos.py`: metadata-only photo sidecar importer (PRM, Immich-style, generic JSON/JSONL) coarsening GPS coordinates to ~1 km (`lat_coarse` / `lon_coarse`) and linking co-appearances into graph edges.

- **Localhost & GitHub Pages Web UI**
  - Zero-dependency ES-module interface (`web/`) with **Light / Dark mode** toggle (persists preference in `localStorage` and respects `prefers-color-scheme`).
  - Five views: **Overview**, **Contacts & Sync** (inline curation, structured name/alias/`is_self` editor, one-click duplicate merge, dry-run iPhone sync diff, data quality audit), **Relationship Graph**, **Statistics** (contact & name completeness, sources/channels, email counts by year, top domains, local disk & archive sizes, most active contacts), and **Imports & Rules** (local upload & folder scan for extensionless mbox files, scoped JSON export buttons for emails, contacts, and identity map).
  - Localhost-only server (`scripts/serve_local.py --local`) bound strictly to `127.0.0.1` with loopback `Host` header guards for all write endpoints.

### Security & Privacy

- All personal data, parsed exports, SQLite indexes, rule overrides, and identity maps stay strictly outside git.
- Write and raw-data export endpoints are disabled (`403`) in `synthetic_demo` mode and on GitHub Pages.
- Automated privacy scanning runs locally (`.githooks/pre-commit`) and in CI (`privacy-guard.yml`).

[0.1.0]: https://github.com/kreier/prm/releases/tag/v0.1.0
