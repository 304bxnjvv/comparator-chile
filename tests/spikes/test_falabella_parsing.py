from pathlib import Path

from spikes.falabella.parsing import (
    _clp_to_int,
    canonicalize_url,
    discover_product_urls,
    extract_product_id,
    parse_product_page,
    parse_robots,
)
from spikes.falabella.schema import PriceType

FIXTURES = Path(__file__).parent.parent / "fixtures" / "falabella"


def _read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestDiscoverProductUrls:
    def test_only_product_paths_discovered(self):
        html = _read_fixture("category.html")
        urls = discover_product_urls(html, "https://www.falabella.com/falabella-cl/category/cat1/")
        for u in urls:
            assert "/falabella-cl/product/" in u

    def test_query_and_fragment_stripped(self):
        html = _read_fixture("category.html")
        urls = discover_product_urls(html, "https://www.falabella.com/falabella-cl/category/cat1/")
        for u in urls:
            assert "?" not in u
            assert "#" not in u

    def test_duplicates_keep_first_occurrence(self):
        html = _read_fixture("category.html")
        urls = discover_product_urls(html, "https://www.falabella.com/falabella-cl/category/cat1/")
        assert len(urls) == len(set(urls))

    def test_max_two_products(self):
        html = _read_fixture("category.html")
        urls = discover_product_urls(html, "https://www.falabella.com/falabella-cl/category/cat1/")
        assert len(urls) <= 2

    def test_external_links_excluded(self):
        html = _read_fixture("category.html")
        urls = discover_product_urls(html, "https://www.falabella.com/falabella-cl/category/cat1/")
        for u in urls:
            assert "othersite.com" not in u


class TestCanonicalizeUrl:
    def test_strips_query(self):
        assert canonicalize_url("https://www.falabella.com/falabella-cl/product/123/X?kid=abc") == (
            "https://www.falabella.com/falabella-cl/product/123/X"
        )

    def test_strips_fragment(self):
        assert canonicalize_url("https://www.falabella.com/falabella-cl/product/123/X#reviews") == (
            "https://www.falabella.com/falabella-cl/product/123/X"
        )


class TestExtractProductId:
    def test_extracts_numeric_id(self):
        assert (
            extract_product_id("https://www.falabella.com/falabella-cl/product/123456/X")
            == "123456"
        )

    def test_no_id_returns_none(self):
        assert extract_product_id("https://www.falabella.com/falabella-cl/category/cat1/") is None


class TestParseRobots:
    def test_sitemaps_extracted(self):
        text = _read_fixture("robots.txt")
        result = parse_robots(text)
        assert len(result.sitemaps) == 2

    def test_disallowed_paths_extracted(self):
        text = _read_fixture("robots.txt")
        result = parse_robots(text)
        assert len(result.disallowed_paths) >= 3


class TestParseProductPage:
    def test_public_price_extracted(self):
        html = _read_fixture("product_public_price.html")
        result = parse_product_page(
            html, "https://www.falabella.com/falabella-cl/product/123456/X", "cat1"
        )
        assert result.title is not None
        assert result.title.value == "Extractor Manual Medela Harmony"
        assert result.brand is not None
        assert result.brand.value == "Medela"
        public_prices = [p for p in result.prices if p.type == PriceType.PUBLIC]
        assert len(public_prices) >= 1
        assert public_prices[0].amount_clp == 49990

    def test_conditioned_price_extracted(self):
        html = _read_fixture("product_conditioned_price.html")
        result = parse_product_page(
            html, "https://www.falabella.com/falabella-cl/product/789012/X", "cat1"
        )
        card_prices = [p for p in result.prices if p.type == PriceType.CARD]
        public_prices = [p for p in result.prices if p.type == PriceType.PUBLIC]
        assert len(card_prices) >= 1 or len(public_prices) >= 1

    def test_missing_fields_warnings(self):
        html = _read_fixture("product_missing_fields.html")
        result = parse_product_page(
            html, "https://www.falabella.com/falabella-cl/product/999/X", "cat1"
        )
        assert len(result.warnings) >= 1

    def test_ambiguous_price_unknown(self):
        html = _read_fixture("product_missing_fields.html")
        result = parse_product_page(
            html, "https://www.falabella.com/falabella-cl/product/999/X", "cat1"
        )
        ambiguous = [p for p in result.prices if p.confidence == "ambiguous"]
        if ambiguous:
            assert ambiguous[0].type == PriceType.UNKNOWN

    def test_invalid_json_no_crash(self):
        html = "<html><script type='application/ld+json'>not json{{{</script></html>"
        result = parse_product_page(
            html, "https://www.falabella.com/falabella-cl/product/999/X", "cat1"
        )
        assert result is not None  # no crash


class TestClpConversion:
    def test_string_with_dots(self):
        assert _clp_to_int("49.990") == 49990

    def test_string_with_dollar(self):
        assert _clp_to_int("$49.990") == 49990

    def test_float_to_int(self):
        assert _clp_to_int(49990.0) == 49990

    def test_int_passthrough(self):
        assert _clp_to_int(49990) == 49990
