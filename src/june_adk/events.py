"""Pure ADK-event normalization + rendering. No I/O.

Operates on duck-typed ADK ``Event`` objects (pydantic models with
``.id``, ``.author``, ``.timestamp`` and ``.content`` holding a genai
``Content`` with ``parts``). Text parts are extracted; function calls,
partial/streaming frames and empty events are dropped.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def event_text(event: Any) -> str:
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) or []
    texts = []
    for p in parts:
        t = getattr(p, "text", None)
        if isinstance(t, str) and t.strip():
            texts.append(t)
    return "\n".join(texts)


def event_row(event: Any) -> dict[str, str] | None:
    """Normalize one event → ``{id, author, text, ts}`` (None if nothing to show)."""
    if getattr(event, "partial", False):        # streaming frame, not a message
        return None
    text = event_text(event).strip()
    if not text:
        return None                             # tool calls / empty turns
    ts = getattr(event, "timestamp", None)
    when = ""
    if isinstance(ts, (int, float)) and ts > 0:
        when = datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d %H:%M")
    return {
        "id": str(getattr(event, "id", "") or f"ts-{ts}"),
        "author": str(getattr(event, "author", "") or "unknown"),
        "text": text,
        "ts": when,
    }


def event_rows(events: list[Any]) -> list[dict[str, str]]:
    rows = []
    for e in events:
        r = event_row(e)
        if r:
            rows.append(r)
    return rows


def session_markdown(app_name: str, user_id: str, session_id: str,
                     rows: list[dict[str, str]], *, continued: bool = False) -> str:
    head = (f"# Agent conversation — app `{app_name}` · user `{user_id}` · "
            f"session `{session_id}`" + (" (continued)" if continued else "") + "\n")
    lines = []
    for r in rows:
        stamp = f" ({r['ts']})" if r["ts"] else ""
        lines.append(f"**{r['author']}**{stamp}:\n\n{r['text']}")
    return head + "\n" + "\n\n".join(lines)


def chunk_markdown(md: str, max_chars: int) -> list[str]:
    """Split on message boundaries so NO chunk exceeds the bound; single
    oversize messages are hard-split (line-break-aware) rather than passed
    through — a clamp on our side is visible, the server's would be silent."""
    if len(md) <= max_chars:
        return [md]
    chunks, cur = [], ""

    def flush():
        nonlocal cur
        if cur:
            chunks.append(cur)
            cur = ""

    def hard_split(block: str) -> list[str]:
        parts = []
        while len(block) > max_chars:
            cut = block.rfind("\n", 0, max_chars)
            if cut < max_chars // 2:
                cut = max_chars
            parts.append(block[:cut])
            block = block[cut:].lstrip("\n")
        if block:
            parts.append(block)
        return parts

    for block in md.split("\n\n"):
        if len(block) > max_chars:
            flush()
            chunks.extend(hard_split(block))
            continue
        if cur and len(cur) + len(block) + 2 > max_chars:
            flush()
        cur = f"{cur}\n\n{block}" if cur else block
    flush()
    return chunks


__all__ = [
    "chunk_markdown",
    "event_row",
    "event_rows",
    "event_text",
    "session_markdown",
]
