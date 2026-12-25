# ADR-0001: Strict Code and Private Data Separation

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

`prm` processes highly sensitive personal data: email archives (`.mbox`), contact lists, messaging histories, photo co-appearances, and location metadata. The source code, documentation, schemas, and demo site must live publicly on GitHub so others can clone, inspect, and contribute without any personal data ever entering git history or GitHub Pages.

## Options Considered

1. **Private fork holding data mixed with code** — High risk of accidental merge/push leaks and breaks clean code updates.
2. **Encrypted git submodules / `git-crypt`** — Adds key-management friction and still exposes file metadata, sizes, and commit patterns.
3. **Gitignored local workspace (`data/`, `rules/overrides/`) with multi-layer automated privacy checks** — Zero private blobs in git, works identically for every user who clones the repo, easy to back up separately.

## Decision

Store all personal inputs, parsed outputs, curated datasets, local databases, and personal rule overrides exclusively inside gitignored paths (`data/`, `rules/overrides/`, `*.local.json`, `*.local.yaml`). Keep only code, schemas, documentation, default non-personal rules, and RFC 2606 synthetic fixtures (`examples/`) in git.

Enforce this boundary via four layers:
1. Explicit `.gitignore` exclusions for folders and sensitive file extensions (`.mbox`, `.vcf`, `.sqlite`, `.db`, photos, embeddings).
2. Opt-in local pre-commit hook (`.githooks/pre-commit`).
3. Automated scanner (`scripts/check_privacy.py`) checking tracked/staged files and validating that `examples/` only contains synthetic domains/numbers.
4. Dedicated CI workflow (`.github/workflows/privacy-guard.yml`).

## Consequences

- **Positive:** Anyone can safely clone and run `prm` on private data while contributing improvements upstream.
- **Negative / Trade-offs:** Users must manage encrypted backups of `data/raw/` and `rules/overrides/` outside this git repository.
- **Follow-up:** Document history-remediation steps in `PRIVACY.md` in case a file is ever committed accidentally.
