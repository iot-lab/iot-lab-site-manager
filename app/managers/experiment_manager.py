# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait

from app.core.log_context import short_name, submit
from app.drivers.base import ResourceDriver
from app.schemas.experiment import ExperimentSite
from app.schemas.result import CommandResult, CommandsResult

logger = logging.getLogger(__name__)

# 6-minute pool timeout matching OAR prologue/epilogue server constraint (8 min)
_POOL_TIMEOUT = 360

# The Java service used an unbounded cached thread pool: one thread per node
# so a whole-site experiment fans out at once. The Python default (~32) would
# process large sites in slow batches of 90 second gateway timeouts; threads
# are created lazily so a high bound costs nothing on small sites.
_MAX_WORKERS = 512


class ExperimentManager:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=_MAX_WORKERS)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)

    def start_experiment(
        self,
        resources: list[ResourceDriver],
        exp_id: int,
        exp_site: ExperimentSite,
        exp_files: dict[tuple[str, str], bytes],
    ) -> CommandsResult:
        futures = {
            self._submit(r, r.start_experiment, exp_id, exp_site, exp_files): (
                r.network_address
            )
            for r in resources
        }
        results = self._collect(futures, set(exp_site.nodes))
        return CommandsResult.merge(results, set(exp_site.nodes))

    def stop_experiment(
        self,
        resources: list[ResourceDriver],
        exp_id: int,
        exp_site: ExperimentSite,
    ) -> CommandsResult:
        futures = {
            self._submit(r, r.stop_experiment, exp_id, exp_site): r.network_address
            for r in resources
        }
        results = self._collect(futures, set(exp_site.nodes))
        return CommandsResult.merge(results, set(exp_site.nodes))

    def _submit(self, resource: ResourceDriver, fn: Callable, *args):
        """Run fn on the pool in the log context of the caller and of the
        node, with its duration logged"""

        name = getattr(fn, "__name__", "command")

        def timed() -> CommandResult:
            started = time.monotonic()
            result = fn(*args)
            logger.debug(
                "%s: ret %d in %.1fs", name, result.ret, time.monotonic() - started
            )
            return result

        return submit(self._pool, timed, node=short_name(resource.network_address))

    def _collect(self, futures: dict, all_nodes: set[str]) -> list[CommandResult]:
        started = time.monotonic()
        done, not_done = wait(futures, timeout=_POOL_TIMEOUT)
        logger.info(
            "%d node(s) answered in %.1fs, %d without answer",
            len(done),
            time.monotonic() - started,
            len(not_done),
        )
        if not_done:
            logger.error(
                "%d node(s) did not answer within %ds, reported failed: %s",
                len(not_done),
                _POOL_TIMEOUT,
                sorted(futures[f] for f in not_done),
            )
        results: list[CommandResult] = []
        for f in done:
            try:
                results.append(f.result())
            except Exception:
                addr = futures[f]
                logger.exception("Error getting result for %s", addr)
                results.append(CommandResult(addr, 1))
        return results
