"""HTTP transport doubles for Gemini client tests."""

import json as json_module
from collections.abc import Callable
from urllib.request import Request as UrlRequest


class Request:
    """Expose the request fields used by tests."""

    def __init__(self, request: UrlRequest):
        """Initialize the test double."""
        self.url = request.full_url
        self._body = request.data or b""

    def read(self) -> bytes:
        """Return the request body."""
        return self._body


class Response:
    """Minimal response double for client transport tests."""

    def __init__(self, status_code: int, json: dict, headers: dict | None = None):
        """Initialize the test double."""
        self.status_code = status_code
        self.headers = headers or {}
        self._body = json_module.dumps(json).encode("utf-8")

    def read(self) -> bytes:
        """Return the serialized response body."""
        return self._body


class MockTransport:
    """Adapt test handlers to the callable transport interface."""

    def __init__(self, handler: Callable[[Request], Response]):
        """Initialize the test double."""
        self.handler = handler

    def __call__(self, request: UrlRequest) -> tuple[int, dict, bytes]:
        """Dispatch the request to the configured test handler."""
        response = self.handler(Request(request))
        return response.status_code, response.headers, response.read()
