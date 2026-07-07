import requests
import time
from datetime import datetime
from pathlib import Path

# Генерация отчета
def create_report(sess, nm_id, start_date, end_date):
    report_id = f"report-{nm_id}-{start_date}-{end_date}"
    url = "https://seller-content.wildberries.ru/ns/analytics-api/content-analytics/api/v1/file-manager/create"
    payload = {
        "nmID": nm_id,
        "startDate": start_date,
        "endDate": end_date,
    }
    
    response = sess.post(url, json=payload)
    response.raise_for_status()
    
    return report_id

# Поллинг статуса отчета
def poll_report(sess, report_id):
    url = f"https://seller-content.wildberries.ru/ns/analytics-api/content-analytics/api/v1/file-manager/status/{report_id}"
    while True:
        response = sess.get(url)
        response.raise_for_status()
        status = response.json().get("status")
        if status == "SUCCESS":
            return
        elif status == "FAILED":
            raise RuntimeError(f"Отчет {report_id} не был успешно создан")
        time.sleep(2)

# Скачивание отчета
def download_report(sess, report_id, out_path):
    url = f"https://seller-content.wildberries.ru/ns/analytics-api/content-analytics/api/v1/file-manager/download/{report_id}"
    response = sess.get(url)
    response.raise_for_status()
    
    with open(out_path, "wb") as f:
        f.write(response.content)
