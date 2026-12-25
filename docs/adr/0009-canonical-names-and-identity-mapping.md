# ADR-0009: Canonical IDs, Structured Multilingual Names, and Alias Mapping

- **Status:** Proposed
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

Contacts appear under inconsistent name strings across email headers, messaging apps, address books, and photo libraries (for example, surname-only headers, initial+surname, English vs. native names, Western `Given Middle Family` order, and Vietnamese `Family Middle Given` order with or without diacritics). Relying on a single display-name string as a primary key breaks cross-system consistency and causes collisions when tagging people in photo metadata.

## Options Considered

1. **One global name string everywhere** — Simple initially, but brittle across cultures (middle names, Vietnamese name order, diacritics), nicknames, name changes, and collisions between people sharing short names.
2. **Immutable internal ID + structured name fields + alias/photo-tag mapping layer** — Separates identity from formatting, preserves cultural naming order, handles multiple external names cleanly, and provides one unambiguous `photo_tag` for image metadata exports.

## Decision

Adopt an **immutable internal `id`** (`c-<hash>`) paired with optional structured name and mapping fields in `schemas/contact.schema.json`:
- `display_name` — preferred human label (e.g., `"Alice Rivera"` or `"Nguyễn Minh An"`).
- `given_name`, `middle_name`, `family_name`, `nickname` — structured components compatible with vCard `N:` / `NICKNAME:`.
- `name_order` — `"given_family"` (Western default) or `"family_given"` (Vietnamese / East Asian).
- `aliases[]` — alternate strings observed in headers/chats (kept in local overrides/decisions so matching never relies on overwriting history).
- `photo_tag` — single canonical, disambiguated label exported to photo metadata systems (Immich, Apple Photos, digiKam, XMP).
- `is_self` — marks the repository owner's own contact record so analytics and external exports can distinguish self from other contacts.

Store personal name edits and alias mappings exclusively inside gitignored local state (`data/state/curation-decisions.json` or `rules/overrides/`).

## Consequences

- **Positive:** Handles Western and Vietnamese naming conventions cleanly, prevents photo-tag collisions, allows renaming without breaking relationships, and preserves external aliases across backup rebuilds.
- **Negative / Trade-offs:** Slightly richer contact schema and a small mapping step when exporting to third-party photo tools.
- **Follow-up:** Keep `scripts/build_curated.py` and `scripts/serve_local.py` applying persisted name/alias edits on every rebuild, and reuse `photo_tag` when adding XMP/Immich write-back exporters later.
