from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class PriceType(Enum):
    PUBLIC = "public"
    CARD = "card"
    REFERENCE = "reference"
    COUPON = "coupon"
    MEMBERSHIP = "membership"
    QUANTITY = "quantity"
    UNKNOWN = "unknown"


class Condition(Enum):
    NEW = "new"
    USED = "used"
    REFURBISHED = "refurbished"
    OTHER = "other"
    UNKNOWN = "unknown"


class Stock(Enum):
    IN_STOCK = "in_stock"
    OUT_OF_STOCK = "out_of_stock"
    UNKNOWN = "unknown"


class Decision(Enum):
    GO_HTTP = "GO_HTTP"
    ADJUST_HTTP = "ADJUST_HTTP"
    STOP_HTTP = "STOP_HTTP"


@dataclass
class Fact:
    value: str
    source: str  # "url" | "json_ld" | "meta" | "embedded_json" | "visible_html"
    confidence: str  # "explicit" | "ambiguous"
    evidence_label: str | None = None  # max 160 chars


@dataclass
class PriceCandidate:
    type: PriceType
    amount_clp: int  # always integer
    condition_label: str | None  # e.g. "Cencosud Visa"
    source: str
    confidence: str
    display_label: str | None = None
    declared_discount_percent: int | None = None  # 1-100


@dataclass
class ProductFact:
    category_key: str
    requested_url: str
    final_url: str
    canonical_url: str
    external_product_id: str | None
    store_code: str | None
    title: Fact | None
    brand: Fact | None
    model: Fact | None
    seller: Fact | None
    condition: Fact | None
    image_url: Fact | None
    stock: Fact | None
    declared_discount_percent: Fact | None
    prices: list[PriceCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    discovery_source: str = "category_html"
    location_context: Fact | None = None


@dataclass
class RunInfo:
    mode: str
    started_at_utc: datetime
    finished_at_utc: datetime | None = None
    user_agent: str = ""
    delay_seconds: float = 0.0
    timeout_seconds: float = 0.0
    logical_request_limit: int = 0
    transaction_limit: int = 0
    transactions_attempted: int = 0
    status_counts: dict[str, int] = field(default_factory=dict)
    stop_reason: str | None = None
    raw_bodies_persisted: bool = False


@dataclass
class RobotsResult:
    requested_url: str
    final_url: str
    http_status: int
    content_type: str | None
    body_sha256: str
    allowed: bool
    sitemaps: list[str] = field(default_factory=list)
    disallowed_paths: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class CategoryResult:
    requested_url: str
    final_url: str
    http_status: int
    body_sha256: str
    product_urls_discovered: int
    product_urls_used: int
    products: list[ProductFact] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class CoverageReport:
    total_products: int = 0
    with_title: int = 0
    with_brand: int = 0
    with_model: int = 0
    with_seller: int = 0
    with_condition: int = 0
    with_image_url: int = 0
    with_stock: int = 0
    with_discount: int = 0
    with_external_product_id: int = 0
    with_store_code: int = 0
    with_public_price: int = 0
    with_card_price: int = 0
    with_reference_price: int = 0
    prices_per_retailer: dict[str, int] = field(default_factory=dict)
    total_warnings: int = 0
    # Paris additions:
    with_location_context: int = 0
    products_discovered: int = 0
    products_from_canary: int = 0


@dataclass
class DiscoverySource:
    kind: str  # "category" | "list_candidate"
    requested_url: str
    final_url: str
    status_code: int
    canonical_url: str | None
    useful_for_expected_category: str  # "true" | "false" | "unknown"
    product_urls_discovered: int
    product_urls_used: int
    rejected_link_counts_by_reason: dict[str, int]
    warnings: list[str]
    products: list  # will reference ProductFact


@dataclass
class PriceClassificationCoverage:
    products_with_any_price: int = 0
    products_with_explicit_public_price: int = 0
    products_with_explicit_card_price: int = 0
    products_with_explicit_reference_price: int = 0
    products_with_multiple_price_types: int = 0
    ambiguous_price_candidates: int = 0
    prices_with_explicit_condition_label: int = 0
    prices_with_declared_discount_percent: int = 0
