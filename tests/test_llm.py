"""The shared Groq client waits out rate limits instead of reporting them as failures."""

import io
import json
import urllib.error
from email.message import Message

import pytest

from src import llm


class _Reply:
    def __init__(self, text: str) -> None:
        self.body = json.dumps({"choices": [{"message": {"content": text}}]}).encode()

    def read(self) -> bytes:
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(code: int, body: str = "", **headers: str) -> urllib.error.HTTPError:
    msg = Message()
    for k, v in headers.items():
        msg[k] = v
    return urllib.error.HTTPError(llm.GROQ_URL, code, "error", msg, io.BytesIO(body.encode()))


def test_rate_limit_is_waited_out_and_not_counted_as_an_attempt(monkeypatch):
    outcomes = [_http_error(429, **{"retry-after": "2"})] * 3 + [_Reply("`ok`")]
    sleeps: list[float] = []

    def fake_urlopen(request, timeout):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr("src.llm.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("src.llm.time.sleep", sleeps.append)
    assert llm.chat("hi", api_key="k", retries=0) == "`ok`"  # 3 rate limits, zero retries allowed
    assert sleeps == [2.5, 2.5, 2.5]


def test_rate_limit_beyond_the_cap_fails(monkeypatch):
    def fake_urlopen(request, timeout):
        raise _http_error(429, **{"retry-after": "60"})

    monkeypatch.setattr("src.llm.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("src.llm.time.sleep", lambda _: None)
    with pytest.raises(llm.LLMError):
        llm.chat("hi", api_key="k", retries=0, max_wait_s=100)


@pytest.mark.parametrize("value, seconds", [("1m26.4s", 86.4), ("705ms", 0.705), ("7.5s", 7.5)])
def test_groq_duration_headers_are_parsed(value, seconds):
    assert llm._retry_after(_http_error(429, **{"x-ratelimit-reset-tokens": value})) == pytest.approx(seconds)


def test_missing_key_is_an_error(monkeypatch):
    monkeypatch.setattr(llm, "groq_api_key", lambda: None)
    with pytest.raises(llm.LLMError, match="GROQ_API_KEY"):
        llm.chat("hi")


def test_daily_limit_stops_at_once_instead_of_waiting(monkeypatch):
    body = json.dumps({"error": {"message": "Rate limit reached ... on tokens per day (TPD): Limit 200000"}})
    sleeps: list[float] = []

    def fake_urlopen(request, timeout):
        raise _http_error(429, body, **{"retry-after": "384"})

    monkeypatch.setattr("src.llm.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("src.llm.time.sleep", sleeps.append)
    with pytest.raises(llm.DailyLimitError, match="daily limit"):
        llm.chat("hi", api_key="k")
    assert sleeps == []
