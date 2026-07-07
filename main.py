#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import base64
import json
import random
import time
import uuid
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Optional, List, Dict, Tuple

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError, ConnectionError, Timeout, HTTPError
from urllib3.util.retry import Retry

load_dotenv()

# =========================
# НАСТРОЙКИ
# =========================

ITEMS_FILE = os.getenv("ITEMS_FILE", "item_ids.txt")  # по одному NM-ID в строке
OUT_DIR = Path("event_calendar")

# Диапазон отчёта
START_DATE = os.getenv("START_DATE", "2024-08-20")
END_DATE   = os.getenv("END_DATE", "2025-08-19")

# Батч: 20 создаём → ждём/качаем → следующий
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "20"))

# Опрос и таймауты
LIST_POLL_PERIOD  = 3.0               # секунд между опросами /downloads
BATCH_TIMEOUT     = 5 * 60.0         # максимум на батч (сек)
REQUEST_TIMEOUT   = 30                # HTTP timeout

# Anti-DDOS для create
CREATE_BASE_SPACING  = 1.2            # минимальная пауза между create
CREATE_MAX_ATTEMPTS  = 8
CREATE_MAX_BACKOFF   = 15.0

# Кэш x-download-token
DOWNLOAD_TOKEN_MIN_TTL = 240.0        # если не смогли распарсить expiresAt
DOWNLOAD_TOKEN_SAFETY  = 30.0         # обновлять чуть раньше истечения

# Отладка
DEBUG = True
DEBUG_DUMP_EVERY = 5                  # каждые N опросов сохраняем debug_downloads.json

# =========================
# Эндпоинты
# =========================

API_BASE    = "https://seller-content.wildberries.ru/ns"
GEN_URL     = f"{API_BASE}/analytics-api/content-analytics/api/v1/file-manager/download"
LIST_URL    = f"{API_BASE}/analytics-api/content-analytics/api/v1/file-manager/downloads"
TOKENS_URL  = f"{API_BASE}/suppliers-auth-tokens/suppliers-portal-core/api/v1/tokensjrpc"
LIST_PARAMS = {"report_types": "EVENT_CALENDAR_REPORT"}

# =========================
# Глобальные состояния
# =========================

_create_next_allowed_ts = 0.0
_download_token_cache = {"token": None, "exp_mono": 0.0}

# =========================
# Вспомогалки
# =========================

def now_mono() -> float:
    return time.monotonic()

def sleep_until(ts: float):
    dt = ts - now_mono()
    if dt > 0:
        time.sleep(dt)

def safe_print(msg: str):
    print(msg, flush=True)

def parse_retry_after(resp: requests.Response) -> Optional[float]:
    ra = resp.headers.get("Retry-After")
    if not ra:
        return None
    try:
        return float(ra)
    except ValueError:
        return None

def b64url_to_text(b64: str) -> Optional[str]:
    try:
        pad = '=' * (-len(b64) % 4)
        return base64.urlsafe_b64decode(b64 + pad).decode("utf-8", errors="ignore")
    except Exception:
        return None

def extract_token_exp(token_b64: str) -> Optional[datetime]:
    s = b64url_to_text(token_b64)
    if not s:
        return None
    try:
        data = json.loads(s)
        exp = data.get("expiresAt")
        if not exp:
            return None
        exp = exp.replace("Z", "+00:00")
        return datetime.fromisoformat(exp).astimezone(timezone.utc)
    except Exception:
        return None

def just_date(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    return s[:10]  # только YYYY-MM-DD

# =========================
# Session + сетевые ретраи
# =========================

def build_session(authorizev3: str, cookie: str, user_agent: str) -> requests.Session:
    sess = requests.Session()
    sess.headers.update({
        "accept":       "*/*",
        "content-type": "application/json",
        "origin":       "https://seller.wildberries.ru",
        "referer":      "https://seller.wildberries.ru/",
        "authorizev3":  authorizev3,
        "Cookie":       cookie,
        "user-agent":   user_agent,
    })
    retry = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=(408, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST"])
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    return sess

def tls_send(callable_method, url, **kwargs) -> requests.Response:
    """Повторяем на обрывах TLS/Timeout."""
    attempts = 4
    delay = 0.6
    for i in range(1, attempts + 1):
        try:
            return callable_method(url, **kwargs)
        except (SSLError, ConnectionError, Timeout) as e:
            txt = str(e)
            if "UNEXPECTED_EOF_WHILE_READING" in txt or "EOF occurred" in txt or isinstance(e, Timeout):
                wait = delay * (1.5 ** (i - 1)) + random.uniform(0, 0.25)
                safe_print(f"[net] {e.__class__.__name__} — retry {i}/{attempts} через {wait:.1f}s")
                time.sleep(wait)
                continue
            raise
    return callable_method(url, **kwargs)

# =========================
# Токен скачивания
# =========================

def get_download_token(sess: requests.Session, cookie: str) -> str:
    """Кэшируем x-download-token до срока годности (с запасом)."""
    now = now_mono()
    tok = _download_token_cache.get("token")
    exp = _download_token_cache.get("exp_mono", 0.0)
    if tok and now < exp:
        return tok

    headers = {
        "Accept":       "*/*",
        "Content-Type": "application/json",
        "authorizev3":  sess.headers.get("authorizev3", ""),
        "Cookie":       cookie,
        "Origin":       "https://seller.wildberries.ru",
        "Referer":      "https://seller.wildberries.ru/",
        "User-Agent":   sess.headers.get("user-agent", "Mozilla/5.0"),
    }
    payload = {
        "method": "generateToken",
        "params": {"team": "content-analytics"},
        "jsonrpc": "2.0",
        "id": "json-rpc_1"
    }
    r = tls_send(sess.post, TOKENS_URL, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    data = r.json()
    res = data.get("result")
    if isinstance(res, dict):
        token = res.get("token") or res.get("authorizev3")
    else:
        token = res
    if not isinstance(token, str) or not token:
        raise RuntimeError(f"Не получили x-download-token, ответ: {data}")

    exp_dt = extract_token_exp(token)
    if exp_dt is None:
        exp_mono = now + DOWNLOAD_TOKEN_MIN_TTL
    else:
        ttl = (exp_dt - datetime.now(timezone.utc)).total_seconds()
        exp_mono = now + max(0.0, ttl - DOWNLOAD_TOKEN_SAFETY)

    _download_token_cache["token"] = token
    _download_token_cache["exp_mono"] = exp_mono
    return token

# =========================
# WB операции
# =========================

def create_report(sess: requests.Session, nm_id: int) -> Optional[Tuple[str, int]]:
    """
    Создаём отчёт; возвращаем (report_id, nm_id) при успехе.
    Уважаем 429/Retry-After и делаем паузы между запросами.
    """
    global _create_next_allowed_ts
    report_id = str(uuid.uuid4())
    body = {
        "id": report_id,
        "userReportName": "",  # UI реально шлёт пустое
        "reportType": "EVENT_CALENDAR_REPORT",
        "params": {"startDate": START_DATE, "endDate": END_DATE, "nmID": nm_id}
    }
    backoff = 2.0
    for attempt in range(1, CREATE_MAX_ATTEMPTS + 1):
        sleep_until(_create_next_allowed_ts)
        try:
            r = tls_send(sess.post, GEN_URL, json=body, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            _create_next_allowed_ts = now_mono() + CREATE_BASE_SPACING
            safe_print(f"[create] NM {nm_id} — создан")
            return (report_id, nm_id)
        except HTTPError as e:
            if e.response is not None and e.response.status_code == 429:
                hinted = parse_retry_after(e.response)
                wait_sec = hinted if hinted is not None else min(backoff, CREATE_MAX_BACKOFF)
                wait_sec += random.uniform(0.2, 0.8)
                safe_print(f"[create] NM {nm_id} — 429, ждём {wait_sec:.1f}s (attempt {attempt}/{CREATE_MAX_ATTEMPTS})")
                _create_next_allowed_ts = now_mono() + wait_sec
                backoff = min(backoff * 1.8, CREATE_MAX_BACKOFF)
                continue
            raise
        except (SSLError, ConnectionError, Timeout) as e:
            txt = str(e)
            if "UNEXPECTED_EOF_WHILE_READING" in txt or "EOF occurred" in txt or isinstance(e, Timeout):
                wait_sec = min(1.0 * attempt, 5.0) + random.uniform(0, 0.5)
                safe_print(f"[create] NM {nm_id} — сетевой сбой ({e.__class__.__name__}), ждём {wait_sec:.1f}s")
                _create_next_allowed_ts = now_mono() + wait_sec
                continue
            raise
    safe_print(f"[create] NM {nm_id} — не удалось создать (пропускаю)")
    return None

def fetch_downloads(sess: requests.Session) -> List[dict]:
    r = tls_send(sess.get, LIST_URL, params=LIST_PARAMS, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return (r.json() or {}).get("data", {}).get("downloads", []) or []

def _dates_match(it: dict) -> bool:
    sd = just_date(it.get("startDate"))
    ed = just_date(it.get("endDate"))
    return sd == START_DATE and ed == END_DATE

def attempt_download(sess: requests.Session, url: str, cookie: str) -> bytes:
    def do_get(use_new_token: bool) -> requests.Response:
        token = get_download_token(sess, cookie) if use_new_token else (_download_token_cache.get("token") or get_download_token(sess, cookie))
        headers = {
            "Accept": "*/*",
            "Cookie": cookie,
            "Origin": "https://seller.wildberries.ru",
            "Referer": "https://seller.wildberries.ru/",
            "x-download-token": token,
            "User-Agent": sess.headers.get("user-agent", "Mozilla/5.0"),
        }
        return tls_send(sess.get, url, headers=headers, timeout=REQUEST_TIMEOUT)

    r = do_get(use_new_token=False)
    if r.status_code == 403:
        safe_print("[download] 403 → берём новый x-download-token")
        r = do_get(use_new_token=True)
    r.raise_for_status()
    return r.content

def save_report(raw: bytes, out_path: Path):
    try:
        z = zipfile.ZipFile(BytesIO(raw))
        for name in z.namelist():
            if name.lower().endswith(".xlsx"):
                out_path.write_bytes(z.read(name))
                return
        out_path.write_bytes(raw)  # fallback
    except zipfile.BadZipFile:
        out_path.write_bytes(raw)

# =========================
# Обработка батча
# =========================

def process_batch(sess: requests.Session, cookie: str, nm_list: List[int]):
    # 1) Создаём отчёты и накапливаем map report_id -> nm
    report_to_nm: Dict[str, int] = {}
    for nm in nm_list:
        pair = create_report(sess, nm)
        if pair:
            report_id, nm_id = pair
            report_to_nm[report_id] = nm_id

    if not report_to_nm:
        safe_print("[batch] ничего не создано — пропускаю батч")
        return

    safe_print(f"[batch] создано {len(report_to_nm)}/{len(nm_list)}. Ждём готовности и скачиваем…")

    # 2) Ждём и скачиваем по совпадению ID (а не NM!)
    pending_ids = set(report_to_nm.keys())
    used_urls = set()
    start_ts = now_mono()

    time.sleep(2.0)  # маленькая пауза перед первым опросом
    downloaded = 0
    poll_no = 0

    while pending_ids and (now_mono() - start_ts) < BATCH_TIMEOUT:
        poll_no += 1
        try:
            items = fetch_downloads(sess)
        except Exception as e:
            safe_print(f"[poll] ошибка опроса списка: {e}")
            time.sleep(1.0)
            continue

        # Отладочный дамп структуры
        if DEBUG and (poll_no % DEBUG_DUMP_EVERY == 1):
            try:
                (OUT_DIR / "debug_downloads.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

        # Собираем готовые по id
        ready: List[Tuple[str, str]] = []  # (report_id, downloadUrl)
        for it in items:
            rid = it.get("id")
            if rid not in pending_ids:
                continue
            if it.get("status") != "SUCCESS":
                continue
            if not _dates_match(it):
                continue
            url = it.get("downloadUrl")
            if not url:
                continue
            if url in used_urls:
                continue
            ready.append((rid, url))

        # Качаем готовые
        for rid, url in ready:
            nm = report_to_nm.get(rid)
            if nm is None:
                pending_ids.discard(rid)
                continue
            try:
                raw = attempt_download(sess, url, cookie)
                out_path = OUT_DIR / f"report_{nm}_{START_DATE}_{END_DATE}.xlsx"
                save_report(raw, out_path)
                used_urls.add(url)
                pending_ids.discard(rid)
                downloaded += 1
                safe_print(f"[save] NM {nm} — OK ({downloaded}/{len(report_to_nm)}) → {out_path}")
            except Exception as e:
                safe_print(f"[download] NM {nm} — ошибка: {e}")

        # Немного логов, если всё ещё ждём
        if DEBUG:
            safe_print(f"[poll] цикл {poll_no}, осталось pending={len(pending_ids)}")

        time.sleep(LIST_POLL_PERIOD)

    if pending_ids:
        # Покажем, какие ID не успели и к каким NM они относятся
        unresolved = {rid: report_to_nm[rid] for rid in pending_ids if rid in report_to_nm}
        safe_print(f"[batch] таймаут. Не успели (ID→NM): {unresolved}")
    else:
        safe_print("[batch] готово: все скачаны")

# =========================
# Главная
# =========================

def read_nm_list(path: str) -> List[int]:
    res = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            try:
                res.append(int(s))
            except ValueError:
                safe_print(f"[warn] пропускаю строку (не int): {s}")
    return res

def chunks(lst: List[int], n: int):
    for i in range(0, len(lst), n):
        yield lst[i:i+n]

def main():
    load_dotenv()

    full_cookie_header = os.getenv("COOKIE_HEADER")
    authorize_v3_token = os.getenv("AUTHORIZE_V3")
    user_agent = os.getenv("USER_AGENT", "Mozilla/5.0")

    if not full_cookie_header or not authorize_v3_token:
        raise RuntimeError("Set COOKIE_HEADER and AUTHORIZE_V3 in .env")

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    items = read_nm_list(ITEMS_FILE)
    if not items:
        safe_print("Список NM пуст. Заполни item_ids.txt")
        return

    safe_print(f"Старт. NM-ов: {len(items)}. Работаем батчами по {BATCH_SIZE} → create → download → дальше.")

    sess = build_session(authorizev3=authorize_v3_token, cookie=full_cookie_header, user_agent=user_agent)

    batch_no = 1
    for batch in chunks(items, BATCH_SIZE):
        safe_print(f"\n=== БАТЧ #{batch_no} (NM: {len(batch)}) ===")
        process_batch(sess, full_cookie_header, batch)
        batch_no += 1

    safe_print("\nГотово.")

if __name__ == "__main__":
    main()
