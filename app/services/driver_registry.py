import logging

import httpx

from app.core.config import Settings
from app.drivers.a8 import A8Driver
from app.drivers.base import ResourceDriver, WsnDriver
from app.drivers.custom import CustomDriver
from app.drivers.m3 import M3Driver

logger = logging.getLogger(__name__)


class DriverRegistry:
    """Maintains a map of network_address → ResourceDriver.

    On startup (or on PUT /nodes) it queries the OAR API to discover all
    resources registered at this site and instantiates the correct driver
    for each one based on the 'archi' property.
    """

    def __init__(self, settings: Settings) -> None:
        self._oar_api_url = settings.oar_api_url.rstrip("/")
        self._site = settings.site
        self._drivers: dict[str, ResourceDriver] = {}

    def load(self) -> None:
        """Fetch resources from OAR API and rebuild the driver map."""
        try:
            url = f"{self._oar_api_url}/resources/details"
            resp = httpx.get(url, timeout=10)
            resp.raise_for_status()
            resources = resp.json().get("items", [])
        except Exception:
            logger.exception("Failed to load resources from OAR API")
            return

        new_drivers: dict[str, ResourceDriver] = {}
        for res in resources:
            addr = res.get("network_address", "")
            archi = res.get("archi", "")
            mobile = bool(res.get("mobile", False))
            camera = bool(res.get("camera", False))
            radio = res.get("radio_sniffing", "")
            try:
                driver = self._make_driver(addr, archi, mobile, camera, radio)
                if driver:
                    new_drivers[addr] = driver
            except Exception:
                logger.exception("Failed to create driver for %s", addr)

        self._drivers = new_drivers
        logger.info("DriverRegistry loaded %d drivers", len(self._drivers))

    def _make_driver(
        self,
        network_address: str,
        archi: str,
        mobile: bool,
        camera: bool,
        radio: str,
    ) -> ResourceDriver | None:
        base = archi.split(":")[0].lower() if archi else ""
        if base == "m3":
            return M3Driver(network_address, radio, mobile, camera)
        if base == "a8":
            return A8Driver(network_address, radio, mobile)
        if base in ("custom", "des", "rtl-sdr", "lora-gw"):
            return CustomDriver(network_address, radio, mobile, camera)
        # Treat unknown archi as custom
        if network_address:
            return CustomDriver(network_address, radio, mobile, camera)
        return None

    def get_drivers_for(self, network_addresses: list[str]) -> list[ResourceDriver]:
        return [self._drivers[a] for a in network_addresses if a in self._drivers]

    def get_wsn_drivers_for(self, network_addresses: list[str]) -> list[WsnDriver]:
        return [
            d
            for a in network_addresses
            if a in self._drivers
            for d in [self._drivers[a]]
            if isinstance(d, WsnDriver)
        ]

    def all_drivers(self) -> list[ResourceDriver]:
        return list(self._drivers.values())
