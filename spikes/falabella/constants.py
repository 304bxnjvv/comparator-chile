RETAILER_KEY = "falabella_cl"
ROBOTS_AGENT = "comparator-chile-spike"
USER_AGENT = "comparator-chile-spike/0.1 (+https://github.com/304bxnjvv/comparator-chile)"
DEFAULT_DELAY_SECONDS = 2
DEFAULT_TIMEOUT_SECONDS = 15
MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_PRODUCTS_PER_CATEGORY = 2
MAX_LOGICAL_REQUESTS = 7
MAX_HTTP_TRANSACTIONS = 10
MAX_REDIRECTS_TOTAL = 3

ALLOWED_HOST = "www.falabella.com"
ALLOWED_SCHEME = "https"
ALLOWED_PATH_PREFIX = "/falabella-cl/product/"

ROBOTS_URL = "https://www.falabella.com/robots.txt"
CATEGORY_URLS = [
    "https://www.falabella.com/falabella-cl/category/cat2670020/Extractores-de-Leche",
    "https://www.falabella.com/falabella-cl/category/cat3228/Sillas-de-Auto",
]

FORBIDDEN_PATH_PATTERNS = ["/cart", "/account", "/checkout", "/order", "/login", "/signup"]
