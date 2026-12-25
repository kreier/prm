# Synthetic Example Data

Everything inside `examples/` is **100% fabricated** for documentation, automated tests, and the GitHub Pages demo.

## Safety Rules

- Only RFC 2606 domains (`example.com`, `example.org`, `example.net`, `example.test`, `example.invalid`) are allowed.
- Only fictional phone numbers (`+1-555-0100` to `+1-555-0199`) are allowed.
- Automated checks (`scripts/check_privacy.py` and `.github/workflows/privacy-guard.yml`) fail if non-example contact data appears here.

## Contents

- `raw/email/sample-archive-1.mbox` — Initial backup containing 3 synthetic emails (including 1 automated `noreply@` message).
- `raw/email/sample-archive-2.mbox` — Overlapping follow-up backup repeating 2 messages from archive 1 and adding 2 new messages (one without a `Message-ID` header to exercise fallback hashing).
- `raw/contacts/sample-iphone.vcf` — Synthetic vCard 3.0 export (with folded `NOTE` line).
- `raw/contacts/sample-google.csv` — Synthetic Google Contacts CSV overlapping with Clara Sato to exercise cross-source merge and conflict detection.
- `raw/messaging/whatsapp/sample-chat.txt` — Synthetic WhatsApp export with multiline message and `<Media omitted>` marker.
- `raw/messaging/viber/sample-viber.csv` — Synthetic Viber CSV chat backup.
- `raw/messaging/zalo/sample-zalo.json` — Synthetic structured Zalo JSON export.
- `raw/photos/sample-sidecars.json` — Synthetic metadata-only photo sidecars (PRM + Immich shapes, coarsened coordinates, zero binaries).
- `curated/demo-dataset.json` — Synthetic PRM dataset powering the web UI demo locally and on GitHub Pages.
