"""june-adk CLI — backfill and check an ADK session database against June.

    june-adk sync --db sessions.db          one incremental catch-up pass
    june-adk watch --db sessions.db         keep syncing (Ctrl+C to stop)
    june-adk doctor --db sessions.db        PASS/FAIL every part of the setup

The live path needs no CLI at all: wire ``JuneMemoryService`` into your
Runner and ADK's own memory tools do the rest. Exit codes: 0 ok · 1 a check
failed / sync had errors · 2 bad usage.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

from .client import JuneClient, JuneError, JuneUnreachable
from .memory_service import DEFAULT_CANVAS, JuneMemoryService
from .sync import looks_like_adk_db, normalize_db_url, sqlite_path, sync_once


def _memory_from(args: argparse.Namespace) -> JuneMemoryService:
    return JuneMemoryService(
        june_url=args.june_url or os.environ.get("JUNE_BASE_URL",
                                                 "http://127.0.0.1:8799"),
        api_key=args.june_key or os.environ.get("JUNE_API_KEY", "local"),
        canvas=args.canvas or os.environ.get("JUNE_CANVAS", DEFAULT_CANVAS),
        state_file=args.state_file, strict=True)   # CLI: loud beats quiet


def cmd_sync(args: argparse.Namespace) -> int:
    memory = _memory_from(args)
    try:
        report = asyncio.run(sync_once(args.db, memory,
                                       app=args.app, user=args.user))
    except (JuneError, JuneUnreachable) as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    print(report.line())
    for err in report.errors:
        print(f"  ! {err}", file=sys.stderr)
    return 1 if report.errors else 0


def cmd_watch(args: argparse.Namespace) -> int:
    memory = _memory_from(args)
    print(f"Watching {args.db} — new agent conversations sync to June every "
          f"~{int(args.interval)}s. Press Ctrl+C to stop.")
    try:
        while True:
            try:
                report = asyncio.run(sync_once(args.db, memory,
                                               app=args.app, user=args.user))
                if report.events_pushed or report.errors:
                    print(report.line())
            except JuneUnreachable as e:
                print(f"{e} — will keep trying.", file=sys.stderr)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped. Run `june-adk watch` any time to resume.")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    ok = True

    def check(label, fn):
        nonlocal ok
        try:
            note = fn() or ""
            print(f"  PASS  {label}" + (f" — {note}" if note else ""))
        except Exception as e:  # noqa: BLE001 — doctor reports, never crashes
            print(f"  FAIL  {label} — {e}")
            ok = False

    print("june-adk doctor\n")
    url = args.june_url or os.environ.get("JUNE_BASE_URL", "http://127.0.0.1:8799")
    key = args.june_key or os.environ.get("JUNE_API_KEY", "local")
    canvas = args.canvas or os.environ.get("JUNE_CANVAS", DEFAULT_CANVAS)
    client = JuneClient(url, key)
    check("June reachable", lambda: (client.healthz(), url)[1])
    check("canvas resolves",
          lambda: f"'{canvas}' → {client.resolve_canvas(canvas, create=True)[:8]}…")
    if args.db:
        db_url = normalize_db_url(args.db)
        path = sqlite_path(db_url)
        if path:
            check("session database", lambda: (
                None if looks_like_adk_db(path) else (_ for _ in ()).throw(
                    RuntimeError(f"{path} is missing ADK's sessions table"))))
        else:
            check("session database", lambda: "server database (checked at sync time)")
    check("ADK importable", lambda: __import__("google.adk").__name__ and "ok")
    print("\n" + ("Everything looks good." if ok
                  else "Fix the FAILs above, then re-run doctor."))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="june-adk",
        description="Sync a Google ADK agent's session history into June memory.")
    sub = p.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default="",
                        help="ADK session DB (SQLite path or SQLAlchemy URL)")
    common.add_argument("--app", default=None, help="only this app_name")
    common.add_argument("--user", default=None, help="only this user_id")
    common.add_argument("--june-url", default="", help="June address")
    common.add_argument("--june-key", default="", help="June key")
    common.add_argument("--canvas", default="", help="June canvas name")
    common.add_argument("--state-file", default=None,
                        help="dedupe ledger path (recommended for sync/watch)")

    ps = sub.add_parser("sync", parents=[common], help="one catch-up pass")
    ps.set_defaults(fn=cmd_sync)
    pw = sub.add_parser("watch", parents=[common], help="sync continuously")
    pw.add_argument("--interval", type=float, default=10.0, help="poll seconds")
    pw.set_defaults(fn=cmd_watch)
    pd = sub.add_parser("doctor", parents=[common], help="check the setup")
    pd.set_defaults(fn=cmd_doctor)

    args = p.parse_args(argv)
    if args.command in ("sync", "watch") and not args.db:
        print("--db is required (an ADK session database).", file=sys.stderr)
        return 2
    try:
        return args.fn(args)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 1


if __name__ == "__main__":
    sys.exit(main())
