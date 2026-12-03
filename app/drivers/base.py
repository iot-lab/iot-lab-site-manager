# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import errno
from abc import ABC, abstractmethod

from app.schemas.experiment import ExperimentSite
from app.schemas.profile import Profile
from app.schemas.result import CommandResult

# OAR prologue/epilogue server timeout is 8 minutes; drivers add this delay to
# experiment walltime so the gateway times out before OAR does.
WALLTIME_ADDITIONAL_DELAY = 480  # seconds


def is_host_unreachable(exc: Exception) -> bool:
    """Tell whether an exception comes from an unreachable host.

    Equivalent of catching NoRouteToHostException in the Java drivers: an
    unreachable gateway is reported as OK because the OAR ping checker
    detects this case itself.
    """
    causes: list[BaseException] = []
    seen: BaseException | None = exc
    while seen is not None and seen not in causes:
        causes.append(seen)
        seen = seen.__cause__ or seen.__context__
    for cause in causes:
        if getattr(cause, "errno", None) == errno.EHOSTUNREACH:
            return True
        if "no route to host" in str(cause).lower():
            return True
    return False


class ResourceDriver(ABC):
    """Abstract base for all node resource drivers."""

    @property
    @abstractmethod
    def network_address(self) -> str: ...

    @property
    @abstractmethod
    def gateway_ip(self) -> str: ...

    @property
    @abstractmethod
    def is_mobile(self) -> bool: ...

    @abstractmethod
    def get_firewall_ports(self) -> list[tuple[str, int]]:
        """Return list of (ip_address, port) pairs to open in iptables."""
        ...

    @abstractmethod
    def start_experiment(
        self,
        exp_id: int,
        exp_site: ExperimentSite,
        exp_files: dict[tuple[str, str], bytes],
    ) -> CommandResult: ...

    @abstractmethod
    def stop_experiment(
        self, exp_id: int, exp_site: ExperimentSite
    ) -> CommandResult: ...


class LinuxNodeDriver(ABC):
    """Open Linux node: its root filesystem is set up and torn down by the
    Linux distribution scripts of the NFS host (LinuxDistributionManager)."""

    # Flavour of the root filesystem images the node boots
    # (Settings.user_image_flavours, set by the driver registry), None if
    # it can't boot an image of the user
    user_image_flavour: str | None = None

    @abstractmethod
    def get_linux_distribution(self, action: str) -> tuple[str, str, str]:
        """Return (script_path, distribution_path, ip_address)."""
        ...


class PoweredDriver(ABC):
    """Node powered directly by a PoE port of the switch (no gateway): power
    cycled by the site manager to boot its new root filesystem, powered on,
    off or reset by the start, stop and reset commands of the users."""

    @abstractmethod
    def power_cycle(self, wait: bool = False) -> CommandResult:
        """Power cycle the node, wait for it to answer with wait."""
        ...

    @abstractmethod
    def power_on(self) -> CommandResult:
        """Power the node on."""
        ...

    @abstractmethod
    def power_off(self) -> CommandResult:
        """Power the node off."""
        ...

    @abstractmethod
    def boot_idle(self, exp_id: int, owner: str) -> CommandResult:
        """Boot the idle root filesystem at the end of an experiment, wait
        for the node to answer."""
        ...


class WsnDriver(ResourceDriver):
    """Extended interface for WSN (wireless sensor node) drivers."""

    @abstractmethod
    def start_open_node(self) -> CommandResult: ...

    @abstractmethod
    def stop_open_node(self) -> CommandResult: ...

    @abstractmethod
    def reset_open_node(self) -> CommandResult: ...

    @abstractmethod
    def debug_start_open_node(self) -> CommandResult: ...

    @abstractmethod
    def debug_stop_open_node(self) -> CommandResult: ...

    @abstractmethod
    def update_open_node(
        self, firmware: bytes, firmware_name: str, binary: bool = False, offset: int = 0
    ) -> CommandResult: ...

    @abstractmethod
    def flash_idle_open_node(self) -> CommandResult: ...

    @abstractmethod
    def reset_profile_control_node(self) -> CommandResult: ...

    @abstractmethod
    def update_profile_control_node(self, profile: Profile) -> CommandResult: ...

    @abstractmethod
    def reset_control_node(self) -> CommandResult: ...

    @abstractmethod
    def update_control_node(
        self, firmware: bytes, firmware_name: str
    ) -> CommandResult: ...

    @abstractmethod
    def get_status_gateway_node(self) -> CommandResult: ...
