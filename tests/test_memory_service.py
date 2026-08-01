import asyncio

import pytest
from conftest import text_event
from google.adk.memory.base_memory_service import SearchMemoryResponse

from june_adk import JuneMemoryService
from june_adk.client import JuneError


class FakeSession:
    def __init__(self, app_name, user_id, sid, events):
        self.app_name, self.user_id, self.id, self.events = \
            app_name, user_id, sid, events


def _svc(june, tmp_path, **kw):
    return JuneMemoryService(june_url=june.url, canvas="mem",
                             state_file=str(tmp_path / "state.json"), **kw)


def test_add_session_then_repeat_is_delta_deduped(june, tmp_path):
    svc = _svc(june, tmp_path)
    events = [text_event("user", "user", "the deadline is friday"),
              text_event("agent", "model", "noted, friday it is")]
    s = FakeSession("app1", "u1", "s1", events)
    asyncio.run(svc.add_session_to_memory(s))
    assert len(june.ingested) == 1
    # "a session may be added multiple times during its lifetime" — no dupes
    asyncio.run(svc.add_session_to_memory(s))
    assert len(june.ingested) == 1
    # session grows → only the delta ships
    s.events = events + [text_event("user", "user", "actually make it monday")]
    asyncio.run(svc.add_session_to_memory(s))
    assert len(june.ingested) == 2
    assert "monday" in june.ingested[-1]["text"]
    assert "friday" not in june.ingested[-1]["text"]
    assert "(continued)" in june.ingested[-1]["text"]


def test_add_events_to_memory_delta_path(june, tmp_path):
    svc = _svc(june, tmp_path)
    asyncio.run(svc.add_events_to_memory(
        app_name="app1", user_id="u1", session_id="s9",
        events=[text_event("agent", "model", "delta fact")]))
    assert "delta fact" in june.ingested[-1]["text"]


def test_restart_does_not_repush(june, tmp_path):
    events = [text_event("user", "user", "persistent fact")]
    s = FakeSession("app1", "u1", "s2", events)
    asyncio.run(_svc(june, tmp_path).add_session_to_memory(s))
    n = len(june.ingested)
    asyncio.run(_svc(june, tmp_path).add_session_to_memory(s))   # fresh instance
    assert len(june.ingested) == n


def test_failsoft_by_default_strict_raises(june, tmp_path, capsys):
    s = FakeSession("app1", "u1", "s3", [text_event("user", "user", "x")])
    june.fail_next = 1
    asyncio.run(_svc(june, tmp_path).add_session_to_memory(s))   # must not raise
    assert "memory write skipped" in capsys.readouterr().err
    june.fail_next = 1
    with pytest.raises(JuneError):
        asyncio.run(_svc(june, tmp_path, strict=True).add_session_to_memory(s))


def test_search_memory_maps_to_adk_types(june, tmp_path):
    june.search_items = [
        {"snippet": "the deadline is friday", "score": 0.91, "node_id": "n-1"},
        {"label": "Deadline", "node_id": "n-2"},
        {"other": "no text fields"},                     # dropped, not crashed
    ]
    resp = asyncio.run(_svc(june, tmp_path).search_memory(
        app_name="app1", user_id="u1", query="deadline"))
    assert isinstance(resp, SearchMemoryResponse)
    assert len(resp.memories) == 2
    m = resp.memories[0]
    assert m.content.parts[0].text == "the deadline is friday"
    assert m.author == "june" and m.custom_metadata["score"] == 0.91
    assert m.id == "n-1"


def test_search_failsoft_returns_empty(tmp_path):
    svc = JuneMemoryService(june_url="http://127.0.0.1:1", canvas="mem")
    resp = asyncio.run(svc.search_memory(app_name="a", user_id="u", query="q"))
    assert isinstance(resp, SearchMemoryResponse) and resp.memories == []
