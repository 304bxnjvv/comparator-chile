RETAILER_KEY = "paris_cl"
ROBOTS_AGENT = "comparator-chile-spike"
USER_AGENT = "comparator-chile-spike/0.1 (+https://github.com/304bxnjvv/comparator-chile)"
ALLOWED_SCHEME = "https"
ALLOWED_HOST = "www.paris.cl"
DEFAULT_DELAY_SECONDS = 2
DEFAULT_TIMEOUT_SECONDS = 15
MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_PRODUCTS_PER_CATEGORY = 2
MAX_LOGICAL_REQUESTS = 7
MAX_HTTP_TRANSACTIONS = 10
MAX_REDIRECTS_TOTAL = 3

ROBOTS_URL = "https://www.paris.cl/robots.txt"

CAR_SEATS_URL = "https://www.paris.cl/ninos/sillas/"
EXTRACTORS_URL = "https://www.paris.cl/listas/extractor-de-leche/"

CANARY_EXTRACTOR_PARIS = (
    "https://www.paris.cl/extractor-de-leche-materna-manos-libres-blanco-bebesit-696599999.html"
)
CANARY_EXTRACTOR_MARKETPLACE = (
    "https://www.paris.cl/extractor-leche-materna-doble-control-remoto-10-bolsas-MKKGBCLJBH.html"
)
CANARY_CAR_SEAT_PARIS = (
    "https://www.paris.cl/silla-de-auto-convertible-orbit-gris-bebesit-730002999.html"
)

FORBIDDEN_PATH_PATTERNS = [
    "/cart",
    "/account",
    "/checkout",
    "/order",
    "/login",
    "/signup",
    "/wishlist",
]
