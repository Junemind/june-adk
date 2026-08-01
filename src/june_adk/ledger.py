"""The push ledger — which messages have already reached June.

One JSON file per (database, canvas) pair, written atomically (tmp + rename)
so a crash mid-write never corrupts it. Losing the ledger is safe: the worst
case is a re-push, and June's read-side dedup + ``june_resolve`` fold
duplicates — the ledger exists to make re-pushes rare, not to be a source of
truth.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


class Ledger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, dict[str, Any]] = {}
        if path.exists():
            try:
                self._data = json.loads(path.read_text())
            except (json.JSONDecodeError, OSError):
                self._data = {}         # unreadable ledger == empty ledger (safe)

    @classmethod
    def for_target(cls, config_dir: Path, db: str, canvas_id: str) -> Ledger:
        key = hashlib.sha256(f"{db}\n{canvas_id}".encode()).hexdigest()[:16]
        return cls(config_dir / f"ledger-{key}.json")

    # ── reads ────────────────────────────────────────────────────────────
    def checkpoint(self, thread_id: str) -> str:
        return self._data.get(thread_id, {}).get("checkpoint_id", "")

    def pushed(self, thread_id: str) -> set[str]:
        return set(self._data.get(thread_id, {}).get("pushed", []))

    def threads(self) -> int:
        return len(self._data)

    def messages(self) -> int:
        return sum(len(v.get("pushed", [])) for v in self._data.values())

    # ── writes ───────────────────────────────────────────────────────────
    def mark(self, thread_id: str, checkpoint_id: str, message_ids: set[str]) -> None:
        self._data[thread_id] = {"checkpoint_id": checkpoint_id,
                                 "pushed": sorted(message_ids)}
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data))
        os.replace(tmp, self.path)


__all__ = ["Ledger"]
