"""HTTP access: one polite, retrying client built on ``urllib``."""

from __future__ import annotations

import gzip
import http.client
import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

USER_AGENT = "Mozilla/5.0 (compatible; substack-archive/%s)" % __version__
SESSION_COOKIES = ("substack.sid", "connect.sid")
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_WAIT = 120.0


class HttpError(Exception):
    """A request that did not succeed, after any retries."""

    def __init__(self, url: str, status: int | None, reason: str):
        super().__init__("%s (%s)" % (reason, url) if status is None else "HTTP %s %s (%s)" % (status, reason, url))
        self.url = url
        self.status = status


@dataclass
class Response:
    body: bytes
    content_type: str

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class Client:
    """Fetches URLs with cookies, throttling and retries.

    ``delay`` is the minimum gap between throttled requests (API calls);
    image downloads opt out with ``throttle=False`` because they go to a CDN.
    Transient failures (network errors, 429 and 5xx) are retried with
    exponential backoff, honouring ``Retry-After`` when the server sends it.
    """

    def __init__(
        self,
        cookies: http.cookiejar.CookieJar | None = None,
        *,
        delay: float = 1.0,
        retries: int = 4,
        timeout: float = 30.0,
        opener=None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._next_allowed = 0.0
        self._opener = opener or urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cookies if cookies is not None else http.cookiejar.CookieJar())
        )

    def get(self, url: str, *, throttle: bool = True) -> Response:
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", "Accept": "*/*"}
        )
        attempt = 0
        while True:
            if throttle:
                self._wait_turn()
            try:
                return self._fetch(request)
            except urllib.error.HTTPError as exc:
                error = HttpError(url, exc.code, exc.reason or "error")
                retryable = exc.code in RETRY_STATUSES
                wait = _retry_after(exc.headers.get("Retry-After") if exc.headers else None)
                exc.close()
            except (urllib.error.URLError, http.client.HTTPException, OSError, EOFError) as exc:
                # URLError, timeouts, resets and truncated bodies are all worth another try.
                error = HttpError(url, None, str(getattr(exc, "reason", None) or exc) or type(exc).__name__)
                retryable, wait = True, None
            if not retryable or attempt >= self.retries:
                raise error
            self._sleep(min(wait if wait is not None else 2.0**attempt, MAX_RETRY_WAIT))
            attempt += 1

    def get_json(self, url: str):
        response = self.get(url)
        try:
            return response.json()
        except ValueError:
            raise HttpError(url, None, "response was not JSON") from None

    def _fetch(self, request) -> Response:
        with self._opener.open(request, timeout=self.timeout) as raw:
            body = raw.read()
            if raw.headers.get("Content-Encoding", "").lower() == "gzip":
                body = gzip.decompress(body)
            return Response(body, raw.headers.get_content_type())

    def _wait_turn(self) -> None:
        with self._lock:
            now = self._clock()
            wait = self._next_allowed - now
            self._next_allowed = max(now, self._next_allowed) + self.delay
        if wait > 0:
            self._sleep(wait)


def _retry_after(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None  # an HTTP-date; fall back to our own backoff


class CookieError(Exception):
    pass


def load_cookies(cookies_file: str | None, cookie_pairs: list[str], host: str) -> http.cookiejar.CookieJar:
    """Build a cookie jar from a Netscape ``cookies.txt`` and/or ``NAME=VALUE`` pairs.

    Pairs are scoped to ``host`` only, so a session cookie given on the
    command line is never sent to image CDNs or other sites.
    """
    jar = http.cookiejar.MozillaCookieJar()
    if cookies_file:
        try:
            jar.load(cookies_file, ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError) as exc:
            raise CookieError("could not read cookies file %s: %s" % (cookies_file, exc)) from None
    for pair in cookie_pairs:
        name, sep, value = pair.partition("=")
        if not (sep and name.strip() and value.strip()):
            raise CookieError("cookie must look like NAME=VALUE, got %r" % pair)
        jar.set_cookie(
            http.cookiejar.Cookie(
                version=0, name=name.strip(), value=value.strip(), port=None, port_specified=False,
                domain=host, domain_specified=False, domain_initial_dot=False, path="/", path_specified=True,
                secure=True, expires=None, discard=True, comment=None, comment_url=None, rest={},
            )
        )  # fmt: skip
    return jar


def has_session(jar: http.cookiejar.CookieJar, host: str) -> bool:
    """True if the jar holds an unexpired Substack login cookie that would be sent to ``host``."""
    for cookie in jar:
        domain = cookie.domain.lstrip(".")
        if (
            cookie.name in SESSION_COOKIES
            and not cookie.is_expired()
            and (host == domain or host.endswith("." + domain))
        ):
            return True
    return False
