## Summary

Describe what changed and why.

## Related ADR / Schema

- ADR: (e.g. `docs/adr/0004-...` or N/A)
- Schema updated: (Yes / No / N/A)

## Privacy & Verification Checklist

- [ ] No personal data, raw backups, photos, embeddings, or `rules/overrides/` files are included.
- [ ] All examples/fixtures use RFC 2606 domains (`example.com`, `example.org`, `example.net`) and `+1-555-01xx` phone numbers.
- [ ] `python3 scripts/check_privacy.py` passes.
- [ ] `python3 scripts/validate_repo.py` passes.
- [ ] `python3 -m unittest discover -s tests -v` passes.
- [ ] `node --check web/app.js` passes (if `web/` was modified).
