"""Request limits, response headers, and safe uploads shared by every route."""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, UploadFile

# The studio runs a candidate's own code in a browser worker, which needs eval and Pyodide from jsDelivr.
# Google sign-in needs accounts.google.com; Cloudflare's visitor statistics need cloudflareinsights.com. Everything else must come from this site.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-eval' blob: https://cdn.jsdelivr.net/pyodide/ https://accounts.google.com/gsi/client https://static.cloudflareinsights.com",
    "worker-src 'self' blob:",
    "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style",
    "img-src 'self' data: blob: https://*.googleusercontent.com",
    "media-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self' blob: https://cdn.jsdelivr.net/pyodide/ https://accounts.google.com/gsi/ https://cloudflareinsights.com",
    "frame-src https://accounts.google.com/gsi/",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
])
SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
}


async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


class RateLimiter:
    """Counts events per key in a sliding window. In memory: the app runs as one process."""

    def __init__(self, limit: int, seconds: int):
        self.limit, self.seconds = limit, seconds
        self._events: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque:
        events, cutoff = self._events[key], time.monotonic() - self.seconds
        while events and events[0] < cutoff:
            events.popleft()
        return events

    def check(self, key: str) -> None:
        """Refuse the request when the key has used up its limit."""
        with self._lock:
            events = self._recent(key)
            if len(events) >= self.limit:
                wait = max(1, int(self.seconds - (time.monotonic() - events[0])))
                raise HTTPException(429, "Too many attempts. Please wait a few minutes and try again.", {"Retry-After": str(wait)})
            if not events:
                del self._events[key]

    def add(self, key: str) -> None:
        with self._lock:
            if len(self._events) > 10_000:
                for old in list(self._events):
                    if not self._recent(old):
                        del self._events[old]
            self._recent(key).append(time.monotonic())

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


# Failed sign-ins: strict for one visitor on one account, looser per visitor and per account.
login_pair = RateLimiter(8, 15 * 60)
login_visitor = RateLimiter(40, 15 * 60)
login_account = RateLimiter(60, 60 * 60)
new_accounts = RateLimiter(10, 60 * 60)


def visitor(request: Request) -> str:
    """The visitor's address. The server listens on localhost only, so Cloudflare's header can be trusted."""
    peer = request.client.host if request.client else "unknown"
    if peer in {"127.0.0.1", "::1"}:
        return request.headers.get("cf-connecting-ip", peer)[:64]
    return peer


async def read_upload(file: UploadFile, limit: int, message: str) -> bytes:
    """Read an upload without holding more than the limit in memory."""
    payload = await file.read(limit + 1)
    if len(payload) > limit:
        raise HTTPException(status_code=413, detail=message)
    return payload


def docs_urls() -> dict:
    """The interactive API docs are for development only."""
    if os.getenv("ENABLE_API_DOCS") == "1":
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}
