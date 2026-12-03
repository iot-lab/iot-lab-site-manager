# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import threading
import time
from dataclasses import dataclass, field

from app.clients.ssh_client import SshClient
from app.core.config import Settings
from app.drivers.base import ResourceDriver

logger = logging.getLogger(__name__)


@dataclass
class _Change:
    """The rules of one experiment waiting for a script on the frontend,
    and its outcome once run."""

    lines: list[str]
    done: threading.Event = field(default_factory=threading.Event)
    status: int = -1
    # experiments in the script that applied it
    batch: int = 0
    error: BaseException | None = None


class FirewallManager:
    """Generates and applies iptables rules via SSH (mirrors FirewallManager.java).

    One script runs on the frontend at a time. The experiments that ask
    while one runs wait together and go in the next script: a burst of
    starts or stops costs a few scripts instead of one each (200 starts
    on a site, a script of 0.1 s each: up to 20 s of wait for the last
    one). Each experiment adds or removes one copy of its own rules, so
    their order in a script changes nothing.
    """

    def __init__(self, settings: Settings) -> None:
        self._host_ssh = settings.host_ssh
        self._network_interface = settings.network_interface
        self._ssh = SshClient("root", settings.ssh_private_key_path, settings.ssh_port)
        self._pending: list[_Change] = []
        self._pending_lock = threading.Lock()
        # one script at a time on the frontend
        self._run_lock = threading.Lock()

    def _rule_lines(
        self,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> list[str]:
        action = "-A" if append else "-D"
        lines = []
        for resource_ports in firewall_ports:
            for ip, port in resource_ports:
                rule = f"$IPTABLES {action} OUTPUT -d {ip} -p tcp"
                if port != 0:
                    rule += f" --dport {port}"
                rule += f" -m owner --uid-owner {user_login} -j ACCEPT"
                lines.append(rule)
        return lines

    def _script(self, rule_lines: list[str]) -> str:
        """A shell script of these rules, the REJECT rule moved after them."""
        iface = self._network_interface
        lines = ["#!/bin/sh", "IPTABLES=/sbin/iptables", *rule_lines]
        lines.append(
            f"$IPTABLES -D OUTPUT -o {iface} -j REJECT && "
            f"$IPTABLES -A OUTPUT -o {iface} -j REJECT"
        )
        return "\n".join(lines) + "\n"

    def _create_iptables_script(
        self,
        exp_id: int,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> str:
        """The iptables commands of an experiment, a shell script."""
        return self._script(self._rule_lines(user_login, firewall_ports, append))

    def _run_pending(self) -> None:
        """Run the changes waiting in one script (the caller holds the run
        lock); their outcome set, they are done."""
        with self._pending_lock:
            changes, self._pending = self._pending, []
        script = self._script([line for c in changes for line in c.lines])
        try:
            with self._ssh.kept_session(self._host_ssh) as session:
                status, _ = session.run_script(script)
        except BaseException as exc:
            for change in changes:
                change.error = exc
                change.done.set()
            raise
        for change in changes:
            change.status = status
            change.batch = len(changes)
            change.done.set()

    def _apply(
        self,
        exp_id: int,
        user_login: str,
        firewall_ports: list[list[tuple[str, int]]],
        append: bool,
    ) -> None:
        """The rules on the frontend: the script on the standard input of
        sh, over a connection kept open, with the rules of the experiments
        waiting at the same time."""
        change = _Change(self._rule_lines(user_login, firewall_ports, append))
        started = time.monotonic()
        with self._pending_lock:
            self._pending.append(change)
        with self._run_lock:
            # not run yet by the script of another experiment
            if not change.done.is_set():
                self._run_pending()
        if change.error is not None:
            raise change.error
        logger.log(
            logging.INFO if change.status == 0 else logging.ERROR,
            "Firewall: %s %d rule(s) for %s on %s: exit %d in %.1fs"
            " (script of %d experiment(s))",
            "added" if append else "removed",
            len(change.lines),
            user_login,
            self._host_ssh,
            change.status,
            time.monotonic() - started,
            change.batch,
        )

    @property
    def enabled(self) -> bool:
        """False without frontend (local testbed): no rules to apply"""
        return bool(self._host_ssh)

    def setup(
        self, exp_id: int, user_login: str, resources: list[ResourceDriver]
    ) -> None:
        if not self.enabled:
            return
        ports = [r.get_firewall_ports() for r in resources]
        self._apply(exp_id, user_login, ports, append=True)

    def teardown(
        self, exp_id: int, user_login: str, resources: list[ResourceDriver]
    ) -> None:
        if not self.enabled:
            return
        ports = [r.get_firewall_ports() for r in resources]
        self._apply(exp_id, user_login, ports, append=False)

    def shutdown(self) -> None:
        self._ssh.close()
        if not self.enabled:
            return
        try:
            self._ssh.exec_ssh(self._host_ssh, "/etc/init.d/iptables restart")
        except Exception:
            logger.exception("iptables restart error on %s", self._host_ssh)
