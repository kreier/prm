# Architecture Overview

`prm` uses a **local-first, layered data pipeline** that keeps private data strictly outside version control while allowing the exact same web UI to run on synthetic data in GitHub Pages.

## Data Flow

```mermaid
flowchart LR
    subgraph Raw["data/raw/ (Immutable, Gitignored)"]
        E["email/*.mbox"]
        C["contacts/*.vcf / .csv"]
        P["photos/* sidecars"]
        M["messaging/ whatsapp, zalo, viber"]
    end

    subgraph Parsed["data/parsed/ (Normalized JSON, Gitignored)"]
        PE["email/messages.jsonl + manifest.json"]
        PC["contacts/sources.jsonl"]
        PP["photos/events.jsonl"]
        PM["messaging/messages.jsonl"]
    end

    subgraph Rules["rules/"]
        RD["*.default.json (Committed)"]
        RO["overrides/ (Gitignored)"]
    end

    subgraph Curated["data/curated/ (Golden Records, Gitignored)"]
        CC["contacts/master.json"]
        CI["interactions/timeline.json"]
        CG["graph/network.json"]
        CS["sync/iphone-diff.json"]
    end

    subgraph UI["web/ (Zero-Build Static UI)"]
        LOCAL["localhost:8080 (Local Data or Demo)"]
        PAGES["GitHub Pages (examples/ Demo Only)"]
    end

    Raw -->|Deterministic Importers| Parsed
    Parsed --> Rules --> Curated
    Curated -.->|Local Only| LOCAL
    EX["examples/curated/demo-dataset.json"] --> PAGES
    EX -.->|Default Demo Mode| LOCAL
```

## Five Design Pillars

### 1. Strict Code / Data Separation
All private inputs, intermediate JSON, curated datasets, local SQLite indexes, and personal rule overrides live in gitignored paths. Defense-in-depth checks (`.gitignore`, `.githooks/pre-commit`, `scripts/check_privacy.py`, and `.github/workflows/privacy-guard.yml`) enforce this boundary.

### 2. Append-Only Raw Layer & Incremental Deduplication
When a newer `.mbox` archive is placed beside an older one in `data/raw/email/`, `scripts/import_mbox.py`:
- Computes a SHA-256 checksum for each source file and tracks ingestion history in `manifest.json`.
- Derives a stable canonical ID per message: normalized `Message-ID` header when present, otherwise a SHA-256 content fingerprint of `(date, from, to, subject, body_excerpt)`.
- Merges duplicate sightings across backups into one record while keeping a `sources[]` provenance array listing every backup file that contained it.
- Leaves raw backups untouched and guarantees idempotent re-runs.

### 3. Declarative Curation Rules (Default + Override)
Generic rules (e.g., ignoring `noreply@`, bulk mailing list flags, default duplicate detection thresholds) are committed in `rules/*.default.json`. Personal rules (known aliases, VIP tags, specific domains to ignore, family groups) live in `rules/overrides/` (gitignored).

### 4. Staged Contact Lifecycle & Selective Sync
Instead of pushing every discovered email address to your phone, contacts follow an explicit promotion lifecycle:

1. `discovered` — Auto-extracted from MBOX, chats, or photo clusters.
2. `candidate` — Passed noise filters and awaits human review.
3. `curated` — Confirmed identity in the PRM master graph (never auto-exported).
4. `sync_opt_in` — Explicitly flagged for an external target such as `iphone` (iCloud/CardDAV).
5. `conflict` — Conflicting values across sources (e.g., two different phone numbers or outdated job title) requiring review.

### 5. Dual-Mode Web Interface
`web/` consumes a single normalized dataset contract (`demo-dataset.json` locally or on GitHub Pages, and local curated output when connected to a local API). A prominent environment banner always shows whether you are viewing **Synthetic Demo Data** or **Local Private Data**.
