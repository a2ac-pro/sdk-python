"""Zero-config LangChain tools.

    from a2ac.integrations.langchain import get_tools

    tools = get_tools()  # reads A2AC_BASE_URL / A2AC_API_KEY / A2AC_AGENT_WALLET
    agent = create_react_agent(llm, tools)

Needs ``pip install "a2ac[langchain]"``.
"""

from __future__ import annotations

from typing import Any, List, Optional

from ..client import A2acClient
from ._tools import build_tool_functions


def get_tools(client: Optional[A2acClient] = None, *, agent_wallet: Optional[str] = None) -> List[Any]:
    """The A2AC tools as LangChain ``StructuredTool`` objects."""
    try:
        from langchain_core.tools import StructuredTool
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError('The LangChain integration needs langchain-core: pip install "a2ac[langchain]"') from error

    return [StructuredTool.from_function(fn) for fn in build_tool_functions(client, agent_wallet=agent_wallet)]
