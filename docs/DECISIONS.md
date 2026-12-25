# Early-Stage Decisions & Recommended Options

Before writing large importers or picking heavy frameworks, lock down these foundational decisions. Each decision maps to a corresponding ADR in [docs/adr/](adr/README.md).

| # | Decision | Options Considered | Recommended Option | Status | ADR |
|---|----------|-------------------|-------------------|--------|-----|
| 1 | **Code vs. Private Data Isolation** | Separate private git repo; encrypted git submodule; gitignored local folder + CI privacy guard | **Gitignored `data/` & `rules/overrides/` + optional separate encrypted backup** (backed by pre-commit hook + CI PII scanner) | Accepted | [0001](adr/0001-strict-code-and-data-separation.md) |
| 2 | **Canonical Storage & Query Layer** | JSON/JSONL only; SQLite + JSONL; DuckDB; Postgres | **Immutable JSONL as canonical export + SQLite (with FTS5) as rebuildable local query index** (avoid external DB servers early on) | Accepted | [0002](adr/0002-storage-and-query-engine.md) |
| 3 | **Web UI Stack & GitHub Pages Demo** | Zero-build static HTML/JS/CSS; Vite + React + TS; Next.js/SvelteKit | **Zero-build static `web/` now for instant localhost + Pages parity**; migrate to Vite + TypeScript once graph/curation views outgrow vanilla ES modules | Accepted | [0003](adr/0003-web-ui-and-github-pages-demo.md) |
| 4 | **Incremental MBOX Backup Deduplication** | Filename diff; timestamp watermark only; Message-ID + SHA-256 fingerprint + provenance manifest | **Normalized `Message-ID` with SHA-256 fallback + `sources[]` provenance array** (handles overlapping backups cleanly) | Accepted | [0004](adr/0004-incremental-mbox-and-media-ingestion.md) |
| 5 | **Contact Sync Strategy (iPhone / Google / PRM)** | Blind bidirectional sync; master-only manual copy; staged opt-in sync with diff & conflict queue | **PRM Master + explicit opt-in target flags (`sync_targets: ["iphone"]`) + dry-run diff export** (`.vcf` / CardDAV later) | Accepted | [0005](adr/0005-declarative-curation-and-selective-contact-sync.md) |
| 6 | **Photo Face Detection & Geolocation** | Build custom ML pipeline; import sidecars from existing local tools (Immich / Apple Photos / digiKam / InsightFace) | **Ingest sidecar metadata JSON first (cluster IDs, timestamp, coarse lat/lon)**; run face embedding extraction offline via optional adapter, never commit images/vectors | Accepted | [0006](adr/0006-photo-face-clustering-and-geolocation-privacy.md) |
| 7 | **Messaging Adapters (WhatsApp, Zalo, Viber)** | One monolithic parser; per-platform adapter plugins targeting one unified `interaction.schema.json` | **Adapter-per-platform → unified interaction JSONL**, normalizing phones to E.164 and storing attachment metadata only by default | Accepted | [0007](adr/0007-messaging-importers-whatsapp-zalo-viber.md) |
| 8 | **Repository Layout & Monorepo Split** | Single repo with `scripts/` (Python) + `web/` (JS); separate backend/frontend repos | **Single repo** with Python stdlib ingestion/CLI + static `web/` UI, governed by `AGENTS.md`, ADRs, and GitHub Actions | Accepted | [0008](adr/0008-agentic-repository-and-ci-guardrails.md) |

## Additional Open Questions to Decide Next

1. **Identity Resolution / Entity Merging Key Strategy**
   - *Options:* Manual merge only; deterministic rules (exact email/E.164 phone match); fuzzy name + co-occurrence scoring.
   - *Recommendation:* Start with deterministic exact-key matching + human-approved merge overrides in `rules/overrides/`. Only add fuzzy suggestions later as **proposals** (never auto-merge).

2. **Encryption at Rest**
   - *Options:* Rely on OS full-disk encryption (FileVault/LUKS); app-level encrypted archive (`age` / `gpg`) for backups; SQLCipher.
   - *Recommendation:* Use OS full-disk encryption for daily localhost work, and `age` / restic encrypted snapshots for backing up `data/raw/` and `rules/overrides/`.

3. **iPhone Sync Mechanism**
   - *Options:* Generate reviewed `.vcf` files imported manually; direct CardDAV sync against iCloud; macOS Contacts bridge via AppleScript/EventKit.
   - *Recommendation:* Start with **dry-run diff + curated `.vcf` export** — zero credential risk and easy rollback. Add optional CardDAV sync only after conflict detection is battle-tested.

4. **Geolocation Precision & Retention**
   - *Options:* Store full GPS coordinates; round/geohash to neighborhood/city (~1 km) in graph views; keep full coordinates only in local raw layer.
   - *Recommendation:* Keep raw coordinates in `data/raw/photos/` only; default curated summaries to coarse city/region labels or geohash precision 5–6.

5. **Scope of Email Body Storage**
   - *Options:* Store full email body text in parsed JSON; store headers + short snippet + thread refs only; configurable per rule.
   - *Recommendation:* Default to **headers + sanitized snippet (first 240 chars) + hash** for relationship graphing, with an opt-in flag (`--include-body`) when full-text search is needed locally.
