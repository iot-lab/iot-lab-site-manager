# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.clients.power_client import PowerClient
from app.core.config import Settings
from app.drivers.a8 import A8Driver
from app.drivers.base import LinuxNodeDriver, PoweredDriver, ResourceDriver, WsnDriver
from app.drivers.custom import CustomDriver
from app.drivers.m3 import M3Driver
from app.drivers.nodecustom import NodeCustomDriver
from app.drivers.poe_linux import PoeLinuxNodeDriver

logger = logging.getLogger(__name__)

# We don't want to work with OAR REST API links collection (limit = size of
# the pages). The value must be greater than the testbed resources number.
_OAR_LIMIT_SIZE = 3072

# Driver constructors resolve DNS names (twice for A8 nodes); creating them
# concurrently keeps startup and PUT /nodes reloads fast on large sites
_LOAD_MAX_WORKERS = 32


def _flag(value) -> bool:
    """Parse an OAR boolean property, encoded as int 1 or text "1"."""
    return value in (1, "1", True)


class DriverRegistry:
    """Maintains a map of network_address → ResourceDriver.

    On startup (or on PUT /nodes) it queries the OAR API to discover all
    resources registered at this site and instantiates the correct driver
    for each one based on the 'archi' property, or on gw_type none for the
    open Linux nodes without gateway.
    """

    def __init__(self, settings: Settings) -> None:
        self._oar_api_url = settings.oar_api_url.rstrip("/")
        self._site = settings.site
        self._drivers: dict[str, ResourceDriver] = {}
        self._settings = settings
        # Power command of the nodes without gateway (gw_type none)
        self._power = (
            PowerClient(
                settings.host_power,
                settings.power_ssh_user,
                settings.ssh_private_key_path,
                settings.power_ssh_port,
            )
            if settings.host_power
            else None
        )

    def load(self) -> bool:
        """Fetch resources from OAR API and rebuild the driver map.

        Returns False, keeping the current drivers, when OAR could not be
        queried.
        """
        try:
            url = f"{self._oar_api_url}/resources/full.json"
            resp = httpx.get(url, params={"limit": _OAR_LIMIT_SIZE}, timeout=10)
            resp.raise_for_status()
            resources = resp.json().get("items", [])
        except Exception:
            logger.exception(
                "Failed to load resources from OAR API, keeping %d driver(s)",
                len(self._drivers),
            )
            return False

        # Like the Java factory, only production resources of this site
        # get a driver instance
        eligible = [
            res
            for res in resources
            if res.get("site") == self._site and res.get("production") == "YES"
        ]

        new_drivers: dict[str, ResourceDriver] = {}
        with ThreadPoolExecutor(max_workers=_LOAD_MAX_WORKERS) as pool:
            for addr, driver in pool.map(self._build_driver, eligible):
                if driver:
                    new_drivers[addr] = driver

        self._drivers = new_drivers
        by_type = Counter(type(d).__name__ for d in self._drivers.values())
        logger.info(
            "DriverRegistry loaded %d drivers out of %d production resource(s) "
            "of %s: %s",
            len(self._drivers),
            len(eligible),
            self._site,
            ", ".join(f"{name} {n}" for name, n in sorted(by_type.items())) or "none",
        )
        if not self._drivers:
            logger.error(
                "No driver loaded for %s: every node command will fail", self._site
            )
        return True

    def _build_driver(self, res: dict) -> tuple[str, ResourceDriver | None]:
        addr = res.get("network_address", "")
        archi = res.get("archi", "")
        mobile = _flag(res.get("mobile"))
        camera = _flag(res.get("camera"))
        gw_type = res.get("gw_type") or ""
        try:
            driver = self._make_driver(addr, archi, mobile, camera, gw_type)
        except Exception:
            logger.exception("Failed to create driver for %s", addr)
            return addr, None
        if isinstance(driver, LinuxNodeDriver):
            base = archi.split(":")[0].lower() if archi else ""
            driver.user_image_flavour = self._settings.user_image_flavour(base)
        return addr, driver

    def _make_driver(
        self,
        network_address: str,
        archi: str,
        mobile: bool,
        camera: bool,
        gw_type: str = "",
    ) -> ResourceDriver | None:
        # archi is "<base>:<radio type>", e.g. "m3:at86rf231"
        parts = archi.split(":") if archi else [""]
        base = parts[0].lower()
        radio_type = parts[1] if len(parts) > 1 else ""
        # Open Linux nodes without gateway, powered by a PoE port of the
        # switch (Jetson, Raspberry Pi), whatever their archi
        if gw_type == "none":
            return PoeLinuxNodeDriver(
                network_address,
                self._power,
                radio_type,
                self._settings.boot_timeout(base),
                self._settings.boot_delay(base),
                self._settings.users_home_path,
                self._settings.users_gid,
            )
        if base == "m3":
            return M3Driver(network_address, radio_type, mobile, camera)
        if base == "a8":
            return A8Driver(network_address, radio_type, mobile)
        if base == "rpi3":
            return NodeCustomDriver(network_address, radio_type, mobile, base)
        # Like the Java factory, any other archi (custom, des, rtl-sdr,
        # lora-gw, unknown boards) gets a custom driver
        if network_address:
            return CustomDriver(network_address, radio_type, mobile, camera)
        return None

    def _warn_unknown(self, network_addresses: list[str]) -> None:
        """Nodes without a driver are reported failed: tell why."""
        unknown = sorted(a for a in network_addresses if a not in self._drivers)
        if unknown:
            logger.warning(
                "No driver for %d node(s) (not in production or not on %s): %s",
                len(unknown),
                self._site,
                unknown,
            )

    def get_drivers_for(self, network_addresses: list[str]) -> list[ResourceDriver]:
        self._warn_unknown(network_addresses)
        return [self._drivers[a] for a in network_addresses if a in self._drivers]

    def get_wsn_drivers_for(self, network_addresses: list[str]) -> list[WsnDriver]:
        self._warn_unknown(network_addresses)
        return [
            d
            for a in network_addresses
            if a in self._drivers
            for d in [self._drivers[a]]
            if isinstance(d, WsnDriver)
        ]

    def get_powered_drivers_for(
        self, network_addresses: list[str]
    ) -> list[PoweredDriver]:
        """Drivers of the nodes powered directly by a PoE port (gw_type none)"""
        return [
            d
            for a in network_addresses
            if a in self._drivers
            for d in [self._drivers[a]]
            if isinstance(d, PoweredDriver)
        ]

    def all_drivers(self) -> list[ResourceDriver]:
        return list(self._drivers.values())
