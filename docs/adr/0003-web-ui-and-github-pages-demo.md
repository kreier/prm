# ADR-0003: Dual-Mode Static Web UI for Localhost and GitHub Pages

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

The PRM web interface must run locally on `localhost` against private data while also publishing to GitHub Pages backed strictly by synthetic example data to demonstrate the project's purpose and features.

## Options Considered

1. **Separate static marketing site + local app** — Duplicated UI work that drifts quickly.
2. **Heavy SSR framework (Next.js / Nuxt)** — Complicates GitHub Pages static hosting and adds build/dependency overhead at day zero.
3. **Single static-first web app (`web/`) with zero build dependencies now** — Serves instantly via `python3 scripts/serve_local.py` and deploys directly to GitHub Pages with `.github/workflows/pages.yml`. Can be migrated to Vite + React + TypeScript later once interactive curation workflows grow complex.

## Decision

Build `web/` as a zero-dependency ES-module static web application consuming a unified dataset JSON contract (`examples/curated/demo-dataset.json` on GitHub Pages and default local demo mode, with a clear UI banner indicating **Synthetic Demo Data** vs **Local Private Data**).

## Consequences

- **Positive:** Instant local preview, trivial GitHub Pages deployment, zero npm supply-chain risk during early exploration, and guaranteed visual parity between demo and local UI.
- **Negative / Trade-offs:** Complex state management (inline editing, drag-and-drop merging, rich force-directed graphs) may eventually justify migrating to Vite + TypeScript + React/Svelte in Phase 4.
- **Follow-up:** Re-evaluate UI framework choice via a superseding ADR before Phase 2 interactive editing expands.
