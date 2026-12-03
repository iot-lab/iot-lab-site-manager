# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import time
from collections import defaultdict

from app.clients.ssh_client import SshClient
from app.core.config import Settings
from app.drivers.base import LinuxNodeDriver, ResourceDriver

logger = logging.getLogger(__name__)


class LinuxDistributionManager:
    """Runs Linux image distribution scripts on NFS host for the open Linux
    nodes (A8, custom Linux nodes, nodes without gateway)."""

    def __init__(self, settings: Settings) -> None:
        self._host_nfs = settings.host_nfs
        self._ssh = SshClient("root", settings.ssh_private_key_path, settings.ssh_port)

    def _exec_distributions(
        self,
        exp_id: int,
        user_login: str,
        distributions: dict[str, list[str]],
    ) -> None:
        if not distributions:
            return
        with self._ssh.session(self._host_nfs) as session:
            for idx, (script_path, ip_list) in enumerate(distributions.items()):
                dest_dir = f"{exp_id}_{idx}"
                ip_args = " ".join(ip_list)
                cmd = f"{script_path} {user_login} {dest_dir} {ip_args}"
                script = script_path.split()[0].rsplit("/", 1)[-1]
                started = time.monotonic()
                status, _ = session.run(cmd)
                # A failure is also logged by the SSH session, with the
                # output: this line gives the nodes and the duration
                logger.log(
                    logging.INFO if status == 0 else logging.ERROR,
                    "%s %s on %s for %d node(s) %s: exit %d in %.1fs",
                    script,
                    dest_dir,
                    self._host_nfs,
                    len(ip_list),
                    ip_list,
                    status,
                    time.monotonic() - started,
                )

    @staticmethod
    def concerns(resources: list[ResourceDriver]) -> bool:
        """True when some of the nodes boot a Linux distribution, the only
        ones the setup and teardown act on."""
        return any(isinstance(r, LinuxNodeDriver) for r in resources)

    def _collect(
        self,
        resources: list[ResourceDriver],
        action: str,
        image_paths: dict[str, str] | None = None,
    ) -> dict[str, list[str]]:
        """Nodes by distribution command; the nodes booting an image of the
        user (image_paths, by network address) get its path instead of their
        distribution path"""
        dist: dict[str, list[str]] = defaultdict(list)
        for r in resources:
            if not isinstance(r, LinuxNodeDriver):
                continue
            script, dist_path, ip = r.get_linux_distribution(action)
            dist_path = (image_paths or {}).get(r.network_address, dist_path)
            key = f"{script} {dist_path}"
            dist[key].append(ip)
        return dist

    def setup(
        self,
        exp_id: int,
        user_login: str,
        resources: list[ResourceDriver],
        image_paths: dict[str, str] | None = None,
    ) -> None:
        dist = self._collect(resources, "start", image_paths)
        self._exec_distributions(exp_id, user_login, dist)

    def teardown(
        self,
        exp_id: int,
        user_login: str,
        resources: list[ResourceDriver],
        image_paths: dict[str, str] | None = None,
    ) -> None:
        dist = self._collect(resources, "stop", image_paths)
        self._exec_distributions(exp_id, user_login, dist)
