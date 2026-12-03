# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import random
import threading
from datetime import datetime, timedelta

import httpx

from app.core.config import Settings
from app.drivers.base import WsnDriver
from app.services.driver_registry import _OAR_LIMIT_SIZE, DriverRegistry

logger = logging.getLogger(__name__)


class NodesStatusManager:
    """Nightly check of gateway status against the OAR resource state.

    Port of NodesStatusManager.java: runs every night at 2am (random
    minute so that all site managers do not hit their gateways at the
    same time) and logs nodes whose gateway status disagrees with the
    OAR Alive/Dead state. Like in the Java version, the OAR state is
    not modified, only reported.
    """

    def __init__(self, settings: Settings, registry: DriverRegistry) -> None:
        self._oar_api_url = settings.oar_api_url.rstrip("/")
        self._site = settings.site
        self._registry = registry
        self._minute = 1 + random.randrange(60)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run_loop, name="nodes-status-manager", daemon=True
        )
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()

    def _seconds_until_next_run(self) -> float:
        now = datetime.now()
        next_run = now.replace(hour=2, minute=self._minute % 60, second=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        return (next_run - now).total_seconds()

    def _run_loop(self) -> None:
        while not self._stop.wait(self._seconds_until_next_run()):
            try:
                self.check_nodes_status()
            except Exception:
                logger.exception("Nodes status check failed")

    def _get_nodes_state(self) -> dict[str, str]:
        """Return network_address to OAR state (Alive/Dead/...) for the site."""
        try:
            url = f"{self._oar_api_url}/resources/full.json"
            resp = httpx.get(url, params={"limit": _OAR_LIMIT_SIZE}, timeout=10)
            resp.raise_for_status()
            items = resp.json().get("items", [])
        except Exception:
            logger.exception("Failed to load resources state from OAR API")
            return {}
        return {
            res.get("network_address", ""): res.get("state", "")
            for res in items
            if res.get("site") == self._site
        }

    def check_nodes_status(self) -> None:
        logger.info("Nodes status check starting")
        nodes_state = self._get_nodes_state()
        if not nodes_state:
            logger.warning(
                "Nodes status check skipped: no OAR state for %s", self._site
            )
            return
        checked = 0
        mismatches = 0
        for driver in self._registry.all_drivers():
            if not isinstance(driver, WsnDriver):
                continue
            checked += 1
            address = driver.network_address
            ret = driver.get_status_gateway_node().ret
            state = nodes_state.get(address)
            # Reported only, the OAR state is left unchanged
            if ret == 0 and state == "Dead":
                mismatches += 1
                logger.warning("Gateway alive but OAR state Dead: %s", address)
            elif ret == 1 and state == "Alive":
                mismatches += 1
                logger.warning("Gateway failed but OAR state Alive: %s", address)
        logger.info(
            "Nodes status check done: %d node(s) checked, %d mismatch(es)",
            checked,
            mismatches,
        )
