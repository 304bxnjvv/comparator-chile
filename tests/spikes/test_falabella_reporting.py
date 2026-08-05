import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from spikes.falabella.reporting import generate_reports
from spikes.falabella.schema import (
    CategoryResult,
    CoverageReport,
    Decision,
    Fact,
    PriceCandidate,
    PriceType,
    ProductFact,
    RobotsResult,
    RunInfo,
)


def _make_run_info(**kwargs) -> RunInfo:
    defaults = {
        "mode": "live",
        "started_at_utc": datetime(2025, 1, 1, 12, 0, 0, tzinfo=UTC),
        "finished_at_utc": datetime(2025, 1, 1, 12, 0, 5, tzinfo=UTC),
        "user_agent": "test/1.0",
        "delay_seconds": 2.0,
        "timeout_seconds": 15.0,
        "logical_request_limit": 7,
        "transaction_limit": 10,
        "transactions_attempted": 3,
        "status_counts": {"200": 3},
        "stop_reason": None,
        "raw_bodies_persisted": False,
    }
    defaults.update(kwargs)
    return RunInfo(**defaults)


def _make_robots() -> RobotsResult:
    return RobotsResult(
        requested_url="https://www.falabella.com/robots.txt",
        final_url="https://www.falabella.com/robots.txt",
        http_status=200,
        content_type="text/plain",
        body_sha256="abc123",
        allowed=True,
        sitemaps=["https://www.falabella.com/sitemap.xml"],
        disallowed_paths=["/cart/", "/checkout/"],
    )


def _make_category() -> CategoryResult:
    return CategoryResult(
        requested_url="https://www.falabella.com/category/cat1",
        final_url="https://www.falabella.com/category/cat1",
        http_status=200,
        body_sha256="def456",
        product_urls_discovered=2,
        product_urls_used=1,
    )


def _make_product() -> ProductFact:
    return ProductFact(
        category_key="cat1",
        requested_url="https://www.falabella.com/falabella-cl/product/123/X",
        final_url="https://www.falabella.com/falabella-cl/product/123/X",
        canonical_url="https://www.falabella.com/falabella-cl/product/123/X",
        external_product_id="123",
        store_code=None,
        title=Fact(value="Test Product", source="json_ld", confidence="explicit"),
        brand=Fact(value="Test Brand", source="json_ld", confidence="explicit"),
        model=None,
        seller=Fact(value="Falabella", source="json_ld", confidence="explicit"),
        condition=None,
        image_url=None,
        stock=Fact(value="in_stock", source="json_ld", confidence="explicit"),
        declared_discount_percent=None,
        prices=[
            PriceCandidate(
                type=PriceType.PUBLIC,
                amount_clp=49990,
                condition_label=None,
                source="json_ld",
                confidence="explicit",
            )
        ],
        warnings=[],
    )


class TestJsonReport:
    def test_json_has_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(total_products=1, with_title=1),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["schema_version"] == "mp-02-v1"
            assert data["retailer"] == "falabella_cl"
            assert data["decision"] == "GO_HTTP"

    def test_dates_are_iso8601_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.ADJUST_HTTP,
                str(jp),
                str(mp),
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            assert "2025-01-01T12:00:00+00:00" in data["run"]["started_at_utc"]

    def test_raw_bodies_is_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(raw_bodies_persisted=False),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["run"]["raw_bodies_persisted"] is False


class TestMarkdownReport:
    def test_md_no_html_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            text = mp.read_text(encoding="utf-8")
            assert "<html" not in text.lower()
            assert "doctype" not in text.lower()

    def test_md_no_cookies(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            text = mp.read_text(encoding="utf-8")
            assert "cookie" not in text.lower()

    def test_md_no_local_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            text = mp.read_text(encoding="utf-8")
            assert "C:\\" not in text
            assert "/home/" not in text

    def test_shares_totals_with_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            cov = CoverageReport(
                total_products=2,
                with_title=2,
                with_brand=1,
                with_public_price=2,
                total_warnings=0,
            )
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category(), _make_category()],
                [_make_product(), _make_product()],
                cov,
                Decision.GO_HTTP,
                str(jp),
                str(mp),
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            md_text = mp.read_text(encoding="utf-8")
            assert data["coverage"]["total_products"] == 2
            assert "2" in md_text  # total_products appears in markdown
            assert data["coverage"]["with_title"] == 2

    def test_decision_in_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(),
                Decision.ADJUST_HTTP,
                str(jp),
                str(mp),
            )
            text = mp.read_text(encoding="utf-8")
            assert "ADJUST_HTTP" in text
