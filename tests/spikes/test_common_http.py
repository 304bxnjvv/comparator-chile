import httpx
import pytest

from spikes.common.http import (
    AllowlistRejectedError,
    HttpClient,
    HttpPolicy,
)


def _make_falabella_policy(delay=2.0):
    return HttpPolicy(
        user_agent="test/1.0",
        allowed_scheme="https",
        allowed_host="www.falabella.com",
        forbidden_path_prefixes=["/cart", "/account", "/checkout"],
        delay_seconds=delay,
        timeout_seconds=15,
        max_body_bytes=8 * 1024 * 1024,
        max_logical_requests=7,
        max_http_transactions=10,
        max_redirects_total=3,
    )


def _make_paris_policy(delay=2.0):
    return HttpPolicy(
        user_agent="test/1.0",
        allowed_scheme="https",
        allowed_host="www.paris.cl",
        forbidden_path_prefixes=[
            "/cart",
            "/account",
            "/checkout",
            "/order",
            "/login",
            "/signup",
            "/wishlist",
        ],
        delay_seconds=delay,
        timeout_seconds=15,
        max_body_bytes=8 * 1024 * 1024,
        max_logical_requests=7,
        max_http_transactions=10,
        max_redirects_total=3,
    )


def _ok_html(url):
    return httpx.Response(
        200,
        content=b"<html><body>OK</body></html>",
        headers={"content-type": "text/html"},
        request=httpx.Request("GET", url),
    )


def _build_client(policy, handler, sleep_fn=None):
    transport = httpx.MockTransport(handler)
    client = HttpClient(
        live=True,
        policy=policy,
        sleep_fn=sleep_fn or (lambda *_a: None),
    )
    client._client = httpx.Client(transport=transport, trust_env=False)
    return client


class TestHttpPolicyApplies:
    def test_falabella_policy_enforces_host(self):
        policy = _make_falabella_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        client._client = httpx.Client(transport=transport, trust_env=False)
        with pytest.raises(AllowlistRejectedError, match="Host"):
            client.fetch("https://www.paris.cl/product/123")

    def test_paris_policy_enforces_host(self):
        policy = _make_paris_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        client._client = httpx.Client(transport=transport, trust_env=False)
        with pytest.raises(AllowlistRejectedError, match="Host"):
            client.fetch("https://www.falabella.com/product/123")

    def test_falabella_policy_allows_falabella_host(self):
        policy = _make_falabella_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        client._client = httpx.Client(transport=transport, trust_env=False)
        result = client.fetch("https://www.falabella.com/falabella-cl/product/123/X")
        assert result.status_code == 200

    def test_paris_policy_allows_paris_host(self):
        policy = _make_paris_policy()
        client = HttpClient(live=True, policy=policy, sleep_fn=lambda *_a: None)
        transport = httpx.MockTransport(lambda req: _ok_html(str(req.url)))
        client._client = httpx.Client(transport=transport, trust_env=False)
        result = client.fetch("https://www.paris.cl/product-123456789.html")
        assert result.status_code == 200


class TestRedirectPolicy:
    def test_same_host_redirect_allowed(self):
        policy = _make_falabella_policy()

        def handler(req):
            url = str(req.url)
            if "product/777/Old" in url:
                return httpx.Response(
                    301,
                    headers={"location": "/falabella-cl/product/777/New"},
                    request=req,
                )
            return _ok_html(str(req.url))

        client = _build_client(policy, handler)
        result = client.fetch("https://www.falabella.com/falabella-cl/product/777/Old")
        assert result.status_code == 200

    def test_external_redirect_rejected(self):
        policy = _make_falabella_policy()

        def handler(req):
            return httpx.Response(
                301,
                headers={"location": "https://www.other.com/product/123"},
                request=req,
            )

        client = _build_client(policy, handler)
        with pytest.raises(AllowlistRejectedError):
            client.fetch("https://www.falabella.com/falabella-cl/product/777/Old")
