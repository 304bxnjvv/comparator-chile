import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from spikes.common.schema import (
    Fact,
    PriceCandidate,
    PriceType,
    ProductFact,
    RobotsResult,
)
from spikes.paris.constants import MAX_PRODUCTS_PER_CATEGORY

# PDP URL pattern: path ending in -(6+ digits or MK+6+ alphanumeric).html
_PDP_PATTERN = re.compile(r"-(?:\d{6,}|MK[A-Z0-9]{6,})\.html$")


def is_valid_paris_pdp_url(url: str) -> bool:
    parsed = urlparse(url)
    return bool(_PDP_PATTERN.search(parsed.path))


def canonicalize_paris_url(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(query="", fragment="").geturl()


def extract_paris_product_id(url: str) -> str | None:
    match = re.search(r"-(?:\d{6,}|MK[A-Z0-9]{6,})\.html$", url)
    if match:
        raw = match.group()
        return raw[1:].replace(".html", "")
    return None


def discover_product_urls(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    seen: set[str] = set()
    result: list[str] = []

    for link in soup.find_all("a", href=True):
        raw = link["href"]
        resolved = urljoin(base_url, raw)

        if not is_valid_paris_pdp_url(resolved):
            continue

        canonical = canonicalize_paris_url(resolved)
        if canonical in seen:
            continue
        seen.add(canonical)
        result.append(canonical)
        if len(result) >= MAX_PRODUCTS_PER_CATEGORY:
            break

    return result


def parse_robots(text: str) -> RobotsResult:
    from urllib.robotparser import RobotFileParser

    rp = RobotFileParser()
    rp.parse(text.splitlines())

    sitemaps: list[str] = []
    disallowed: list[str] = []
    warnings: list[str] = []

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("sitemap:"):
            sitemaps.append(stripped.split(":", 1)[1].strip())
        if stripped.lower().startswith("disallow:"):
            path = stripped.split(":", 1)[1].strip()
            if path:
                disallowed.append(path)

    return RobotsResult(
        requested_url="",
        final_url="",
        http_status=200,
        content_type="text/plain",
        body_sha256="",
        allowed=True,
        sitemaps=sitemaps,
        disallowed_paths=disallowed,
        warnings=warnings,
    )


def parse_product_page(
    html: str, url: str, category_key: str, discovery_source: str = "category_html"
) -> ProductFact:
    soup = BeautifulSoup(html, "html.parser")
    warnings: list[str] = []

    title = _extract_title(soup)
    brand = _extract_brand(soup)
    model = _extract_model(soup)
    seller = _extract_seller(soup)
    condition = _extract_condition(soup)
    image_url = _extract_image_url(soup)
    stock = _extract_stock(soup)
    discount = _extract_discount(soup)
    location = _extract_location(soup)
    prices = extract_prices(soup, warnings)

    if title is None:
        warnings.append("Missing title")
    if brand is None:
        warnings.append("Missing brand")
    if seller is None:
        warnings.append("Missing seller")
    if stock is None:
        warnings.append("Missing stock indicator")

    product_id = extract_paris_product_id(url)
    canonical = canonicalize_paris_url(url)

    return ProductFact(
        category_key=category_key,
        requested_url=url,
        final_url=url,
        canonical_url=canonical,
        external_product_id=product_id,
        store_code=_extract_sku(soup),
        title=title,
        brand=brand,
        model=model,
        seller=seller,
        condition=condition,
        image_url=image_url,
        stock=stock,
        declared_discount_percent=discount,
        prices=prices,
        warnings=warnings,
        discovery_source=discovery_source,
        location_context=location,
    )


def extract_prices(soup: BeautifulSoup, warnings: list[str] | None = None) -> list[PriceCandidate]:
    if warnings is None:
        warnings = []
    candidates: list[PriceCandidate] = []

    _extract_json_ld_prices(soup, candidates, warnings)
    _extract_meta_prices(soup, candidates)
    _extract_visible_prices(soup, candidates)
    _extract_discount_percent(soup, candidates)

    # Deduplicate: keep first occurrence of each amount+type combo
    seen: set[tuple[int, str]] = set()
    deduped: list[PriceCandidate] = []
    for c in candidates:
        key = (c.amount_clp, c.type.value)
        if key not in seen:
            seen.add(key)
            deduped.append(c)

    return deduped[:10]


def _extract_json_ld_prices(
    soup: BeautifulSoup, candidates: list[PriceCandidate], warnings: list[str]
) -> None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            warnings.append("JSON-LD parse error")
            continue

        items: list[dict] = []
        if isinstance(data, dict) and "@graph" in data:
            items = data["@graph"]
        elif isinstance(data, list):
            items = data
        else:
            items = [data]

        for item in items:
            if not isinstance(item, dict):
                continue
            offers = item.get("offers")
            if not offers:
                continue
            if isinstance(offers, dict):
                offers = [offers]
            for offer in offers:
                if not isinstance(offer, dict):
                    continue
                price = offer.get("price")
                currency = offer.get("priceCurrency", "")
                if price is None or "CLP" not in str(currency).upper():
                    continue
                try:
                    amount = _clp_to_int(price)
                except (ValueError, TypeError):
                    continue

                ptype = _classify_price_from_json_ld(offer)
                cand = PriceCandidate(
                    type=ptype,
                    amount_clp=amount,
                    condition_label=offer.get("name") or offer.get("description"),
                    source="json_ld",
                    confidence="explicit",
                )
                candidates.append(cand)

        # Also extract from Product nodes with nested offers
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("@type") == "Product":
                offers = item.get("offers")
                if isinstance(offers, dict):
                    offers = [offers]
                if isinstance(offers, list):
                    for offer in offers:
                        if not isinstance(offer, dict):
                            continue
                        price = offer.get("price")
                        currency = offer.get("priceCurrency", "")
                        if price is None or "CLP" not in str(currency).upper():
                            continue
                        try:
                            amount = _clp_to_int(price)
                        except (ValueError, TypeError):
                            continue
                        ptype = _classify_price_from_json_ld(offer)
                        candidates.append(
                            PriceCandidate(
                                type=ptype,
                                amount_clp=amount,
                                condition_label=offer.get("name") or offer.get("description"),
                                source="json_ld",
                                confidence="explicit",
                            )
                        )


def _classify_price_from_json_ld(offer: dict) -> PriceType:
    price_type_str = str(offer.get("priceType", offer.get("@type", ""))).lower()
    name_str = str(offer.get("name", "")).lower()
    desc_str = str(offer.get("description", "")).lower()
    combined = price_type_str + " " + name_str + " " + desc_str

    if "sale" in price_type_str or "public" in price_type_str:
        return PriceType.PUBLIC
    if "reference" in combined or "list" in price_type_str or "precio referencia" in combined:
        return PriceType.REFERENCE
    if any(w in combined for w in ["cencosud", "visa", "master", "tarjeta", "card"]):
        return PriceType.CARD
    if "member" in price_type_str:
        return PriceType.MEMBERSHIP
    return PriceType.PUBLIC


def _extract_meta_prices(soup: BeautifulSoup, candidates: list[PriceCandidate]) -> None:
    for meta in soup.find_all("meta", attrs={"itemprop": "price"}):
        content = meta.get("content", "")
        try:
            amount = _clp_to_int(content)
        except (ValueError, TypeError):
            continue
        candidates.append(
            PriceCandidate(
                type=PriceType.PUBLIC,
                amount_clp=amount,
                condition_label=None,
                source="meta",
                confidence="explicit",
            )
        )


def _extract_visible_prices(
    soup: BeautifulSoup,
    candidates: list[PriceCandidate],
) -> None:
    # Look for elements with price-related classes or data attributes
    price_elements = soup.find_all(attrs={"data-price": True})

    if not price_elements:
        price_elements = soup.find_all(class_=re.compile(r"price|precio|Price|Precio"))

    for elem in price_elements:
        text = elem.get_text(strip=True)
        if not text:
            continue

        data_price = elem.get("data-price", "")
        if data_price:
            try:
                amount = _clp_to_int(data_price)
            except (ValueError, TypeError):
                continue
        else:
            amount = _extract_number_from_text(text)
            if amount is None:
                continue

        ptype = _classify_visible_price(elem, text)
        label = _find_price_label(elem)

        candidates.append(
            PriceCandidate(
                type=ptype,
                amount_clp=amount,
                condition_label=label,
                source="visible_html",
                confidence="explicit" if ptype != PriceType.UNKNOWN else "ambiguous",
            )
        )

    # Fallback: look for any number that looks like a price
    if not candidates:
        amounts = _find_standalone_prices(text=soup.get_text())
        for amount in amounts:
            candidates.append(
                PriceCandidate(
                    type=PriceType.UNKNOWN,
                    amount_clp=amount,
                    condition_label=None,
                    source="visible_html",
                    confidence="ambiguous",
                )
            )


def _classify_visible_price(elem, text: str) -> PriceType:
    text_lower = text.lower()
    parent_text = elem.parent.get_text(strip=True).lower() if elem.parent else ""

    combined = text_lower + " " + parent_text

    if any(w in combined for w in ["internet", "normal", "precio internet", "precio normal"]):
        return PriceType.PUBLIC
    if any(
        w in combined
        for w in ["referencia", "reference", "antes", "precio lista", "precio referencia"]
    ):
        return PriceType.REFERENCE
    if any(
        w in combined for w in ["tarjeta", "cencosud", "visa", "master", "cmr", "banco", "card"]
    ):
        return PriceType.CARD
    if any(w in combined for w in ["socio", "club", "miembro"]):
        return PriceType.MEMBERSHIP
    if any(w in combined for w in ["cupon", "cupón", "coupon"]):
        return PriceType.COUPON

    classes = " ".join(elem.get("class", []))
    if any(w in classes for w in ["card", "tarjeta", "cmr"]):
        return PriceType.CARD
    if any(w in classes for w in ["internet", "normal", "public"]):
        return PriceType.PUBLIC

    return PriceType.UNKNOWN


def _find_price_label(elem) -> str | None:
    parent = elem.parent
    if parent:
        parent_text = parent.get_text(strip=True)
        if len(parent_text) <= 160:
            return parent_text
    elem_text = elem.get_text(strip=True)
    if len(elem_text) <= 160:
        return elem_text
    return None


def _extract_number_from_text(text: str) -> int | None:
    cleaned = re.sub(r"[^\d]", "", text)
    if cleaned:
        try:
            return int(cleaned)
        except ValueError:
            pass
    return None


def _find_standalone_prices(text: str) -> list[int]:
    pattern = r"\$[\d.,]+\b"
    matches = re.findall(pattern, text)
    result: list[int] = []
    seen: set[int] = set()
    for m in matches:
        cleaned = re.sub(r"[^\d]", "", m)
        if cleaned:
            try:
                val = int(cleaned)
                if val > 0 and val not in seen:
                    seen.add(val)
                    result.append(val)
            except ValueError:
                pass
    return result


def _extract_discount_percent(soup: BeautifulSoup, candidates: list[PriceCandidate]) -> None:
    for elem in soup.find_all(class_=re.compile(r"discount|descuento|badge", re.IGNORECASE)):
        text = elem.get_text(strip=True)
        match = re.search(r"(\d{1,3})\s*%", text)
        if match:
            pct = int(match.group(1))
            if 1 <= pct <= 100:
                # Associate with the lowest-price candidate
                if candidates:
                    cheapest = min(candidates, key=lambda c: c.amount_clp)
                    cheapest.declared_discount_percent = pct
                return

    for elem in soup.find_all(
        string=re.compile(r"(\d{1,3})\s*%\s*(?:dto|descuento)", re.IGNORECASE)
    ):
        match = re.search(r"(\d{1,3})\s*%", elem.strip())
        if match:
            pct = int(match.group(1))
            if 1 <= pct <= 100 and candidates:
                cheapest = min(candidates, key=lambda c: c.amount_clp)
                cheapest.declared_discount_percent = pct
                return


def _clp_to_int(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    cleaned = re.sub(r"[^\d]", "", str(value))
    if not cleaned:
        raise ValueError(f"Cannot convert {value!r} to int")
    return int(cleaned)


def _extract_title(soup: BeautifulSoup) -> Fact | None:
    # JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                return Fact(value=item["name"], source="json_ld", confidence="explicit")

    # Meta
    meta = soup.find("meta", attrs={"property": "og:title"})
    if meta and meta.get("content"):
        return Fact(value=meta["content"], source="meta", confidence="explicit")

    # Visible
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        return Fact(value=h1.get_text(strip=True), source="visible_html", confidence="explicit")

    return None


def _extract_brand(soup: BeautifulSoup) -> Fact | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("brand"):
                brand = item["brand"]
                val = brand.get("name", str(brand)) if isinstance(brand, dict) else str(brand)
                return Fact(value=val, source="json_ld", confidence="explicit")

    meta = soup.find("meta", attrs={"property": "product:brand"})
    if meta and meta.get("content"):
        return Fact(value=meta["content"], source="meta", confidence="explicit")

    return None


def _extract_model(soup: BeautifulSoup) -> Fact | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("model"):
                return Fact(value=str(item["model"]), source="json_ld", confidence="explicit")
    return None


def _extract_seller(soup: BeautifulSoup) -> Fact | None:
    # JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("offers"):
                offers = item["offers"]
                if isinstance(offers, dict):
                    offers = [offers]
                for offer in offers:
                    if isinstance(offer, dict) and offer.get("seller"):
                        seller = offer["seller"]
                        if isinstance(seller, dict):
                            val = seller.get("name", str(seller))
                        else:
                            val = str(seller)
                        return Fact(value=val, source="json_ld", confidence="explicit")

    # Visible: "Vendido por" pattern
    for elem in soup.find_all(string=re.compile(r"Vendido\s+por", re.IGNORECASE)):
        parent = elem.parent
        if parent:
            text = parent.get_text(strip=True)
            match = re.search(r"Vendido\s+por\s+(.+)", text, re.IGNORECASE)
            if match:
                return Fact(
                    value=match.group(1).strip(),
                    source="visible_html",
                    confidence="explicit",
                )

    return None


def _extract_condition(soup: BeautifulSoup) -> Fact | None:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("offers"):
                offers = item["offers"]
                if isinstance(offers, dict):
                    offers = [offers]
                for offer in offers:
                    if isinstance(offer, dict) and offer.get("itemCondition"):
                        return Fact(
                            value=str(offer["itemCondition"]),
                            source="json_ld",
                            confidence="explicit",
                        )
    return None


def _extract_image_url(soup: BeautifulSoup) -> Fact | None:
    # JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("image"):
                img = item["image"]
                if isinstance(img, list):
                    img = img[0] if img else None
                if img and isinstance(img, str):
                    return Fact(value=img, source="json_ld", confidence="explicit")

    # Meta og:image
    meta = soup.find("meta", attrs={"property": "og:image"})
    if meta and meta.get("content"):
        return Fact(value=meta["content"], source="meta", confidence="explicit")

    # Visible img tag
    img_tag = soup.find("img", class_=re.compile(r"product|gallery", re.IGNORECASE))
    if img_tag and img_tag.get("src"):
        return Fact(value=img_tag["src"], source="visible_html", confidence="explicit")

    return None


def _extract_stock(soup: BeautifulSoup) -> Fact | None:
    # JSON-LD
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for item in items:
            if isinstance(item, dict) and item.get("offers"):
                offers = item["offers"]
                if isinstance(offers, dict):
                    offers = [offers]
                for offer in offers:
                    if isinstance(offer, dict) and offer.get("availability"):
                        url_val = str(offer["availability"])
                        if "instock" in url_val.lower() or "in_stock" in url_val.lower():
                            return Fact(value="in_stock", source="json_ld", confidence="explicit")
                        if "outofstock" in url_val.lower() or "out_of_stock" in url_val.lower():
                            return Fact(
                                value="out_of_stock", source="json_ld", confidence="explicit"
                            )

    # Visible
    for elem in soup.find_all(string=re.compile(r"Disponible|Agotado|Stock", re.IGNORECASE)):
        text = elem.strip().lower()
        if "disponible" in text:
            return Fact(value="in_stock", source="visible_html", confidence="explicit")
        if "agotado" in text:
            return Fact(value="out_of_stock", source="visible_html", confidence="explicit")

    return None


def _extract_discount(soup: BeautifulSoup) -> Fact | None:
    for elem in soup.find_all(class_=re.compile(r"discount|descuento|badge", re.IGNORECASE)):
        text = elem.get_text(strip=True)
        match = re.search(r"(\d+)\s*%", text)
        if match:
            return Fact(
                value=match.group(1) + "%",
                source="visible_html",
                confidence="explicit",
            )

    for elem in soup.find_all(string=re.compile(r"(\d+)\s*%\s*(?:dto|descuento)", re.IGNORECASE)):
        match = re.search(r"(\d+)\s*%", elem.strip())
        if match:
            return Fact(
                value=match.group(1) + "%",
                source="visible_html",
                confidence="explicit",
            )

    return None


def _extract_sku(soup: BeautifulSoup) -> str | None:
    for elem in soup.find_all(string=re.compile(r"SKU\s*:\s*(\S+)", re.IGNORECASE)):
        match = re.search(r"SKU\s*:\s*(\S+)", elem.strip(), re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def _extract_location(soup: BeautifulSoup) -> Fact | None:
    # Look for visible comuna/region patterns
    for elem in soup.find_all(
        string=re.compile(
            r"(?:Santiago|Viña|Valparaíso|Concepción|Antofagasta|Temuco|Rancagua)", re.IGNORECASE
        )
    ):
        text = elem.strip()
        if len(text) <= 160:
            return Fact(value=text, source="visible_html", confidence="explicit")
    return None
