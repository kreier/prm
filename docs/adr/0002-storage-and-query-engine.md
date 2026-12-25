# ADR-0002: Canonical JSONL Storage with Rebuildable SQLite Index

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

`prm` converts raw exports (`.mbox`, `.vcf`, messaging logs, photo metadata) into JSON for further analysis and must support incremental updates, full-text search, deduplication, and graph queries locally with minimal setup.

## Options Considered

1. **Flat JSON files only** — Simple and inspectable, but slow for cross-source queries, filtering, and large multi-GB mail archives.
2. **Client-server DB (Postgres / Neo4j)** — Powerful graph/search capabilities, but heavy operational overhead for a personal local-first tool.
3. **JSONL canonical files (`data/parsed/`, `data/curated/`) + rebuildable SQLite (FTS5) local index (`data/state/prm.sqlite`)** — Human-readable, diffable, schema-validated canonical exports paired with fast local SQL querying from Python's stdlib `sqlite3`.

## Decision

Use **newline-delimited JSON (JSONL) / JSON** as the canonical, portable representation in `data/parsed/` and `data/curated/` (governed by `schemas/`). Add a **rebuildable SQLite database with FTS5** under `data/state/` when query scale requires it, keeping zero external database server dependencies.

## Consequences

- **Positive:** Easy debugging, zero Docker/server requirement, and deterministic regeneration from `data/raw/`.
- **Negative / Trade-offs:** Must keep SQLite schema synchronized with canonical JSON schemas during ingestion/indexing steps.
- **Follow-up:** Implement SQLite indexer in Phase 1 once `.vcf` and additional importers land.
