# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import os
import socket
import threading
import time
from datetime import UTC, datetime

from app.clients.power_client import PowerClient, wait_node_up
from app.core.user_dirs import check_name, open_user_exp_subdir, user_exp_log_path
from app.drivers.a8 import _LINUX_DIST_PATH, _LINUX_SCRIPT_PATH
from app.drivers.base import LinuxNodeDriver, PoweredDriver, ResourceDriver
from app.schemas.experiment import ExperimentSite
from app.schemas.result import CommandResult

logger = logging.getLogger(__name__)

# Boot timings of the archis without settings (POWER_BOOT_TIMEOUTS,
# POWER_BOOT_DELAYS)
DEFAULT_BOOT_TIMEOUT = 240
DEFAULT_BOOT_DELAY = 150


class NodeEventLog:
    """Power and boot events of a node, appended to <node>.log in the log
    directory of the experiment of its user (.iot-lab/<exp id>/log).

    The directory is created at the start of the experiment (ExperimentDao);
    the file is readable and writable by the users group, like it. Opened
    without following the links of the user (app/core/user_dirs.py)."""

    def __init__(
        self, users_home: str, owner: str, exp_id: int, name: str, gid: int
    ) -> None:
        self._users_home = users_home
        self._owner = owner
        self._exp_id = exp_id
        self._name = name
        self.path = user_exp_log_path(users_home, owner, exp_id, name)
        self._gid = gid
        self._lock = threading.Lock()

    def write(self, message: str) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            with self._lock:
                log_fd = open_user_exp_subdir(
                    self._users_home, self._owner, self._exp_id, "log"
                )
                try:
                    fd = os.open(
                        check_name(self._name),
                        os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW,
                        0o660,
                        dir_fd=log_fd,
                    )
                finally:
                    os.close(log_fd)
                with os.fdopen(fd, "a") as log:
                    if os.fstat(fd).st_size == 0:
                        os.fchown(fd, -1, self._gid)
                        # the mode of os.open is masked by the umask (022 in
                        # the container): set it, writable by the group
                        os.fchmod(fd, 0o660)
                    log.write(f"{stamp} {message}\n")
        except (OSError, ValueError) as exc:
            logger.error("Cannot write the node log %s: %s", self.path, exc)


class PoeLinuxNodeDriver(ResourceDriver, LinuxNodeDriver, PoweredDriver):
    """Driver for the open Linux nodes without gateway (OAR gw_type none):
    Jetson, Raspberry Pi, powered directly by a PoE port of the switch
    through a splitter.

    They always boot a root filesystem image, an idle one outside the
    experiments (iot-lab-install, OPEN_LINUX_ROOTFS.md). The Linux
    distribution scripts set up the root filesystem of the experiment
    (start) and the idle one back (stop); the node is power cycled after
    each to boot it, and waited for: at the start by start_experiment, at the
    stop by the experiment service after the teardown of the Linux
    distribution (boot_idle).

    During an experiment, the power and boot events of the node (start,
    stop, power commands of the user) are logged for the user
    (NodeEventLog).
    """

    def __init__(
        self,
        network_address: str,
        power: PowerClient | None,
        radio_type: str = "",
        boot_timeout: int = DEFAULT_BOOT_TIMEOUT,
        boot_delay: int = DEFAULT_BOOT_DELAY,
        users_home: str = "",
        users_gid: int = -1,
    ) -> None:
        self._network_address = network_address
        # The second part of the archi (GPU of jetson-nano:maxwell), unused
        self._radio_type = radio_type
        self._power = power
        self._boot_timeout = boot_timeout
        self._boot_delay = boot_delay
        self._users_home = users_home
        self._users_gid = users_gid
        # Event log of the running experiment, None outside experiments
        self._event_log: NodeEventLog | None = None
        self._node_ip = self._resolve(network_address)

    @staticmethod
    def _resolve(hostname: str) -> str:
        try:
            return socket.gethostbyname(hostname)
        except socket.gaierror:
            logger.error("DNS resolution error: %s", hostname)
            return hostname

    @property
    def network_address(self) -> str:
        return self._network_address

    @property
    def gateway_ip(self) -> str:
        # No gateway: the node itself
        return self._node_ip

    @property
    def is_mobile(self) -> bool:
        return False

    @property
    def boot_timeout(self) -> int:
        return self._boot_timeout

    @property
    def boot_delay(self) -> int:
        return self._boot_delay

    def get_firewall_ports(self) -> list[tuple[str, int]]:
        return [(self._node_ip, 0)]  # all ports, as an open A8 node

    def get_linux_distribution(self, action: str) -> tuple[str, str, str]:
        """Return (script_path, distribution_path, ip_address).

        The distribution path (Yocto image) is unused by the scripts for
        the nodes booting a root filesystem image."""
        return _LINUX_SCRIPT_PATH.format(action=action), _LINUX_DIST_PATH, self._node_ip

    def experiment_log(self, exp_id: int, owner: str) -> NodeEventLog | None:
        """Event log of the node in the log directory of the experiment"""
        if not self._users_home or not owner:
            return None
        node = self._network_address.split(".")[0]
        return NodeEventLog(
            self._users_home, owner, exp_id, f"{node}.log", self._users_gid
        )

    def _event(self, message: str) -> None:
        if self._event_log is not None:
            self._event_log.write(message)

    def start_experiment(
        self,
        exp_id: int,
        exp_site: ExperimentSite,
        exp_files: dict[tuple[str, str], bytes],
    ) -> CommandResult:
        # The root filesystem of the experiment is set up: boot it, and wait
        # for it to answer, the experiment is Running (end of the OAR
        # prologue) once the node is usable
        self._event_log = self.experiment_log(exp_id, exp_site.owner)
        self._event(f"start of experiment {exp_id}: boot of its root filesystem")
        return self.power_cycle(wait=True)

    def stop_experiment(self, exp_id: int, exp_site: ExperimentSite) -> CommandResult:
        # Nothing on the node: the idle root filesystem is set up by the
        # teardown of the Linux distribution, the service boots it after
        # (boot_idle)
        self._event(f"stop of experiment {exp_id}")
        return CommandResult(self._network_address, 0)

    def boot_idle(self, exp_id: int, owner: str) -> CommandResult:
        """Boot the idle root filesystem at the end of an experiment, wait for
        the node to answer, and close the event log of the experiment."""
        if self._event_log is None:
            self._event_log = self.experiment_log(exp_id, owner)
        self._event("boot of the idle root filesystem")
        try:
            return self.power_cycle(wait=True)
        finally:
            self._event_log = None

    def _power_command(self, action: str) -> CommandResult:
        """Run the power command of the site host for the node."""
        if self._power is None:
            logger.error("No power command (HOST_POWER) for %s", self._network_address)
            self._event(f"power {action} failed: no power command")
            return CommandResult(self._network_address, 1)
        started = time.monotonic()
        try:
            status, output = self._power.run(action, self._network_address)
        except Exception:
            logger.exception("Power %s of %s failed", action, self._network_address)
            self._event(f"power {action} failed")
            return CommandResult(self._network_address, 1)
        if status != 0:
            logger.error(
                "Power %s of %s failed (exit %d): %s",
                action,
                self._network_address,
                status,
                output,
            )
            self._event(f"power {action} failed (exit {status})")
            return CommandResult(self._network_address, 1)
        logger.info(
            "Power %s of %s done in %.1fs",
            action,
            self._network_address,
            time.monotonic() - started,
        )
        self._event(f"power {action}")
        return CommandResult(self._network_address, 0)

    def power_on(self) -> CommandResult:
        return self._power_command("on")

    def power_off(self) -> CommandResult:
        return self._power_command("off")

    def power_cycle(self, wait: bool = False) -> CommandResult:
        result = self._power_command("cycle")
        if result.ret != 0 or not wait:
            return result
        started = time.monotonic()
        logger.info(
            "Waiting for %s (%s:22): %ds without packets, up to %ds",
            self._network_address,
            self._node_ip,
            self._boot_delay,
            self._boot_timeout,
        )
        if not wait_node_up(self._node_ip, self._boot_timeout, self._boot_delay):
            logger.error(
                "%s not up %ds after its power cycle",
                self._network_address,
                self._boot_timeout,
            )
            self._event(f"not up (ssh) {self._boot_timeout}s after the power cycle")
            return CommandResult(self._network_address, 1)
        logger.info(
            "%s up (ssh) %.0fs after its power cycle",
            self._network_address,
            time.monotonic() - started,
        )
        self._event("up (ssh)")
        return CommandResult(self._network_address, 0)
