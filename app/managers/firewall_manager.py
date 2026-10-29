import logging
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
        """The iptables commands of an experiment, a shell script."""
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
        return "\n".join(lines) + "\n"

    def _apply(
        self,
        exp_id: int,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> None:
        """The rules on the frontend: the script on the standard input of
        sh, over a connection kept open (the callers hold the firewall
        lock): one round trip instead of a connection, an upload, the run
        and a removal for each experiment."""
        script = self._create_iptables_script(
            exp_id, user_login, firewall_ports, append
        )
        rules = sum(len(ports) for ports in firewall_ports)
        started = time.monotonic()
        with self._ssh.kept_session(self._host_ssh) as session:
            status, _ = session.run_script(script)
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
        self._ssh.close()
        try:
            self._ssh.exec_ssh(self._host_ssh, "/etc/init.d/iptables restart")
        except Exception:
            logger.exception("iptables restart error on %s", self._host_ssh)
