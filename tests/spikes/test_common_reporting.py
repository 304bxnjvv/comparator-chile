import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from spikes.common.reporting import generate_reports
from spikes.common.schema import (
    CategoryResult,
    CoverageReport,
    Decision,
    DiscoverySource,
    Fact,
    PriceCandidate,
    PriceClassificationCoverage,
    PriceType,
    ProductFact,
    RobotsResult,
    RunInfo,
)


def _make_run_info(**kwargs):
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


def _make_robots():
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


def _make_category():
    return CategoryResult(
        requested_url="https://www.falabella.com/category/cat1",
        final_url="https://www.falabella.com/category/cat1",
        http_status=200,
        body_sha256="def456",
        product_urls_discovered=2,
        product_urls_used=1,
    )


def _make_product():
    return ProductFact(
        category_key="cat1",
        requested_url="https://www.falabella.com/product/123",
        final_url="https://www.falabella.com/product/123",
        canonical_url="https://www.falabella.com/product/123",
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


class TestCommonJsonReport:
    def test_falabella_json_has_schema_version(self):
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
                retailer_key="falabella_cl",
                title="MP-02 — Spike HTTP Falabella",
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["schema_version"] == "mp-02-v1"
            assert data["retailer"] == "falabella_cl"

    def test_paris_json_has_schema_version_11(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "report.json"
            mp = Path(tmp) / "report.md"
            ds = DiscoverySource(
                kind="car_seats",
                requested_url="https://www.paris.cl/ninos/sillas/",
                final_url="https://www.paris.cl/ninos/sillas/",
                status_code=200,
                canonical_url=None,
                useful_for_expected_category="true",
                product_urls_discovered=2,
                product_urls_used=2,
                rejected_link_counts_by_reason={},
                warnings=[],
                products=[],
            )
            pcc = PriceClassificationCoverage(
                products_with_any_price=2,
                products_with_explicit_public_price=2,
            )
            generate_reports(
                _make_run_info(),
                _make_robots(),
                [_make_category()],
                [_make_product()],
                CoverageReport(total_products=1, with_title=1),
                Decision.GO_HTTP,
                str(jp),
                str(mp),
                retailer_key="paris_cl",
                title="MP-03 — Spike HTTP Paris",
                discovery_sources=[ds],
                price_classification_coverage=pcc,
            )
            data = json.loads(jp.read_text(encoding="utf-8"))
            assert data["schema_version"] == "1.1"
            assert data["retailer"] == "paris_cl"
            assert "discovery_sources" in data
            assert len(data["discovery_sources"]) == 1
            assert data["discovery_sources"][0]["kind"] == "car_seats"
            assert "price_classification_coverage" in data
            assert data["price_classification_coverage"]["products_with_any_price"] == 2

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


class TestCommonMarkdownReport:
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

    def test_md_has_correct_title(self):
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
                title="MP-03 — Spike HTTP Paris",
            )
            text = mp.read_text(encoding="utf-8")
            assert "MP-03 — Spike HTTP Paris" in text
