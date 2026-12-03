# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait

from app.core.log_context import short_name, submit
from app.drivers.base import PoweredDriver, WsnDriver
from app.schemas.profile import Profile
from app.schemas.result import CommandResult, CommandsResult

logger = logging.getLogger(__name__)

# One thread per node like the Java cached thread pool, so whole-site
# commands fan out at once instead of running in batches of ~32
_MAX_WORKERS = 512


class NodesManager:
    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=_MAX_WORKERS)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False)

    def _run(
        self, resources: list[WsnDriver] | list[PoweredDriver], fn_name: str, *args
    ) -> CommandsResult:
        started = time.monotonic()
        futures = {
            submit(
                self._pool,
                getattr(r, fn_name),
                *args,
                node=short_name(r.network_address),
            ): r.network_address
            for r in resources
        }
        done, _ = wait(futures)
        results: list[CommandResult] = []
        for f in done:
            try:
                results.append(f.result())
            except Exception:
                addr = futures[f]
                logger.exception("Error in %s for %s", fn_name, addr)
                results.append(CommandResult(addr, 1))
        commands = CommandsResult(results)
        logger.info(
            "%s on %d node(s) in %.1fs: %s",
            fn_name,
            len(resources),
            time.monotonic() - started,
            commands.summary(),
        )
        return commands

    def start_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "start_open_node")

    def stop_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "stop_open_node")

    def reset_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "reset_open_node")

    def power_on_nodes(self, resources: list[PoweredDriver]) -> CommandsResult:
        return self._run(resources, "power_on")

    def power_off_nodes(self, resources: list[PoweredDriver]) -> CommandsResult:
        return self._run(resources, "power_off")

    def power_cycle_nodes(self, resources: list[PoweredDriver]) -> CommandsResult:
        return self._run(resources, "power_cycle")

    def debug_start_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "debug_start_open_node")

    def debug_stop_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "debug_stop_open_node")

    def flash_idle_open_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "flash_idle_open_node")

    def update_open_nodes(
        self,
        resources: list[WsnDriver],
        firmware: bytes,
        firmware_name: str,
        binary: bool = False,
        offset: int = 0,
    ) -> CommandsResult:
        return self._run(
            resources, "update_open_node", firmware, firmware_name, binary, offset
        )

    def reset_profile_control_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "reset_profile_control_node")

    def update_profile_control_nodes(
        self, resources: list[WsnDriver], profile: Profile
    ) -> CommandsResult:
        return self._run(resources, "update_profile_control_node", profile)

    def reset_control_nodes(self, resources: list[WsnDriver]) -> CommandsResult:
        return self._run(resources, "reset_control_node")

    def update_control_nodes(
        self,
        resources: list[WsnDriver],
        firmware: bytes,
        firmware_name: str,
    ) -> CommandsResult:
        return self._run(resources, "update_control_node", firmware, firmware_name)
