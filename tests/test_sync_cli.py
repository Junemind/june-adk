import asyncio

from june_adk import JuneMemoryService, sync_once
from june_adk.cli import main
from june_adk.sync import discover_scopes, looks_like_adk_db


def test_discovery_and_sniff(adk_db):
    assert looks_like_adk_db(adk_db)
    scopes = discover_scopes(f"sqlite+aiosqlite:///{adk_db}")
    assert set(scopes) == {("support-bot", "u1"), ("research-bot", "u2")}


def test_backfill_real_adk_db_then_incremental(adk_db, june, tmp_path):
    memory = JuneMemoryService(june_url=june.url, canvas="mem",
                               state_file=str(tmp_path / "s.json"), strict=True)
    r1 = asyncio.run(sync_once(adk_db, memory))
    assert r1.sessions_seen == 2 and r1.events_pushed == 3 and not r1.errors
    text = "\n".join(i["text"] for i in june.ingested)
    assert "order 4412" in text and "quantum sandwich" in text
    r2 = asyncio.run(sync_once(adk_db, memory))                  # incremental
    assert r2.events_pushed == 0


def test_cli_sync_and_doctor(adk_db, june, tmp_path, capsys):
    rc = main(["sync", "--db", adk_db, "--june-url", june.url,
               "--june-key", "local", "--canvas", "mem",
               "--state-file", str(tmp_path / "s.json")])
    assert rc == 0
    assert "3 new event(s)" in capsys.readouterr().out
    rc = main(["doctor", "--db", adk_db, "--june-url", june.url,
               "--june-key", "local", "--canvas", "mem"])
    out = capsys.readouterr().out
    assert rc == 0 and out.count("PASS") == 4 and "FAIL" not in out


def test_cli_requires_db(capsys):
    assert main(["sync"]) == 2
    assert "--db is required" in capsys.readouterr().err
