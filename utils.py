import time

# Для удобного вывода
def safe_print(msg: str):
    print(msg, flush=True)

# Получение текущего времени в монорежиме
def now_mono() -> float:
    return time.monotonic()

# Пауза до определенного времени
def sleep_until(ts: float):
    dt = ts - now_mono()
    if dt > 0:
        time.sleep(dt)
