import logging

import httpx

logger = logging.getLogger(__name__)

# Mirrors the Java RestClient timeouts used in M3/A8/CustomDriver
_CONNECT_TIMEOUT = 5.0  # seconds
_READ_TIMEOUT = 90.0  # seconds
_TIMEOUT = httpx.Timeout(
    connect=_CONNECT_TIMEOUT, read=_READ_TIMEOUT, write=30.0, pool=5.0
)


class RestClient:
    """Sync httpx-based REST client for gateway HTTP API calls.

    A single httpx.Client (thread safe) is kept per instance so requests
    to the same gateway reuse the TCP connection.
    """

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=_TIMEOUT)

    def close(self) -> None:
        self._client.close()

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def get(self, path: str) -> dict:
        resp = self._client.get(self._url(path))
        resp.raise_for_status()
        return resp.json()

    def put(self, path: str) -> dict:
        resp = self._client.put(self._url(path))
        resp.raise_for_status()
        return resp.json()

    def post_json(self, path: str, data: str) -> dict:
        resp = self._client.post(
            self._url(path),
            content=data,
            headers={"Content-Type": "application/json"},
        )
        resp.raise_for_status()
        return resp.json()

    def post_multipart(
        self,
        path: str,
        files: dict[str, tuple[str, bytes]],
        params: dict[str, str] | None = None,
    ) -> dict:
        resp = self._client.post(
            self._url(path),
            files=files,
            params=params or {},
        )
        resp.raise_for_status()
        return resp.json()

    def delete(self, path: str) -> dict:
        resp = self._client.delete(self._url(path))
        resp.raise_for_status()
        return resp.json()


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
