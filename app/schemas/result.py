# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from dataclasses import dataclass, field


@dataclass
class CommandResult:
    network_address: str
    ret: int
    output: str = ""


@dataclass
class CommandsResult:
    results: list[CommandResult] = field(default_factory=list)

    def to_dict(self) -> dict[int, dict[str, str]]:
        out: dict[int, dict[str, str]] = {}
        for r in self.results:
            bucket = out.setdefault(r.ret, {})
            bucket[r.network_address] = r.output
        return out

    def failed_nodes(self) -> list[str]:
        return sorted(r.network_address for r in self.results if r.ret != 0)

    def summary(self, limit: int = 20) -> str:
        """One line for the logs: "12 ok, 2 failed: m3-1, m3-7", the failed
        nodes by their short name, at most limit of them"""
        failed = [n.split(".")[0] for n in self.failed_nodes()]
        line = f"{len(self.results) - len(failed)} ok, {len(failed)} failed"
        if failed:
            line += ": " + ", ".join(failed[:limit])
            if len(failed) > limit:
                line += f" (+{len(failed) - limit} more)"
        return line

    @staticmethod
    def failed(nodes: set[str]) -> "CommandsResult":
        return CommandsResult([CommandResult(n, 1) for n in nodes])

    @staticmethod
    def merge(
        completed: list["CommandResult"], all_nodes: set[str]
    ) -> "CommandsResult":
        seen = {r.network_address for r in completed}
        missing = [CommandResult(n, 1) for n in all_nodes if n not in seen]
        return CommandsResult(completed + missing)
