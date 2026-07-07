import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# базовые директории
ROOT_DIR = Path(__file__).resolve().parent
OUT_DIR = ROOT_DIR / "out"

# env / дефолты
AUTHORIZE_V3_ENV = os.getenv("AUTHORIZE_V3") or ""
USER_AGENT = os.getenv("USER_AGENT") or "Mozilla/5.0"

START_DATE = os.getenv("START_DATE") or "2025-08-03"
END_DATE   = os.getenv("END_DATE") or "2025-08-09"

BATCH_SIZE = int(os.getenv("BATCH_SIZE") or "20")

CDP_PORT = int(os.getenv("CDP_PORT") or "9222")

# сетевые таймауты/паузы
REQUEST_TIMEOUT = 30
LIST_POLL_PERIOD = 3.0
BATCH_TIMEOUT = 30 * 60.0

# create (анти-429)
CREATE_BASE_SPACING = 1.2
CREATE_MAX_ATTEMPTS = 8
CREATE_MAX_BACKOFF = 15.0

# download token (x-download-token)
DOWNLOAD_TOKEN_MIN_TTL = 240.0
DOWNLOAD_TOKEN_SAFETY = 30.0

# эндпоинты
API_BASE    = "https://seller-content.wildberries.ru/ns"
GEN_URL     = f"{API_BASE}/analytics-api/content-analytics/api/v1/file-manager/download"
LIST_URL    = f"{API_BASE}/analytics-api/content-analytics/api/v1/file-manager/downloads"
TOKENS_URL  = f"{API_BASE}/suppliers-auth-tokens/suppliers-portal-core/api/v1/tokensjrpc"
LIST_PARAMS = {"report_types": "EVENT_CALENDAR_REPORT"}

# домены для cookie
COOKIE_DOMAINS = [
    "seller.wildberries.ru",
    "seller-content.wildberries.ru",
    "downloads-content-analytics.wildberries.ru",
]
