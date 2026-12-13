"""Thread-safe, lazy Application Default Credentials for Google Cloud REST clients."""

from __future__ import annotations

from threading import Lock
from typing import Any

import google.auth
from google.auth.credentials import Credentials
from google.auth.transport import Response as GoogleAuthResponse
from google.auth.transport.requests import Request as GoogleAuthRequest

_CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


class _BoundedAuthRequest(GoogleAuthRequest):
    def __call__(self, *args: Any, **kwargs: Any) -> GoogleAuthResponse:
        kwargs["timeout"] = 5
        return super().__call__(*args, **kwargs)  # type: ignore[no-untyped-call, no-any-return]


class GoogleAdc:
    """Discover and refresh credentials on a worker thread, without provider payloads."""

    def __init__(self, *, quota_project: str | None = None) -> None:
        self._quota_project = quota_project
        self._credentials: Credentials | None = None
        self._lock = Lock()

    def headers(self, url: str) -> dict[str, str]:
        with self._lock:
            headers: dict[str, str] = {}
            request = _BoundedAuthRequest()
            try:
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=[_CLOUD_SCOPE], request=request, quota_project_id=self._quota_project
                    )
                self._credentials.before_request(  # type: ignore[no-untyped-call]
                    request, "POST", url, headers
                )
            finally:
                request.session.close()
            return headers
