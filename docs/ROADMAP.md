# Roadmap

## Phase 0 — Foundation (Current)
- [x] Strict code/data separation (`.gitignore`, `PRIVACY.md`, `.githooks/pre-commit`, `scripts/check_privacy.py`)
- [x] Agentic instructions (`AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`)
- [x] Initial ADRs (`0000`–`0008`) and early-stage decision matrix (`docs/DECISIONS.md`)
- [x] Canonical JSON schemas (`schemas/`) and default rule templates (`rules/`)
- [x] Starter incremental, idempotent MBOX → JSONL importer (`scripts/import_mbox.py`)
- [x] Synthetic overlapping `.mbox` fixtures and demo dataset (`examples/`)
- [x] Zero-build localhost & GitHub Pages demo web UI (`web/`)
- [x] GitHub Actions workflows (CI, Privacy Guard, GitHub Pages, ADR Check, Link Check)

## Phase 1 — Core Ingestion & Index (Current)
- [x] vCard (`.vcf`) and Google/CSV contact importer (`scripts/import_contacts.py`)
- [x] Local SQLite rebuildable index (`scripts/build_index.py` → `data/state/prm.sqlite`) with FTS5 search
- [x] Deterministic identity resolution engine (`scripts/build_curated.py`) producing `data/curated/contacts/master.json`, `graph/network.json`, and `dataset.json`
- [x] Rules override loader (`scripts/rules_loader.py`) merging `rules/*.default.json` with `rules/overrides/*.local.json`

## Phase 2 — Contact Curation & Selective iPhone Sync (Current)
- [x] Interactive curation queue in localhost web UI (backed by local Python API bound to `127.0.0.1`)
- [x] Duplicate, stale-field, and mistake detector (`scripts/audit_contacts.py`)
- [x] Dry-run selective export (`scripts/export_sync.py`) generating diff report + clean `.vcf` for `sync_targets: ["iphone"]`

## Phase 3 — Messaging & Photo Networks (Current)
- [x] WhatsApp `.txt`/`.zip` parser (`scripts/import_messaging.py --platform whatsapp`)
- [x] Viber export adapter (`scripts/import_messaging.py --platform viber`)
- [x] Zalo export/bridge adapter (`scripts/import_messaging.py --platform zalo`)
- [x] Photo metadata sidecar importer (`scripts/import_photos.py`) building coarse-location co-appearance graph edges

## Phase 4 — Analytics & Richer UI
- [ ] Relationship warmth / decay scoring and reconnect nudges
- [ ] Interactive force-directed network explorer & timeline filters
- [ ] Optional evaluation of migrating `web/` to Vite + React + TypeScript if complexity warrants it
