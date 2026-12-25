# ADR-0008: Agentic Repository Structure and CI Guardrails

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

`prm` is developed iteratively with AI coding agents and human contributors. Without explicit machine-readable invariants, automated PR checks, and structured ADRs, agents risk accidentally introducing personal data into fixtures, breaking schema contracts, bypassing selective contact sync, or drifting from architectural decisions.

## Options Considered

1. **Informal README notes only** — Easily missed by agents and contributors; no automated enforcement.
2. **Agentic repository structure (`AGENTS.md` + thin tool pointers + ADRs + schemas + GitHub Actions workflows)** — Self-documenting, consistent across coding agents, and automatically enforced on every PR/push.

## Decision

Adopt an agentic repository layout:
- Maintain `AGENTS.md` as the single source of truth for invariants and verification commands, with thin pointers in `CLAUDE.md` and `.github/copilot-instructions.md`.
- Maintain numbered ADRs in `docs/adr/` with an automated index/numbering check (`.github/workflows/adr-check.yml`).
- Provide structured GitHub issue and PR templates requiring privacy attestation.
- Run five focused GitHub Actions workflows:
  1. `ci.yml` — Repository validation, schema checks, unit tests, JS syntax check.
  2. `privacy-guard.yml` — Strict scan for forbidden personal files and non-example PII.
  3. `pages.yml` — Deploys `web/` + synthetic `examples/` demo to GitHub Pages (never `data/`).
  4. `adr-check.yml` — Validates ADR sequential numbering, required sections, and index sync.
  5. `link-check.yml` — Verifies internal markdown links resolve cleanly.

## Consequences

- **Positive:** Humans and AI agents share unambiguous guardrails, and privacy regressions fail CI immediately.
- **Negative / Trade-offs:** Small maintenance overhead to keep `docs/adr/README.md` and schemas updated alongside code changes.
- **Follow-up:** Extend CI workflows as additional importers or optional frontend build steps are introduced.
