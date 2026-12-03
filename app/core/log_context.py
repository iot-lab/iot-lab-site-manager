# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Context of the log lines: the request, experiment and node they belong to.

Experiments and node commands run concurrently, and each fans out to worker
threads (one per node): without context, their log lines interleave and
can't be told apart. log_context() adds fields (req=, exp=, node=...) for the
code it wraps; ContextFilter writes them in every line, between the logger
name and the message:

    2026-10-19 16:44:56 INFO [app.drivers.m3] [req=4f2a9c1e exp=4242 node=m3-12] ...

Context variables follow the code into the threads of run_in_threadpool (the
FastAPI routes) but not into a ThreadPoolExecutor: submit() copies the
context of the caller into the task.
"""

import contextvars
import logging
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from contextlib import contextmanager
from typing import Any

_fields: contextvars.ContextVar[tuple[tuple[str, str], ...]] = contextvars.ContextVar(
    "log_context", default=()
)


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    """Add fields to the context of the log lines of the wrapped code.
    Empty values (None, "") are left out."""
    added = tuple((k, str(v)) for k, v in fields.items() if v not in (None, ""))
    token = _fields.set(_fields.get() + added)
    try:
        yield
    finally:
        _fields.reset(token)


def current_context() -> str:
    """The fields of the current context, "key=value key=value" """
    return " ".join(f"{k}={v}" for k, v in _fields.get())


def submit(pool: Executor, fn: Callable[..., Any], *args: Any, **fields: Any) -> Future:
    """pool.submit(fn, *args) in a copy of the current log context, with the
    extra fields (e.g. node=...) for this task."""
    ctx = contextvars.copy_context()

    def run() -> Any:
        with log_context(**fields):
            return fn(*args)

    return pool.submit(ctx.run, run)


class ContextFilter(logging.Filter):
    """Sets record.ctx: "[key=value ...] " or "" without context"""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = current_context()
        record.ctx = f"[{ctx}] " if ctx else ""
        return True


def short_name(network_address: str) -> str:
    """m3-12.grenoble.iot-lab.info -> m3-12"""
    return network_address.split(".")[0]
