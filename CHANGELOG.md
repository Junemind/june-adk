# Changelog

## 0.1.0 — 2026-07-31

First release.

- `JuneMemoryService` — Google ADK `BaseMemoryService` backed by June:
  `add_session_to_memory` (delta-deduped per event, safe to call repeatedly),
  `add_events_to_memory` (incremental path), `search_memory` (June fused
  search mapped to `SearchMemoryResponse`/`MemoryEntry` with provenance).
  Fail-soft by default, `strict=True` to raise; HTTP in worker threads.
- `june-adk sync` / `watch` / `doctor` — incremental backfill of existing
  `DatabaseSessionService` databases; metadata-only discovery, content read
  through ADK's own service; sqlite URLs auto-upgraded to the async driver.
- Same June conventions as june-mcp / june-langgraph: `X-API-Key` auth,
  canvas name→id resolution (fail-closed on ambiguity), bounded chunking
  with hard-split of oversize messages, per-verb ingest timeout, atomic
  ledger, redacted errors.
