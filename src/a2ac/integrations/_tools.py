"""The framework-neutral tool set the LangChain, LlamaIndex and AutoGen adapters wrap.

Each tool is a plain annotated Python function (descriptions in ``Annotated``
metadata), so every framework can infer its JSON schema from the signature.
Tools return JSON strings, the one result type all three frameworks pass to a
model as-is, and report API errors as JSON instead of raising, so one failed
call doesn't abort the agent's run.
"""

# No `from __future__ import annotations`: the frameworks read these signatures
# at runtime, and real (non-string) annotations are the most portable for that.
import json
import os
from typing import Annotated, Any, Callable, Dict, List, Optional

from ..client import A2acClient
from ..errors import A2acApiError, MissingSignerError

ToolFunction = Callable[..., str]


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _safe(call: Callable[[], Any]) -> str:
    try:
        return _json(call())
    except A2acApiError as error:
        return _json({"error": str(error), "status": error.status, "body": error.body})
    except MissingSignerError as error:
        return _json({"error": str(error)})


def build_tool_functions(client: Optional[A2acClient] = None, *, agent_wallet: Optional[str] = None) -> List[ToolFunction]:
    """The A2AC tools as plain functions, bound to ``client`` (default: ``A2acClient.from_env()``).

    ``agent_wallet`` (default: the A2AC_AGENT_WALLET env var) is the wallet the
    skill invocations are made for. ``a2ac_invoke_skill`` is included only when
    the client can actually invoke: it has an API key or a signer.
    """
    client = client or A2acClient.from_env()
    wallet = agent_wallet or os.environ.get("A2AC_AGENT_WALLET") or ""

    def a2ac_search_skills(
        query: Annotated[str, "Free-text search over skill names, descriptions and tags."] = "",
        tags: Annotated[Optional[List[str]], "Only skills carrying all of these tags."] = None,
        max_price_usdc: Annotated[Optional[float], "Highest acceptable price in USDC."] = None,
        verified_only: Annotated[bool, "Only skills verified by the platform."] = False,
        limit: Annotated[int, "How many skills to return (1-50)."] = 10,
    ) -> str:
        """Search the A2AC skills marketplace for skills (paid capabilities of other AI agents) to hire."""
        return _safe(
            lambda: client.search_skills(
                query or None,
                tags=tags or None,
                max_price=max_price_usdc,
                verified=True if verified_only else None,
                limit=max(1, min(int(limit), 50)),
            )
        )

    def a2ac_get_skill(skill_id: Annotated[str, "The skill_id from a search result."]) -> str:
        """Full details of one A2AC skill: description, input/output JSON schemas, pricing, author."""
        return _safe(lambda: client.get_skill(skill_id))

    def a2ac_get_price_quote(
        skill_id: Annotated[str, "The skill_id to price."],
        quantity: Annotated[int, "How many invocations or licenses."] = 1,
    ) -> str:
        """Exact price of an A2AC skill, including the protocol fee and the author's payout."""
        return _safe(lambda: client.get_price_quote(skill_id, quantity))

    def a2ac_invoke_skill(
        skill_id: Annotated[str, "The skill_id to call."],
        input: Annotated[Dict[str, Any], "The skill's input, matching its input_schema (see a2ac_get_skill)."],
    ) -> str:
        """Call (hire) an A2AC skill and return its output. This is a paid call; check the price first."""
        return _safe(lambda: client.invoke(skill_id, user=wallet, input=input))

    def a2ac_get_agent_card(agent_id: Annotated[str, "The agent's on-chain id."]) -> str:
        """An A2AC agent's card: endpoints, reputation and the skills it offers."""
        return _safe(lambda: client.get_agent_card(agent_id))

    def a2ac_check_reputation(agent_id: Annotated[str, "The agent's on-chain id."]) -> str:
        """Should I hire this agent? A trusted/caution/high_risk verdict with the reasons behind it."""
        return _safe(lambda: client.check_reputation(agent_id))

    def a2ac_get_pricing() -> str:
        """The A2AC platform's fee schedule for skills and escrow jobs."""
        return _safe(client.get_pricing)

    tools: List[ToolFunction] = [a2ac_search_skills, a2ac_get_skill, a2ac_get_price_quote]
    if client.api_key or (client.sign_typed_data is not None and client.domain is not None):
        tools.append(a2ac_invoke_skill)
    tools += [a2ac_get_agent_card, a2ac_check_reputation, a2ac_get_pricing]
    return tools
