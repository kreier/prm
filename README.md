# Personal Relationship Manager (`prm`)

A local-first Personal Relationship Manager (PRM) designed like a personal CRM — combining email archives, contact lists, photo co-appearance metadata, and messaging exports (WhatsApp, Zalo, Viber) into a private relationship graph.

> **Privacy First:** This repository contains **code, schemas, rules templates, documentation, and synthetic example data only**. All personal data stays strictly on your local machine inside gitignored directories and is never committed to GitHub.

## Key Capabilities

- **Strict Code / Data Separation** — Private data lives under `data/` (gitignored), personal curation overrides live under `rules/overrides/` (gitignored), enforced by `.githooks/pre-commit`, `scripts/check_privacy.py`, and GitHub Actions (`privacy-guard.yml`).
- **Incremental, Idempotent Ingestion** — Add a newer `.mbox` backup alongside older backups in `data/raw/email/` and re-run ingestion without duplicating messages or losing history.
- **Multi-Source Contact Curation & Selective Sync** — Merge contacts from Apple/iCloud, Google Contacts, vCards, and discovered email senders into a PRM master graph while keeping external targets (like your iPhone contact list) strictly opt-in.
- **Photo & Geolocation Signals** — Ingest local face-cluster sidecars, timestamps, and geolocation metadata (never raw images or biometrics in git) to map co-appearances and shared events.
- **Localhost Web UI + GitHub Pages Demo** — Five-tab interface (**Overview**, **Contacts & Sync**, **Relationship Graph**, **Statistics**, **Imports & Rules**) with **Light / Dark mode**, running locally on your private data or on GitHub Pages backed exclusively by synthetic example data from `examples/curated/demo-dataset.json`.
- **Canonical Identity Mapping & Selective Export** — Merge multiple email addresses/handles into one person via `rules/overrides/identity_map.local.json` (template: [rules/identity_map.example.json](rules/identity_map.example.json)), edit structured names/nicknames/`photo_tag`/`is_self`, and export scoped JSON for emails, contacts, or your identity map.
- **Agentic Repository & ADRs** — Structured instructions in [AGENTS.md](AGENTS.md), Architecture Decision Records (`0001`–`0009`) in [docs/adr/](docs/adr/README.md), [CHANGELOG.md](CHANGELOG.md), and automated CI guardrails in `.github/workflows/`.

## Repository Layout

```text
prm/
├── data/                  # LOCAL ONLY (gitignored contents)
│   ├── raw/               # Unmodified backups: email/, contacts/, photos/, messaging/
│   ├── parsed/            # Normalized JSON produced by importers
│   ├── curated/           # Golden contacts, unified timeline, graph, sync diffs
│   └── state/             # Ingestion manifests & local database indexes
├── rules/                 # Default declarative curation/sync rules + gitignored overrides/
├── schemas/               # JSON Schemas defining every data contract
├── examples/              # Safe, synthetic demo data (RFC 2606 domains & 555-01xx phones)
├── scripts/               # Ingestion, privacy guard, validation, and localhost server
├── web/                   # Zero-dependency web UI (localhost + GitHub Pages)
├── docs/                  # Architecture, early-stage decisions, roadmap, and ADRs
└── tests/                 # Automated unit & integration tests (offline-safe)
```

## Quick Start

### 1. Enable the Local Privacy Pre-Commit Hook

```bash
git config core.hooksPath .githooks
```

### 2. Inspect the Synthetic Demo UI Locally

```bash
python3 scripts/serve_local.py
```

Open `http://127.0.0.1:8080` to explore the PRM interface powered by synthetic data (`examples/curated/demo-dataset.json`).

### 3. Test Incremental MBOX Ingestion (Using Synthetic Backups)

```bash
python3 scripts/import_mbox.py \
  --input-dir examples/raw/email \
  --output-dir /tmp/prm-demo-parsed/email \
  --manifest /tmp/prm-demo-parsed/email/manifest.json
```

Re-run with the same or additional `.mbox` files to observe idempotent deduplication across overlapping backups.

### 4. Run the Local Private Web UI (Auto-Reloading Dev Mode)

```bash
# Ubuntu / macOS
python3 scripts/serve_local.py --local --reload

# Windows 11
py scripts/serve_local.py --local --reload
```

`--reload` watches `scripts/*.py` and restarts automatically when backend code changes (frontend edits under `web/` only need a browser refresh). Keep Python stdlib zero-dependency for now; Docker packaging and optional single-user login are tracked in [docs/ROADMAP.md](docs/ROADMAP.md).

Open `http://127.0.0.1:8080` (or forward port `8080` over SSH), go to **Imports & Rules**, optionally add an account label, and upload extensionless mbox files (e.g., Thunderbird `INBOX`/`Sent` archives) or click **Scan `data/raw/email/` & Rebuild**. It starts cleanly even before your first import.

### 5. Run the Local CLI Pipeline (Alternative)

```bash
python3 scripts/import_mbox.py
python3 scripts/import_contacts.py
python3 scripts/import_messaging.py --platform all
python3 scripts/import_photos.py
python3 scripts/build_curated.py
python3 scripts/audit_contacts.py
python3 scripts/export_sync.py --target iphone
python3 scripts/build_index.py --search "Lisbon"
python3 scripts/serve_local.py --local
```

### 6. Run All Local Checks

```bash
python3 scripts/check_privacy.py
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
```

## Documentation

- [Early-Stage Decisions & Recommended Options](docs/DECISIONS.md)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Architecture Decision Records (ADRs)](docs/adr/README.md)
- [Privacy Policy & Threat Model](PRIVACY.md)
- [Agentic Contributor Guide](AGENTS.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Roadmap](docs/ROADMAP.md)

## License

Licensed under the [Apache License 2.0](LICENSE).
