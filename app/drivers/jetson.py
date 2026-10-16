import logging
import socket

from app.clients.power_client import PowerClient, wait_node_up
from app.drivers.a8 import _LINUX_DIST_PATH, _LINUX_SCRIPT_PATH
from app.drivers.base import LinuxNodeDriver, PoweredDriver, ResourceDriver
from app.schemas.experiment import ExperimentSite
from app.schemas.result import CommandResult

logger = logging.getLogger(__name__)


class JetsonDriver(ResourceDriver, LinuxNodeDriver, PoweredDriver):
    """Driver for the NVIDIA Jetson open Linux nodes.

    No gateway: the node is powered directly by a PoE port of the switch and
    always boots its root filesystem image, an idle one outside the
    experiments (iot-lab-install, OPEN_LINUX_ROOTFS.md). The Linux
    distribution scripts set up the root filesystem of the experiment
    (start) and the idle one back (stop); the node is power cycled after
    each to boot it, and waited for: at the start by start_experiment, at the
    stop by the experiment service after the teardown of the Linux
    distribution.
    """

    def __init__(
        self,
        network_address: str,
        power: PowerClient | None,
        radio_type: str = "",
        boot_timeout: int = 240,
        boot_delay: int = 150,
    ) -> None:
        self._network_address = network_address
        # The GPU architecture (archi jetson-nano:maxwell), unused
        self._radio_type = radio_type
        self._power = power
        self._boot_timeout = boot_timeout
        self._boot_delay = boot_delay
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

    def get_firewall_ports(self) -> list[tuple[str, int]]:
        return [(self._node_ip, 0)]  # all ports, as an open A8 node

    def get_linux_distribution(self, action: str) -> tuple[str, str, str]:
        """Return (script_path, distribution_path, ip_address).

        The distribution path (Yocto image) is unused by the scripts for
        the nodes booting a root filesystem image."""
        return _LINUX_SCRIPT_PATH.format(action=action), _LINUX_DIST_PATH, self._node_ip

    def start_experiment(
        self,
        exp_id: int,
        exp_site: ExperimentSite,
        exp_files: dict[tuple[str, str], bytes],
    ) -> CommandResult:
        # The root filesystem of the experiment is set up: boot it, and wait
        # for it to answer, the experiment is Running (end of the OAR
        # prologue) once the node is usable
        return self.power_cycle(wait=True)

    def stop_experiment(self, exp_id: int, exp_site: ExperimentSite) -> CommandResult:
        # Nothing on the node: the idle root filesystem is set up by the
        # teardown of the Linux distribution, the service power cycles the
        # node after it
        return CommandResult(self._network_address, 0)

    def _power_command(self, action: str) -> CommandResult:
        """Run the power command of the site host for the node."""
        if self._power is None:
            logger.error("No power command (HOST_POWER) for %s", self._network_address)
            return CommandResult(self._network_address, 1)
        try:
            status, output = self._power.run(action, self._network_address)
        except Exception:
            logger.exception("Power %s of %s failed", action, self._network_address)
            return CommandResult(self._network_address, 1)
        if status != 0:
            logger.error(
                "Power %s of %s failed (exit %d): %s",
                action,
                self._network_address,
                status,
                output,
            )
            return CommandResult(self._network_address, 1)
        return CommandResult(self._network_address, 0)

    def power_on(self) -> CommandResult:
        return self._power_command("on")

    def power_off(self) -> CommandResult:
        return self._power_command("off")

    def power_cycle(self, wait: bool = False) -> CommandResult:
        result = self._power_command("cycle")
        if result.ret != 0:
            return result
        if wait and not wait_node_up(
            self._node_ip, self._boot_timeout, self._boot_delay
        ):
            logger.error(
                "%s not up %ds after its power cycle",
                self._network_address,
                self._boot_timeout,
            )
            return CommandResult(self._network_address, 1)
        return CommandResult(self._network_address, 0)
