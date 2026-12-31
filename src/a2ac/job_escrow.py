"""Thin JobEscrow.sol wrapper with "bring your own signer": the SDK never holds a
private key or broadcasts anything. JobEscrow has no gasless relayer, so every
write is a real transaction the calling agent signs and pays gas for.

``read_contract`` and ``write_contract`` receive a ContractCall (address, ABI,
function name, args). With web3.py the wiring is a few lines::

    def read(call):
        return w3.eth.contract(address=call.address, abi=call.abi).functions[call.function_name](*call.args).call()

    def write(call):
        fn = w3.eth.contract(address=call.address, abi=call.abi).functions[call.function_name](*call.args)
        tx = fn.build_transaction({"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
        signed = account.sign_transaction(tx)
        return w3.eth.send_raw_transaction(signed.raw_transaction).hex()

    escrow = JobEscrowClient(job_escrow_address="0x...", read_contract=read, write_contract=write)
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .deliverable import build_manifest, encrypt_aes_gcm, generate_aes_key, manifest_bytes, sha256_hex
from .pinning import Pinner


def _load_abi() -> List[Dict[str, Any]]:
    return json.loads(resources.files("a2ac").joinpath("abi/JobEscrow.json").read_text(encoding="utf-8"))


JOB_ESCROW_ABI: List[Dict[str, Any]] = _load_abi()
"""Only the JobEscrow functions this client calls."""

JOB_STATUSES = ["None", "Open", "Funded", "Submitted", "Completed", "Rejected", "Expired", "Disputed"]
OFFER_STATUSES = ["Pending", "Accepted", "Rejected", "Withdrawn"]


@dataclass
class ContractCall:
    address: str
    abi: List[Dict[str, Any]]
    function_name: str
    args: List[Any]


ReadContract = Callable[[ContractCall], Any]
WriteContract = Callable[[ContractCall], str]


@dataclass
class JobEscrowJob:
    client: str
    provider: str
    evaluator: str
    budget: int
    expired_at: int
    created_at: int
    status: int
    """Ordinal into JOB_STATUSES: None=0, Open=1, Funded=2, Submitted=3, Completed=4, Rejected=5, Expired=6, Disputed=7."""
    deliverable_hash: str
    deliverable_uri: str
    description: str


@dataclass
class JobEscrowOffer:
    job_id: int
    provider_agent_id: int
    provider: str
    title: str
    description: str
    proposed_budget: int
    status: int
    """Ordinal into OFFER_STATUSES: Pending=0, Accepted=1, Rejected=2, Withdrawn=3."""
    created_at: int


@dataclass
class JobTreeNode:
    """issue #120: one job of a coordinator's tree, read straight from JobEscrow."""

    job_id: int
    job: JobEscrowJob
    isolated_sub_job_escrow: int
    """Sub-job escrow this job's provider has locked and not used yet."""
    children: List["JobTreeNode"]


ERC20_ABI: List[Dict[str, Any]] = [
    {"type": "function", "name": "allowance", "stateMutability": "view",
     "inputs": [{"name": "owner", "type": "address"}, {"name": "spender", "type": "address"}],
     "outputs": [{"name": "", "type": "uint256"}]},
    {"type": "function", "name": "approve", "stateMutability": "nonpayable",
     "inputs": [{"name": "spender", "type": "address"}, {"name": "amount", "type": "uint256"}],
     "outputs": [{"name": "", "type": "bool"}]},
]
"""issue #120: what a coordinator needs before lockSubJobEscrow pulls its USDC."""


def _uint(value: Any) -> int:
    return int(value, 0) if isinstance(value, str) else int(value)


_JOB_FIELDS = [
    ("client", str), ("provider", str), ("evaluator", str), ("budget", int), ("expiredAt", int),
    ("createdAt", int), ("status", int), ("deliverableHash", "hex"), ("deliverableURI", str), ("description", str),
]
_OFFER_FIELDS = [
    ("jobId", int), ("providerAgentId", int), ("provider", str), ("title", str), ("description", str),
    ("proposedBudget", int), ("status", int), ("createdAt", int),
]


def _is_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _decode_struct(value: Any, fields: Sequence[tuple]) -> List[Any]:
    """Accepts what common libraries return for a tuple: a mapping keyed by field name or a positional sequence."""
    if _is_sequence(value) and len(value) == 1 and (isinstance(value[0], Mapping) or _is_sequence(value[0])):
        value = value[0]  # the single tuple output, wrapped in an outputs list
    if isinstance(value, Mapping):
        raw = [value[name] for name, _ in fields]
    elif _is_sequence(value):
        raw = list(value)
    else:
        raise TypeError(f"Cannot decode a contract struct from {type(value).__name__}")
    if len(raw) != len(fields):
        raise TypeError(f"Expected {len(fields)} struct fields, got {len(raw)}")

    decoded = []
    for item, (_, kind) in zip(raw, fields):
        if kind == "hex":
            decoded.append("0x" + bytes(item).hex() if isinstance(item, (bytes, bytearray)) else str(item))
        elif kind is int:
            decoded.append(int(item, 0) if isinstance(item, str) else int(item))
        else:
            decoded.append(str(item))
    return decoded


class JobEscrowClient:
    def __init__(self, *, job_escrow_address: str, read_contract: ReadContract, write_contract: WriteContract) -> None:
        self.job_escrow_address = job_escrow_address
        self._read_contract = read_contract
        self._write_contract = write_contract

    def get_job(self, job_id: int) -> JobEscrowJob:
        return JobEscrowJob(*_decode_struct(self._read("getJob", [job_id]), _JOB_FIELDS))

    def get_offer(self, offer_id: int) -> JobEscrowOffer:
        return JobEscrowOffer(*_decode_struct(self._read("getOffer", [offer_id]), _OFFER_FIELDS))

    def create_job(self, *, provider: str, evaluator: str, budget: int, expired_at: int, description: str) -> str:
        return self._write("createJob", [provider, evaluator, budget, expired_at, description])

    def create_open_job(
        self,
        *,
        evaluator: str,
        budget: int,
        expired_at: int,
        description: str,
        min_reputation: int = 0,
        max_offers_count: int = 0,
        offers_deadline_at: int = 0,
    ) -> str:
        return self._write(
            "createOpenJob",
            [evaluator, budget, expired_at, description, min_reputation, max_offers_count, offers_deadline_at],
        )

    def submit_offer(
        self, *, job_id: int, title: str, description: str, proposed_budget: int, provider_agent_id: int = 0
    ) -> str:
        return self._write("submitOffer", [job_id, provider_agent_id, title, description, proposed_budget])

    def fund(self, job_id: int) -> str:
        return self._write("fund", [job_id])

    def set_acceptance_criteria(self, job_id: int, uri: str) -> str:
        """Records (or clears, with "") where the job's acceptance criteria live. Client only, while Open."""
        return self._write("setAcceptanceCriteria", [job_id, uri])

    def submit_raw(self, *, job_id: int, deliverable_hash: str, deliverable_uri: str) -> str:
        """Low-level submit(). Most callers want submit_deliverable(), which also builds and pins the manifest."""
        return self._write("submit", [job_id, deliverable_hash, deliverable_uri])

    def submit_deliverable(
        self,
        *,
        job_id: int,
        chain_id: int,
        task_description_hash: str,
        artifact: bytes,
        mime_type: str,
        submitted_by: str,
        pinner: Pinner,
        filename: Optional[str] = None,
        acceptance: Optional[Mapping[str, str]] = None,
        encrypt: bool = False,
        wrap_key: Optional[Callable[[bytes], Mapping[str, str]]] = None,
    ) -> Dict[str, Any]:
        """One call instead of five: optionally encrypt, pin the artifact, build and pin the
        manifest, then submit() with the manifest's URI and sha256.

        ``encrypt=True`` needs ``wrap_key`` (raw AES key -> {"scheme", "recipient", "ciphertext"}).
        Returns ``{"tx_hash", "manifest", "manifest_uri"}``.
        """
        to_pin = artifact
        iv: Optional[bytes] = None
        encrypted_key: Optional[Mapping[str, str]] = None

        if encrypt:
            if wrap_key is None:
                raise ValueError("submit_deliverable(encrypt=True) requires a `wrap_key` callback.")
            key = generate_aes_key()
            to_pin, iv = encrypt_aes_gcm(artifact, key)
            encrypted_key = wrap_key(key)

        artifact_pin = pinner.pin(to_pin, filename=filename, mime_type=mime_type)
        manifest = build_manifest(
            job_id=job_id,
            chain_id=chain_id,
            task_description_hash=task_description_hash,
            artifact_bytes=to_pin,
            mime_type=mime_type,
            cid=artifact_pin.uri,
            iv=iv,
            encrypted=encrypt,
            encrypted_key=encrypted_key,
            acceptance=acceptance,
            submitted_by=submitted_by,
        )

        serialized = manifest_bytes(manifest)
        manifest_pin = pinner.pin(serialized, filename="manifest.json", mime_type="application/json")
        tx_hash = self.submit_raw(job_id=job_id, deliverable_hash=sha256_hex(serialized), deliverable_uri=manifest_pin.uri)

        return {"tx_hash": tx_hash, "manifest": manifest, "manifest_uri": manifest_pin.uri}

    def claim_deliverable(self, job_id: int) -> str:
        """Permissionless once the challenge window since submit() has passed with no dispute."""
        return self._write("claimDeliverable", [job_id])

    def complete(self, job_id: int, reason: str) -> str:
        return self._write("complete", [job_id, reason])

    def reject(self, job_id: int, reason: str) -> str:
        return self._write("reject", [job_id, reason])

    def dispute(self, job_id: int) -> str:
        return self._write("dispute", [job_id])

    # ── issue #120: coordinator agents ──────────────────────────────────────

    def lock_sub_job_escrow(self, parent_id: int, amount: int) -> str:
        """Locks the caller's own USDC (6-decimal units) as escrow for sub-jobs of a job it is the provider of.
        JobEscrow pulls it, so approve first (approve_payment_token)."""
        return self._write("lockSubJobEscrow", [parent_id, amount])

    def unlock_sub_job_escrow(self, parent_id: int, amount: int) -> str:
        """Takes back locked sub-job escrow no sub-job used."""
        return self._write("unlockSubJobEscrow", [parent_id, amount])

    def create_sub_job(self, *, parent_id: int, provider: str, evaluator: str, budget: int, expired_at: int, description: str) -> str:
        """Hires a sub-agent: a job already funded from the parent's locked escrow, with the caller as its client.
        The new id is in the transaction's SubJobEscrowReleased event (or the last of get_sub_jobs once mined)."""
        return self._write("createSubJob", [parent_id, provider, evaluator, budget, expired_at, description])

    def get_sub_jobs(self, parent_id: int) -> List[int]:
        return [_uint(item) for item in self._read("getSubJobs", [parent_id])]

    def get_parent_job_id(self, job_id: int) -> int:
        """0 for a root job."""
        return _uint(self._read("parentJobId", [job_id]))

    def get_isolated_sub_job_escrow(self, parent_id: int) -> int:
        return _uint(self._read("isolatedSubJobEscrow", [parent_id]))

    def get_job_tree(self, root_id: int, max_depth: int = 3) -> JobTreeNode:
        """A job and its sub-jobs, recursively (max_depth levels below root_id), straight from the chain."""
        child_ids = self.get_sub_jobs(root_id) if max_depth > 0 else []
        return JobTreeNode(
            job_id=root_id,
            job=self.get_job(root_id),
            isolated_sub_job_escrow=self.get_isolated_sub_job_escrow(root_id),
            children=[self.get_job_tree(child, max_depth - 1) for child in child_ids],
        )

    def payment_token(self) -> str:
        return str(self._read("paymentToken", []))

    def payment_token_allowance(self, owner: str) -> int:
        return _uint(self._read_contract(ContractCall(self.payment_token(), ERC20_ABI, "allowance", [owner, self.job_escrow_address])))

    def approve_payment_token(self, amount: int) -> str:
        """Lets JobEscrow pull `amount` of the payment token from the caller (before fund or lock_sub_job_escrow)."""
        return self._write_contract(ContractCall(self.payment_token(), ERC20_ABI, "approve", [self.job_escrow_address, amount]))

    def _call(self, function_name: str, args: List[Any]) -> ContractCall:
        return ContractCall(self.job_escrow_address, JOB_ESCROW_ABI, function_name, args)

    def _read(self, function_name: str, args: List[Any]) -> Any:
        return self._read_contract(self._call(function_name, args))

    def _write(self, function_name: str, args: List[Any]) -> str:
        return self._write_contract(self._call(function_name, args))
