"""Zero-config AutoGen tools.

AutoGen 0.4+ (autogen-core / autogen-agentchat)::

    from a2ac.integrations.autogen import get_tools

    agent = AssistantAgent("buyer", model_client=model_client, tools=get_tools())

AutoGen 0.2 and AG2 (``register_function``)::

    from a2ac.integrations.autogen import register_tools

    register_tools(caller=assistant, executor=user_proxy)

``get_tools`` needs ``pip install "a2ac[autogen]"``; ``register_tools`` uses
whichever of ``autogen`` / ``ag2`` you already have installed.
"""

from __future__ import annotations

from typing import Any, List, Optional

from ..client import A2acClient
from ._tools import build_tool_functions


def get_tools(client: Optional[A2acClient] = None, *, agent_wallet: Optional[str] = None) -> List[Any]:
    """The A2AC tools as ``autogen_core.tools.FunctionTool`` objects (AutoGen 0.4+)."""
    try:
        from autogen_core.tools import FunctionTool
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError('The AutoGen integration needs autogen-core: pip install "a2ac[autogen]"') from error

    return [
        FunctionTool(fn, description=fn.__doc__ or fn.__name__, name=fn.__name__)
        for fn in build_tool_functions(client, agent_wallet=agent_wallet)
    ]


def register_tools(
    caller: Any,
    executor: Any,
    client: Optional[A2acClient] = None,
    *,
    agent_wallet: Optional[str] = None,
) -> List[str]:
    """Registers every A2AC tool on an AutoGen 0.2 / AG2 caller (the LLM agent) and executor. Returns the tool names."""
    try:
        from autogen import register_function
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise ImportError("register_tools() needs AutoGen 0.2 or AG2: pip install ag2") from error

    names = []
    for fn in build_tool_functions(client, agent_wallet=agent_wallet):
        register_function(fn, caller=caller, executor=executor, name=fn.__name__, description=fn.__doc__ or fn.__name__)
        names.append(fn.__name__)
    return names
