"""Deliverable manifest helpers: the off-chain manifest.json a JobEscrow job's
``deliverableURI`` / ``acceptanceCriteriaURI`` points at, plus the sha256 and
AES-256-GCM primitives the scheme needs.

sha256 comes from the standard library. AES-256-GCM needs the optional
``cryptography`` package (``pip install "a2ac[crypto]"``); it is imported only
when you actually encrypt or decrypt.

Not bundled: ECIES (secp256k1) wrapping of the AES key for the job's client.
``wrap_key`` is a callback instead; plug in ``eciespy``, your wallet's own
decrypt, or whatever your stack already uses.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Tuple, Union

from .errors import InvalidManifestError

MANIFEST_PROTOCOL_VERSION = "a2ac-deliverable/1"

_SHA256_PATTERN = re.compile(r"^0x[0-9a-f]{64}$")


def sha256_hex(data: bytes) -> str:
    """sha256 of ``data`` as a 0x-prefixed hex string: what JobEscrow's ``deliverableHash`` (bytes32) expects."""
    return "0x" + hashlib.sha256(data).hexdigest()


def generate_aes_key() -> bytes:
    """A fresh random 256-bit AES key."""
    return os.urandom(32)


def _aesgcm(key: bytes) -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError(
            'AES-256-GCM needs the "cryptography" package: pip install "a2ac[crypto]"'
        ) from error
    return AESGCM(key)


def encrypt_aes_gcm(data: bytes, key: bytes) -> Tuple[bytes, bytes]:
    """Encrypts with a fresh random 96-bit IV. Returns ``(ciphertext, iv)``; the IV isn't secret."""
    iv = os.urandom(12)
    return _aesgcm(key).encrypt(iv, data, None), iv


def decrypt_aes_gcm(ciphertext: bytes, iv: bytes, key: bytes) -> bytes:
    return _aesgcm(key).decrypt(iv, ciphertext, None)


def _iso_now() -> str:
    # Same shape as JavaScript's Date.toISOString(): millisecond precision, "Z".
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def build_manifest(
    *,
    job_id: Union[int, str],
    chain_id: int,
    task_description_hash: str,
    artifact_bytes: bytes,
    mime_type: str,
    submitted_by: str,
    encrypted: bool = False,
    cid: Optional[str] = None,
    iv: Optional[bytes] = None,
    inline: bool = False,
    encrypted_key: Optional[Mapping[str, str]] = None,
    acceptance: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Builds a manifest dict ready to serialize, pin and submit.

    Pass ``cid`` when the (encrypted) bytes are already pinned elsewhere, or
    ``inline=True`` to embed small results as base64 instead. Doesn't pin
    anything itself; see JobEscrowClient.submit_deliverable() for the fully
    orchestrated path.
    """
    if not cid and not inline:
        raise InvalidManifestError("either artifact.cid or inline must be set")

    artifact: Dict[str, Any] = {"encoding": "aes-256-gcm" if encrypted else "none"}
    if cid:
        artifact["cid"] = cid
    else:
        artifact["inline"] = base64.b64encode(artifact_bytes).decode("ascii")
    artifact["sha256"] = sha256_hex(artifact_bytes)
    artifact["mimeType"] = mime_type
    artifact["sizeBytes"] = len(artifact_bytes)
    if iv is not None:
        artifact["iv"] = base64.b64encode(iv).decode("ascii")

    manifest: Dict[str, Any] = {
        "protocolVersion": MANIFEST_PROTOCOL_VERSION,
        "jobId": str(job_id),
        "chainId": chain_id,
        "taskDescriptionHash": task_description_hash,
        "artifact": artifact,
    }
    if encrypted_key is not None:
        manifest["encryptedKey"] = dict(encrypted_key)
    if acceptance is not None:
        manifest["acceptance"] = dict(acceptance)
    manifest["submittedBy"] = submitted_by
    manifest["submittedAt"] = _iso_now()
    return manifest


def manifest_bytes(manifest: Mapping[str, Any]) -> bytes:
    """Compact JSON, byte-for-byte what the TypeScript SDK's JSON.stringify() produces for the same manifest."""
    return json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def validate_manifest(manifest: Any) -> Dict[str, Any]:
    """Structural validation only: would an evaluator have enough to go on?"""
    if not isinstance(manifest, Mapping):
        raise InvalidManifestError("must be an object")
    if manifest.get("protocolVersion") != MANIFEST_PROTOCOL_VERSION:
        raise InvalidManifestError(f'protocolVersion must be "{MANIFEST_PROTOCOL_VERSION}"')
    if not isinstance(manifest.get("jobId"), str) or manifest["jobId"] == "":
        raise InvalidManifestError("jobId is required")
    chain_id = manifest.get("chainId")
    if not isinstance(chain_id, int) or isinstance(chain_id, bool):
        raise InvalidManifestError("chainId is required")
    artifact = manifest.get("artifact")
    if not isinstance(artifact, Mapping):
        raise InvalidManifestError("artifact is required")
    if artifact.get("encoding") not in ("aes-256-gcm", "none"):
        raise InvalidManifestError('artifact.encoding must be "aes-256-gcm" or "none"')
    if not artifact.get("cid") and not artifact.get("inline"):
        raise InvalidManifestError("artifact.cid or artifact.inline is required")
    if artifact.get("cid") and artifact.get("inline"):
        raise InvalidManifestError("artifact.cid and artifact.inline are mutually exclusive — set exactly one")
    sha256 = artifact.get("sha256")
    if not isinstance(sha256, str) or sha256 == "":
        raise InvalidManifestError("artifact.sha256 is required")
    if not _SHA256_PATTERN.match(sha256):
        raise InvalidManifestError("artifact.sha256 must be a 0x-prefixed 32-byte hex string")
    if artifact["encoding"] == "aes-256-gcm" and (not isinstance(artifact.get("iv"), str) or artifact["iv"] == ""):
        raise InvalidManifestError('artifact.iv is required when artifact.encoding is "aes-256-gcm"')
    if not isinstance(manifest.get("submittedBy"), str) or manifest["submittedBy"] == "":
        raise InvalidManifestError("submittedBy is required")
    return dict(manifest)
