import json
import time
from pathlib import Path
from typing import List, Dict, Tuple, Optional

import requests

from config import (
    OUT_DIR, START_DATE, END_DATE, LIST_POLL_PERIOD, BATCH_TIMEOUT, BATCH_SIZE
)
from utils import safe_print, now_mono, make_out_dir
from wb_api import (
    attach_auth, create_report, fetch_downloads, dates_match,
    attempt_download, save_report
)


class Progress:
    def __init__(self, total: int):
        self.total = total
        self.created = 0
        self.downloaded = 0
        self.processed_overall = 0  # сколько уже скачали суммарно

    def tick_created(self, nm: int):
        self.created += 1
        safe_print(f"[create] ({self.created}/{self.total}) NM {nm} — создан")

    def tick_saved(self, nm: int, out_path: Path):
        self.downloaded += 1
        self.processed_overall += 1
        safe_print(f"[save] ({self.processed_overall}/{self.total}) NM {nm} — OK → {out_path}")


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


def process_batch(sess: requests.Session, cookie_header: str, batch: List[int], progress: Progress, debug_dump_path: Optional[Path] = None):
    # report_id -> nm
    report_to_nm: Dict[str, int] = {}

    # 1) создаём
    for nm in batch:
        pair = create_report(sess, nm)
        if pair:
            report_id, nm_id = pair
            report_to_nm[report_id] = nm_id
            progress.tick_created(nm_id)
        else:
            safe_print(f"[create] NM {nm} — не удалось создать")

    if not report_to_nm:
        safe_print("[batch] ничего не создано — пропускаю батч")
        return

    safe_print(f"[batch] создано {len(report_to_nm)}/{len(batch)}. Ждём SUCCESS и скачиваем…")

    # 2) ждём и качаем по id
    pending_ids = set(report_to_nm.keys())
    used_urls = set()
    start_ts = now_mono()

    time.sleep(2.0)
    poll_no = 0

    while pending_ids and (now_mono() - start_ts) < BATCH_TIMEOUT:
        poll_no += 1
        try:
            items = fetch_downloads(sess)
        except Exception as e:
            safe_print(f"[poll] ошибка: {e}")
            time.sleep(1.0)
            continue

        # дебаг: дампим список, чтобы видеть реальные поля
        if debug_dump_path and (poll_no % 5 == 1):
            try:
                debug_dump_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

        ready: List[Tuple[str, str]] = []
        for it in items:
            rid = it.get("id")
            if rid not in pending_ids:
                continue
            if it.get("status") != "SUCCESS":
                continue
            if not dates_match(it):
                continue
            url = it.get("downloadUrl")
            if not url or url in used_urls:
                continue
            ready.append((rid, url))

        for rid, url in ready:
            nm = report_to_nm.get(rid)
            if nm is None:
                pending_ids.discard(rid)
                continue
            try:
                raw = attempt_download(sess, url, cookie_header)
                out_path = OUT_DIR / f"report_{nm}_{START_DATE}_{END_DATE}.xlsx"
                save_report(raw, out_path)
                used_urls.add(url)
                pending_ids.discard(rid)
                progress.tick_saved(nm, out_path)
            except Exception as e:
                safe_print(f"[download] NM {nm} — ошибка: {e}")

        safe_print(f"[poll] осталось pending={len(pending_ids)}")
        time.sleep(LIST_POLL_PERIOD)

    if pending_ids:
        unresolved = {rid: report_to_nm[rid] for rid in pending_ids if rid in report_to_nm}
        safe_print(f"[batch] таймаут. Не успели (ID→NM): {unresolved}")
    else:
        safe_print("[batch] батч завершён")


def run_batched(sess: requests.Session, cookie_header: str, authorize_v3: str, nm_all: List[int]):
    make_out_dir(OUT_DIR)
    attach_auth(sess, cookie_header, authorize_v3)

    total = len(nm_all)
    progress = Progress(total=total)

    safe_print(f"Старт. NM-ов: {total}. Работаем батчами по {BATCH_SIZE} → create → download → дальше.")

    for i, batch in enumerate(chunks(nm_all, BATCH_SIZE), start=1):
        safe_print(f"\n=== БАТЧ #{i} (NM: {len(batch)}) ===")
        debug_path = OUT_DIR / f"debug_downloads_batch_{i}.json"
        process_batch(sess, cookie_header, batch, progress, debug_dump_path=debug_path)

    safe_print("\nГотово.")
