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
