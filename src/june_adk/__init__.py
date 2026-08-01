"""june-adk — give your Google ADK agent a June memory.

Two ways in:
  * Live seam: wire :class:`JuneMemoryService` into your Runner — ADK's own
    memory tools (load_memory & friends) then read and write June.
  * Backfill: ``june-adk sync --db sessions.db`` ingests the session history
    an app has ALREADY saved, through ADK's own DatabaseSessionService.
"""
from .client import JuneClient, JuneError, JuneUnreachable
from .memory_service import JuneMemoryService
from .sync import SyncReport, sync_once

__version__ = "0.1.0"
__all__ = [
           "JuneClient",
           "JuneError",
           "JuneMemoryService",
           "JuneUnreachable",
           "SyncReport",
           "__version__",
           "sync_once",
]
