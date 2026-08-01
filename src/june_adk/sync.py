"""Backfill an existing ADK session database into June.

Same philosophy as june-langgraph: cheap SQL for *discovery* (which
app/user/session scopes exist — metadata columns only), ADK's OWN
``DatabaseSessionService`` for *content* (so ADK deserializes its events,
never us). The ``JuneMemoryService`` delta ledger makes every pass
incremental — re-running never duplicates.
"""
from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import dataclass, field

from .memory_service import JuneMemoryService

_SQLITE_PREFIXES = ("sqlite://", "sqlite+aiosqlite://")


def normalize_db_url(db: str) -> str:
    """Accept a bare file path or sync sqlite URL; ADK 2.x needs an async
    driver, so quietly upgrade to sqlite+aiosqlite (the error users would
    otherwise hit is deeply unhelpful)."""
    if "://" not in db:
        return f"sqlite+aiosqlite:///{db}"
    if db.startswith("sqlite://") and not db.startswith("sqlite+"):
        return "sqlite+aiosqlite://" + db[len("sqlite://"):]
    return db


def sqlite_path(db_url: str) -> str | None:
    """File path from a sqlite URL: ``…:///rel.db`` → ``rel.db``,
    ``…:////abs/x.db`` → ``/abs/x.db``. None for non-sqlite URLs."""
    for p in _SQLITE_PREFIXES:
        if db_url.startswith(p):
            rest = db_url[len(p):]
            return rest[1:] if rest.startswith("//") else rest.lstrip("/")
    return None


def discover_scopes(db_url: str) -> list[tuple[str, str]] | None:
    """(app_name, user_id) pairs — metadata-only SQL, sqlite URLs only.
    Returns None for server databases (caller must pass --app/--user)."""
    path = sqlite_path(db_url)
    if not path:
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT DISTINCT app_name, user_id FROM sessions").fetchall()
            return [(str(a), str(u)) for a, u in rows]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def looks_like_adk_db(path: str) -> bool:
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
            return {"app_name", "user_id", "id"} <= cols
        finally:
            conn.close()
    except sqlite3.Error:
        return False


@dataclass
class SyncReport:
    sessions_seen: int = 0
    events_pushed: int = 0
    errors: list[str] = field(default_factory=list)

    def line(self) -> str:
        s = (f"{self.sessions_seen} session(s) scanned, "
             f"{self.events_pushed} new event(s) sent to June")
        if self.errors:
            s += f" — {len(self.errors)} problem(s), will retry"
        return s


async def sync_once(db_url: str, memory: JuneMemoryService, *,
                    app: str | None = None, user: str | None = None) -> SyncReport:
    from google.adk.sessions import DatabaseSessionService  # [db] extra

    db_url = normalize_db_url(db_url)
    report = SyncReport()
    scopes = ([(app, user)] if app and user else discover_scopes(db_url))
    if scopes is None:
        raise SystemExit(
            "This is a server database, so scopes can't be discovered "
            "automatically — pass --app and --user.")
    svc = DatabaseSessionService(db_url=db_url)
    for app_name, user_id in scopes:
        listing = await svc.list_sessions(app_name=app_name, user_id=user_id)
        for stub in listing.sessions:
            session = await svc.get_session(app_name=app_name, user_id=user_id,
                                            session_id=stub.id)
            if session is None:
                continue
            report.sessions_seen += 1
            try:
                pushed = await asyncio.to_thread(
                    memory._ingest_sync, app_name, user_id, session.id,
                    list(session.events or []))
                report.events_pushed += pushed
            except Exception as e:  # noqa: BLE001 — per-session fail-soft
                report.errors.append(f"session {session.id}: {e}")
    return report


__all__ = [
    "SyncReport",
    "discover_scopes",
    "looks_like_adk_db",
    "normalize_db_url",
    "sync_once",
]
