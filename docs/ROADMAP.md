# Roadmap

## Phase 0 — Foundation (`v0.1.0`)
- [x] Strict code/data separation (`.gitignore`, `PRIVACY.md`, `.githooks/pre-commit`, `scripts/check_privacy.py`)
- [x] Agentic instructions (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`)
- [x] Accepted ADRs (`0001`–`0009`) and early-stage decision matrix (`docs/DECISIONS.md`)
- [x] Canonical JSON schemas (`schemas/`) and default rule templates (`rules/`)
- [x] Incremental, idempotent MBOX → JSONL importer (`scripts/import_mbox.py`, including extensionless folders & account labels)
- [x] Synthetic overlapping `.mbox` fixtures and demo dataset (`examples/`)
- [x] Zero-build localhost & GitHub Pages demo web UI (`web/`) with Light/Dark mode and Statistics tab
- [x] GitHub Actions workflows upgraded for SHA-256 repository support (CI, Privacy Guard, GitHub Pages + status API, ADR Check, Link Check)

## Phase 1 — Core Ingestion & Index (`v0.1.0`)
- [x] vCard (`.vcf`) and Google/CSV contact importer (`scripts/import_contacts.py`)
- [x] Local SQLite rebuildable index (`scripts/build_index.py` → `data/state/prm.sqlite`) with FTS5 search (`interactions_fts` + `contacts_fts`)
- [x] Deterministic identity resolution engine (`scripts/build_curated.py`) producing `data/curated/contacts/master.json`, `graph/network.json`, and `dataset.json`
- [x] Rules override loader (`scripts/rules_loader.py`) merging `rules/*.default.json` with `rules/overrides/*.local.json` and `identity_map.local.json`

## Phase 2 — Contact Curation & Selective iPhone Sync (`v0.1.0`)
- [x] Interactive curation queue, name/alias/`is_self` editor, and duplicate merge in localhost web UI (bound to `127.0.0.1`)
- [x] Duplicate, stale-field, and mistake detector (`scripts/audit_contacts.py`)
- [x] Dry-run selective export (`scripts/export_sync.py`) generating diff report + clean `.vcf` for `sync_targets: ["iphone"]`
- [x] Scoped JSON export (`scripts/export_data.py`) for emails, contacts, and identity map

## Phase 3 — Messaging & Photo Networks (`v0.1.0`)
- [x] WhatsApp `.txt`/`.zip` parser (`scripts/import_messaging.py --platform whatsapp`)
- [x] Viber export adapter (`scripts/import_messaging.py --platform viber`)
- [x] Zalo export/bridge adapter (`scripts/import_messaging.py --platform zalo`)
- [x] Photo metadata sidecar importer (`scripts/import_photos.py`) building coarse-location co-appearance graph edges

## Phase 4 — Analytics & Richer UI (Planned)
- [ ] Relationship warmth / decay scoring and reconnect nudges
- [ ] Interactive force-directed network explorer & timeline filters
- [ ] Optional XMP/Immich write-back exporter using canonical `photo_tag` (ADR-0009)
- [ ] Optional evaluation of migrating `web/` to Vite + React + TypeScript if complexity warrants it
