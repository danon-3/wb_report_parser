import os
from dotenv import load_dotenv

# Загружаем переменные из .env
load_dotenv()

def get_session_secrets() -> tuple[str, str]:
    """
    Возвращает (cookie_header, authorize_v3) из переменных окружения или .env
    """
    cookie_header = os.getenv("COOKIE_HEADER")
    authorize_v3 = os.getenv("AUTHORIZE_V3")

    if not cookie_header:
        raise RuntimeError(
            "COOKIE_HEADER не задан.\nУкажите куки в .env или через переменные окружения."
        )

    if not authorize_v3:
        raise RuntimeError(
            "AUTHORIZE_V3 не задан.\nУкажите токен в .env или через переменные окружения."
        )

    print("[auth] cookies и authorizev3 берём из .env/окружения")
    return cookie_header, authorize_v3
