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
    """Sync httpx-based REST client for gateway HTTP API calls."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def get(self, path: str) -> dict:
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.get(self._url(path))
            resp.raise_for_status()
            return resp.json()

    def put(self, path: str) -> dict:
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.put(self._url(path))
            resp.raise_for_status()
            return resp.json()

    def post_json(self, path: str, data: str) -> dict:
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.post(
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
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.post(
                self._url(path),
                files=files,
                params=params or {},
            )
            resp.raise_for_status()
            return resp.json()

    def delete(self, path: str) -> dict:
        with httpx.Client(timeout=_TIMEOUT) as client:
            resp = client.delete(self._url(path))
            resp.raise_for_status()
            return resp.json()
