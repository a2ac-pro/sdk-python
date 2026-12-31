import json
from typing import Any, List, Optional

import pytest

from a2ac import A2acClient, HttpRequest, HttpResponse


class FakeTransport:
    """Records every request and answers with a canned JSON response."""

    def __init__(self, payload: Any = None, status: int = 200) -> None:
        self.payload = {"data": {}, "status": True} if payload is None else payload
        self.status = status
        self.requests: List[HttpRequest] = []

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse(self.status, json.dumps(self.payload).encode())

    @property
    def last(self) -> HttpRequest:
        return self.requests[-1]

    def last_json(self) -> Optional[dict]:
        return json.loads(self.last.body) if self.last.body else None


@pytest.fixture
def transport() -> FakeTransport:
    return FakeTransport()


@pytest.fixture
def make_client():
    def make(payload: Any = None, status: int = 200, **options: Any):
        fake = FakeTransport(payload, status)
        return A2acClient("https://api.example/v1/", transport=fake, **options), fake

    return make
