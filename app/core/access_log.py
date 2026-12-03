# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Access log with the request duration and the authenticated login.

Uvicorn's access log has neither: a slow OAR or site manager call and who
sent a request can only be told from the application. This middleware
replaces it with one line per HTTP request:

    <client> "<METHOD> <path>?<query>" <status> <duration>ms <login>

The login is the one claimed in the Basic authorization header; whether it
authenticated shows in the status (401 when it did not).

Each request gets an id, in the context of all the log lines it produces
(req=..., app.core.log_context) and in the X-Request-ID response header: the
one of the client (testbed manager) when it sends a valid one, a new one
otherwise.
"""

import base64
import binascii
import logging
import re
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.log_context import log_context

logger = logging.getLogger("app.access")

_REQUEST_ID_HEADER = b"x-request-id"
_REQUEST_ID_RE = re.compile(rb"^[A-Za-z0-9._-]{1,64}$")


def _request_id(scope: Scope) -> str:
    """The id sent by the client if it is a valid one, a new one otherwise"""
    for name, value in scope.get("headers", []):
        if name == _REQUEST_ID_HEADER and _REQUEST_ID_RE.match(value):
            return value.decode()
    return uuid.uuid4().hex[:8]


def _basic_login(scope: Scope) -> str:
    for name, value in scope.get("headers", []):
        if name != b"authorization":
            continue
        scheme, _, credentials = value.partition(b" ")
        if scheme.lower() != b"basic":
            return "-"
        try:
            decoded = base64.b64decode(credentials, validate=True).decode()
        except (binascii.Error, UnicodeDecodeError):
            return "-"
        return decoded.partition(":")[0] or "-"
    return "-"


def _client(scope: Scope) -> str:
    client = scope.get("client")
    return f"{client[0]}:{client[1]}" if client else "-"


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status_code = 500
        request_id = _request_id(scope)

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                message["headers"] = list(message.get("headers", [])) + [
                    (_REQUEST_ID_HEADER, request_id.encode())
                ]
            await send(message)

        with log_context(req=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                path = scope.get("path", "")
                query = scope.get("query_string", b"").decode("latin-1")
                target = f"{path}?{query}" if query else path
                logger.info(
                    '%s "%s %s" %d %.0fms %s',
                    _client(scope),
                    scope.get("method", ""),
                    target,
                    status_code,
                    (time.monotonic() - started) * 1000,
                    _basic_login(scope),
                )
