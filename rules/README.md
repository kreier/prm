# Curation & Ingestion Rules

Rules are intentionally separated into two layers:

1. **Committed defaults** (`*.default.json` in this directory)
   - Generic, non-personal policies safe for GitHub (e.g., filtering `noreply@`, bulk mailing list heuristics, default selective sync behavior for iPhone contacts).
2. **Personal local overrides** (`rules/overrides/` — **gitignored**)
   - Your real allowlists, blocklists, known aliases, VIP tags, domain exclusions, and personal field precedence rules.
   - Never commit files in `rules/overrides/` or files matching `*.local.json` / `*.local.yaml`.

## Rule Files

- `ingestion.default.json` — Incremental deduplication, header normalization, and timezone policy.
- `curation.default.json` — Automated noise filtering, entity matching thresholds, and duplicate detection rules.
- `contact_sync.default.json` — Selective sync policies separating the PRM master directory from external address books such as iPhone/iCloud.
- `identity_map.example.json` — Synthetic template for `rules/overrides/identity_map.local.json` (gitignored), linking multiple email addresses, handles, nicknames, and `photo_tag` values to one canonical person (ADR-0009).
