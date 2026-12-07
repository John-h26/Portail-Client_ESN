"""Worker asynchrone d'envoi des webhooks (outbox PostgreSQL)."""
from __future__ import annotations

import asyncio
import logging

from . import config
from .db import close_pool
from .webhooks import process_pending

log = logging.getLogger("esn.worker")


async def worker_loop(stop: asyncio.Event) -> None:
    log.info("Worker webhooks démarré (intervalle %.0fs)", config.WEBHOOK_POLL_SECONDS)
    while not stop.is_set():
        try:
            await asyncio.to_thread(process_pending)
        except Exception:  # ne jamais tuer la boucle
            log.exception("Erreur lors du traitement des webhooks")
        try:
            await asyncio.wait_for(stop.wait(), timeout=config.WEBHOOK_POLL_SECONDS)
        except asyncio.TimeoutError:
            continue
    log.info("Worker webhooks arrêté")
