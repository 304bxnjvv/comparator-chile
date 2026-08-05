from pathlib import Path

from spikes.common.schema import PriceType
from spikes.paris.parsing import (
    _clp_to_int,
    canonicalize_paris_url,
    discover_product_urls,
    extract_paris_product_id,
    is_valid_paris_pdp_url,
    parse_product_page,
    parse_robots,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "paris"


def _read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestPdpUrlValidation:
    def test_numeric_id_detected(self):
        assert is_valid_paris_pdp_url(
            "https://www.paris.cl/extractor-de-leche-materna-manos-libres-blanco-bebesit-696599999.html"
        )

    def test_mk_id_detected(self):
        assert is_valid_paris_pdp_url(
            "https://www.paris.cl/extractor-leche-materna-doble-control-remoto-10-bolsas-MKKGBCLJBH.html"
        )

    def test_non_pdp_html_rejected(self):
        assert not is_valid_paris_pdp_url("https://www.paris.cl/extractor-info.html")

    def test_short_id_rejected(self):
        assert not is_valid_paris_pdp_url("https://www.paris.cl/product-12345.html")

    def test_no_dash_rejected(self):
        assert not is_valid_paris_pdp_url("https://www.paris.cl/product123456789.html")


class TestCanonicalizeUrl:
    def test_strips_query(self):
        assert (
            canonicalize_paris_url("https://www.paris.cl/product-696599999.html?utm=abc")
            == "https://www.paris.cl/product-696599999.html"
        )

    def test_strips_fragment(self):
        assert (
            canonicalize_paris_url("https://www.paris.cl/product-696599999.html#reviews")
            == "https://www.paris.cl/product-696599999.html"
        )


class TestExtractProductId:
    def test_numeric_id(self):
        assert (
            extract_paris_product_id("https://www.paris.cl/extractor-bebesit-696599999.html")
            == "696599999"
        )

    def test_mk_id(self):
        assert (
            extract_paris_product_id("https://www.paris.cl/extractor-MKKGBCLJBH.html")
            == "MKKGBCLJBH"
        )

    def test_no_id_returns_none(self):
        assert extract_paris_product_id("https://www.paris.cl/ninos/sillas/") is None


class TestDiscoverProductUrls:
    def test_discover_numeric_and_mk_urls(self):
        html = _read_fixture("list_extractors.html")
        urls = discover_product_urls(html, "https://www.paris.cl/listas/extractor-de-leche/")
        assert len(urls) >= 2
        for u in urls:
            assert is_valid_paris_pdp_url(u)

    def test_query_and_fragment_stripped(self):
        html = _read_fixture("list_extractors.html")
        urls = discover_product_urls(html, "https://www.paris.cl/listas/extractor-de-leche/")
        for u in urls:
            assert "?" not in u
            assert "#" not in u

    def test_duplicates_keep_first(self):
        html = _read_fixture("list_extractors.html")
        urls = discover_product_urls(html, "https://www.paris.cl/listas/extractor-de-leche/")
        assert len(urls) == len(set(urls))

    def test_non_pdp_links_excluded(self):
        html = _read_fixture("list_extractors.html")
        urls = discover_product_urls(html, "https://www.paris.cl/listas/extractor-de-leche/")
        for u in urls:
            assert "-info.html" not in u or not u.endswith("extractor-info.html")

    def test_max_two(self):
        html = _read_fixture("list_extractors.html")
        urls = discover_product_urls(html, "https://www.paris.cl/listas/extractor-de-leche/")
        assert len(urls) <= 2


class TestParseRobots:
    def test_sitemaps_extracted(self):
        text = _read_fixture("robots.txt")
        result = parse_robots(text)
        assert len(result.sitemaps) >= 1

    def test_disallowed_paths_extracted(self):
        text = _read_fixture("robots.txt")
        result = parse_robots(text)
        assert len(result.disallowed_paths) >= 1


class TestParseProductPage:
    def test_paris_seller_extracted(self):
        html = _read_fixture("product_paris_seller.html")
        result = parse_product_page(
            html, "https://www.paris.cl/silla-bebesit-730002999.html", "car_seats"
        )
        assert result.title is not None
        assert "Silla" in result.title.value
        assert result.brand is not None
        assert result.brand.value == "Bebesit"
        assert result.seller is not None
        assert "Paris" in result.seller.value
        assert result.store_code == "12345678"
        assert result.location_context is not None
        assert "Santiago" in result.location_context.value

    def test_marketplace_seller_extracted(self):
        html = _read_fixture("product_marketplace.html")
        result = parse_product_page(
            html, "https://www.paris.cl/extractor-MKKGBCLJBH.html", "extractors"
        )
        assert result.seller is not None
        assert "Marketplace" in result.seller.value

    def test_public_price_from_marketplace(self):
        html = _read_fixture("product_marketplace.html")
        result = parse_product_page(
            html, "https://www.paris.cl/extractor-MKKGBCLJBH.html", "extractors"
        )
        public_prices = [p for p in result.prices if p.type == PriceType.PUBLIC]
        assert len(public_prices) >= 1
        assert public_prices[0].amount_clp == 49990

    def test_card_price_with_label(self):
        html = _read_fixture("product_marketplace.html")
        result = parse_product_page(
            html, "https://www.paris.cl/extractor-MKKGBCLJBH.html", "extractors"
        )
        card_prices = [p for p in result.prices if p.type == PriceType.CARD]
        assert len(card_prices) >= 1
        assert card_prices[0].amount_clp == 39990
        assert card_prices[0].condition_label is not None

    def test_reference_price(self):
        html = _read_fixture("product_marketplace.html")
        result = parse_product_page(
            html, "https://www.paris.cl/extractor-MKKGBCLJBH.html", "extractors"
        )
        ref_prices = [p for p in result.prices if p.type == PriceType.REFERENCE]
        assert len(ref_prices) >= 1
        assert ref_prices[0].amount_clp == 59990

    def test_three_ambiguous_prices_remain_ambiguous(self):
        html = _read_fixture("product_multiple_prices.html")
        result = parse_product_page(
            html, "https://www.paris.cl/product-123456789.html", "extractors"
        )
        ambiguous = [p for p in result.prices if p.confidence == "ambiguous"]
        assert len(ambiguous) >= 1

    def test_missing_fields_warnings(self):
        html = _read_fixture("product_missing_fields.html")
        result = parse_product_page(
            html, "https://www.paris.cl/product-999999999.html", "extractors"
        )
        assert len(result.warnings) >= 1

    def test_missing_fields_ambiguous_price(self):
        html = _read_fixture("product_missing_fields.html")
        result = parse_product_page(
            html, "https://www.paris.cl/product-999999999.html", "extractors"
        )
        ambiguous = [p for p in result.prices if p.confidence == "ambiguous"]
        if ambiguous:
            assert ambiguous[0].type == PriceType.UNKNOWN

    def test_invalid_json_no_crash(self):
        html = "<html><script type='application/ld+json'>not json{{{</script></html>"
        result = parse_product_page(html, "https://www.paris.cl/product-999999999.html", "test")
        assert result is not None


class TestClpConversion:
    def test_string_with_dots(self):
        assert _clp_to_int("49.990") == 49990

    def test_string_with_dollar(self):
        assert _clp_to_int("$49.990") == 49990

    def test_float_to_int(self):
        assert _clp_to_int(49990.0) == 49990

    def test_int_passthrough(self):
        assert _clp_to_int(49990) == 49990
