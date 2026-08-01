from conftest import text_event
from google.adk.events import Event

from june_adk.events import chunk_markdown, event_row, event_rows, session_markdown
from june_adk.sync import normalize_db_url, sqlite_path


def test_text_event_extracts():
    row = event_row(text_event("agent", "model", "hello there"))
    assert row["author"] == "agent" and row["text"] == "hello there"
    assert row["id"]


def test_empty_and_partial_events_drop():
    assert event_row(Event(author="agent", invocation_id="i")) is None
    e = text_event("agent", "model", "streaming…")
    e.partial = True
    assert event_row(e) is None


def test_session_markdown_shape():
    rows = event_rows([text_event("user", "user", "q"),
                       text_event("agent", "model", "a")])
    md = session_markdown("app1", "u1", "s1", rows)
    assert "app `app1`" in md and "**user**" in md and "**agent**" in md


def test_chunker_bounds_even_giant_blocks():
    chunks = chunk_markdown("z" * 5000, 1200)
    assert all(len(c) <= 1200 for c in chunks)
    assert "".join(chunks).count("z") == 5000


def test_db_url_normalization():
    assert normalize_db_url("sessions.db") == "sqlite+aiosqlite:///sessions.db"
    assert normalize_db_url("sqlite:///x.db") == "sqlite+aiosqlite:///x.db"
    assert normalize_db_url("postgresql+asyncpg://h/db") == "postgresql+asyncpg://h/db"
    assert sqlite_path("sqlite+aiosqlite:///rel.db") == "rel.db"
    assert sqlite_path("sqlite+aiosqlite:////abs/x.db") == "/abs/x.db"
    assert sqlite_path("postgresql://h/db") is None
