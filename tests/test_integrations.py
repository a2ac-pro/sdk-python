import json
import sys
import types

import pytest

from a2ac import A2acClient, Eip712Domain
from a2ac.integrations import build_tool_functions

from conftest import FakeTransport


def make_client(**options):
    fake = FakeTransport({"data": {"ok": True}, "status": True})
    return A2acClient("https://api.example/v1", transport=fake, **options), fake


def names(tools):
    return [getattr(tool, "name", None) or tool.__name__ for tool in tools]


def test_invoke_tool_is_left_out_without_a_key_or_signer():
    client, _ = make_client()

    assert "a2ac_invoke_skill" not in names(build_tool_functions(client))


def test_invoke_tool_is_offered_with_an_api_key_or_signer():
    with_key, _ = make_client(api_key="sk")
    with_signer, _ = make_client(sign_typed_data=lambda *args: "0x", domain=Eip712Domain("n", "1", 1, "0x"))

    assert "a2ac_invoke_skill" in names(build_tool_functions(with_key))
    assert "a2ac_invoke_skill" in names(build_tool_functions(with_signer))


def test_tools_return_json_and_report_api_errors_instead_of_raising():
    fake = FakeTransport({"message": "Skill not found."}, status=404)
    client = A2acClient("https://api.example/v1", transport=fake)
    get_skill = next(fn for fn in build_tool_functions(client) if fn.__name__ == "a2ac_get_skill")

    result = json.loads(get_skill("missing"))

    assert result["error"] == "Skill not found."
    assert result["status"] == 404


def test_invoke_tool_uses_the_agent_wallet():
    client, fake = make_client(api_key="sk")
    invoke = next(fn for fn in build_tool_functions(client, agent_wallet="0xAgent") if fn.__name__ == "a2ac_invoke_skill")

    invoke("42", {"x": 1})

    assert fake.last_json()["user"] == "0xAgent"
    assert fake.last_json()["input"] == {"x": 1}


def test_langchain_tools():
    pytest.importorskip("langchain_core")
    from a2ac.integrations.langchain import get_tools

    client, fake = make_client(api_key="sk")
    tools = get_tools(client, agent_wallet="0xAgent")

    assert names(tools)[0] == "a2ac_search_skills"
    search = tools[0]
    assert "skills marketplace" in search.description
    assert "query" in search.args
    assert json.loads(search.invoke({"query": "parser", "limit": 3})) == {"skills": {"ok": True}, "next_cursor": None}
    assert "q=parser" in fake.last.url and "limit=3" in fake.last.url

    invoke = next(tool for tool in tools if tool.name == "a2ac_invoke_skill")
    invoke.invoke({"skill_id": "42", "input": {"a": 1}})
    assert fake.last_json()["input"] == {"a": 1}


def test_llamaindex_tools():
    pytest.importorskip("llama_index.core")
    from a2ac.integrations.llamaindex import get_tools

    client, fake = make_client()
    tools = get_tools(client)

    by_name = {tool.metadata.name: tool for tool in tools}
    assert set(by_name) >= {"a2ac_search_skills", "a2ac_get_skill", "a2ac_check_reputation"}
    schema = by_name["a2ac_get_skill"].metadata.get_parameters_dict()
    assert schema["required"] == ["skill_id"]
    by_name["a2ac_check_reputation"].call(agent_id="9")
    assert fake.last.url == "https://api.example/v1/agents/9/reputation-check"


def test_autogen_tools():
    pytest.importorskip("autogen_core")
    import asyncio

    from autogen_core import CancellationToken
    from a2ac.integrations.autogen import get_tools

    client, fake = make_client()
    tools = get_tools(client)

    by_name = {tool.name: tool for tool in tools}
    quote = by_name["a2ac_get_price_quote"]
    assert quote.schema["parameters"]["required"] == ["skill_id"]
    result = asyncio.run(quote.run_json({"skill_id": "42", "quantity": 2}, CancellationToken()))
    assert json.loads(quote.return_value_as_string(result)) == {"ok": True}
    assert fake.last.url == "https://api.example/v1/skills/42/price-quote?quantity=2"


def test_autogen_register_tools_uses_register_function(monkeypatch):
    registered = []
    fake_autogen = types.ModuleType("autogen")
    fake_autogen.register_function = lambda fn, **kwargs: registered.append((fn, kwargs))
    monkeypatch.setitem(sys.modules, "autogen", fake_autogen)
    from a2ac.integrations.autogen import register_tools

    client, _ = make_client()
    names_registered = register_tools("caller", "executor", client)

    assert names_registered[0] == "a2ac_search_skills"
    assert registered[0][1]["caller"] == "caller"
    assert registered[0][1]["executor"] == "executor"
    assert registered[0][1]["description"].startswith("Search the A2AC skills marketplace")
