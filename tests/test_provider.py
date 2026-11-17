"""Provider switch and the chat retry (no network)."""

import importlib
import io
import json
from urllib.error import HTTPError

import pytest

from exerciseai import config, llm


@pytest.fixture
def reload_config(monkeypatch):
    def reload(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(config)

    yield reload
    monkeypatch.undo()
    importlib.reload(config)  # leave the module as the real environment defines it


ENV = {"LLM_BASE_URL": "http://golem/v1/", "LLM_MODEL": "gemma", "LLM_API_KEY": "golem-key",
       "GEMINI_LLM_BASE_URL": "http://gemini/v1/", "GEMINI_LLM_MODEL": "flash", "GEMINI_LLM_API_KEY": "gem-key"}


def test_golem_is_the_default_provider(reload_config, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    c = reload_config(**ENV)
    assert (c.PROVIDER, c.LLM_BASE_URL, c.LLM_MODEL, c.LLM_API_KEY) == ("golem", "http://golem/v1", "gemma", "golem-key")


def test_gemini_switches_chat_but_never_embeddings(reload_config):
    c = reload_config(LLM_PROVIDER="Gemini", **ENV)
    assert (c.PROVIDER, c.LLM_BASE_URL, c.LLM_MODEL, c.LLM_API_KEY) == ("gemini", "http://gemini/v1", "flash", "gem-key")
    assert c.EMBEDDING_BASE_URL == "http://golem/v1" and c.EMBEDDING_API_KEY == "golem-key"


def test_unknown_provider_is_an_error(reload_config):
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        reload_config(LLM_PROVIDER="openai", **ENV)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply():
    body = {"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}
    return FakeResponse(json.dumps(body).encode())


def http_error(code):
    return HTTPError("http://x", code, "err", {}, io.BytesIO(b"{}"))


def test_chat_retries_temporary_errors(monkeypatch):
    outcomes = [http_error(503), http_error(429), reply()]
    monkeypatch.setattr(llm, "urlopen", lambda *a, **k: (_ for _ in ()).throw(o) if isinstance(o := outcomes.pop(0), Exception) else o)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    assert llm.chat([{"role": "user", "content": "x"}]).text == "hi" and outcomes == []


def test_chat_gives_up_after_its_retries_and_does_not_retry_real_errors(monkeypatch):
    calls = []

    def always(code):
        def fail(*a, **k):
            calls.append(code)
            raise http_error(code)
        return fail

    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "urlopen", always(503))
    with pytest.raises(HTTPError):
        llm.chat([{"role": "user", "content": "x"}])
    assert len(calls) == llm.RETRIES + 1
    calls.clear()
    monkeypatch.setattr(llm, "urlopen", always(401))
    with pytest.raises(HTTPError):
        llm.chat([{"role": "user", "content": "x"}])
    assert calls == [401]


def test_reply_without_content_is_an_empty_string(monkeypatch):
    body = {"choices": [{"message": {}}], "usage": {}}
    monkeypatch.setattr(llm, "urlopen", lambda *a, **k: FakeResponse(json.dumps(body).encode()))
    assert llm.chat([{"role": "user", "content": "x"}]).text == ""
