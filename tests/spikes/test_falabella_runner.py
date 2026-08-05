import argparse
import tempfile
from pathlib import Path

import httpx

from spikes.falabella.runner import run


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
        content=(b"User-agent: *\nDisallow: /cart/\nDisallow: /checkout/\nAllow: /falabella-cl/\n"),
        headers={"content-type": "text/plain"},
        request=httpx.Request("GET", url),
    )


def _ok_category(url):
    return httpx.Response(
        200,
        content=(
            b"<!-- SYNTHETIC FIXTURE -->\n"
            b"<html><body>"
            b'<a href="/falabella-cl/product/123/X">Product</a>'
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
            b'{"@type":"Product","name":"Test","brand":{"name":"Brand"},"offers":'
            b'{"@type":"Offer","price":"9990","priceCurrency":"CLP",'
            b'"availability":"https://schema.org/InStock","seller":{"name":"Falabella"}}'
            b"}</script></html>"
        ),
        headers={"content-type": "text/html"},
        request=httpx.Request("GET", url),
    )


class TestRunnerWithoutLive:
    def test_without_live_rejects(self):
        """Without --live, the command must reject with non-zero code and no network access."""
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=False, json_output=str(jp), markdown_output=str(mp))
            result = run(args)
            assert result != 0, "Without --live, exit code must be non-zero"
            # Reports should NOT be written for non-live runs
            assert not jp.exists(), "Should not write JSON report without --live"
            assert not mp.exists(), "Should not write Markdown report without --live"


class TestRunnerWithLive:
    def test_live_go_http(self):
        def handler(req):
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            if "category" in url:
                return _ok_category(url)
            if "product" in url:
                return _ok_product(url)
            return httpx.Response(404, content=b"Not found", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.falabella.runner as rmod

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


class TestDecisionRules:
    def test_go_http_when_conditions_met(self):
        def handler(req):
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            if "category" in url:
                return _ok_category(url)
            if "product" in url:
                return _ok_product(url)
            return httpx.Response(404, content=b"Not found", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.falabella.runner as rmod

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
            assert data["decision"] in ("GO_HTTP", "ADJUST_HTTP")

    def test_adjust_http_with_partial_data(self):
        def handler(req):
            url = str(req.url)
            if "robots.txt" in url:
                return _ok_robots(url)
            if "category" in url:
                return _ok_category(url)
            if "product" in url:
                return httpx.Response(
                    200,
                    content=b"<!-- FIXTURE --><html><body>No prices</body></html>",
                    headers={"content-type": "text/html"},
                    request=req,
                )
            return httpx.Response(404, content=b"Not found", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.falabella.runner as rmod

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
            assert data["decision"] == "ADJUST_HTTP"

    def test_stop_http_when_robots_fails(self):
        def handler(req):
            return httpx.Response(500, content=b"Error", request=req)

        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "out.json"
            mp = Path(tmp) / "out.md"
            args = _make_args(live=True, json_output=str(jp), markdown_output=str(mp))

            import spikes.falabella.runner as rmod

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
