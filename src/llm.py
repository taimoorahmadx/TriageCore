"""One Groq chat call for every LLM use in TriageCore (relocation, CI facts, the LLM-judge baseline).

The LLM only proposes; callers validate its reply. Rate limits (HTTP 429) are waited out using
Groq's own retry-after hint instead of being counted as a failure, because on the free tier a
rate limit is routine and turning it into an escalation would misreport the system.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from dotenv import load_dotenv

load_dotenv()

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-20b"
# How long one call may wait out rate limits. Interactive use keeps the default; batch benchmark
# runs set GROQ_MAX_WAIT_SECONDS higher, since waiting is better than recording a fake failure.
MAX_RATE_LIMIT_WAIT_S = float(os.environ.get("GROQ_MAX_WAIT_SECONDS", "90"))
_rate_lock = threading.Lock()


class LLMError(RuntimeError):
    """No usable reply: missing key, network error, repeated failure or rate limit beyond the cap."""


class DailyLimitError(LLMError):
    """The key's daily quota is used up. Waiting minutes will not help, so callers should stop."""


def groq_api_key() -> str | None:
    return os.environ.get("GROQ_API_KEY") or None


def default_timeout() -> float:
    return float(os.environ.get("GROQ_CURL_TIMEOUT_SECONDS", "20"))


def default_max_wait() -> float:
    return float(os.environ.get("GROQ_MAX_WAIT_SECONDS", str(MAX_RATE_LIMIT_WAIT_S)))


_DURATION = re.compile(r"([\d.]+)(ms|h|m|s)")
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def _retry_after(error: urllib.error.HTTPError) -> float:
    """Seconds to wait, from Groq's headers: plain seconds ("2") or durations ("1m26.4s", "705ms")."""
    for header in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        value = (error.headers.get(header) if error.headers else None) or ""
        value = value.strip()
        if not value:
            continue
        try:
            return float(value)
        except ValueError:
            parts = _DURATION.findall(value)
            if parts:
                return sum(float(n) * _UNIT_SECONDS[unit] for n, unit in parts)
    return 5.0


def _error_message(error: urllib.error.HTTPError) -> str:
    """Groq's error text, read once and kept on the exception."""
    if not hasattr(error, "_triagecore_message"):
        try:
            body = json.loads(error.read() or b"{}")
            message = str((body.get("error") or {}).get("message", ""))
        except (ValueError, AttributeError, OSError):
            message = ""
        error._triagecore_message = message  # type: ignore[attr-defined]
    return error._triagecore_message  # type: ignore[attr-defined]


def _is_daily_limit(error: urllib.error.HTTPError) -> bool:
    message = _error_message(error).lower()
    return "per day" in message or "(tpd)" in message or "(rpd)" in message


def chat(prompt: str, *, api_key: str | None = None, timeout_s: float | None = None, retries: int = 2,
         max_wait_s: float | None = None) -> str:
    """Return the reply text for one user prompt, at temperature 0."""
    key = api_key or groq_api_key()
    if not key:
        raise LLMError("GROQ_API_KEY is not set (add it to .env)")
    timeout = timeout_s or default_timeout()
    wait_cap = default_max_wait() if max_wait_s is None else max_wait_s
    body = json.dumps(
        {"model": GROQ_MODEL, "temperature": 0, "messages": [{"role": "user", "content": prompt}]}
    ).encode()
    waited = 0.0
    attempt = 0
    last_error: Exception | None = None
    while attempt <= retries:
        request = urllib.request.Request(
            GROQ_URL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "Mozilla/5.0 (compatible; TriageCore/1.0)",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read())
            return str(data["choices"][0]["message"]["content"])
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 429 and _is_daily_limit(exc):
                raise DailyLimitError(f"Groq daily limit reached: {_error_message(exc)[:200]}") from exc
            if exc.code == 429 and waited < wait_cap:
                pause = min(_retry_after(exc) + 0.5, wait_cap - waited)
                with _rate_lock:  # one waiter at a time keeps parallel workers from stampeding
                    time.sleep(pause)
                waited += pause
                continue  # a rate limit is not a failed attempt
            if exc.code == 413:
                raise LLMError("prompt too large for this Groq key's per-minute token limit") from exc
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            last_error = exc
        attempt += 1
        if attempt <= retries:
            time.sleep(1.5 * attempt)
    raise LLMError(f"Groq call failed after {retries + 1} attempts: {last_error}")
