"""
Модуль для работы с API курсов валют.
Использует api.exchangerate.host для конвертации валют.

Функции:
- get_current_rate(): получение текущего курса валют
- convert_currency(): конвертация суммы из одной валюты в другую
"""

import requests
from dotenv import load_dotenv
import os

# Загружаем переменные окружения из .env файла
load_dotenv()

# API ключ для доступа к сервису курсов валют
API_KEY = os.getenv("CURRENCY_API_KEY")

# Создаем сессию requests для повторного использования соединений
session = requests.Session()

# Настройка прокси для обхода блокировок (опционально)
PROXY_HOST = os.getenv("PROXY_HOST")
PROXY_PORT = os.getenv("PROXY_PORT")
PROXY_USER = os.getenv("PROXY_USER")
PROXY_PASS = os.getenv("PROXY_PASS")

# Если прокси настроен, добавляем его в сессию
if PROXY_HOST and PROXY_PORT:
    proxy_url = f"socks5h://{PROXY_HOST}:{PROXY_PORT}"
    # Если есть логин/пароль прокси, добавляем их в URL
    if PROXY_USER and PROXY_PASS:
        proxy_url = f"socks5h://{PROXY_USER}:{PROXY_PASS}@{PROXY_HOST}:{PROXY_PORT}"
    session.proxies = {"http": proxy_url, "https": proxy_url}


def get_current_rate(default: str = "USD", currentcies: list[str] = ["EUR", "GBP", "JPY"]):
    """
    Получает текущие курсы валют относительно базовой валюты.
    
    Args:
        default: базовая валюта (по умолчанию USD)
        currentcies: список целевых валют для получения курсов
    
    Returns:
        JSON ответ API с курсами валют
    """
    url = f"https://api.exchangerate.host/live"
    params = {
        "access_key": os.getenv("CURRENCY_ACCESS_KEY"),
        "source": default,
        "currencies": ",".join(currentcies)
    }
    response = session.get(url, params=params, timeout=15)
    data = response.json()
    return data


def convert_currency(amount, from_currency, to_currency):
    """
    Конвертирует одну валюту в другую.
    
    Args:
        amount: сумма для конвертации
        from_currency: исходная валюта (например, "RUB")
        to_currency: целевая валюта (например, "USD")
    
    Returns:
        JSON ответ API с результатом конвертации:
        {
            "success": true,
            "query": {"from": "RUB", "to": "USD", "amount": 100000},
            "info": {"timestamp": 1784655484, "quote": 0.012759},
            "result": 1275.9
        }
    """
    url = "https://api.exchangerate.host/convert"
    params = {
        "access_key": os.getenv("CURRENCY_ACCESS_KEY"),
        "from": from_currency,
        "to": to_currency,
        "amount": amount
    }

    response = session.get(url, params=params, timeout=15)
    data = response.json()
    return data


if __name__ == "__main__":
    # Тестовый запуск: конвертация 100000 RUB в ZWL (зимбабвийский доллар)
    print(convert_currency(100000, "RUB", "ZWL"))
