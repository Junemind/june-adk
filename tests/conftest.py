"""Fixtures: recording mock June (+ search) and REAL ADK session databases
built through ADK's own DatabaseSessionService — never hand-inserted rows."""
from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from google.adk.events import Event
from google.genai import types


class MockJune:
    """In-memory June: healthz, canvases, ingest/text, search."""

    def __init__(self) -> None:
        self.canvases: list[dict] = []
        self.ingested: list[dict] = []
        self.search_items: list[dict] = []
        self.fail_next: int = 0
        self.server: HTTPServer | None = None

    @property
    def url(self) -> str:
        assert self.server
        return f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> MockJune:
        mock = self

        class H(BaseHTTPRequestHandler):
            def _send(self, obj, code=200):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/healthz":
                    self._send({"ok": True})
                elif self.path == "/v1/canvases":
                    self._send(mock.canvases)
                else:
                    self._send({"error": "nf"}, 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(
                    int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                if self.path == "/v1/canvases":
                    row = {"canvas_id": f"c-{len(mock.canvases) + 1}",
                           "name": body["name"]}
                    mock.canvases.append(row)
                    self._send(row)
                elif self.path == "/v1/ingest/text":
                    if mock.fail_next > 0:
                        mock.fail_next -= 1
                        self._send({"error": "boom"}, 500)
                        return
                    mock.ingested.append({
                        "canvas": self.headers.get("X-Canvas", ""),
                        "text": body["text"]})
                    self._send({"nodes": 2, "edges": 1, "engine": "deterministic"})
                elif self.path == "/v1/search":
                    self._send({"items": mock.search_items,
                                "lane_provenance": {"sparse": len(mock.search_items)}})
                else:
                    self._send({"error": "nf"}, 404)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


@pytest.fixture()
def june():
    m = MockJune().start()
    yield m
    m.stop()


def text_event(author: str, role: str, text: str) -> Event:
    return Event(author=author, invocation_id="inv",
                 content=types.Content(role=role, parts=[types.Part(text=text)]))


async def _build_db(db_url: str) -> None:
    from google.adk.sessions import DatabaseSessionService
    svc = DatabaseSessionService(db_url=db_url)
    s1 = await svc.create_session(app_name="support-bot", user_id="u1")
    await svc.append_event(s1, text_event("user", "user", "my order 4412 is late"))
    await svc.append_event(s1, text_event("agent", "model",
                                          "Order 4412 ships Thursday."))
    s2 = await svc.create_session(app_name="research-bot", user_id="u2")
    await svc.append_event(s2, text_event("user", "user",
                                          "summarize the quantum sandwich paper"))


@pytest.fixture()
def adk_db(tmp_path):
    """A real ADK session DB: 2 apps, 2 users, 3 text events."""
    path = tmp_path / "sessions.db"
    asyncio.run(_build_db(f"sqlite+aiosqlite:///{path}"))
    return str(path)
