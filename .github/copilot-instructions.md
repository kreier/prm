# Copilot Instructions

Follow [AGENTS.md](../AGENTS.md) as the single source of truth for repository invariants, privacy boundaries, ADR workflow, and verification commands.

Key reminders:
- Never touch or commit private files under `data/` or `rules/overrides/`.
- Use only synthetic RFC 2606 (`@example.com` / `@example.org` / `@example.net`) and `+1-555-01xx` data in tests and `examples/`.
- Run `python3 scripts/check_privacy.py`, `python3 scripts/validate_repo.py`, and `python3 -m unittest discover -s tests -v` before proposing changes.
