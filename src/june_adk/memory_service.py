"""JuneMemoryService — Google ADK's MemoryService, backed by June.

Drop-in for the pluggable memory seam ADK already defines: where
``VertexAiRagMemoryService`` sends your agent's conversations to Google's
cloud, this sends them to the June endpoint YOU point it at — with the Junê
desktop app, that's the local engine on your own machine, and searches come
back grounded in a canvas-fenced knowledge graph.

    from google.adk.runners import Runner
    from june_adk import JuneMemoryService

    memory = JuneMemoryService(
        june_url="http://127.0.0.1:8799",   # the Junê app's local engine
        api_key="local",
        canvas="agent-memory",
        state_file=".june_adk_pushed.json", # dedupe ledger, survives restarts
    )
    runner = Runner(..., memory_service=memory)
    # agents reach it through ADK's own load_memory / preload memory tools

Contract fidelity (introspected from google-adk, not assumed):
  * ``add_session_to_memory(session)`` — "may be added multiple times during
    its lifetime": we honor that with per-event delta dedup, so repeated adds
    never duplicate.
  * ``add_events_to_memory(...)`` — the incremental path; treated as a delta
    exactly as the base class demands.
  * ``search_memory(...) -> SearchMemoryResponse`` — June's fused search,
    mapped to ``MemoryEntry`` items with provenance in ``custom_metadata``.

Fail-soft by default (an agent's memory writes should never crash the agent);
pass ``strict=True`` to raise on failure instead. All HTTP runs in a worker
thread — the event loop is never blocked.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from google.adk.memory import BaseMemoryService
from google.adk.memory.base_memory_service import SearchMemoryResponse
from google.adk.memory.memory_entry import MemoryEntry
from google.genai import types

from .client import JuneClient, JuneError
from .events import chunk_markdown, event_rows, session_markdown
from .ledger import Ledger

DEFAULT_CANVAS = "agent-memory"


class JuneMemoryService(BaseMemoryService):
    def __init__(self, *, june_url: str, api_key: str = "local",
                 canvas: str = DEFAULT_CANVAS, state_file: str | None = None,
                 max_chars: int = 12000, search_limit: int = 10,
                 strict: bool = False, timeout: float = 30.0) -> None:
        self.client = JuneClient(june_url, api_key, timeout=timeout)
        self._canvas_name = canvas          # resolved lazily on first use
        self.max_chars, self.search_limit, self.strict = max_chars, search_limit, strict
        self._ledger = Ledger(Path(state_file)) if state_file else None
        self._pushed: dict[str, set[str]] = {}

    @classmethod
    def from_env(cls, **overrides: Any) -> JuneMemoryService:
        """Build from the same env family june-mcp / june-langgraph use."""
        kw: dict[str, Any] = {
            "june_url": os.environ.get("JUNE_BASE_URL", "http://127.0.0.1:8799"),
            "api_key": os.environ.get("JUNE_API_KEY", "local"),
            "canvas": os.environ.get("JUNE_CANVAS", DEFAULT_CANVAS),
        }
        kw.update(overrides)
        return cls(**kw)

    # ── plumbing ─────────────────────────────────────────────────────────
    def _ensure_canvas(self) -> None:
        if self._canvas_name and not self.client.canvas_id:
            self.client.resolve_canvas(self._canvas_name, create=True)

    def _seen(self, scope: str) -> set[str]:
        if scope not in self._pushed:
            self._pushed[scope] = self._ledger.pushed(scope) if self._ledger else set()
        return self._pushed[scope]

    def _ingest_sync(self, app_name: str, user_id: str, session_id: str,
                     events: list[Any]) -> int:
        """Delta-ingest; returns how many events were newly pushed. Sync —
        callers wrap in asyncio.to_thread."""
        self._ensure_canvas()
        scope = f"{app_name}\n{user_id}\n{session_id}"
        seen = self._seen(scope)
        rows = [r for r in event_rows(events) if r["id"] not in seen]
        if not rows:
            return 0
        md = session_markdown(app_name, user_id, session_id, rows,
                              continued=bool(seen))
        for part in chunk_markdown(md, self.max_chars):
            self.client.ingest_text(part)
        seen.update(r["id"] for r in rows)      # only after every 2xx
        if self._ledger:
            self._ledger.mark(scope, rows[-1]["id"], seen)
        return len(rows)

    def _guard(self, exc: Exception) -> None:
        if self.strict:
            raise exc
        print(f"june-adk: memory write skipped ({type(exc).__name__}: {exc}) — "
              "will retry on the next add", file=sys.stderr)

    # ── the ADK contract ─────────────────────────────────────────────────
    async def add_session_to_memory(self, session: Any) -> None:
        try:
            await asyncio.to_thread(
                self._ingest_sync, session.app_name, session.user_id,
                session.id, list(session.events or []))
        except Exception as e:  # noqa: BLE001 — fail-soft unless strict
            self._guard(e)

    async def add_events_to_memory(self, *, app_name: str, user_id: str,
                                   events: Any, session_id: str | None = None,
                                   custom_metadata: Any = None) -> None:
        try:
            await asyncio.to_thread(
                self._ingest_sync, app_name, user_id,
                session_id or "-", list(events))
        except Exception as e:  # noqa: BLE001
            self._guard(e)

    async def search_memory(self, *, app_name: str, user_id: str,
                            query: str) -> SearchMemoryResponse:
        try:
            self._ensure_canvas()
            res = await asyncio.to_thread(self.client.search, query,
                                          limit=self.search_limit)
        except JuneError as e:
            if self.strict:
                raise
            print(f"june-adk: search failed ({e}) — returning no memories",
                  file=sys.stderr)
            return SearchMemoryResponse()
        items = res.get("items") or res.get("results") or []
        memories = []
        for item in items:
            text = ""
            if isinstance(item, dict):
                text = (item.get("snippet") or item.get("text")
                        or item.get("label") or item.get("body") or "")
            if not str(text).strip():
                continue
            meta: dict[str, Any] = {"source": "june"}
            if isinstance(item, dict):
                for key in ("score", "node_id", "node_type", "lane"):
                    if item.get(key) is not None:
                        meta[key] = item[key]
            memories.append(MemoryEntry(
                content=types.Content(role="model",
                                      parts=[types.Part(text=str(text))]),
                author="june",
                id=str(item.get("node_id")) if isinstance(item, dict)
                and item.get("node_id") else None,
                custom_metadata=meta,
            ))
        return SearchMemoryResponse(memories=memories)


__all__ = ["DEFAULT_CANVAS", "JuneMemoryService"]
