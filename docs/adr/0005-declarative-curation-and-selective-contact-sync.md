# ADR-0005: Declarative Curation Rules and Selective Contact Sync

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

Importing email archives produces hundreds or thousands of noisy addresses (newsletters, automated notifications, one-off vendors, typos, outdated domains). Pushing all discovered contacts directly into an iPhone/iCloud contact list would pollute it. At the same time, the user wants to detect mistakes, merge duplicates, update stale contact details, and discover connections across sources.

## Options Considered

1. **Auto-sync everything discovered into iPhone contacts** — Immediately pollutes the phone's address book and creates destructive duplicate merges.
2. **Keep completely isolated lists with manual copy/paste** — Loses cross-source mistake detection and stale-data alerts.
3. **PRM Master Contact Graph + declarative rules + explicit per-target sync opt-in with dry-run diffs** — Full relationship awareness in PRM while keeping external targets strictly curated.

## Decision

Separate **PRM master curation** from **external sync targets**:
- Store generic rules in committed `rules/*.default.json` and personal overrides in gitignored `rules/overrides/`.
- Assign every contact a lifecycle status: `discovered` → `candidate` → `curated` (or `ignored`), plus a `conflicts[]` list for mismatched values across sources.
- Track external export destinations via explicit `sync_targets[]` (e.g., `["iphone"]`). Contacts are **never** pushed to iPhone unless explicitly opted in.
- Default synchronization exports a human-reviewable dry-run diff and curated `.vcf` file before any direct CardDAV integration is considered.

## Consequences

- **Positive:** Protects personal iPhone/iCloud contacts from MBOX noise while enabling rich connection analysis and duplicate/mistake cleanup.
- **Negative / Trade-offs:** Requires a brief review/promotion workflow in the UI or local overrides file for new contacts that should appear on the phone.
- **Follow-up:** Build contact source importer (`.vcf` / CSV) and dry-run diff exporter in Phase 2.
