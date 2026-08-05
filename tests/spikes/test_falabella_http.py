import time

import httpx
import pytest

from spikes.falabella.constants import (
    ALLOWED_HOST,
    ALLOWED_SCHEME,
    DEFAULT_DELAY_SECONDS,
    FORBIDDEN_PATH_PATTERNS,
    MAX_BODY_BYTES,
    MAX_HTTP_TRANSACTIONS,
    MAX_LOGICAL_REQUESTS,
    MAX_REDIRECTS_TOTAL,
    USER_AGENT,
)
from spikes.falabella.http import (
    AllowlistRejectedError,
    BudgetExhaustedError,
    ForbiddenPathError,
    HttpClient,
    HttpPolicy,
    ProbeStoppedError,
    TooManyRedirectsError,
)


def _make_policy(delay: float = DEFAULT_DELAY_SECONDS) -> HttpPolicy:
    return HttpPolicy(
        user_agent=USER_AGENT,
        allowed_scheme=ALLOWED_SCHEME,
        allowed_host=ALLOWED_HOST,
        forbidden_path_prefixes=FORBIDDEN_PATH_PATTERNS,
        delay_seconds=delay,
        timeout_seconds=15,
        max_body_bytes=MAX_BODY_BYTES,
        max_logical_requests=MAX_LOGICAL_REQUESTS,
        max_http_transactions=MAX_HTTP_TRANSACTIONS,
        max_redirects_total=MAX_REDIRECTS_TOTAL,
    )


def _ok_html(url):
    return httpx.Response(
        200,
        content=b"<html><body>OK</body></html>",
        headers={"content-type": "text/html"},
        request=httpx.Request("GET", url),
    )


def _ok_robots(url):
    return httpx.Response(
        200,
        content=(
            b"User-agent: *\n"
            b"Disallow: /cart/\n"
            b"Disallow: /checkout/\n"
            b"Allow: /falabella-cl/\n"
            b"Sitemap: https://www.falabella.com/sitemap.xml\n"
        ),
        headers={"content-type": "text/plain"},
        request=httpx.Request("GET", url),
    )


def _build_client(handler, delay=DEFAULT_DELAY_SECONDS, sleep_fn=None, time_fn=None):
    transport = httpx.MockTransport(handler)
    policy = _make_policy(delay=delay)
    client = HttpClient(
        live=True,
        policy=policy,
        delay=delay,
        timeout=15,
        sleep_fn=sleep_fn or (lambda *_a: None),
        time_fn=time_fn or time.time,
    )

    new_headers = dict(client._client.headers)
    new_headers["User-Agent"] = USER_AGENT
    client._client = httpx.Client(
        transport=transport,
        trust_env=False,
        headers=new_headers,
    )
    return client


class TestHttpLiveGate:
    def test_no_live_raises(self):
        policy = _make_policy()
        with pytest.raises(RuntimeError, match="live"):
            HttpClient(live=False, policy=policy)

    def test_live_creates_client(self):
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        policy = _make_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        client._client = httpx.Client(transport=transport, trust_env=False)
        result = client.fetch("https://www.falabella.com/falabella-cl/product/123/X")
        assert result.status_code == 200


class TestUserAgent:
    def test_user_agent_sent(self):
        captured = {}

        def handler(req):
            captured["ua"] = req.headers.get("user-agent", "")
            return _ok_html(str(req.url))

        client = _build_client(handler)
        client.fetch("https://www.falabella.com/falabella-cl/product/123/X")
        assert USER_AGENT in captured["ua"]


class TestTrustEnv:
    def test_trust_env_disabled(self):
        policy = _make_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        assert client._client.trust_env is False


class TestHostExacto:
    def test_wrong_scheme_rejected(self):
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        policy = _make_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        client._client = httpx.Client(transport=transport, trust_env=False)
        with pytest.raises(AllowlistRejectedError, match="http"):
            client.fetch("http://www.falabella.com/falabella-cl/product/123/X")

    def test_wrong_host_rejected(self):
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        policy = _make_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        client._client = httpx.Client(transport=transport, trust_env=False)
        with pytest.raises(AllowlistRejectedError, match="Host"):
            client.fetch("https://www.other.com/falabella-cl/product/123/X")


class TestForbiddenPaths:
    @pytest.mark.parametrize(
        "path",
        ["/cart", "/account", "/checkout", "/order", "/login", "/signup"],
    )
    def test_forbidden_path_rejected(self, path):
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        policy = _make_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        client._client = httpx.Client(transport=transport, trust_env=False)
        url = f"https://www.falabella.com{path}/anything"
        with pytest.raises(ForbiddenPathError):
            client.fetch(url)


class TestRobots:
    def test_robots_fetched_before_categories(self):
        order = []

        def handler(req):
            order.append(str(req.url))
            if "robots.txt" in str(req.url):
                return _ok_robots(str(req.url))
            return _ok_html(str(req.url))

        client = _build_client(handler)
        client.fetch("https://www.falabella.com/robots.txt")
        assert "robots.txt" in order[0]

    def test_robots_failure_no_categories(self):
        def handler(req):
            return httpx.Response(500, content=b"Error", request=req)

        client = _build_client(handler)
        with pytest.raises(ProbeStoppedError):
            client.fetch("https://www.falabella.com/falabella-cl/product/123/X")


class TestDelay:
    def test_delay_between_requests(self):
        sleeps = []

        def handler(req):
            return _ok_html(str(req.url))

        client = _build_client(handler, delay=0.5, sleep_fn=lambda s: sleeps.append(s))
        client.fetch("https://www.falabella.com/falabella-cl/product/111/X")
        # First request does not sleep
        client.fetch("https://www.falabella.com/falabella-cl/product/222/X")
        # Second request should have slept
        assert len(sleeps) == 1
        assert sleeps[0] == 0.5


class TestBudget:
    def test_max_transactions(self):
        call_count = [0]

        def handler(req):
            call_count[0] += 1
            return _ok_html(str(req.url))

        sleep_calls = []

        client = _build_client(handler, delay=0, sleep_fn=lambda s: sleep_calls.append(s))
        # MAX_LOGICAL_REQUESTS=7 caps before MAX_HTTP_TRANSACTIONS=10

        for i in range(MAX_LOGICAL_REQUESTS):
            client.fetch(f"https://www.falabella.com/falabella-cl/product/{i}/X")
        with pytest.raises(BudgetExhaustedError):
            client.fetch("https://www.falabella.com/falabella-cl/product/999/X")


class TestStopCodes:
    @pytest.mark.parametrize("status", [401, 403, 429])
    def test_stop_on_status(self, status):
        def handler(req):
            return httpx.Response(status, content=b"Blocked", request=req)

        client = _build_client(handler)
        with pytest.raises(ProbeStoppedError, match=str(status)):
            client.fetch("https://www.falabella.com/falabella-cl/product/123/X")

    def test_5xx_stops(self):
        def handler(req):
            return httpx.Response(500, content=b"Error", request=req)

        client = _build_client(handler)
        with pytest.raises(ProbeStoppedError, match="500"):
            client.fetch("https://www.falabella.com/falabella-cl/product/123/X")


class TestRedirects:
    def test_same_host_redirect_allowed(self):
        calls = []

        def handler(req):
            calls.append(str(req.url))
            if "product/777/Old" in str(req.url):
                return httpx.Response(
                    301,
                    headers={"location": "/falabella-cl/product/777/New"},
                    request=req,
                )
            return _ok_html(str(req.url))

        client = _build_client(handler)
        result = client.fetch("https://www.falabella.com/falabella-cl/product/777/Old")
        assert result.status_code == 200

    def test_external_redirect_rejected(self):
        def handler(req):
            return httpx.Response(
                301,
                headers={"location": "https://www.other.com/product/123"},
                request=req,
            )

        client = _build_client(handler)
        with pytest.raises(AllowlistRejectedError):
            client.fetch("https://www.falabella.com/falabella-cl/product/777/Old")


class TestRedirectLimit:
    def test_max_3_redirects(self):
        def handler(req):
            location = "/falabella-cl/product/redirected/" + str(req.url)
            return httpx.Response(301, headers={"location": location}, request=req)

        client = _build_client(handler)
        with pytest.raises(TooManyRedirectsError):
            client.fetch("https://www.falabella.com/falabella-cl/product/start")


class TestBodyLimit:
    def test_body_over_8mib(self):
        def handler(req):
            return httpx.Response(
                200,
                content=b"X" * (MAX_BODY_BYTES + 1),
                headers={"content-type": "text/html"},
                request=req,
            )

        client = _build_client(handler)
        with pytest.raises(BudgetExhaustedError, match="body"):
            client.fetch("https://www.falabella.com/falabella-cl/product/999/X")


class TestNoAutoRetry:
    def test_no_auto_retry(self):
        count = [0]

        def handler(req):
            count[0] += 1
            return httpx.Response(503, content=b"Unavailable", request=req)

        client = _build_client(handler)
        with pytest.raises(ProbeStoppedError):
            client.fetch("https://www.falabella.com/falabella-cl/product/999/X")
        assert count[0] == 1
