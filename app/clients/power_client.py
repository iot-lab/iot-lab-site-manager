# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import socket
import time

from app.clients.ssh_client import SshClient

logger = logging.getLogger(__name__)

_SSH_PORT = 22
_POLL_SECONDS = 5


class PowerClient:
    """Power command of the site host for the nodes powered directly by a
    PoE port (iotlab-node-power, forced command of the site manager key):
    ``<on|off|cycle> <node>``, the node by its short name."""

    def __init__(self, host: str, user: str, private_key_path: str, port: int) -> None:
        self._host = host
        self._ssh = SshClient(user, private_key_path, port)

    def run(self, action: str, network_address: str) -> tuple[int, str]:
        """Power a node on, off or cycle it, return the exit status and the
        output."""
        if action not in ("on", "off", "cycle"):
            raise ValueError(f"invalid power action: {action!r}")
        node = network_address.split(".")[0]
        return self._ssh.exec_ssh_status(self._host, f"{action} {node}")

    def cycle(self, network_address: str) -> tuple[int, str]:
        """Power cycle a node, return the exit status and the output."""
        return self.run("cycle", network_address)


def wait_node_up(ip_address: str, timeout: int, delay: int = 0) -> bool:
    """Wait for the ssh port of a node to accept connections, within timeout
    seconds. Nothing is sent to the node during the first delay seconds:
    packets received while it hands over from U-Boot to Linux may hang the
    Jetson boot (its network card still writes into the U-Boot buffers)."""
    deadline = time.monotonic() + timeout
    time.sleep(min(delay, timeout))
    while True:
        try:
            with socket.create_connection(
                (ip_address, _SSH_PORT), timeout=_POLL_SECONDS
            ):
                return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(_POLL_SECONDS)
