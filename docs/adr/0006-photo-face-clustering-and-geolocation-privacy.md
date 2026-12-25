# ADR-0006: Local Photo Face-Cluster Sidecars and Geolocation Privacy

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Repository Owner

## Context

Photos carry strong relationship signals: who appears together (co-appearance), when, and where. However, raw image libraries are huge and contain sensitive biometric data (face embeddings) and exact private locations (such as home addresses).

## Options Considered

1. **Build and bundle a custom computer-vision/face-recognition stack directly inside `prm`** — Large ML dependencies, slow onboarding, platform-specific GPU issues, high biometric privacy risk.
2. **Ingest metadata sidecars exported from existing local photo managers (Immich, Apple Photos, digiKam, Lightroom, or an optional local script)** — Lightweight, modular, keeps heavy ML decoupled, and never stores raw photos or embeddings in git.

## Decision

Define a canonical `schemas/photo-event.schema.json` contract for **metadata sidecars** containing:
- `photo_id` (content hash or external ref),
- `captured_at` (ISO-8601 UTC timestamp),
- `location` (optional city/region label and optional coarse geohash / rounded coordinates),
- `person_clusters[]` (local cluster/person IDs with confidence),
- `event_group` (optional time+location cluster).

Convert co-appearances into weighted `co_appeared_in_photo` edges in the relationship graph. Never commit raw images, thumbnails, or face embedding vectors (`.npy`, `.npz`, `.pkl`, `.onnx`).

## Consequences

- **Positive:** Reuses best-in-class existing photo/face-clustering tools while keeping `prm` lightweight and privacy-safe.
- **Negative / Trade-offs:** Requires an adapter script per photo tool (or standardized JSON export) to generate sidecars.
- **Follow-up:** Implement an optional local InsightFace/Immich sidecar exporter in Phase 3 without making it a core dependency.
