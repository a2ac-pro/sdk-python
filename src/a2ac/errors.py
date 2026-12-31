"""Exceptions raised by the A2AC SDK."""

from __future__ import annotations

from typing import Any


class A2acApiError(Exception):
    """Raised for any non-2xx response from the A2AC API."""

    def __init__(self, message: str, status: int, body: Any) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class MissingSignerError(Exception):
    """Raised by a method that needs a wallet signature when no signer was configured.

    purchase() always needs one; invoke() needs one when the client has no
    api_key. Signing EIP-712 data needs a private key or a wallet this SDK
    deliberately doesn't bundle. See the README's "Signing" section.
    """

    def __init__(self, method: str) -> None:
        super().__init__(
            f"{method}() requires wallet-signature auth but no `sign_typed_data` was provided to the "
            "A2acClient constructor. Either pass an api_key (for flows that support it) or a "
            "sign_typed_data callback together with a domain."
        )


class InvalidManifestError(ValueError):
    """Raised by validate_manifest() and build_manifest(). The message names the field at fault."""

    def __init__(self, message: str) -> None:
        super().__init__(f"Invalid deliverable manifest: {message}")
