"""Storage-agnostic pinning. ``deliverableURI`` is an opaque string on-chain, so
the SDK defines the ``Pinner`` protocol every storage backend plugs into and
ships Pinata (IPFS) plus an in-memory pinner for tests. Implement the same
protocol for S3 or Arweave.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Dict, Optional, Protocol

from .client import HttpRequest, Transport, urllib_transport


@dataclass
class PinResult:
    cid: str
    uri: str
    """Ready to pass straight to submit_deliverable()/set_acceptance_criteria() as the on-chain URI."""


class Pinner(Protocol):
    def pin(self, data: bytes, *, filename: Optional[str] = None, mime_type: Optional[str] = None) -> PinResult: ...


class PinataPinner:
    """Pins to IPFS through Pinata's REST API. ``jwt`` is a Pinata API key, never a wallet key."""

    endpoint = "https://api.pinata.cloud/pinning/pinFileToIPFS"

    def __init__(self, jwt: str, *, transport: Optional[Transport] = None) -> None:
        self._jwt = jwt
        self._transport = transport or urllib_transport(timeout=120.0)

    def pin(self, data: bytes, *, filename: Optional[str] = None, mime_type: Optional[str] = None) -> PinResult:
        boundary = "a2ac-" + uuid.uuid4().hex
        safe_name = (filename or "artifact").replace('"', "")
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime_type or 'application/octet-stream'}\r\n\r\n"
        ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")

        response = self._transport(
            HttpRequest(
                "POST",
                self.endpoint,
                {"Authorization": f"Bearer {self._jwt}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
                body,
            )
        )
        try:
            payload = json.loads(response.body.decode("utf-8"))
        except ValueError:
            payload = None
        if not 200 <= response.status < 300:
            raise RuntimeError(f"Pinata pin failed with status {response.status}: {json.dumps(payload)}")

        cid = payload["IpfsHash"]
        return PinResult(cid=cid, uri=f"ipfs://{cid}")


class InMemoryPinner:
    """Keeps pinned bytes in a dict, for tests and local dev. Nothing else can resolve its ``mem://`` URIs."""

    def __init__(self) -> None:
        self.pinned: Dict[str, bytes] = {}

    def pin(self, data: bytes, *, filename: Optional[str] = None, mime_type: Optional[str] = None) -> PinResult:
        cid = f"mem-{len(self.pinned) + 1}"
        self.pinned[cid] = data
        return PinResult(cid=cid, uri=f"mem://{cid}")
