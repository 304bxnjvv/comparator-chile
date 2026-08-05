import sys
from datetime import UTC, datetime
from pathlib import Path

from spikes.falabella.constants import (
    ALLOWED_HOST,
    ALLOWED_SCHEME,
    CATEGORY_URLS,
    FORBIDDEN_PATH_PATTERNS,
    MAX_BODY_BYTES,
    MAX_HTTP_TRANSACTIONS,
    MAX_LOGICAL_REQUESTS,
    MAX_REDIRECTS_TOTAL,
    ROBOTS_URL,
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
from spikes.falabella.parsing import (
    discover_product_urls,
    parse_product_page,
    parse_robots,
)
from spikes.falabella.reporting import generate_reports
from spikes.falabella.schema import (
    CategoryResult,
    CoverageReport,
    Decision,
    ProductFact,
    RobotsResult,
    RunInfo,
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
        print("Error: --live flag is required to contact Falabella.", file=sys.stderr)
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

    categories: list[CategoryResult] = []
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
                run_info=None,
                robots_result=robots_result,
                categories=categories,
                products=all_products,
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
                logical_completed=client.logical_completed,
                policy=policy,
            )
            return 1

        # Step 2: For each category
        for cat_url in CATEGORY_URLS:
            if client.logical_completed >= MAX_LOGICAL_REQUESTS:
                break

            try:
                cat_result = _process_category(
                    client, cat_url, robots_result, args.products_per_category
                )
                _count_status(cat_result.http_status)
                categories.append(cat_result)
                all_products.extend(cat_result.products)
            except ProbeStoppedError as e:
                print(f"Probe stopped: {e}", file=sys.stderr)
                categories.append(
                    CategoryResult(
                        requested_url=cat_url,
                        final_url=cat_url,
                        http_status=0,
                        body_sha256="",
                        product_urls_discovered=0,
                        product_urls_used=0,
                        warnings=[str(e)],
                    )
                )
                break
            except BudgetExhaustedError:
                print(f"Budget exhausted at category {cat_url}", file=sys.stderr)
                break

        # Step 3: Coverage
        coverage = _build_coverage(all_products)

        # Step 4: Decision
        decision = _compute_decision(robots_result, categories, all_products)

        # Step 5: Reports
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
            categories,
            all_products,
            coverage,
            decision,
            str(json_path),
            str(md_path),
        )

        print(f"Reports written to {json_path} and {md_path}")
        return 0

    except ProbeStoppedError as e:
        _finish_and_report(
            run_info=None,
            robots_result=robots_result,
            categories=categories,
            products=all_products,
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
            logical_completed=client.logical_completed,
            policy=policy,
        )
        return 1
    except BudgetExhaustedError:
        _finish_and_report(
            run_info=None,
            robots_result=robots_result,
            categories=categories,
            products=all_products,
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
            logical_completed=client.logical_completed,
            policy=policy,
        )
        return 1


def _process_category(
    client: HttpClient,
    cat_url: str,
    robots_result: RobotsResult | None,
    max_products: int,
) -> CategoryResult:
    from urllib.robotparser import RobotFileParser

    cat_key = cat_url.split("/")[-1] if "/" in cat_url else cat_url

    result = client.fetch(cat_url, f"category_{cat_key}")

    html = result.body_bytes.decode("utf-8", errors="replace")
    product_urls = discover_product_urls(html, cat_url)

    # Filter by robots
    if robots_result and robots_result.allowed:
        rp = RobotFileParser()
        rp.parse(
            "User-agent: *\n"
            + "\n".join(f"Disallow: {p}" for p in robots_result.disallowed_paths)
            + "\n"
            + "\n".join("Allow: /falabella-cl/product/\n")
        )
        product_urls = [u for u in product_urls if rp.can_fetch("*", u)]

    products: list[ProductFact] = []
    for purl in product_urls[:max_products]:
        if client.logical_completed >= MAX_LOGICAL_REQUESTS:
            break
        try:
            presult = client.fetch(purl, f"product_{cat_key}")
            phtml = presult.body_bytes.decode("utf-8", errors="replace")
            pfact = parse_product_page(phtml, presult.final_url, cat_key)
            products.append(pfact)
        except (ProbeStoppedError, BudgetExhaustedError):
            raise
        except Exception as e:
            products.append(
                ProductFact(
                    category_key=cat_key,
                    requested_url=purl,
                    final_url=purl,
                    canonical_url=purl,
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
            )

    return CategoryResult(
        requested_url=result.requested_url,
        final_url=result.final_url,
        http_status=result.status_code,
        body_sha256=result.body_sha256,
        product_urls_discovered=len(product_urls),
        product_urls_used=len(products),
        products=products,
        warnings=[],
    )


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

        for pc in p.prices:
            if pc.type.value == "public":
                c.with_public_price += 1
            elif pc.type.value == "card":
                c.with_card_price += 1
            elif pc.type.value == "reference":
                c.with_reference_price += 1

        c.total_warnings += len(p.warnings)

    return c


def _compute_decision(
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
) -> Decision:
    if robots_result is None or not robots_result.allowed:
        return Decision.STOP_HTTP

    if not categories or not products:
        return Decision.ADJUST_HTTP

    all_ok = all(
        p.title is not None and any(pc.type.value == "public" for pc in p.prices) for p in products
    )

    if all_ok and len(products) >= 1:
        return Decision.GO_HTTP

    return Decision.ADJUST_HTTP


def _finish_and_report(
    run_info: RunInfo | None,  # noqa: ARG001
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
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
    logical_completed: int,  # noqa: ARG001
    policy: HttpPolicy,
) -> None:
    coverage = _build_coverage(products)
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

    generate_reports(ri, robots_result, categories, products, coverage, decision, str(jp), str(mp))
