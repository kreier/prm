# Changelog

All notable changes to `prm` (Personal Relationship Manager) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.7.0] - 2026-12-26

### Added

- **Pipeline-Generated GitHub Pages Demo** (`scripts/build_demo.py`, `examples/raw/`, `examples/identity_map.demo.json`, `.github/workflows/pages.yml`):
  - Expanded synthetic `examples/raw/` fixtures (14.7 KB total, RFC 2606 + `+1-555-01xx` only) with extensionless multi-account mbox archives (`personal-archive/INBOX`, Unicode `work-archive/Entwürfe`), overlapping deduplication backups, `multipart/mixed` attachments, 2025/2026 emails, richer WhatsApp/Zalo/Viber chats, 5 photo events, and a Vietnamese `family_given` contact (`Tran Ngoc Hana`).
  - Added `scripts/build_demo.py` to execute the real Python ingestion, curation, identity-map consolidation, SQLite FTS5 indexing, and workspace stats pipeline in an isolated temporary directory — keeping Python as the single source of truth for both local mode and GitHub Pages.
  - Updated `pages.yml` to run `python3 scripts/build_demo.py --out _site/data/demo-dataset.json` during CI build and trigger on `examples/**`, `rules/*.default.json`, `scripts/**`, and `web/**`.
  - Generated `examples/curated/demo-dataset.json` directly from the pipeline (9 contacts, 30 unique messages, 5 photo events, 35 `demo_interactions`, 10 ingestion runs, real `demo_stats` including folder & SQLite sizes).
- **Rich Demo Preview & Unsaved Changes Pill** (`web/`):
  - Shared interactions and per-email modals now display pipeline-parsed `demo_interactions` with working **Short preview / Full email** toggle in synthetic demo mode.
  - Statistics in demo mode now render real build-time `demo_stats` (`source_breakdown`, `by_year`, `top_domains`, `with_attachments`, `account_export_counts`, and folder/SQLite archive sizes), clearly labeled as synthetic demo pipeline output.
  - Added demo-only **`Unsaved changes (N)`** topbar pill (`#demo-unsaved-btn`, hidden whenever a Python backend is running) with **Download Modified JSON** and **Reset Demo**.
  - Demo-mode Contact Editor clears resolved conflicts for edited fields in browser memory so conflict resolution can be previewed interactively.
  - Demo-mode email JSON export now downloads matching synthetic email messages instead of an empty array.

### Fixed

- Updated `scripts/check_privacy.py` to invoke `git -c core.quotepath=false` so UTF-8 filenames (e.g., `Entwürfe`) are scanned reliably without octal path escaping.
- Updated unit tests across `tests/` for the expanded `examples/raw/` fixtures and added `test_build_demo_dataset_runs_full_pipeline_cleanly` in `tests/test_validate_repo.py`.

## [0.6.0] - 2026-12-26

### Added

- **Relationship Graph Radio Selectors & Live Rebuild** (`schemas/relationship-edge.schema.json`, `scripts/build_curated.py`, `scripts/serve_local.py`, `web/`):
  - Added `via_emails[]` metadata on relationship edges tracking the exact participating email addresses.
  - Integrated **email radio buttons** directly beside each linked email address in the top-right person summary (`All emails` + one radio per address) while keeping email pills clickable to inspect message history.
  - Added **Sources radio selector** (`All sources` + one radio per `source_origin`) inside **Selected Node Details**, with the **Sort connections** selector positioned directly below it.
  - Added **`Update Graph`** button (`POST /api/graph/rebuild`) and automatic graph/SQLite index rebuilds on contact curation, `is_self`, and structured name updates.
- **Counts on Export Buttons** (`scripts/serve_local.py`, `web/`):
  - Added `account_export_counts` and `identity_map_people_count` to `GET /api/stats`.
  - **Imports & Rules** buttons now display live counts: **`Export Emails (N)`**, **`Export Contacts (M)`**, and **`Export Identity Map (K)`**.

### Fixed

- Upgraded `ReusableTCPServer` in `scripts/serve_local.py` to `(socketserver.ThreadingMixIn, socketserver.TCPServer)` with `daemon_threads = True` and `allow_reuse_address = True`, preventing dropped connections during concurrent requests or `--reload` restarts.
- Wrapped `/api/export/identity-map`, `/api/export/emails`, and `/api/export/contacts` in structured JSON error handlers instead of dropping TCP sockets (fixing `Identity map export failed: Failed to fetch`).

## [0.5.0] - 2026-12-25

### Added

- **Short Preview / Full Email Toggle** (`scripts/serve_local.py`, `web/`):
  - Added **`Short preview` / `Full email`** switch pills in the interactions modal header.
  - Added `?full=1` on `/api/interactions/shared` and `/api/interactions/by-email`, reading full plain-text bodies on demand from immutable archives in `data/raw/email/` while preserving line breaks (`\r\n` → `\n` and `white-space: pre-wrap`).
- **Per-Source Export Rows** (`web/`):
  - Replaced the export dropdown in **Imports & Rules** with one row per imported email account plus **All sources & contacts**, each with its own **Export Emails (JSON)** and **Export Contacts (JSON)** buttons alongside **Export Identity Map (JSON)**.
- **Database Maintenance (`Reimport & Compare` + `Delete Derived Database`)** (`scripts/serve_local.py`, `web/`):
  - Added `POST /api/import/mbox/reimport-compare` to freshly re-ingest `data/raw/email/`, rebuild `dataset.json` + `prm.sqlite`, and display a before/after diff (messages, `+added`, `-removed`, contacts, duplicates merged).
  - Added `POST /api/database/reset` (requires typing **`RESET`**) to delete derived files while keeping `data/raw/` and `rules/overrides/identity_map.local.json` intact (with an optional unchecked checkbox for clearing `curation-decisions.json`).

### Fixed

- Preserved Unicode letters and diacritics (e.g., German umlauts, Vietnamese diacritics) in `sanitize_upload_filename` using `NFC` normalization while still blocking path separators, control chars, and Windows-illegal filename characters.

## [0.4.0] - 2026-12-25

### Added

- **Per-Email Counts & Contact Counter** (`schemas/contact.schema.json`, `scripts/build_curated.py`, `web/`):
  - Tracks exact message counts per email address (`email_counts`) preserved across `identity_map` and `is_self` merges.
  - **Contacts & Sync** now displays total/filtered contact count above the table and lists **all** email addresses for each person (sorted highest count first) with individual count badges.
- **Relationship Graph Drill-Down & Sorting** (`scripts/serve_local.py`, `web/`):
  - Added `GET /api/interactions/shared?a=<id>&b=<id>` and `GET /api/interactions/by-email?email=...` to inspect exact emails, messages, and photo events across all linked addresses of a person.
  - Always displays the **`Me` (`is_self`)** node in the graph (distinct amber highlight + `Select Me` button).
  - Added connection sorting (**Most interactions** / **Name A–Z**).
  - Clickable email pills open the address's email history; clickable **`PRM Only` / `Synced: iPhone`** badge opens the **Edit Name & Identity Mapping** modal directly.

### Changed

- Reordered the **Relationship Graph** right-hand panel: open person summary (no box) on top, followed by a divider, **`Selected Node Details`** + sort selector, and sorted clickable connection cards below.

## [0.3.0] - 2026-12-25

### Added

- **Auto-Reloading Local Dev Server** (`scripts/serve_local.py`):
  - Added `--reload` zero-dependency stdlib file watcher that restarts the server automatically whenever `scripts/*.py` changes (works on both Ubuntu and Windows 11).
  - Subclassed `ReusableTCPServer` with `allow_reuse_address = True` to avoid `Address already in use` errors on rapid restarts.
- **Two-Level Source Provenance (`category` → `origin`)** (`schemas/contact.schema.json`, `scripts/build_curated.py`, `scripts/serve_local.py`, `web/`):
  - Tracks per-contact `source_details[]` (`category`, `origin`, `count`) across email accounts, contact lists, messaging platforms, and photo event groups.
  - Added **Detailed Origins (Category → Source)** breakdown to the **Statistics** tab via `/api/stats`.
- **Topic-Derived Group Connections** (`schemas/relationship-edge.schema.json`, `scripts/build_curated.py`, `web/`):
  - Adds `shared_count`, `via_group_count`, `source_origins[]`, and normalized `topics[]` (reply/forward prefixes stripped) to relationship edges so multi-recipient group emails surface the shared topics linking co-recipients.
  - Displays group counts, `Topics:` chips, and `Sources:` origins inside **Relationship Graph → Selected Node Details**.
- **Updated Roadmap & Cross-Platform Docs** (`docs/ROADMAP.md`, `README.md`):
  - Documented Python stdlib retention, Windows 11 (`py`) quickstart with `--local --reload`, future Synology Photos & WordPress source adapters, and Phase 5 Docker Compose + opt-in single-user `hashlib.scrypt` auth roadmap.

## [0.2.0] - 2026-12-25

### Added

- **Single-Person `is_self` Consolidation** (`scripts/build_curated.py`, `scripts/serve_local.py`):
  - Multiple contacts marked `is_self: true` automatically consolidate into one canonical `Me` record merging all email addresses, phones, sources, and aliases, summing interaction counts, and removing self-loop edges.
  - Conflicting structured name fields (`display_name`, `given_name`, `middle_name`, `family_name`, `nickname`, `photo_tag`) are preserved and surfaced in `conflicts[]` instead of silently discarded.
  - Marking a second contact as `is_self: true` via the local API automatically merges it into the existing `Me` record in `rules/overrides/identity_map.local.json` and rebuilds `dataset.json` + `prm.sqlite`.
- **Edit Name Modal Overlay & Conflict Resolution UX** (`web/`):
  - Replaced the bottom-of-list editor panel with a wider (`min(960px, 95vw)`) centered modal overlay that preserves scroll position and closes via `×`, **Cancel**, backdrop click, or **`Escape`**.
  - Displays all linked email addresses and phones as chips inside the modal.
  - Interactive conflict picker pills (`Use "…"`) highlight the selected value with a `✓`, focus/highlight the updated input, and show an inline modal confirmation toast.
  - Full-width row layout for the `is_self` checkbox so label text and `<code>` tags no longer wrap awkwardly.
- **Warmth Tooltips & Visible Version Badge** (`web/`, `scripts/serve_local.py`):
  - Added explanatory tooltips on the **Warmth** column header and each badge (`high ≤30d`, `medium 31–120d`, `low >120d or undated`).
  - Added visible **`v0.2.0`** version badge in the Web UI header and footer, plus `"version": "0.2.0"` in `/api/meta`.

### Changed

- **Auto-Promote on Edit:** Editing and saving details on a `candidate` or `discovered` contact automatically promotes its status to **`curated`** (button labeled **Save & Mark Curated**).
- **Conflict Auto-Clear on Save:** Explicitly saving a canonical value for a conflicting field clears that field's conflict from `conflicts[]`.

### Fixed

- Added `Cache-Control: no-store, max-age=0` and `Pragma: no-cache` headers in `scripts/serve_local.py` plus versioned asset query strings (`?v=0.2.0`) in `web/index.html` to eliminate stale HTML/JS/CSS cache mismatches.
- Hardened `openContactEditor` against missing modal elements or null `display_name` values when sorting merge candidates.
- Routed editor validation, save, and merge errors to an inline `#edit-modal-toast` so messages remain visible inside the modal dialog.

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

[0.7.0]: https://github.com/kreier/prm/releases/tag/v0.7.0
[0.6.0]: https://github.com/kreier/prm/releases/tag/v0.6.0
[0.5.0]: https://github.com/kreier/prm/releases/tag/v0.5.0
[0.4.0]: https://github.com/kreier/prm/releases/tag/v0.4.0
[0.3.0]: https://github.com/kreier/prm/releases/tag/v0.3.0
[0.2.0]: https://github.com/kreier/prm/releases/tag/v0.2.0
[0.1.0]: https://github.com/kreier/prm/releases/tag/v0.1.0
