# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from app.drivers.a8 import _LINUX_SCRIPT_PATH, A8Driver

_RPI3_DIST_ARCHIVE = "iotlab-image-rpi3-raspberrypi3.tar.gz"
_RPI3_DIST_DIR = "/iotlab/images/open_rpi3_images/"

# Linux distribution archive per supported archi (mirrors NodeCustomDriver.java)
_DISTRIBUTION_PATHS = {
    "rpi3": _RPI3_DIST_DIR + _RPI3_DIST_ARCHIVE,
}


class NodeCustomDriver(A8Driver):
    """Driver for generic Linux custom nodes (e.g. rpi3).

    Behaves like an A8 node (open node IP, NFS Linux distribution) but
    distributes an archi specific Linux image.
    """

    def __init__(
        self,
        network_address: str,
        radio_type: str = "",
        mobile: bool = False,
        archi: str = "rpi3",
    ) -> None:
        super().__init__(network_address, radio_type, mobile)
        self._archi = archi

    def get_linux_distribution(self, action: str) -> tuple[str, str, str]:
        """Return (script_path, distribution_path, ip_address)."""
        script = _LINUX_SCRIPT_PATH.format(action=action)
        return script, _DISTRIBUTION_PATHS[self._archi], self._open_node_ip
