# WB event calendar parser

Скрипт создаёт и скачивает отчёты WB Event Calendar по списку NM-ID.

## Настройка

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
cp item_ids.example.txt item_ids.txt
```

Заполни `.env` и `item_ids.txt`, затем запусти:

```bash
python main.py
```

В репозиторий не добавляются `.env`, `item_ids.txt`, отчёты и папки с выгрузками.
