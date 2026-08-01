"""Minimal June HTTP client — stdlib only, redacted errors.

Same wire shapes and posture as june-langgraph's client (which mirrors the
june-mcp connector client): X-API-Key auth, canvas NAME → id resolution
against /v1/canvases (fail-closed on ambiguity, no X-Canvas on management
calls), per-verb timeouts, errors built from status codes and paths only.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class JuneError(RuntimeError):
    """A June call failed. Message is safe to show and log."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class JuneUnreachable(JuneError):
    """The endpoint could not be reached at all (down / wrong URL)."""


class JuneClient:
    def __init__(self, base_url: str, api_key: str = "local", *,
                 canvas_id: str = "", timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.canvas_id = canvas_id
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None,
                 *, use_canvas: bool = True, timeout: float | None = None) -> Any:
        headers = {"X-API-Key": self.api_key}
        if use_canvas and self.canvas_id:
            headers["X-Canvas"] = self.canvas_id
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base_url + path, data=data,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raise JuneError(f"June answered HTTP {e.code} on {path}",
                            status=e.code) from None
        except urllib.error.URLError as e:
            raise JuneUnreachable(
                f"Could not reach June at {self.base_url} ({e.reason})") from None
        except TimeoutError:
            raise JuneUnreachable(
                f"June at {self.base_url} timed out after {self.timeout}s") from None

    # ── API ──────────────────────────────────────────────────────────────
    def healthz(self) -> dict[str, Any]:
        return self._request("GET", "/healthz", use_canvas=False)

    def list_canvases(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/canvases", use_canvas=False)

    def create_canvas(self, name: str) -> dict[str, Any]:
        return self._request("POST", "/v1/canvases", {"name": name},
                             use_canvas=False)

    def resolve_canvas(self, name_or_id: str, *, create: bool = False) -> str:
        rows = self.list_canvases()
        by_id = [r for r in rows if str(r.get("canvas_id")) == name_or_id]
        by_name = [r for r in rows if r.get("name") == name_or_id]
        if by_id:
            self.canvas_id = str(by_id[0]["canvas_id"])
        elif len(by_name) == 1:
            self.canvas_id = str(by_name[0]["canvas_id"])
        elif len(by_name) > 1:
            raise JuneError(
                f"Canvas name {name_or_id!r} is ambiguous ({len(by_name)} canvases "
                "share it) — use the canvas id instead")
        elif create:
            made = self.create_canvas(name_or_id)
            self.canvas_id = str(made["canvas_id"])
        else:
            have = ", ".join(sorted(str(r.get("name")) for r in rows)) or "none yet"
            raise JuneError(
                f"No canvas named {name_or_id!r} on this June (existing: {have})")
        return self.canvas_id

    def ingest_text(self, text: str, *, source_app: str = "adk") -> dict[str, Any]:
        # Per-verb budget: ingest carries server-side extraction, which on a
        # Pro endpoint can legitimately outlive the default read timeout.
        return self._request("POST", "/v1/ingest/text",
                             {"text": text, "format": "markdown",
                              "source_app": source_app}, timeout=120.0)

    def search(self, query: str, *, limit: int = 10) -> dict[str, Any]:
        return self._request("POST", "/v1/search",
                             {"query": query, "limit": limit})


__all__ = ["JuneClient", "JuneError", "JuneUnreachable"]
