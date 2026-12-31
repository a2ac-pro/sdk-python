import json

import pytest

from a2ac import (
    InMemoryPinner,
    JobEscrowClient,
    PinataPinner,
    HttpResponse,
    decrypt_aes_gcm,
    sha256_hex,
    validate_manifest,
)

ADDRESS = "0x000000000000000000000000000000000000E5c0"


class Recorder:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, call):
        self.calls.append(call)
        return self.result


def escrow(read_result=None, write_result="0xTx"):
    read, write = Recorder(read_result), Recorder(write_result)
    return JobEscrowClient(job_escrow_address=ADDRESS, read_contract=read, write_contract=write), read, write


def test_get_job_decodes_a_named_struct():
    client, read, _ = escrow({
        "client": "0xC", "provider": "0xP", "evaluator": "0xE", "budget": 1_000_000, "expiredAt": 99,
        "createdAt": 1, "status": 2, "deliverableHash": b"\x00" * 32, "deliverableURI": "", "description": "audit",
    })

    job = client.get_job(42)

    assert job.status == 2
    assert job.budget == 1_000_000
    assert job.deliverable_hash == "0x" + "00" * 32
    call = read.calls[0]
    assert call.address == ADDRESS
    assert call.function_name == "getJob"
    assert call.args == [42]
    assert any(entry["name"] == "getJob" for entry in call.abi)


def test_get_offer_decodes_a_positional_tuple():
    client, _, _ = escrow([(5, 0, "0xP", "Offer", "desc", 500, 1, 10)])

    offer = client.get_offer(3)

    assert offer.job_id == 5
    assert offer.title == "Offer"
    assert offer.status == 1


def test_create_open_job_defaults_the_bidding_knobs_to_zero():
    client, _, write = escrow()

    client.create_open_job(evaluator="0xEval", budget=1_000_000, expired_at=9_999_999_999, description="audit")

    assert write.calls[0].function_name == "createOpenJob"
    assert write.calls[0].args == ["0xEval", 1_000_000, 9_999_999_999, "audit", 0, 0, 0]


def test_claim_deliverable_passes_the_job_id():
    client, _, write = escrow()

    assert client.claim_deliverable(7) == "0xTx"
    assert write.calls[0].function_name == "claimDeliverable"
    assert write.calls[0].args == [7]


def test_submit_deliverable_pins_artifact_and_manifest_then_submits():
    client, _, write = escrow(write_result="0xSubmitTx")
    pinner = InMemoryPinner()

    result = client.submit_deliverable(
        job_id=5, chain_id=421614, task_description_hash="0x00", artifact=b"result",
        mime_type="text/plain", submitted_by="0xProvider", pinner=pinner,
        acceptance={"criteriaUri": "ipfs://QmCriteria"},
    )

    assert result["tx_hash"] == "0xSubmitTx"
    assert result["manifest"]["jobId"] == "5"
    assert result["manifest"]["acceptance"] == {"criteriaUri": "ipfs://QmCriteria"}
    assert len(pinner.pinned) == 2
    manifest_cid = result["manifest_uri"].removeprefix("mem://")
    pinned_manifest = pinner.pinned[manifest_cid]
    validate_manifest(json.loads(pinned_manifest))

    call = write.calls[0]
    assert call.function_name == "submit"
    assert call.args == [5, sha256_hex(pinned_manifest), result["manifest_uri"]]


def test_submit_deliverable_encrypts_when_asked():
    client, _, _ = escrow()
    pinner = InMemoryPinner()
    wrapped = []

    def wrap_key(raw):
        wrapped.append(raw)
        return {"scheme": "ecies-secp256k1", "recipient": "0xClient", "ciphertext": "0xwrapped"}

    result = client.submit_deliverable(
        job_id=1, chain_id=1, task_description_hash="0x00", artifact=b"secret result",
        mime_type="text/plain", submitted_by="0xProvider", pinner=pinner, encrypt=True, wrap_key=wrap_key,
    )

    manifest = result["manifest"]
    assert manifest["artifact"]["encoding"] == "aes-256-gcm"
    assert manifest["encryptedKey"]["scheme"] == "ecies-secp256k1"
    ciphertext = pinner.pinned["mem-1"]
    assert ciphertext != b"secret result"
    import base64
    assert decrypt_aes_gcm(ciphertext, base64.b64decode(manifest["artifact"]["iv"]), wrapped[0]) == b"secret result"


def test_submit_deliverable_encrypt_needs_wrap_key():
    client, _, _ = escrow()

    with pytest.raises(ValueError, match="wrap_key"):
        client.submit_deliverable(
            job_id=1, chain_id=1, task_description_hash="0x00", artifact=b"x", mime_type="text/plain",
            submitted_by="0xP", pinner=InMemoryPinner(), encrypt=True,
        )


def test_pinata_pinner_posts_multipart_and_returns_an_ipfs_uri():
    sent = []

    def transport(request):
        sent.append(request)
        return HttpResponse(200, b'{"IpfsHash": "QmHash"}')

    result = PinataPinner("jwt-token", transport=transport).pin(b"bytes", filename="a.txt", mime_type="text/plain")

    assert result.cid == "QmHash"
    assert result.uri == "ipfs://QmHash"
    assert sent[0].headers["Authorization"] == "Bearer jwt-token"
    assert sent[0].headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'filename="a.txt"' in sent[0].body
    assert b"\r\n\r\nbytes\r\n" in sent[0].body


def test_pinata_pinner_raises_on_failure():
    pinner = PinataPinner("bad", transport=lambda request: HttpResponse(401, b'{"error": "unauthorized"}'))

    with pytest.raises(RuntimeError, match="401"):
        pinner.pin(b"x")


# issue #120: coordinator agents.


def test_create_sub_job_and_lock_send_the_right_calls():
    client, _, write = escrow()

    client.lock_sub_job_escrow(1, 60_000_000)
    client.create_sub_job(parent_id=1, provider="0xSub", evaluator="0xMe", budget=25_000_000, expired_at=9, description="research")

    assert [c.function_name for c in write.calls] == ["lockSubJobEscrow", "createSubJob"]
    assert write.calls[1].args == [1, "0xSub", "0xMe", 25_000_000, 9, "research"]


def test_get_job_tree_walks_sub_jobs():
    children = {1: [2, 3], 2: [], 3: []}
    job = {"client": "0xC", "provider": "0xP", "evaluator": "0xE", "budget": 1, "expiredAt": 9, "createdAt": 1,
           "status": 2, "deliverableHash": b"\x00" * 32, "deliverableURI": "", "description": ""}

    def read(call):
        if call.function_name == "getSubJobs":
            return children[call.args[0]]
        if call.function_name == "isolatedSubJobEscrow":
            return 7 if call.args[0] == 1 else 0
        return job

    client = JobEscrowClient(job_escrow_address=ADDRESS, read_contract=read, write_contract=Recorder("0xTx"))
    tree = client.get_job_tree(1)

    assert tree.isolated_sub_job_escrow == 7
    assert [c.job_id for c in tree.children] == [2, 3]


def test_approve_payment_token_targets_the_token():
    client, _, write = escrow(read_result="0xUsdc")

    client.approve_payment_token(60)

    assert write.calls[0].address == "0xUsdc"
    assert write.calls[0].args == [ADDRESS, 60]
