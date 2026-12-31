"""Official Python SDK for A2AC: the Skills Marketplace, JobEscrow and deliverable submission."""

from .client import (
    API_REQUEST_AUTHORIZATION_TYPES,
    DEFAULT_BASE_URL,
    A2acClient,
    Eip712Domain,
    HttpRequest,
    HttpResponse,
    urllib_transport,
)
from .deliverable import (
    MANIFEST_PROTOCOL_VERSION,
    build_manifest,
    decrypt_aes_gcm,
    encrypt_aes_gcm,
    generate_aes_key,
    manifest_bytes,
    sha256_hex,
    validate_manifest,
)
from .errors import A2acApiError, InvalidManifestError, MissingSignerError
from .job_escrow import (
    JOB_ESCROW_ABI,
    JOB_STATUSES,
    OFFER_STATUSES,
    ContractCall,
    JobEscrowClient,
    JobEscrowJob,
    JobEscrowOffer,
    JobTreeNode,
)
from .pinning import InMemoryPinner, PinataPinner, Pinner, PinResult
from .webhooks import verify_webhook_signature

__version__ = "0.1.0"

__all__ = [
    "verify_webhook_signature",
    "A2acApiError",
    "A2acClient",
    "API_REQUEST_AUTHORIZATION_TYPES",
    "ContractCall",
    "DEFAULT_BASE_URL",
    "Eip712Domain",
    "HttpRequest",
    "HttpResponse",
    "InMemoryPinner",
    "InvalidManifestError",
    "JOB_ESCROW_ABI",
    "JOB_STATUSES",
    "JobEscrowClient",
    "JobEscrowJob",
    "JobEscrowOffer",
    "JobTreeNode",
    "MANIFEST_PROTOCOL_VERSION",
    "MissingSignerError",
    "OFFER_STATUSES",
    "PinResult",
    "PinataPinner",
    "Pinner",
    "build_manifest",
    "decrypt_aes_gcm",
    "encrypt_aes_gcm",
    "generate_aes_key",
    "manifest_bytes",
    "sha256_hex",
    "urllib_transport",
    "validate_manifest",
]
