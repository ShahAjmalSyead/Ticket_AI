"""Calls the FastAPI application as a signed-in support agent. Every rule the app enforces still applies."""

from typing import Any

import httpx


class BackendError(Exception):
    """The application refused the request, or returned an error."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"The support system returned {status_code}: {detail}")


class BackendClient:
    def __init__(self, base_url: str, email: str, password: str, timeout_seconds: float, transport=None):
        self.base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._timeout = timeout_seconds
        self._transport = transport  # set by tests
        self._token: str | None = None

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=self._timeout, transport=self._transport)

    def _sign_in(self) -> None:
        if not self._email or not self._password:
            raise BackendError(401, "The MCP server has no service account. Set MCP_SERVICE_EMAIL and MCP_SERVICE_PASSWORD.")
        response = self._exchange("POST", "/api/auth/login", json={"email": self._email, "password": self._password})
        if response.status_code != 200:
            raise BackendError(response.status_code, "The service account could not sign in")
        self._token = response.json()["access_token"]

    def request(self, method: str, path: str, json: Any = None, params: dict | None = None) -> Any:
        if self._token is None:
            self._sign_in()
        response = self._send(method, path, json, params)
        if response.status_code == 401:  # the token expired: sign in again once
            self._sign_in()
            response = self._send(method, path, json, params)
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", "")
            except ValueError:
                detail = ""
            raise BackendError(response.status_code, str(detail))
        return response.json() if response.content else None

    def _send(self, method: str, path: str, json: Any, params: dict | None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"}
        return self._exchange(method, path, json=json, params=params, headers=headers)

    def _exchange(self, method: str, path: str, **options) -> httpx.Response:
        try:
            with self._client() as client:
                return client.request(method, path, **options)
        except httpx.TimeoutException:
            raise BackendError(504, "The support system did not answer in time")
        except httpx.TransportError:
            raise BackendError(503, "The support system could not be reached")
