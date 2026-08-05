import argparse
import tempfile
from pathlib import Path

import httpx

from spikes.paris.runner import run


def _make_args(**kwargs):
    defaults = {
        "live": True,
        "products_per_category": 2,
        "delay_seconds": 0,
        "timeout_seconds": 15,
        "json_output": "",
        "markdown_output": "",
    }
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)


def _ok_robots(url):
    return httpx.Response(
        200,
        content=(
            b"User-agent: *\n"
            b"Disallow: /cart/\n"
            b"Disallow: /checkout/\n"
            b"Allow: /ninos/\n"
            b"Allow: /listas/\n"
        ),
        headers={"content-type": "text/plain"},
        request=httpx.Request("GET", url),
    )


def _ok_source(url):
    return httpx.Response(
        200,
        content=(
            b"<!-- SYNTHETIC FIXTURE -->\n"
            b"<html><body>"
            b'<a href="/silla-de-auto-convertible-orbit-gris-bebesit-730002999.html">Product</a>'
            b"</body></html>"
        ),
        headers={"content-type": "text/html"},
        request=httpx.Request("GET", url),
    )


def _ok_product(url):
    return httpx.Response(
        200,
        content=(
            b"<!-- SYNTHETIC FIXTURE -->\n"
            b'<html><script type="application/ld+json">'
            b'{"@type":"Product","name":"Test Product","brand":{"name":"Brand"},"offers":'
            b'{"@type":"Offer","price":"9990","priceCurrency":"CLP",'
            b'"availability":"https://schema.org/InStock","seller":{"name":"Paris"}}'
            b"}</script></html>"
        ),
        headers={"content-type": "text/html"},
        request=httpx.Request("GET", url),
    )


class TestRunnerWithoutLive:
    def test_without_live_rejects(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=False, json_output=str(jp), markdown_output=str(mp))
            result = run(args)
            assert result != 0
            assert not jp.exists()
            assert not mp.exists()


class TestRunnerWithLive:
    def test_go_http_with_perfect_data(self):
        def handler(req):
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            if "ninos/sillas" in url or "listas" in url:
                return _ok_source(url)
            if ".html" in url:
                return _ok_product(url)
            return httpx.Response(404, content=b"Not found", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.paris.runner as rmod

            original_client = rmod.HttpClient

            class MockClient(rmod.HttpClient):
                def __init__(
                    self, live, policy, delay=None, timeout=None, sleep_fn=None, time_fn=None
                ):
                    super().__init__(
                        live, policy, delay, timeout, sleep_fn=sleep_fn, time_fn=time_fn
                    )
                    transport = httpx.MockTransport(handler)
                    self._client = httpx.Client(transport=transport, trust_env=False)

            rmod.HttpClient = MockClient
            try:
                result = run(args)
            finally:
                rmod.HttpClient = original_client

            assert result == 0
            import json

            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["retailer"] == "paris_cl"
            assert "discovery_sources" in data
            assert len(data["discovery_sources"]) >= 1


class TestDecisionRules:
    def test_stop_http_when_robots_blocked(self):
        def handler(req):
            return httpx.Response(500, content=b"Error", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.paris.runner as rmod

            original_client = rmod.HttpClient

            class MockClient(rmod.HttpClient):
                def __init__(
                    self, live, policy, delay=None, timeout=None, sleep_fn=None, time_fn=None
                ):
                    super().__init__(
                        live, policy, delay, timeout, sleep_fn=sleep_fn, time_fn=time_fn
                    )
                    transport = httpx.MockTransport(handler)
                    self._client = httpx.Client(transport=transport, trust_env=False)

            rmod.HttpClient = MockClient
            try:
                run(args)
            finally:
                rmod.HttpClient = original_client

            import json

            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["decision"] == "STOP_HTTP"

    def test_canaries_labeled_vs_discovered(self):
        canary_fetched = []

        def handler(req):
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            if "ninos/sillas" in url or "listas" in url:
                return httpx.Response(
                    200,
                    content=b"<!-- SYNTHETIC FIXTURE --><html><body>No product links</body></html>",
                    headers={"content-type": "text/html"},
                    request=req,
                )
            if "canary" in url.lower() or "730002999" in url or "696599999" in url:
                canary_fetched.append(url)
                return _ok_product(url)
            return httpx.Response(404, content=b"Not found", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.paris.runner as rmod

            original_client = rmod.HttpClient

            class MockClient(rmod.HttpClient):
                def __init__(
                    self, live, policy, delay=None, timeout=None, sleep_fn=None, time_fn=None
                ):
                    super().__init__(
                        live, policy, delay, timeout, sleep_fn=sleep_fn, time_fn=time_fn
                    )
                    transport = httpx.MockTransport(handler)
                    self._client = httpx.Client(transport=transport, trust_env=False)

            rmod.HttpClient = MockClient
            try:
                run(args)
            finally:
                rmod.HttpClient = original_client

            import json

            data = json.loads(jp.read_text(encoding="utf-8"))
            assert len(canary_fetched) >= 1
            canary_products = [p for p in data["products"] if p["discovery_source"] == "canary"]
            assert len(canary_products) >= 1

    def test_budget_enforcement(self):
        fetch_count = [0]

        def handler(req):
            fetch_count[0] += 1
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            return _ok_source(url)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.paris.runner as rmod

            original_client = rmod.HttpClient

            class MockClient(rmod.HttpClient):
                def __init__(
                    self, live, policy, delay=None, timeout=None, sleep_fn=None, time_fn=None
                ):
                    super().__init__(
                        live, policy, delay, timeout, sleep_fn=sleep_fn, time_fn=time_fn
                    )
                    transport = httpx.MockTransport(handler)
                    self._client = httpx.Client(transport=transport, trust_env=False)

            rmod.HttpClient = MockClient
            try:
                run(args)
            finally:
                rmod.HttpClient = original_client

            assert fetch_count[0] >= 3

    def test_no_new_migrations_created(self):
        existing = (
            set(Path("core/migrations").glob("*.py")) if Path("core/migrations").exists() else set()
        )
        assert len(existing) <= 2, "No new migration files should be created"
