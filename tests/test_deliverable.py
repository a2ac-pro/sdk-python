import base64
import re

import pytest

from a2ac import (
    MANIFEST_PROTOCOL_VERSION,
    InvalidManifestError,
    build_manifest,
    decrypt_aes_gcm,
    encrypt_aes_gcm,
    generate_aes_key,
    manifest_bytes,
    sha256_hex,
    validate_manifest,
)


def test_sha256_hex_matches_a_known_digest():
    assert sha256_hex(b"hello world") == "0xb94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"


def test_aes_gcm_round_trip():
    key = generate_aes_key()
    ciphertext, iv = encrypt_aes_gcm(b"deliverable contents", key)

    assert ciphertext != b"deliverable contents"
    assert len(iv) == 12
    assert decrypt_aes_gcm(ciphertext, iv, key) == b"deliverable contents"


def test_build_manifest_with_a_cid_and_no_encryption():
    data = b"audit report contents"
    manifest = build_manifest(
        job_id=42,
        chain_id=421614,
        task_description_hash="0xdeadbeef",
        artifact_bytes=data,
        mime_type="application/pdf",
        cid="ipfs://QmFakeCid",
        submitted_by="0xProvider",
    )

    assert manifest["protocolVersion"] == MANIFEST_PROTOCOL_VERSION
    assert manifest["jobId"] == "42"
    assert manifest["artifact"]["encoding"] == "none"
    assert manifest["artifact"]["cid"] == "ipfs://QmFakeCid"
    assert "inline" not in manifest["artifact"]
    assert manifest["artifact"]["sizeBytes"] == len(data)
    assert re.match(r"^0x[0-9a-f]{64}$", manifest["artifact"]["sha256"])
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$", manifest["submittedAt"])


def test_build_manifest_inline():
    data = b'{"signal":"buy"}'
    manifest = build_manifest(
        job_id="7", chain_id=1, task_description_hash="0x00", artifact_bytes=data,
        mime_type="application/json", submitted_by="0xProvider", inline=True,
    )

    assert "cid" not in manifest["artifact"]
    assert manifest["artifact"]["inline"] == base64.b64encode(data).decode()


def test_build_manifest_with_encryption_includes_iv_and_key():
    ciphertext, iv = encrypt_aes_gcm(b"secret", generate_aes_key())
    manifest = build_manifest(
        job_id=1, chain_id=1, task_description_hash="0x00", artifact_bytes=ciphertext,
        mime_type="application/octet-stream", cid="ipfs://QmCipher", iv=iv, encrypted=True,
        encrypted_key={"scheme": "ecies-secp256k1", "recipient": "0xClient", "ciphertext": "0xkey"},
        submitted_by="0xProvider",
    )

    assert manifest["artifact"]["encoding"] == "aes-256-gcm"
    assert manifest["artifact"]["iv"] == base64.b64encode(iv).decode()
    assert manifest["encryptedKey"]["scheme"] == "ecies-secp256k1"
    validate_manifest(manifest)


def test_build_manifest_needs_a_cid_or_inline():
    with pytest.raises(InvalidManifestError):
        build_manifest(job_id=1, chain_id=1, task_description_hash="0x00", artifact_bytes=b"x",
                       mime_type="text/plain", submitted_by="0xProvider")


def test_manifest_bytes_are_compact_json_in_field_order():
    manifest = build_manifest(job_id=1, chain_id=1, task_description_hash="0x00", artifact_bytes=b"x",
                              mime_type="text/plain", cid="ipfs://Qm", submitted_by="0xP")

    serialized = manifest_bytes(manifest).decode()

    assert serialized.startswith('{"protocolVersion":"a2ac-deliverable/1","jobId":"1","chainId":1,')
    assert " " not in serialized


@pytest.mark.parametrize(
    "partial",
    [
        {"protocolVersion": "wrong"},
        {"protocolVersion": MANIFEST_PROTOCOL_VERSION},
        {"protocolVersion": MANIFEST_PROTOCOL_VERSION, "jobId": "1"},
        {"protocolVersion": MANIFEST_PROTOCOL_VERSION, "jobId": "1", "chainId": 1},
        {"protocolVersion": MANIFEST_PROTOCOL_VERSION, "jobId": "1", "chainId": 1, "artifact": {"encoding": "none"}},
    ],
)
def test_validate_manifest_rejects_incomplete_manifests(partial):
    with pytest.raises(InvalidManifestError):
        validate_manifest(partial)


def _manifest(**artifact):
    return {
        "protocolVersion": MANIFEST_PROTOCOL_VERSION,
        "jobId": "1",
        "chainId": 1,
        "artifact": {"encoding": "none", "sha256": "0x" + "aa" * 32, **artifact},
        "submittedBy": "0xProvider",
    }


def test_validate_manifest_rejects_a_bad_sha256():
    with pytest.raises(InvalidManifestError, match=r"artifact\.sha256"):
        validate_manifest(_manifest(cid="ipfs://Qm", sha256="0xtoo-short"))


def test_validate_manifest_rejects_cid_and_inline_together():
    with pytest.raises(InvalidManifestError, match="mutually exclusive"):
        validate_manifest(_manifest(cid="ipfs://Qm", inline="aGVsbG8="))


def test_validate_manifest_requires_iv_when_encrypted():
    with pytest.raises(InvalidManifestError, match=r"artifact\.iv"):
        validate_manifest(_manifest(cid="ipfs://Qm", encoding="aes-256-gcm"))
