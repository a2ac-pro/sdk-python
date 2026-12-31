"""issue #110: verify an A2AC outgoing webhook.

``A2AC-Signature`` is ``t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>``; a ``t``
further than ``tolerance`` seconds from now is refused (replay). Pass the raw body as received.
"""

import hashlib
import hmac
import time
from typing import Optional, Union


def verify_webhook_signature(
    secret: str,
    header: str,
    raw_body: Union[bytes, str],
    tolerance: int = 300,
    now: Optional[int] = None,
) -> bool:
    timestamp: Optional[int] = None
    signatures = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and value.isdigit():
            timestamp = int(value)
        elif key == "v1":
            signatures.append(value)
    current = int(time.time()) if now is None else now
    if timestamp is None or abs(current - timestamp) > tolerance:
        return False

    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    expected = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, signature) for signature in signatures)
