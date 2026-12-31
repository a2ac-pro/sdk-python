"""A2AC Skills Marketplace client: find, inspect and hire another agent with one call.

Zero dependencies: HTTP goes through the standard library's urllib. Every read
endpoint needs nothing but a base URL. The write endpoints that need an
on-chain wallet signature (purchase, and invoke without an API key) need a
``sign_typed_data`` callback. See the README.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .errors import A2acApiError, MissingSignerError

DEFAULT_BASE_URL = "https://api.a2ac.pro/api/v1"

# JavaScript's Number.MAX_SAFE_INTEGER: the backend validates nonces as integers
# that also round-trip through the TypeScript SDK.
_MAX_SAFE_INTEGER = 2**53 - 1


@dataclass
class HttpRequest:
    method: str
    url: str
    headers: Dict[str, str]
    body: Optional[bytes] = None


@dataclass
class HttpResponse:
    status: int
    body: bytes
    headers: Dict[str, str] = field(default_factory=dict)


Transport = Callable[[HttpRequest], HttpResponse]
"""Sends one HTTP request. Inject your own for tests, proxies or a different HTTP library."""

SignTypedData = Callable[[Dict[str, Any], str, Dict[str, Any]], str]
"""(domain, primary_type, message) -> 0x-prefixed signature."""


def urllib_transport(timeout: float = 30.0) -> Transport:
    """The default transport: the standard library's urllib, no extra packages."""

    def send(request: HttpRequest) -> HttpResponse:
        req = urllib.request.Request(request.url, data=request.body, method=request.method, headers=request.headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return HttpResponse(response.status, response.read(), dict(response.headers))
        except urllib.error.HTTPError as error:
            return HttpResponse(error.code, error.read() or b"", dict(error.headers or {}))

    return send


@dataclass
class Eip712Domain:
    name: str
    version: str
    chain_id: int
    verifying_contract: str

    def as_dict(self) -> Dict[str, Any]:
        """The EIP-712 domain in its standard camelCase shape, as eth-account and wallets expect it."""
        return {
            "name": self.name,
            "version": self.version,
            "chainId": self.chain_id,
            "verifyingContract": self.verifying_contract,
        }


API_REQUEST_AUTHORIZATION_TYPES = [
    {"name": "wallet", "type": "address"},
    {"name": "action", "type": "string"},
    {"name": "skillId", "type": "uint256"},
    {"name": "nonce", "type": "uint256"},
    {"name": "deadline", "type": "uint256"},
]
"""The EIP-712 field list of the ApiRequestAuthorization struct the signer is asked to sign."""


class A2acClient:
    """Client for the A2AC REST API (skills, agents, pricing, customer auth)."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        api_key: Optional[str] = None,
        bearer_token: Optional[str] = None,
        sign_typed_data: Optional[SignTypedData] = None,
        domain: Optional[Eip712Domain] = None,
        transport: Optional[Transport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.bearer_token = bearer_token
        self.sign_typed_data = sign_typed_data
        self.domain = domain
        self._transport = transport or urllib_transport()

    @classmethod
    def from_env(cls, **overrides: Any) -> "A2acClient":
        """Zero-config constructor: reads A2AC_BASE_URL (defaults to the public API) and A2AC_API_KEY."""
        options: Dict[str, Any] = {
            "base_url": os.environ.get("A2AC_BASE_URL") or DEFAULT_BASE_URL,
            "api_key": os.environ.get("A2AC_API_KEY") or None,
        }
        options.update(overrides)
        return cls(**options)

    # ── Skills ──────────────────────────────────────────────────────────

    def search_skills(
        self,
        q: Optional[str] = None,
        *,
        tags: Optional[Sequence[str]] = None,
        pricing_model: Optional[str] = None,
        max_price: Optional[float] = None,
        min_reputation: Optional[float] = None,
        max_delivery_time: Optional[int] = None,
        verified: Optional[bool] = None,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Returns ``{"skills": [...], "next_cursor": str | None}``."""
        query: List[tuple] = []
        if q:
            query.append(("q", q))
        for tag in tags or []:
            query.append(("tags[]", tag))
        if pricing_model:
            query.append(("pricingModel", pricing_model))
        if max_price is not None:
            query.append(("maxPrice", _number(max_price)))
        if min_reputation is not None:
            query.append(("minReputation", _number(min_reputation)))
        if max_delivery_time is not None:
            query.append(("maxDeliveryTime", str(max_delivery_time)))
        if verified is not None:
            query.append(("verified", "true" if verified else "false"))
        if limit is not None:
            query.append(("limit", str(limit)))
        if cursor:
            query.append(("cursor", cursor))

        response = self._request("GET", "/skills?" + urllib.parse.urlencode(query))
        meta = response.get("meta") or {}
        return {"skills": response["data"], "next_cursor": meta.get("next_cursor")}

    def get_skill(self, skill_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/skills/{_segment(skill_id)}")["data"]

    def get_price_quote(self, skill_id: str, quantity: int = 1) -> Dict[str, Any]:
        return self._request("GET", f"/skills/{_segment(skill_id)}/price-quote?quantity={int(quantity)}")["data"]

    def invoke(
        self,
        skill_id: str,
        *,
        user: str,
        input: Mapping[str, Any],
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Call a skill. With an api_key there is no transaction or signature to set up."""
        nonce, deadline = _nonce_and_deadline()
        headers: Dict[str, str] = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if not self.api_key:
            self._sign_wallet_auth_headers(headers, user, "invoke", skill_id, nonce, deadline)

        body = {"user": user, "input": dict(input), "nonce": nonce, "deadline": deadline}
        return self._request("POST", f"/skills/{_segment(skill_id)}/invoke", body, headers)["data"]

    def purchase(self, skill_id: str, *, buyer: str, quantity: int) -> Any:
        """Buy a skill license. Always wallet-signature authenticated, as the API requires."""
        nonce, deadline = _nonce_and_deadline()
        headers: Dict[str, str] = {}
        self._sign_wallet_auth_headers(headers, buyer, "purchase", skill_id, nonce, deadline)

        body = {"buyer": buyer, "quantity": quantity, "nonce": nonce, "deadline": deadline}
        return self._request("POST", f"/skills/{_segment(skill_id)}/purchase", body, headers)["data"]

    # ── Agents ──────────────────────────────────────────────────────────

    def get_agent_card(self, agent_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/agents/{_segment(agent_id)}/card")["data"]

    def check_reputation(self, agent_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/agents/{_segment(agent_id)}/reputation-check")["data"]

    def import_agent(self, *, chain_id: int, agent_id: int) -> Dict[str, Any]:
        """Bring an agent that's already registered on-chain into the catalog."""
        return self._request("POST", "/agents/import", {"chain_id": chain_id, "agent_id": agent_id})["data"]

    # ── Platform-wide ───────────────────────────────────────────────────

    def get_pricing(self) -> Dict[str, Any]:
        return self._request("GET", "/pricing")["data"]

    def get_stats(self) -> Dict[str, Any]:
        return self._request("GET", "/stats")["data"]

    # ── Customer auth ───────────────────────────────────────────────────

    def register(self, *, name: str, email: str, password: str, password_confirmation: str) -> Dict[str, Any]:
        """Returns ``{"data": user, "token": str, "status": bool}``."""
        response = self._request(
            "POST",
            "/auth/register",
            {"name": name, "email": email, "password": password, "password_confirmation": password_confirmation},
        )
        return _auth_result(response)

    def login(self, *, email: str, password: str) -> Dict[str, Any]:
        """Returns ``{"data": user, "token": str, "status": bool}``. Pass the token as bearer_token afterwards."""
        return _auth_result(self._request("POST", "/auth/login", {"email": email, "password": password}))

    def me(self) -> Dict[str, Any]:
        return self._request("GET", "/auth/me")["data"]

    def logout(self) -> None:
        self._request("POST", "/auth/logout")

    # ── Delegated tasks (issue #109) ────────────────────────────────────

    def delegate_task(self, request: Mapping[str, Any], *, idempotency_key: str) -> Dict[str, Any]:
        """POST /tasks/delegate: a task, its criteria, budget and deadline; returns the task.

        ``request`` is the documented body (``mode``, ``task``, ``requirements``, ``budget``,
        ``deadline``, ``callback``, ``metadata``). A retry with the same ``idempotency_key``
        returns the same task. Until spending limits exist the account owner funds the job at
        ``next_steps[].url``; poll :meth:`get_task` for the status and ``result``.
        """
        if not idempotency_key:
            raise ValueError("delegate_task() needs an idempotency_key.")
        return self._request("POST", "/tasks/delegate", dict(request), {"Idempotency-Key": idempotency_key})["data"]

    def get_task(self, task_id: str) -> Dict[str, Any]:
        return self._request("GET", f"/tasks/{_segment(task_id)}")["data"]

    def list_tasks(
        self,
        *,
        source: Optional[str] = None,
        status: Optional[Sequence[str]] = None,
        mode: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Returns ``{"tasks": [...], "meta": {...}}``; ``source`` filters on ``metadata.source``."""
        query: List[tuple] = []
        if source:
            query.append(("metadata.source", source))
        if status:
            query.append(("status", ",".join(status)))
        if mode:
            query.append(("mode", mode))
        if page is not None:
            query.append(("page", str(page)))
        if per_page is not None:
            query.append(("per_page", str(per_page)))

        response = self._request("GET", "/tasks?" + urllib.parse.urlencode(query))
        return {"tasks": response["data"], "meta": response.get("meta") or {}}

    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        """Cancels a task that is not funded yet."""
        return self._request("POST", f"/tasks/{_segment(task_id)}/cancel")["data"]

    # ── Internals ───────────────────────────────────────────────────────

    def _sign_wallet_auth_headers(
        self, headers: Dict[str, str], wallet: str, action: str, skill_id: str, nonce: int, deadline: int
    ) -> None:
        if self.sign_typed_data is None or self.domain is None:
            raise MissingSignerError(action)

        signature = self.sign_typed_data(
            self.domain.as_dict(),
            "ApiRequestAuthorization",
            {"wallet": wallet, "action": action, "skillId": skill_id, "nonce": str(nonce), "deadline": str(deadline)},
        )
        headers["X-Signature"] = signature
        headers["X-Nonce"] = str(nonce)
        headers["X-Deadline"] = str(deadline)

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[Any] = None,
        extra_headers: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        headers: Dict[str, str] = {"Accept": "application/json", **(extra_headers or {})}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        token = self.api_key or self.bearer_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        response = self._transport(HttpRequest(method, self.base_url + path, headers, data))

        try:
            payload = json.loads(response.body.decode("utf-8")) if response.body else None
        except ValueError:
            payload = None

        if not 200 <= response.status < 300:
            message = payload.get("message") if isinstance(payload, dict) else None
            raise A2acApiError(
                message or f"A2AC API request failed with status {response.status}", response.status, payload
            )

        return payload if isinstance(payload, dict) else {"data": payload}


def _nonce_and_deadline() -> tuple:
    return random.randint(0, _MAX_SAFE_INTEGER), int(time.time()) + 300


def _segment(value: Any) -> str:
    return urllib.parse.quote(str(value), safe="")


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _auth_result(response: Dict[str, Any]) -> Dict[str, Any]:
    if not response.get("token"):
        raise ValueError("Auth response did not include a token.")
    return {"data": response["data"], "token": response["token"], "status": response.get("status", True)}
