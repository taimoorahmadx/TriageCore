"""Local rate-limiting proxy between the healer (opencode) and OpenRouter.

Free OpenRouter models allow only a few requests per minute, and opencode sends its model calls
back to back. Every call passes through this proxy, which starts at most `per_minute` requests in
any 60 seconds and counts them, so a run cannot spill the per-minute cap and the request budget
is measured, not guessed. Responses (including streamed ones) are passed through unchanged.

The proxy listens on 127.0.0.1 only; opencode reaches it through a `baseURL` override in the
benchmark workspace's opencode.json (src/eval/healer_bench.py). It forwards only to OpenRouter.
"""

from __future__ import annotations

import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "https://openrouter.ai"
HOP_HEADERS = {"host", "connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade",
               "proxy-authorization", "proxy-connection", "content-length", "accept-encoding"}


class RateLimiter:
    """At most `per_minute` starts in any sliding 60-second window."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.starts: deque[float] = deque()
        self.lock = threading.Lock()
        self.count = 0
        self.rate_limited = 0  # 429 answers seen from upstream

    def wait(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                while self.starts and now - self.starts[0] >= 60:
                    self.starts.popleft()
                if len(self.starts) < self.per_minute:
                    self.starts.append(now)
                    self.count += 1
                    return
                delay = 60 - (now - self.starts[0]) + 0.05
            time.sleep(delay)


def _handler(limiter: RateLimiter):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # the response ends when the connection closes (fine for SSE)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _forward(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
            limiter.wait()
            request = urllib.request.Request(UPSTREAM + self.path, data=body, headers=headers,
                                             method=self.command)
            try:
                response = urllib.request.urlopen(request, timeout=300)  # noqa: S310 - fixed upstream
            except urllib.error.HTTPError as exc:
                response = exc
                if exc.code == 429:
                    with limiter.lock:
                        limiter.rate_limited += 1
            except OSError as exc:
                self.send_error(502, f"upstream unreachable: {type(exc).__name__}")
                return
            self.send_response(response.status if hasattr(response, "status") else response.code)
            for key, value in response.headers.items():
                if key.lower() not in HOP_HEADERS:
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = response.read1(8192) if hasattr(response, "read1") else response.read(8192)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()

        do_GET = do_POST = _forward

    return Handler


class RateLimitedProxy:
    def __init__(self, per_minute: int) -> None:
        self.limiter = RateLimiter(per_minute)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self.limiter))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/api/v1"

    def __enter__(self) -> RateLimitedProxy:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
