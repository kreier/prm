# Architecture Decision Records (ADRs)

This directory records the key architectural decisions for `prm`, their context, trade-offs, and consequences.

## Index

| ID | Title | Status | Date |
|----|-------|--------|------|
| [0001](0001-strict-code-and-data-separation.md) | Strict Code and Private Data Separation | Accepted | 2026-12-25 |
| [0002](0002-storage-and-query-engine.md) | Canonical JSONL Storage with Rebuildable SQLite Index | Accepted | 2026-12-25 |
| [0003](0003-web-ui-and-github-pages-demo.md) | Dual-Mode Static Web UI for Localhost and GitHub Pages | Accepted | 2026-12-25 |
| [0004](0004-incremental-mbox-and-media-ingestion.md) | Incremental, Idempotent MBOX and Backup Ingestion | Accepted | 2026-12-25 |
| [0005](0005-declarative-curation-and-selective-contact-sync.md) | Declarative Curation Rules and Selective Contact Sync | Accepted | 2026-12-25 |
| [0006](0006-photo-face-clustering-and-geolocation-privacy.md) | Local Photo Face-Cluster Sidecars and Geolocation Privacy | Accepted | 2026-12-25 |
| [0007](0007-messaging-importers-whatsapp-zalo-viber.md) | Adapter-Per-Platform Messaging Ingestion (WhatsApp, Zalo, Viber) | Accepted | 2026-12-25 |
| [0008](0008-agentic-repository-and-ci-guardrails.md) | Agentic Repository Structure and CI Guardrails | Accepted | 2026-12-25 |
| [0009](0009-canonical-names-and-identity-mapping.md) | Canonical IDs, Structured Multilingual Names, and Alias Mapping | Proposed | 2026-12-25 |

## How to Add a New ADR

1. Copy [0000-template.md](0000-template.md) to `NNNN-short-kebab-title.md` using the next sequential number.
2. Fill in `Status`, `Date`, `Context`, `Decision`, `Options Considered`, and `Consequences`.
3. Add a row to the table above.
4. Run `python3 scripts/validate_repo.py` to confirm ADR numbering and index synchronization.
