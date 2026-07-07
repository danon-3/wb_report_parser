#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import pandas as pd
import os
from pathlib import Path
from datetime import date

# ---- настройки ----
IN_DIR = Path("event_calendar")          # папка с .xlsx отчётами WB
OUT_DIR = Path("out_pbi")           # куда складывать csv
OUT_DIR.mkdir(parents=True, exist_ok=True)

MONTH_MAP = {
    'Января':1,'Февраля':2,'Марта':3,'Апреля':4,'Мая':5,'Июня':6,
    'Июля':7,'Августа':8,'Сентября':9,'Октября':10,'Ноября':11,'Декабря':12
}

# список метрик, которые нужно оставить
KEEP_METRICS = {
    "Средняя позиция",
    "Переходы в карточку",
    "Положили в корзину",
    "Заказали, шт",
    "Выкупили, шт",
    "Процент выкупа",
    "Рейтинг по отзывам"
}

def parse_ru_day_month(s: str, today: date = None):
    if not isinstance(s, str): 
        return None
    parts = s.strip().split()
    if len(parts) != 2 or parts[1] not in MONTH_MAP:
        return None
    d = int(parts[0]); m = MONTH_MAP[parts[1]]
    if today is None:
        today = date.today()
    y = today.year
    dt = date(y, m, d)
    # WB часто без года: если дата из будущего — считаем прошлый год
    if dt > today:
        dt = date(y-1, m, d)
    return dt

def extract_card_article(filepath: Path):
    try:
        info = pd.read_excel(filepath, sheet_name=0, header=None, engine="openpyxl")
        mask = info.iloc[:,0] == 'Артикул ВБ'
        if mask.any():
            return str(info.loc[mask, 1].iloc[0]).strip()
    except Exception:
        pass
    return None

def analyze_file(filepath: Path):
    card_article = extract_card_article(filepath)

    df = pd.read_excel(filepath, sheet_name="Данные", header=None, engine="openpyxl")

    # --- 1) Соберём подписи дат по позиции ---
    date_labels_all = df.iloc[1, 1:].tolist()
    date_labels_all = [str(x) if isinstance(x, str) else "" for x in date_labels_all]

    # --- 2) Сырые блоки событий и метрик ---
    ev_raw = df.iloc[2:12, :].copy()     # строки событий
    met_raw = df.iloc[13:, :].copy()     # строки метрик

    ev_cols = [str(df.iloc[1, 0])] + date_labels_all[:ev_raw.shape[1]-1]
    ev_raw.columns = ev_cols
    ev = ev_raw.set_index(ev_raw.columns[0])

    met_cols = [str(df.iloc[11, 0])] + date_labels_all[:met_raw.shape[1]-1]
    met_raw.columns = met_cols
    met = met_raw.set_index(met_raw.columns[0])

    events_rows, metrics_rows = [], []

    # a) события
    for event_type, row in ev.iterrows():
        if str(event_type).strip() == 'Текущая цена продавца, ₽':
            continue
        for pos, d_str in enumerate(ev.columns):
            val = row.iloc[pos]
            dt = parse_ru_day_month(d_str)
            if dt is None:
                continue
            num = pd.to_numeric(val, errors='coerce')
            if pd.notna(num) and float(num) != 0.0:
                events_rows.append({
                    "CardArticle": card_article,
                    "EventDate": dt,
                    "EventType": str(event_type).strip(),
                    "EventValue": float(num),
                    "SourceFile": filepath.name
                })

    # b) метрики
    for metric_name, row in met.iterrows():
        metric_name = str(metric_name).strip()
        if metric_name not in KEEP_METRICS:   # <-- фильтрация метрик
            continue
        for pos, d_str in enumerate(met.columns):
            dt = parse_ru_day_month(d_str)
            if dt is None:
                continue
            val = row.iloc[pos]
            num = pd.to_numeric(val, errors='coerce')
            if pd.notna(num):
                metrics_rows.append({
                    "CardArticle": card_article,
                    "Date": dt,
                    "MetricName": metric_name,
                    "Value": float(num)
                })

    return events_rows, metrics_rows


def main():
    all_events, all_metrics = [], []
    files = [fn for fn in os.listdir(IN_DIR) if fn.endswith(".xlsx") and not fn.startswith("~$")]

    for idx, fn in enumerate(files, start=1):
        filepath = IN_DIR / fn
        try:
            ev, met = analyze_file(filepath)
            all_events.extend(ev)
            all_metrics.extend(met)
            print(f"[{idx}/{len(files)}] OK: {fn} (events={len(ev)}, metrics={len(met)})")
        except Exception as e:
            print(f"[{idx}/{len(files)}] FAIL: {fn} -> {e}")

    df_events  = pd.DataFrame(all_events)
    df_metrics = pd.DataFrame(all_metrics)

    if not df_events.empty:
        df_events["EventDate"] = pd.to_datetime(df_events["EventDate"])
        df_events["EventValue"] = df_events["EventValue"].astype("float32")
        df_events["CardArticle"] = df_events["CardArticle"].astype("string")
        df_events["EventType"]   = df_events["EventType"].astype("string")
        df_events.to_csv(OUT_DIR / "FactEvents.csv", index=False, encoding="utf-8-sig")

    if not df_metrics.empty:
        df_metrics["Date"]  = pd.to_datetime(df_metrics["Date"])
        df_metrics["Value"] = df_metrics["Value"].astype("float32")
        df_metrics["CardArticle"] = df_metrics["CardArticle"].astype("string")
        df_metrics["MetricName"]  = df_metrics["MetricName"].astype("string")
        # сохраняем только нужные поля (без Year/Month) <-- здесь
        df_metrics = df_metrics[["CardArticle","Date","MetricName","Value"]]
        df_metrics.to_csv(OUT_DIR / "FactDaily.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    main()
