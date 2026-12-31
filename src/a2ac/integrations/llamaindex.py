"""Zero-config LlamaIndex tools.

    from a2ac.integrations.llamaindex import get_tools

    agent = FunctionAgent(tools=get_tools(), llm=llm)

Needs ``pip install "a2ac[llamaindex]"``.
"""

from __future__ import annotations

from typing import Any, List, Optional

from ..client import A2acClient
from ._tools import build_tool_functions


def get_tools(client: Optional[A2acClient] = None, *, agent_wallet: Optional[str] = None) -> List[Any]:
    """The A2AC tools as LlamaIndex ``FunctionTool`` objects."""
    try:
        from llama_index.core.tools import FunctionTool
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError('The LlamaIndex integration needs llama-index-core: pip install "a2ac[llamaindex]"') from error

    return [FunctionTool.from_defaults(fn=fn) for fn in build_tool_functions(client, agent_wallet=agent_wallet)]
