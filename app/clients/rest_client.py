# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import ssl
import time

import httpx

logger = logging.getLogger(__name__)

# Mirrors the Java RestClient timeouts used in M3/A8/CustomDriver
_CONNECT_TIMEOUT = 5.0  # seconds
_READ_TIMEOUT = 90.0  # seconds
_TIMEOUT = httpx.Timeout(
    connect=_CONNECT_TIMEOUT, read=_READ_TIMEOUT, write=30.0, pool=5.0
)
# A gateway answering slower than this is logged: one slow gateway delays a
# whole start or stop (all the nodes are waited for)
_SLOW_CALL = 10.0  # seconds
# One SSL context for all the clients: httpx builds one per client by
# default (the CA bundle loaded each time, about 700 kB), one client per
# node driver. The gateways are plain HTTP: the context is never used.
_SSL_CONTEXT = ssl.create_default_context()


class RestClient:
    """Sync httpx-based REST client for gateway HTTP API calls.

    A single httpx.Client (thread safe) is kept per instance so requests
    to the same gateway reuse the TCP connection.
    """

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=_TIMEOUT, verify=_SSL_CONTEXT)

    def close(self) -> None:
        self._client.close()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def _timed(self, method: str, url: str, call) -> dict:
        """Run the request, log its duration (a warning when slow), raise on
        an HTTP error status, return the JSON answer"""
        started = time.monotonic()
        resp = call()
        elapsed = time.monotonic() - started
        if elapsed > _SLOW_CALL:
            logger.warning(
                "Slow gateway: %s %s answered %d in %.1fs",
                method,
                url,
                resp.status_code,
                elapsed,
            )
        else:
            logger.debug("%s %s: %d in %.2fs", method, url, resp.status_code, elapsed)
        resp.raise_for_status()
        return resp.json()

    def get(self, path: str) -> dict:
        url = self._url(path)
        return self._timed("GET", url, lambda: self._client.get(url))

    def put(self, path: str) -> dict:
        url = self._url(path)
        return self._timed("PUT", url, lambda: self._client.put(url))

    def post_json(self, path: str, data: str) -> dict:
        url = self._url(path)
        return self._timed(
            "POST",
            url,
            lambda: self._client.post(
                url, content=data, headers={"Content-Type": "application/json"}
            ),
        )

    def post_multipart(
        self,
        path: str,
        files: dict[str, tuple[str, bytes]],
        params: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
    ) -> dict:
        """Multipart POST: files, and form fields in data (not logged, unlike
        the query string params)"""
        url = self._url(path)
        return self._timed(
            "POST",
            url,
            lambda: self._client.post(
                url, files=files, params=params or {}, data=data or None
            ),
        )

    def delete(self, path: str) -> dict:
        url = self._url(path)
        return self._timed("DELETE", url, lambda: self._client.delete(url))


def log_gateway_error(
    logger: logging.Logger, what: str, node: str, exc: Exception
) -> None:
    """Log a failed gateway call in one line when the cause is known.

    A gateway that answered (HTTP status: 404 for a command the node does not
    support, 500 with the details in its own log) or that could not be
    reached (connection refused, no route, timeout) is an expected outcome
    reported as a failed node; only unexpected exceptions get a traceback.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        logger.warning(
            "%s for %s: gateway answered %d on %s",
            what,
            node,
            exc.response.status_code,
            exc.request.url,
        )
    elif isinstance(exc, httpx.TransportError):
        logger.warning("%s for %s: %s (%s)", what, node, exc, type(exc).__name__)
    else:
        logger.exception("%s failed for %s", what, node)
