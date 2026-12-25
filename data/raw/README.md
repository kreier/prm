# Local Raw Input Directory (Gitignored)

Place unmodified, append-only backups from external services in these folders:

- `email/` — One or more `.mbox` archives (including overlapping incremental backups).
- `contacts/` — Contact exports such as `.vcf` (vCard), Google Contacts CSV, or iCloud exports.
- `photos/` — JSON/CSV metadata sidecars with timestamps, geolocation, and face-cluster labels (avoid storing raw photo binaries or embedding arrays in git-adjacent folders if unnecessary).
- `messaging/whatsapp/` — Exported WhatsApp chat archives (`.txt` / `.zip`).
- `messaging/zalo/` — Exported Zalo backups or structured exports.
- `messaging/viber/` — Exported Viber CSV/SQLite/chat history exports.

**Treat `data/raw/` as immutable.** Always keep older backups alongside newer ones; importers deduplicate records deterministically while preserving source provenance.
