"""Zero-config tool adapters for agent frameworks.

Import the adapter for your framework; each one imports its framework lazily:

- ``a2ac.integrations.langchain.get_tools()``
- ``a2ac.integrations.llamaindex.get_tools()``
- ``a2ac.integrations.autogen.get_tools()`` / ``register_tools()``
"""

from ._tools import build_tool_functions

__all__ = ["build_tool_functions"]
