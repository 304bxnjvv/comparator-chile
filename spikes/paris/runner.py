import sys
from datetime import UTC, datetime
from pathlib import Path

from spikes.common.http import (
    AllowlistRejectedError,
    BudgetExhaustedError,
    ForbiddenPathError,
    HttpClient,
    HttpPolicy,
    ProbeStoppedError,
    TooManyRedirectsError,
)
from spikes.common.reporting import generate_reports
from spikes.common.schema import (
    CategoryResult,
    CoverageReport,
    Decision,
    DiscoverySource,
    PriceClassificationCoverage,
    ProductFact,
    RobotsResult,
    RunInfo,
)
from spikes.paris.constants import (
    ALLOWED_HOST,
    ALLOWED_SCHEME,
    CANARY_CAR_SEAT_PARIS,
    CANARY_EXTRACTOR_PARIS,
    CAR_SEATS_URL,
    EXTRACTORS_URL,
    FORBIDDEN_PATH_PATTERNS,
    MAX_BODY_BYTES,
    MAX_HTTP_TRANSACTIONS,
    MAX_LOGICAL_REQUESTS,
    MAX_REDIRECTS_TOTAL,
    RETAILER_KEY,
    ROBOTS_URL,
    USER_AGENT,
)
from spikes.paris.parsing import (
    canonicalize_paris_url,
    discover_product_urls,
    is_valid_paris_pdp_url,
    parse_product_page,
    parse_robots,
)


def _make_policy(delay: float, timeout: float) -> HttpPolicy:
    return HttpPolicy(
        user_agent=USER_AGENT,
        allowed_scheme=ALLOWED_SCHEME,
        allowed_host=ALLOWED_HOST,
        forbidden_path_prefixes=FORBIDDEN_PATH_PATTERNS,
        delay_seconds=delay,
        timeout_seconds=timeout,
        max_body_bytes=MAX_BODY_BYTES,
        max_logical_requests=MAX_LOGICAL_REQUESTS,
        max_http_transactions=MAX_HTTP_TRANSACTIONS,
        max_redirects_total=MAX_REDIRECTS_TOTAL,
    )


def run(args) -> int:
    mode = "live" if args.live else "dry_run"
    started_at = datetime.now(UTC)

    if not args.live:
        print("Error: --live flag is required to contact Paris.cl.", file=sys.stderr)
        print("This spike does not generate reports without live network access.", file=sys.stderr)
        return 1

    policy = _make_policy(args.delay_seconds, args.timeout_seconds)

    try:
        client = HttpClient(
            live=True,
            policy=policy,
            delay=args.delay_seconds,
            timeout=args.timeout_seconds,
        )
    except RuntimeError:
        print("HTTP client requires --live flag", file=sys.stderr)
        return 1

    discovery_sources: list[DiscoverySource] = []
    all_products: list[ProductFact] = []
    robots_result: RobotsResult | None = None
    status_counts: dict[str, int] = {}

    def _count_status(code: int) -> None:
        key = str(code)
        status_counts[key] = status_counts.get(key, 0) + 1

    try:
        # Step 1: Fetch robots.txt
        try:
            result = client.fetch(ROBOTS_URL, "robots_txt")
            _count_status(result.status_code)
            robots_parsed = parse_robots(result.body_bytes.decode("utf-8", errors="replace"))
            robots_parsed.requested_url = result.requested_url
            robots_parsed.final_url = result.final_url
            robots_parsed.http_status = result.status_code
            robots_parsed.content_type = result.content_type
            robots_parsed.body_sha256 = result.body_sha256
            robots_result = robots_parsed
        except (AllowlistRejectedError, ForbiddenPathError, TooManyRedirectsError) as e:
            print(f"Robots check failed: {e}", file=sys.stderr)
            robots_result = RobotsResult(
                requested_url=ROBOTS_URL,
                final_url=ROBOTS_URL,
                http_status=0,
                content_type=None,
                body_sha256="",
                allowed=False,
                warnings=[str(e)],
            )
            _finish_and_report(
                robots_result=robots_result,
                categories=[],
                products=all_products,
                discovery_sources=discovery_sources,
                decision=Decision.STOP_HTTP,
                json_path=args.json_output,
                md_path=args.markdown_output,
                mode=mode,
                started_at=started_at,
                delay=args.delay_seconds,
                timeout=args.timeout_seconds,
                transactions=client.transactions_attempted,
                status_counts=status_counts,
                stop_reason=str(e),
                policy=policy,
            )
            return 1

        # Step 2: Process discovery sources
        sources = [
            ("car_seats", CAR_SEATS_URL, CANARY_CAR_SEAT_PARIS),
            ("extractors", EXTRACTORS_URL, CANARY_EXTRACTOR_PARIS),
        ]

        for source_kind, source_url, canary_url in sources:
            if client.logical_completed >= MAX_LOGICAL_REQUESTS:
                break
            try:
                ds, products = _process_discovery_source(
                    client,
                    source_kind,
                    source_url,
                    canary_url,
                    args.products_per_category,
                    robots_result,
                )
                _count_status(ds.status_code)
                discovery_sources.append(ds)
                all_products.extend(products)
            except ProbeStoppedError as e:
                print(f"Probe stopped at {source_kind}: {e}", file=sys.stderr)
                ds = DiscoverySource(
                    kind=source_kind,
                    requested_url=source_url,
                    final_url=source_url,
                    status_code=0,
                    canonical_url=None,
                    useful_for_expected_category="unknown",
                    product_urls_discovered=0,
                    product_urls_used=0,
                    rejected_link_counts_by_reason={},
                    warnings=[str(e)],
                    products=[],
                )
                discovery_sources.append(ds)
                break
            except BudgetExhaustedError:
                print(f"Budget exhausted at {source_kind}", file=sys.stderr)
                break

        # Step 3: Coverage
        coverage = _build_coverage(all_products)

        # Step 4: Price classification coverage
        pcc = _build_price_classification_coverage(all_products)

        # Step 5: Decision
        decision = _compute_decision(robots_result, discovery_sources, all_products)

        # Step 6: Reports
        finished_at = datetime.now(UTC)

        run_info = RunInfo(
            mode=mode,
            started_at_utc=started_at,
            finished_at_utc=finished_at,
            user_agent=USER_AGENT,
            delay_seconds=args.delay_seconds,
            timeout_seconds=args.timeout_seconds,
            logical_request_limit=MAX_LOGICAL_REQUESTS,
            transaction_limit=MAX_HTTP_TRANSACTIONS,
            transactions_attempted=client.transactions_attempted,
            status_counts=status_counts,
            stop_reason=client.stop_reason,
            raw_bodies_persisted=False,
        )

        json_path = Path(args.json_output)
        md_path = Path(args.markdown_output)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.parent.mkdir(parents=True, exist_ok=True)

        generate_reports(
            run_info,
            robots_result,
            _ds_to_categories(discovery_sources),
            all_products,
            coverage,
            decision,
            str(json_path),
            str(md_path),
            retailer_key=RETAILER_KEY,
            title="MP-03 — Spike HTTP Paris Chile",
            discovery_sources=discovery_sources,
            price_classification_coverage=pcc,
        )

        print(f"Reports written to {json_path} and {md_path}")
        return 0

    except ProbeStoppedError as e:
        _finish_and_report(
            robots_result=robots_result,
            categories=[],
            products=all_products,
            discovery_sources=discovery_sources,
            decision=Decision.STOP_HTTP,
            json_path=args.json_output,
            md_path=args.markdown_output,
            mode=mode,
            started_at=started_at,
            delay=args.delay_seconds,
            timeout=args.timeout_seconds,
            transactions=client.transactions_attempted,
            status_counts=status_counts,
            stop_reason=str(e),
            policy=policy,
        )
        return 1
    except BudgetExhaustedError:
        _finish_and_report(
            robots_result=robots_result,
            categories=[],
            products=all_products,
            discovery_sources=discovery_sources,
            decision=Decision.ADJUST_HTTP,
            json_path=args.json_output,
            md_path=args.markdown_output,
            mode=mode,
            started_at=started_at,
            delay=args.delay_seconds,
            timeout=args.timeout_seconds,
            transactions=client.transactions_attempted,
            status_counts=status_counts,
            stop_reason="budget_exhausted",
            policy=policy,
        )
        return 1


def _process_discovery_source(
    client: HttpClient,
    kind: str,
    source_url: str,
    canary_url: str,
    max_products: int,
    robots_result: RobotsResult | None,
) -> tuple[DiscoverySource, list[ProductFact]]:
    from urllib.robotparser import RobotFileParser

    rejected_counts: dict[str, int] = {}
    warnings: list[str] = []
    products: list[ProductFact] = []

    try:
        result = client.fetch(source_url, f"discovery_{kind}")
        html = result.body_bytes.decode("utf-8", errors="replace")

        # Discover PDP URLs
        product_urls = discover_product_urls(html, source_url)

        # Track non-PDP links for reporting
        soup = __import__("bs4").BeautifulSoup(html, "html.parser")
        for link in soup.find_all("a", href=True):
            raw = link["href"]
            from urllib.parse import urljoin as _urljoin

            resolved = _urljoin(source_url, raw)
            if resolved.endswith(".html") and not is_valid_paris_pdp_url(resolved):
                rejected_counts["non_pdp_pattern"] = rejected_counts.get("non_pdp_pattern", 0) + 1

        # Filter by robots
        if robots_result and robots_result.allowed:
            rp = RobotFileParser()
            rp.parse(
                "User-agent: *\n"
                + "\n".join(f"Disallow: {p}" for p in robots_result.disallowed_paths)
            )
            product_urls = [u for u in product_urls if rp.can_fetch("*", u)]

        product_urls_discovered = len(product_urls)
        product_urls_used = 0

        # Determine if useful for expected category
        useful = "unknown"
        if (kind == "car_seats" and product_urls_discovered > 0) or (
            kind == "extractors" and product_urls_discovered > 0
        ):
            useful = "true"
        elif product_urls_discovered == 0:
            useful = "false"

        # Fill discovered products
        for purl in product_urls[:max_products]:
            if client.logical_completed >= MAX_LOGICAL_REQUESTS:
                break
            try:
                presult = client.fetch(purl, f"product_{kind}")
                phtml = presult.body_bytes.decode("utf-8", errors="replace")
                pfact = parse_product_page(
                    phtml, presult.final_url, kind, discovery_source="category_html"
                )
                products.append(pfact)
                product_urls_used += 1
            except (ProbeStoppedError, BudgetExhaustedError):
                raise
            except Exception as e:
                pfact = ProductFact(
                    category_key=kind,
                    requested_url=purl,
                    final_url=purl,
                    canonical_url=canonicalize_paris_url(purl),
                    external_product_id=None,
                    store_code=None,
                    title=None,
                    brand=None,
                    model=None,
                    seller=None,
                    condition=None,
                    image_url=None,
                    stock=None,
                    declared_discount_percent=None,
                    warnings=[f"Product page parse error: {e}"],
                )
                products.append(pfact)
                product_urls_used += 1

        # Fill remaining slots with canary
        remaining = max_products - product_urls_used
        if remaining > 0 and client.logical_completed < MAX_LOGICAL_REQUESTS:
            try:
                presult = client.fetch(canary_url, f"canary_{kind}")
                phtml = presult.body_bytes.decode("utf-8", errors="replace")
                pfact = parse_product_page(
                    phtml, presult.final_url, kind, discovery_source="canary"
                )
                products.append(pfact)
                product_urls_used += 1
            except (ProbeStoppedError, BudgetExhaustedError):
                raise
            except Exception as e:
                warnings.append(f"Canary {canary_url} failed: {e}")

        ds = DiscoverySource(
            kind=kind,
            requested_url=result.requested_url,
            final_url=result.final_url,
            status_code=result.status_code,
            canonical_url=None,
            useful_for_expected_category=useful,
            product_urls_discovered=product_urls_discovered,
            product_urls_used=len(products),
            rejected_link_counts_by_reason=rejected_counts,
            warnings=warnings,
            products=products,
        )
        return ds, products

    except (ProbeStoppedError, BudgetExhaustedError):
        raise
    except Exception as e:
        ds = DiscoverySource(
            kind=kind,
            requested_url=source_url,
            final_url=source_url,
            status_code=0,
            canonical_url=None,
            useful_for_expected_category="unknown",
            product_urls_discovered=0,
            product_urls_used=0,
            rejected_link_counts_by_reason={},
            warnings=[str(e)],
            products=[],
        )
        return ds, []


def _build_coverage(products: list[ProductFact]) -> CoverageReport:
    c = CoverageReport()
    c.total_products = len(products)

    for p in products:
        if p.title:
            c.with_title += 1
        if p.brand:
            c.with_brand += 1
        if p.model:
            c.with_model += 1
        if p.seller:
            c.with_seller += 1
        if p.condition:
            c.with_condition += 1
        if p.image_url:
            c.with_image_url += 1
        if p.stock:
            c.with_stock += 1
        if p.declared_discount_percent:
            c.with_discount += 1
        if p.external_product_id:
            c.with_external_product_id += 1
        if p.store_code:
            c.with_store_code += 1
        if p.location_context:
            c.with_location_context += 1

        for pc in p.prices:
            if pc.type.value == "public":
                c.with_public_price += 1
            elif pc.type.value == "card":
                c.with_card_price += 1
            elif pc.type.value == "reference":
                c.with_reference_price += 1

        if p.discovery_source == "canary":
            c.products_from_canary += 1
        c.products_discovered += 1

        c.total_warnings += len(p.warnings)

    return c


def _build_price_classification_coverage(
    products: list[ProductFact],
) -> PriceClassificationCoverage:
    pcc = PriceClassificationCoverage()
    for p in products:
        if p.prices:
            pcc.products_with_any_price += 1
        if any(pc.type.value == "public" for pc in p.prices):
            pcc.products_with_explicit_public_price += 1
        if any(pc.type.value == "card" for pc in p.prices):
            pcc.products_with_explicit_card_price += 1
        if any(pc.type.value == "reference" for pc in p.prices):
            pcc.products_with_explicit_reference_price += 1
        types_found = {pc.type.value for pc in p.prices}
        if len(types_found) >= 2:
            pcc.products_with_multiple_price_types += 1
        pcc.ambiguous_price_candidates += sum(1 for pc in p.prices if pc.confidence == "ambiguous")
        pcc.prices_with_explicit_condition_label += sum(
            1 for pc in p.prices if pc.condition_label is not None
        )
        pcc.prices_with_declared_discount_percent += sum(
            1 for pc in p.prices if pc.declared_discount_percent is not None
        )
    return pcc


def _compute_decision(
    robots_result: RobotsResult | None,
    discovery_sources: list[DiscoverySource],
    products: list[ProductFact],
) -> Decision:
    if robots_result is None or not robots_result.allowed:
        return Decision.STOP_HTTP

    if not discovery_sources or not products:
        return Decision.ADJUST_HTTP

    # Check if we have at least one source that's useful with discovered (non-canary) PDPs
    has_discovered = any(
        p.discovery_source != "canary" and p.title and p.external_product_id and p.seller
        for p in products
    )
    has_multi_price = any(len({pc.type.value for pc in p.prices}) >= 2 for p in products)
    sources_useful = all(
        ds.useful_for_expected_category in ("true", "unknown") for ds in discovery_sources
    )

    if has_discovered and sources_useful:
        if has_multi_price:
            return Decision.GO_HTTP
        return Decision.ADJUST_HTTP

    # Check for canary-only data
    all_canary = all(p.discovery_source == "canary" for p in products)
    if all_canary:
        return Decision.ADJUST_HTTP

    return Decision.ADJUST_HTTP


def _ds_to_categories(discovery_sources: list[DiscoverySource]) -> list[CategoryResult]:
    categories = []
    for ds in discovery_sources:
        categories.append(
            CategoryResult(
                requested_url=ds.requested_url,
                final_url=ds.final_url,
                http_status=ds.status_code,
                body_sha256="",
                product_urls_discovered=ds.product_urls_discovered,
                product_urls_used=ds.product_urls_used,
                products=ds.products,
                warnings=ds.warnings,
            )
        )
    return categories


def _finish_and_report(
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
    discovery_sources: list[DiscoverySource],
    decision: Decision,
    json_path: str,
    md_path: str,
    mode: str,
    started_at: datetime,
    delay: float,
    timeout: float,
    transactions: int,
    status_counts: dict[str, int],
    stop_reason: str,
    policy: HttpPolicy,
) -> None:
    coverage = _build_coverage(products)
    pcc = _build_price_classification_coverage(products)
    finished_at = datetime.now(UTC)

    ri = RunInfo(
        mode=mode,
        started_at_utc=started_at,
        finished_at_utc=finished_at,
        user_agent=policy.user_agent,
        delay_seconds=delay,
        timeout_seconds=timeout,
        logical_request_limit=policy.max_logical_requests,
        transaction_limit=policy.max_http_transactions,
        transactions_attempted=transactions,
        status_counts=status_counts,
        stop_reason=stop_reason,
        raw_bodies_persisted=False,
    )

    jp = Path(json_path)
    mp = Path(md_path)
    jp.parent.mkdir(parents=True, exist_ok=True)
    mp.parent.mkdir(parents=True, exist_ok=True)

    generate_reports(
        ri,
        robots_result,
        categories,
        products,
        coverage,
        decision,
        str(jp),
        str(mp),
        retailer_key=RETAILER_KEY,
        title="MP-03 — Spike HTTP Paris Chile",
        discovery_sources=discovery_sources,
        price_classification_coverage=pcc,
    )
