import contextlib
import hashlib
import time
import urllib.parse
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx


@dataclass
class HttpPolicy:
    user_agent: str
    allowed_scheme: str
    allowed_host: str
    forbidden_path_prefixes: list[str]
    delay_seconds: float
    timeout_seconds: float
    max_body_bytes: int
    max_logical_requests: int
    max_http_transactions: int
    max_redirects_total: int


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str | None
    elapsed_ms: float
    body_bytes: bytes
    body_sha256: str
    redirect_count: int
    retry_after: int | None


class BudgetExhaustedError(Exception):
    pass


class AllowlistRejectedError(Exception):
    pass


class ForbiddenPathError(Exception):
    pass


class TooManyRedirectsError(Exception):
    pass


class ProbeStoppedError(Exception):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class HttpClient:
    def __init__(
        self,
        live: bool,
        policy: HttpPolicy,
        delay: float | None = None,
        timeout: float | None = None,
        sleep_fn=None,
        time_fn=None,
    ):
        self._live = live
        self._policy = policy
        self._delay = delay if delay is not None else policy.delay_seconds
        self._timeout = timeout if timeout is not None else policy.timeout_seconds
        self._sleep = sleep_fn if sleep_fn is not None else time.sleep
        self._time = time_fn if time_fn is not None else time.time
        self._logical_completed = 0
        self._transactions_attempted = 0
        self._stop_reason: str | None = None

        if not self._live:
            raise RuntimeError("HTTP client requires --live flag")

        self._client = httpx.Client(
            trust_env=False,
            timeout=httpx.Timeout(self._timeout),
            headers={
                "User-Agent": policy.user_agent,
                "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
                "Accept-Language": "es-CL,es;q=0.9",
            },
        )

    @property
    def stop_reason(self) -> str | None:
        return self._stop_reason

    @property
    def transactions_attempted(self) -> int:
        return self._transactions_attempted

    @property
    def logical_completed(self) -> int:
        return self._logical_completed

    def _check_allowlist(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme != self._policy.allowed_scheme:
            raise AllowlistRejectedError(
                f"Scheme {parsed.scheme!r} not allowed, expected {self._policy.allowed_scheme!r}"
            )
        if parsed.hostname != self._policy.allowed_host:
            raise AllowlistRejectedError(
                f"Host {parsed.hostname!r} not allowed, expected {self._policy.allowed_host!r}"
            )
        path = parsed.path or "/"
        for forbidden in self._policy.forbidden_path_prefixes:
            if path.startswith(forbidden):
                raise ForbiddenPathError(f"Path {path!r} matches forbidden pattern {forbidden!r}")

    def _delay_between(self) -> None:
        self._sleep(self._delay)

    def _check_budget(self) -> None:
        if self._transactions_attempted >= self._policy.max_http_transactions:
            self._stop_reason = "transaction_limit"
            raise BudgetExhaustedError("HTTP transaction budget exhausted")
        if self._logical_completed >= self._policy.max_logical_requests:
            self._stop_reason = "logical_limit"
            raise BudgetExhaustedError("Logical request budget exhausted")

    def _stop_codes(self, status_code: int) -> None:
        if status_code in (401, 403, 429):
            self._stop_reason = f"status_{status_code}"
            raise ProbeStoppedError(f"HTTP {status_code} — stopping probe")
        if 500 <= status_code <= 599:
            self._stop_reason = f"status_{status_code}"
            raise ProbeStoppedError(f"HTTP {status_code} — stopping probe")

    def fetch(self, url: str, logical_label: str = "") -> FetchResult:  # noqa: ARG002
        self._check_budget()
        self._check_allowlist(url)

        parsed = urlparse(url)
        full_path = parsed.path
        if parsed.query:
            full_path += "?" + parsed.query
        target = self._policy.allowed_scheme + "://" + self._policy.allowed_host + full_path
        request = self._client.build_request("GET", target)

        start_time = self._time()
        response = self._follow_redirects(request, 0)

        self._logical_completed += 1

        retry_after = None
        if response.headers.get("retry-after"):
            with contextlib.suppress(ValueError):
                retry_after = int(response.headers["retry-after"])

        return FetchResult(
            requested_url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            content_type=response.headers.get("content-type"),
            elapsed_ms=(self._time() - start_time) * 1000,
            body_bytes=response.content,
            body_sha256=hashlib.sha256(response.content).hexdigest(),
            redirect_count=response.history.__len__(),
            retry_after=retry_after,
        )

    def _follow_redirects(self, request: httpx.Request, redirect_count: int) -> httpx.Response:
        if redirect_count > self._policy.max_redirects_total:
            raise TooManyRedirectsError(
                f"Exceeded max redirects ({self._policy.max_redirects_total})"
            )

        self._transactions_attempted += 1

        if self._transactions_attempted > 1:
            self._delay_between()

        if self._transactions_attempted > self._policy.max_http_transactions:
            self._stop_reason = "transaction_limit"
            raise BudgetExhaustedError("HTTP transaction budget exhausted")

        response = self._client.send(request, follow_redirects=False)
        self._stop_codes(response.status_code)

        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location")
            if not location:
                return response
            resolved = urllib.parse.urljoin(str(response.url), location)
            parsed = urlparse(resolved)
            if parsed.hostname and parsed.hostname != self._policy.allowed_host:
                raise AllowlistRejectedError(f"Redirect to external host {parsed.hostname!r}")
            new_url = parsed.path
            if parsed.query:
                new_url += "?" + parsed.query
            new_request = self._client.build_request(
                "GET", self._policy.allowed_scheme + "://" + self._policy.allowed_host + new_url
            )
            return self._follow_redirects(new_request, redirect_count + 1)

        body = b""
        total = 0
        for chunk in response.iter_bytes(chunk_size=8192):
            total += len(chunk)
            if total > self._policy.max_body_bytes:
                self._stop_reason = "body_too_large"
                raise BudgetExhaustedError(
                    f"Response body exceeds {self._policy.max_body_bytes} bytes"
                )
            body += chunk

        response._content = body
        return response
