"""The Gemini chat model keeps thought signatures between turns (no network)."""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from exerciseai.chat_model import KEEP, GeminiChatOpenAI, make_chat_model


def model():
    return GeminiChatOpenAI(model="m", base_url="http://x/v1", api_key="k")


RESPONSE = {
    "id": "r", "object": "chat.completion", "created": 0, "model": "m",
    "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_1", "type": "function", "function": {"name": "search_exercises", "arguments": '{"query": "core"}'},
         "extra_content": {"google": {"thought_signature": "SIG-A"}}},
        {"id": "call_2", "type": "function", "function": {"name": "search_exercises", "arguments": '{"query": "legs"}'}},
    ]}}],
    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
}


def test_signature_is_kept_from_the_response_by_call_id():
    message = model()._create_chat_result(RESPONSE).generations[0].message
    assert [c["id"] for c in message.tool_calls] == ["call_1", "call_2"]
    assert message.additional_kwargs[KEEP] == {"call_1": {"google": {"thought_signature": "SIG-A"}}}


def test_signature_is_sent_back_on_the_matching_tool_call_only():
    reply = model()._create_chat_result(RESPONSE).generations[0].message
    history = [HumanMessage("find exercises"), reply,
               ToolMessage(content="[]", tool_call_id="call_1", name="search_exercises"),
               ToolMessage(content="[]", tool_call_id="call_2", name="search_exercises")]
    payload = model()._get_request_payload(history)
    calls = next(m for m in payload["messages"] if m.get("tool_calls"))["tool_calls"]
    assert calls[0]["extra_content"] == {"google": {"thought_signature": "SIG-A"}}
    assert "extra_content" not in calls[1]


def test_history_without_signatures_is_unchanged():
    history = [HumanMessage("hi"), AIMessage(content="", tool_calls=[{"name": "t", "args": {}, "id": "c1"}]),
               ToolMessage(content="x", tool_call_id="c1", name="t")]
    payload = model()._get_request_payload(history)
    assert all("extra_content" not in c for m in payload["messages"] for c in m.get("tool_calls") or [])


def test_golem_uses_the_plain_client(monkeypatch):
    from exerciseai import chat_model, config

    monkeypatch.setattr(config, "PROVIDER", "golem")
    monkeypatch.setattr(config, "LLM_BASE_URL", "http://x/v1")
    monkeypatch.setattr(config, "LLM_API_KEY", "k")
    assert type(make_chat_model()).__name__ == "ChatOpenAI"
    monkeypatch.setattr(config, "PROVIDER", "gemini")
    assert isinstance(chat_model.make_chat_model(), GeminiChatOpenAI)
    assert chat_model.make_chat_model().max_retries == 3 and make_chat_model.__defaults__ == (3000, 60)
    monkeypatch.setattr(config, "PROVIDER", "golem")
    assert chat_model.make_chat_model().max_retries == 2
