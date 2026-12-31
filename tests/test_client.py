import pytest

from a2ac import A2acApiError, A2acClient, Eip712Domain, MissingSignerError


def test_search_skills_builds_the_query_and_returns_the_cursor(make_client):
    client, fake = make_client({"data": [{"skill_id": "1"}], "status": True, "meta": {"next_cursor": "abc"}})

    result = client.search_skills("solana", tags=["json"], limit=5, verified=True, max_price=2)

    assert fake.last.method == "GET"
    assert fake.last.url.startswith("https://api.example/v1/skills?")
    assert "q=solana" in fake.last.url
    assert "tags%5B%5D=json" in fake.last.url
    assert "limit=5" in fake.last.url
    assert "verified=true" in fake.last.url
    assert "maxPrice=2" in fake.last.url
    assert result == {"skills": [{"skill_id": "1"}], "next_cursor": "abc"}


def test_search_skills_defaults_the_cursor_to_none(make_client):
    client, _ = make_client({"data": [], "status": True})

    assert client.search_skills()["next_cursor"] is None


def test_get_skill_and_price_quote_hit_the_right_paths(make_client):
    client, fake = make_client({"data": {"skill_id": "42"}, "status": True})

    assert client.get_skill("42")["skill_id"] == "42"
    assert fake.last.url == "https://api.example/v1/skills/42"

    client.get_price_quote("42", 2)
    assert fake.last.url == "https://api.example/v1/skills/42/price-quote?quantity=2"


def test_invoke_with_an_api_key_never_signs(make_client):
    client, fake = make_client(api_key="sk_test_123")

    client.invoke("42", user="0xabc", input={"x": 1}, idempotency_key="once")

    assert fake.last.url == "https://api.example/v1/skills/42/invoke"
    assert fake.last.headers["Authorization"] == "Bearer sk_test_123"
    assert fake.last.headers["Idempotency-Key"] == "once"
    assert "X-Signature" not in fake.last.headers
    body = fake.last_json()
    assert body["user"] == "0xabc"
    assert body["input"] == {"x": 1}
    assert isinstance(body["nonce"], int)
    assert isinstance(body["deadline"], int)


def test_invoke_without_key_or_signer_raises_before_any_request(make_client):
    client, fake = make_client()

    with pytest.raises(MissingSignerError):
        client.invoke("42", user="0xabc", input={})
    assert fake.requests == []


def test_invoke_signs_the_api_request_authorization_struct(make_client):
    calls = []

    def sign(domain, primary_type, message):
        calls.append((domain, primary_type, message))
        return "0xsignature"

    domain = Eip712Domain("A2AC SkillsRegistry", "1", 42161, "0xRegistry")
    client, fake = make_client(sign_typed_data=sign, domain=domain)

    client.invoke("42", user="0xabc", input={})

    (signed_domain, primary_type, message), = calls
    assert signed_domain == {"name": "A2AC SkillsRegistry", "version": "1", "chainId": 42161, "verifyingContract": "0xRegistry"}
    assert primary_type == "ApiRequestAuthorization"
    assert message["wallet"] == "0xabc"
    assert message["action"] == "invoke"
    assert message["skillId"] == "42"
    assert message["nonce"] == str(fake.last_json()["nonce"])
    assert fake.last.headers["X-Signature"] == "0xsignature"
    assert fake.last.headers["X-Nonce"] == message["nonce"]
    assert fake.last.headers["X-Deadline"] == message["deadline"]


def test_purchase_always_signs(make_client):
    client, _ = make_client(api_key="sk_test_123")

    with pytest.raises(MissingSignerError):
        client.purchase("42", buyer="0xabc", quantity=1)


def test_agent_and_platform_reads(make_client):
    client, fake = make_client({"data": {"recommendation": "trusted"}, "status": True})

    client.get_agent_card("7")
    assert fake.last.url == "https://api.example/v1/agents/7/card"
    assert client.check_reputation("7")["recommendation"] == "trusted"
    assert fake.last.url == "https://api.example/v1/agents/7/reputation-check"

    client.import_agent(chain_id=42161, agent_id=555)
    assert fake.last.url == "https://api.example/v1/agents/import"
    assert fake.last_json() == {"chain_id": 42161, "agent_id": 555}

    client.get_pricing()
    assert fake.last.url == "https://api.example/v1/pricing"


def test_register_returns_the_issued_token(make_client):
    client, fake = make_client({"data": {"email": "ada@example.com"}, "token": "sanctum-token", "status": True})

    result = client.register(name="Ada", email="ada@example.com", password="secret123", password_confirmation="secret123")

    assert result["token"] == "sanctum-token"
    assert result["data"]["email"] == "ada@example.com"
    assert fake.last_json()["password_confirmation"] == "secret123"


def test_bearer_token_is_sent_on_authenticated_calls(make_client):
    client, fake = make_client(bearer_token="sanctum-token")

    client.me()

    assert fake.last.headers["Authorization"] == "Bearer sanctum-token"


def test_non_2xx_raises_api_error_with_status_and_message(make_client):
    client, _ = make_client({"message": "Skill not found."}, status=404)

    with pytest.raises(A2acApiError) as raised:
        client.get_skill("1")

    assert raised.value.status == 404
    assert str(raised.value) == "Skill not found."
    assert raised.value.body == {"message": "Skill not found."}


def test_from_env_reads_base_url_and_api_key(monkeypatch):
    monkeypatch.setenv("A2AC_BASE_URL", "https://staging.example/api/v1/")
    monkeypatch.setenv("A2AC_API_KEY", "sk_env")

    client = A2acClient.from_env()

    assert client.base_url == "https://staging.example/api/v1"
    assert client.api_key == "sk_env"


def test_from_env_defaults_to_the_public_api(monkeypatch):
    monkeypatch.delenv("A2AC_BASE_URL", raising=False)
    monkeypatch.delenv("A2AC_API_KEY", raising=False)

    client = A2acClient.from_env()

    assert client.base_url == "https://api.a2ac.pro/api/v1"
    assert client.api_key is None


def test_delegate_task_sends_the_idempotency_key_and_the_body(make_client):
    client, fake = make_client({"data": {"task_id": "01JTASK", "status": "awaiting_funding"}, "status": True}, api_key="ak_test")

    task = client.delegate_task(
        {
            "mode": "auto",
            "task": {"title": "Translate", "description": "EN to DE", "acceptance_criteria": ["Native quality"]},
            "budget": {"max_amount": "20", "chain": "arbitrum"},
            "deadline": "2026-12-20T12:00:00Z",
            "metadata": {"source": "n8n"},
        },
        idempotency_key="wf-42-run-7",
    )

    assert fake.last.method == "POST"
    assert fake.last.url == "https://api.example/v1/tasks/delegate"
    assert fake.last.headers["Idempotency-Key"] == "wf-42-run-7"
    assert fake.last.headers["Authorization"] == "Bearer ak_test"
    assert fake.last_json()["budget"]["max_amount"] == "20"
    assert task["task_id"] == "01JTASK"


def test_delegate_task_needs_an_idempotency_key(make_client):
    client, _ = make_client()

    with pytest.raises(ValueError):
        client.delegate_task({}, idempotency_key="")


def test_list_get_and_cancel_tasks(make_client):
    client, fake = make_client({"data": [{"task_id": "01JTASK"}], "status": True, "meta": {"current_page": 1}})

    result = client.list_tasks(source="n8n", status=["funded", "submitted"])
    assert "metadata.source=n8n" in fake.last.url
    assert "status=funded%2Csubmitted" in fake.last.url
    assert result["tasks"] == [{"task_id": "01JTASK"}]

    client.get_task("01JTASK")
    assert fake.last.url == "https://api.example/v1/tasks/01JTASK"

    client.cancel_task("01JTASK")
    assert fake.last.method == "POST"
    assert fake.last.url == "https://api.example/v1/tasks/01JTASK/cancel"
