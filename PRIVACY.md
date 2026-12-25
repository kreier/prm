# Privacy Policy & Data Separation

This repository is designed so that **no personal data is ever committed, pushed, or deployed**.

## Core Rules

1. **Zero Personal Data in Git**
   - Private backups, exports, photos, face embeddings, contact lists, chat transcripts, parsed JSON, curated databases, and personal rule overrides live strictly in gitignored paths (`data/`, `rules/overrides/`, `*.local.json`, `*.local.yaml`).
   - Only code, schemas, documentation, default rule templates, and **synthetic** example fixtures under `examples/` are tracked.

2. **Synthetic Data Requirements (`examples/`)**
   - Email addresses must use RFC 2606 reserved domains: `example.com`, `example.org`, `example.net`, `example.test`, or `example.invalid`.
   - Phone numbers must use fictional test ranges (e.g., `+1-555-0100` to `+1-555-0199`).
   - Names, locations, timestamps, and messages must be fabricated — never anonymized dumps of real contacts.

3. **Biometrics & Geolocation**
   - Raw images and face-recognition embedding vectors (`.npy`, `.npz`, `.pkl`, `.onnx`) are never committed.
   - Only local metadata sidecars (cluster IDs, timestamps, coarse/exact coordinates) are ingested into `data/parsed/photos/`.
   - Exact home/private coordinates should be coarsened or excluded if exporting any derived summaries.

4. **Defense in Depth**
   - Layer 1: `.gitignore` blocks `data/`, `rules/overrides/`, and common archive/media/database extensions.
   - Layer 2: `.githooks/pre-commit` runs `scripts/check_privacy.py --staged` before every commit.
   - Layer 3: `.github/workflows/privacy-guard.yml` blocks pull requests and flags pushes containing forbidden files or non-example PII.
   - Layer 4: `web/` refuses to bundle `data/` when built for GitHub Pages (`.github/workflows/pages.yml`).

5. **If Personal Data Is Accidentally Committed**
   - Do **not** just delete the file in a follow-up commit — it remains in git history.
   - Rewrite history with `git filter-repo` or BFG Repo-Cleaner, force-push, and ask GitHub Support to purge cached views if the repository is public.
   - Rotate any exposed credentials or private tokens immediately.

## Local Security Recommendations

- Store `data/` on an encrypted disk volume (FileVault, LUKS, or BitLocker).
- Maintain encrypted offline backups of `data/raw/` and `rules/overrides/`.
- Keep the localhost server bound to `127.0.0.1` (never `0.0.0.0`).
