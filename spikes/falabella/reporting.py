import json

from spikes.falabella.schema import (
    CategoryResult,
    CoverageReport,
    Decision,
    ProductFact,
    RobotsResult,
    RunInfo,
)


def generate_reports(
    run_info: RunInfo,
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
    coverage: CoverageReport,
    decision: Decision,
    json_path: str,
    md_path: str,
) -> None:
    _write_json_report(run_info, robots_result, categories, products, coverage, decision, json_path)
    _write_md_report(run_info, robots_result, categories, products, coverage, decision, md_path)


def _build_json_structure(
    run_info: RunInfo,
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
    coverage: CoverageReport,
    decision: Decision,
) -> dict:
    run_data = {
        "mode": run_info.mode,
        "started_at_utc": run_info.started_at_utc.isoformat(),
        "finished_at_utc": run_info.finished_at_utc.isoformat()
        if run_info.finished_at_utc
        else None,
        "user_agent": run_info.user_agent,
        "delay_seconds": run_info.delay_seconds,
        "timeout_seconds": run_info.timeout_seconds,
        "logical_request_limit": run_info.logical_request_limit,
        "transaction_limit": run_info.transaction_limit,
        "transactions_attempted": run_info.transactions_attempted,
        "status_counts": run_info.status_counts,
        "stop_reason": run_info.stop_reason,
        "raw_bodies_persisted": run_info.raw_bodies_persisted,
    }

    robots_data = None
    if robots_result:
        robots_data = {
            "requested_url": robots_result.requested_url,
            "final_url": robots_result.final_url,
            "http_status": robots_result.http_status,
            "content_type": robots_result.content_type,
            "body_sha256": robots_result.body_sha256,
            "allowed": robots_result.allowed,
            "sitemaps": robots_result.sitemaps,
            "disallowed_paths": robots_result.disallowed_paths,
            "warnings": robots_result.warnings,
        }

    categories_data = []
    for cat in categories:
        cat_data = {
            "requested_url": cat.requested_url,
            "final_url": cat.final_url,
            "http_status": cat.http_status,
            "body_sha256": cat.body_sha256,
            "product_urls_discovered": cat.product_urls_discovered,
            "product_urls_used": cat.product_urls_used,
            "warnings": cat.warnings,
        }
        categories_data.append(cat_data)

    products_data = []
    for p in products:
        prices_data = []
        for pc in p.prices:
            prices_data.append(
                {
                    "type": pc.type.value,
                    "amount_clp": pc.amount_clp,
                    "condition_label": pc.condition_label,
                    "source": pc.source,
                    "confidence": pc.confidence,
                }
            )

        prod_data = {
            "category_key": p.category_key,
            "requested_url": p.requested_url,
            "final_url": p.final_url,
            "canonical_url": p.canonical_url,
            "external_product_id": p.external_product_id,
            "store_code": p.store_code,
            "title": _fact_to_dict(p.title),
            "brand": _fact_to_dict(p.brand),
            "model": _fact_to_dict(p.model),
            "seller": _fact_to_dict(p.seller),
            "condition": _fact_to_dict(p.condition),
            "image_url": _fact_to_dict(p.image_url),
            "stock": _fact_to_dict(p.stock),
            "declared_discount_percent": _fact_to_dict(p.declared_discount_percent),
            "prices": prices_data,
            "warnings": p.warnings,
        }
        products_data.append(prod_data)

    coverage_data = {
        "total_products": coverage.total_products,
        "with_title": coverage.with_title,
        "with_brand": coverage.with_brand,
        "with_model": coverage.with_model,
        "with_seller": coverage.with_seller,
        "with_condition": coverage.with_condition,
        "with_image_url": coverage.with_image_url,
        "with_stock": coverage.with_stock,
        "with_discount": coverage.with_discount,
        "with_external_product_id": coverage.with_external_product_id,
        "with_store_code": coverage.with_store_code,
        "with_public_price": coverage.with_public_price,
        "with_card_price": coverage.with_card_price,
        "with_reference_price": coverage.with_reference_price,
        "prices_per_retailer": coverage.prices_per_retailer,
        "total_warnings": coverage.total_warnings,
    }

    return {
        "schema_version": "mp-02-v1",
        "retailer": "falabella_cl",
        "run": run_data,
        "robots": robots_data,
        "categories": categories_data,
        "products": products_data,
        "coverage": coverage_data,
        "decision": decision.value,
    }


def _fact_to_dict(fact) -> dict | None:
    if fact is None:
        return None
    return {
        "value": fact.value,
        "source": fact.source,
        "confidence": fact.confidence,
        "evidence_label": fact.evidence_label,
    }


def _write_json_report(
    run_info: RunInfo,
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
    coverage: CoverageReport,
    decision: Decision,
    json_path: str,
) -> None:
    data = _build_json_structure(run_info, robots_result, categories, products, coverage, decision)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _write_md_report(
    run_info: RunInfo,
    robots_result: RobotsResult | None,
    categories: list[CategoryResult],
    products: list[ProductFact],
    coverage: CoverageReport,
    decision: Decision,
    md_path: str,
) -> None:
    lines: list[str] = []

    lines.append("# MP-02 — Spike HTTP Falabella Chile")
    lines.append("")

    # Time and config
    lines.append("## Configuration")
    lines.append("")
    lines.append(f"- **Mode**: {run_info.mode}")
    lines.append(f"- **Started**: {run_info.started_at_utc.isoformat()}")
    if run_info.finished_at_utc:
        lines.append(f"- **Finished**: {run_info.finished_at_utc.isoformat()}")
    lines.append(f"- **Delay**: {run_info.delay_seconds}s")
    lines.append(f"- **Timeout**: {run_info.timeout_seconds}s")
    lines.append(f"- **Logical request limit**: {run_info.logical_request_limit}")
    lines.append(f"- **Transaction limit**: {run_info.transaction_limit}")
    lines.append("")

    # Budget used
    lines.append("## Budget Usage")
    lines.append("")
    lines.append(f"- **Transactions attempted**: {run_info.transactions_attempted}")
    if run_info.stop_reason:
        lines.append(f"- **Stop reason**: {run_info.stop_reason}")
    status_str = ", ".join(f"{k}: {v}" for k, v in run_info.status_counts.items())
    lines.append(f"- **Status counts**: {status_str}")
    lines.append("")

    # Robots
    lines.append("## Robots.txt")
    lines.append("")
    if robots_result:
        lines.append(f"- **HTTP status**: {robots_result.http_status}")
        lines.append(f"- **Allowed**: {robots_result.allowed}")
        lines.append(f"- **Sitemaps found**: {len(robots_result.sitemaps)}")
        if robots_result.disallowed_paths:
            lines.append(f"- **Disallowed paths**: {len(robots_result.disallowed_paths)}")
        if robots_result.warnings:
            for w in robots_result.warnings:
                lines.append(f"- **Warning**: {w}")
    else:
        lines.append("- No robots.txt result available.")
    lines.append("")

    # Per-category
    lines.append("## Categories")
    lines.append("")
    for i, cat in enumerate(categories):
        lines.append(f"### Category {i + 1}")
        lines.append("")
        lines.append(f"- **URL**: {cat.requested_url}")
        lines.append(f"- **Final URL**: {cat.final_url}")
        lines.append(f"- **HTTP status**: {cat.http_status}")
        lines.append(f"- **Product URLs discovered**: {cat.product_urls_discovered}")
        lines.append(f"- **Product URLs used**: {cat.product_urls_used}")
        if cat.warnings:
            for w in cat.warnings:
                lines.append(f"- **Warning**: {w}")
        lines.append("")

    # Products table
    lines.append("## Products")
    lines.append("")
    if products:
        lines.append(
            "| # | Title | Brand | Seller | Public Price | Card Price | Ref Price | Stock |"
        )
        lines.append(
            "|---|-------|-------|--------|-------------|------------|-----------|-------|"
        )
        for i, p in enumerate(products):
            title = p.title.value if p.title else "-"
            brand = p.brand.value if p.brand else "-"
            seller = p.seller.value if p.seller else "-"

            public_prices = [pc.amount_clp for pc in p.prices if pc.type.value == "public"]
            card_prices = [pc.amount_clp for pc in p.prices if pc.type.value == "card"]
            ref_prices = [pc.amount_clp for pc in p.prices if pc.type.value == "reference"]

            public_str = ", ".join(f"${pc}" for pc in public_prices) or "-"
            card_str = ", ".join(f"${pc}" for pc in card_prices) or "-"
            ref_str = ", ".join(f"${pc}" for pc in ref_prices) or "-"

            stock_str = p.stock.value if p.stock else "-"

            lines.append(
                f"| {i + 1} | {title[:60]} | {brand[:30]} | {seller[:30]} | "
                f"{public_str} | {card_str} | {ref_str} | {stock_str} |"
            )
    else:
        lines.append("No products parsed.")
    lines.append("")

    # Field coverage
    lines.append("## Field Coverage")
    lines.append("")
    lines.append(f"- **Total products**: {coverage.total_products}")
    lines.append(f"- **With title**: {coverage.with_title}")
    lines.append(f"- **With brand**: {coverage.with_brand}")
    lines.append(f"- **With model**: {coverage.with_model}")
    lines.append(f"- **With seller**: {coverage.with_seller}")
    lines.append(f"- **With condition**: {coverage.with_condition}")
    lines.append(f"- **With image URL**: {coverage.with_image_url}")
    lines.append(f"- **With stock**: {coverage.with_stock}")
    lines.append(f"- **With discount**: {coverage.with_discount}")
    lines.append(f"- **With external product ID**: {coverage.with_external_product_id}")
    lines.append(f"- **With store code**: {coverage.with_store_code}")
    lines.append(f"- **With public price**: {coverage.with_public_price}")
    lines.append(f"- **With card price**: {coverage.with_card_price}")
    lines.append(f"- **With reference price**: {coverage.with_reference_price}")
    lines.append(f"- **Total warnings**: {coverage.total_warnings}")
    lines.append("")

    # HTTP statuses
    lines.append("## HTTP Statuses")
    lines.append("")
    if run_info.status_counts:
        for status, count in sorted(run_info.status_counts.items()):
            lines.append(f"- **{status}**: {count}")
    else:
        lines.append("- No statuses recorded.")
    lines.append("")

    # Ambiguities/warnings
    lines.append("## Ambiguities and Warnings")
    lines.append("")
    all_warnings: list[str] = []
    for p in products:
        for w in p.warnings:
            all_warnings.append(f"- Product {p.external_product_id or p.requested_url}: {w}")
    if run_info.stop_reason:
        all_warnings.append(f"- Stop reason: {run_info.stop_reason}")
    if all_warnings:
        for w in all_warnings:
            lines.append(w)
    else:
        lines.append("- No warnings or ambiguities.")
    lines.append("")

    # Decision
    lines.append("## Decision")
    lines.append("")
    lines.append(f"**{decision.value}**")
    lines.append("")
    lines.append(
        "_Disclaimer: This is a single-observation spike, not a continuous monitoring result._"
    )

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
