# Contributing to `prm`

Thank you for contributing! Because this project manages sensitive personal data locally, please follow these guardrails.

## Before You Start

1. Enable the local pre-commit privacy hook:
   ```bash
   git config core.hooksPath .githooks
   ```
2. Read [AGENTS.md](AGENTS.md) and [PRIVACY.md](PRIVACY.md).
3. Review existing [ADRs](docs/adr/README.md) before proposing architectural changes.

## Making Changes

- **Never commit real data**: Test importers and UI changes exclusively against synthetic data under `examples/`.
- **Propose significant architectural choices via ADR**: Copy `docs/adr/0000-template.md` to the next sequential number and update `docs/adr/README.md`.
- **Update schemas with contract changes**: Any change to parsed or curated JSON shapes must update the corresponding file in `schemas/`.
- **Keep ingestion idempotent**: Re-running an importer on overlapping backups must produce the same deduplicated output without losing provenance.

## Verification Checklist

```bash
python3 scripts/check_privacy.py
python3 scripts/validate_repo.py
python3 -m unittest discover -s tests -v
```
