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


# --- rate limits: throttle and backoff ------------------------------------------------------------

def test_throttle_spaces_calls_by_the_minimum_interval():
    from exerciseai.throttle import Throttle

    now, slept = [100.0], []
    throttle = Throttle(4.5, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    assert throttle.wait() == 0.0  # the first call goes straight through
    now[0] += 1.0  # 1 s later
    assert throttle.wait() == pytest.approx(3.5)  # waits out the rest of the 4.5 s
    now[0] += 10.0  # a long pause: no wait
    assert throttle.wait() == 0.0
    assert slept == [pytest.approx(3.5)]


def test_throttle_queues_a_burst_instead_of_allowing_it():
    from exerciseai.throttle import Throttle

    now = [0.0]
    throttle = Throttle(4.0, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    waited = [throttle.wait() for _ in range(5)]  # five calls at the same instant
    assert waited == [0.0, 4.0, 4.0, 4.0, 4.0] and now[0] == 16.0  # 15 a minute at most


def test_a_zero_interval_never_waits():
    from exerciseai.throttle import Throttle

    throttle = Throttle(0, sleep=lambda s: pytest.fail("must not sleep"))
    assert [throttle.wait() for _ in range(3)] == [0.0, 0.0, 0.0]


def test_gemini_is_throttled_to_the_free_tier_limit_and_golem_is_not(reload_config, monkeypatch):
    monkeypatch.delenv("LLM_MIN_INTERVAL_S", raising=False)
    assert reload_config(LLM_PROVIDER="gemini", **ENV).MIN_CALL_INTERVAL_S == 4.5  # 60 s / 15 requests, with margin
    assert reload_config(LLM_PROVIDER="golem", **ENV).MIN_CALL_INTERVAL_S == 0
    assert reload_config(LLM_PROVIDER="gemini", LLM_MIN_INTERVAL_S="10", **ENV).MIN_CALL_INTERVAL_S == 10


def test_retry_delay_honors_retry_after_and_waits_longer_for_a_rate_limit():
    def error(code, retry_after=None):
        headers = {"Retry-After": retry_after} if retry_after else {}
        return HTTPError("http://x", code, "err", headers, io.BytesIO(b"{}"))

    assert llm.retry_delay(error(429, "7"), 0) == 7.0
    assert llm.retry_delay(error(429, "500"), 0) == 60.0  # capped
    assert llm.retry_delay(error(429, "soon"), 0) == 15.0  # unreadable header: the default for a rate limit
    assert [llm.retry_delay(error(429), n) for n in range(3)] == [15.0, 30.0, 45.0]
    assert [llm.retry_delay(error(503), n) for n in range(3)] == [2.0, 4.0, 6.0]


def test_every_chat_attempt_goes_through_the_throttle(monkeypatch):
    waits = []
    monkeypatch.setattr(llm, "THROTTLE", type("T", (), {"wait": lambda self: waits.append(1)})())
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    outcomes = [http_error(429), reply()]
    monkeypatch.setattr(llm, "urlopen", lambda *a, **k: (_ for _ in ()).throw(o) if isinstance(o := outcomes.pop(0), Exception) else o)
    assert llm.chat([{"role": "user", "content": "x"}]).text == "hi"
    assert len(waits) == 2  # the first try and the retry


def test_chat_retries_timeouts_and_dropped_connections_then_gives_up(monkeypatch):
    from urllib.error import URLError

    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    outcomes = [TimeoutError("read timed out"), URLError("connection reset"), ConnectionResetError("reset"), reply()]
    monkeypatch.setattr(llm, "urlopen", lambda *a, **k: (_ for _ in ()).throw(o) if isinstance(o := outcomes.pop(0), Exception) else o)
    assert llm.chat([{"role": "user", "content": "x"}]).text == "hi" and outcomes == []  # three failures, then success

    calls = []

    def always_times_out(*a, **k):
        calls.append(1)
        raise TimeoutError("read timed out")

    monkeypatch.setattr(llm, "urlopen", always_times_out)
    with pytest.raises(TimeoutError):
        llm.chat([{"role": "user", "content": "x"}])
    assert len(calls) == llm.RETRIES + 1
