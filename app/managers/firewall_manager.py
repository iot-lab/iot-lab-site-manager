import logging
import os
import tempfile
import time

from app.clients.ssh_client import SshClient
from app.core.config import Settings
from app.drivers.base import ResourceDriver

logger = logging.getLogger(__name__)


class FirewallManager:
    """Generates and applies iptables rules via SSH (mirrors FirewallManager.java)."""

    def __init__(self, settings: Settings) -> None:
        self._host_ssh = settings.host_ssh
        self._network_interface = settings.network_interface
        self._ssh = SshClient("root", settings.ssh_private_key_path, settings.ssh_port)

    def _create_iptables_script(
        self,
        exp_id: int,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> str:
        action = "-A" if append else "-D"
        lines = ["#!/bin/sh", "IPTABLES=/sbin/iptables"]
        for resource_ports in firewall_ports:
            for ip, port in resource_ports:
                rule = f"$IPTABLES {action} OUTPUT -d {ip} -p tcp"
                if port != 0:
                    rule += f" --dport {port}"
                rule += f" -m owner --uid-owner {user_login} -j ACCEPT"
                lines.append(rule)
        iface = self._network_interface
        lines.append(
            f"$IPTABLES -D OUTPUT -o {iface} -j REJECT && "
            f"$IPTABLES -A OUTPUT -o {iface} -j REJECT"
        )
        script = "\n".join(lines) + "\n"
        fd, path = tempfile.mkstemp(suffix=f"_{exp_id}_iptables")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(script)
        except Exception:
            os.close(fd)
            raise
        return path

    def _apply(
        self,
        exp_id: int,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> None:
        script_path = self._create_iptables_script(
            exp_id, user_login, firewall_ports, append
        )
        remote_name = str(exp_id)
        rules = sum(len(ports) for ports in firewall_ports)
        started = time.monotonic()
        try:
            with self._ssh.session(self._host_ssh) as session:
                session.sftp("/tmp", script_path, remote_name, 0o755)
                status, _ = session.run(f"/tmp/{exp_id}")
                session.exec(f"/bin/rm /tmp/{exp_id}")
        finally:
            os.unlink(script_path)
        logger.log(
            logging.INFO if status == 0 else logging.ERROR,
            "Firewall: %s %d rule(s) for %s on %s: exit %d in %.1fs",
            "added" if append else "removed",
            rules,
            user_login,
            self._host_ssh,
            status,
            time.monotonic() - started,
        )

    def setup(
        self, exp_id: int, user_login: str, resources: list[ResourceDriver]
    ) -> None:
        ports = [r.get_firewall_ports() for r in resources]
        self._apply(exp_id, user_login, ports, append=True)

    def teardown(
        self, exp_id: int, user_login: str, resources: list[ResourceDriver]
    ) -> None:
        ports = [r.get_firewall_ports() for r in resources]
        self._apply(exp_id, user_login, ports, append=False)

    def shutdown(self) -> None:
        try:
            self._ssh.exec_ssh(self._host_ssh, "/etc/init.d/iptables restart")
        except Exception:
            logger.exception("iptables restart error on %s", self._host_ssh)
