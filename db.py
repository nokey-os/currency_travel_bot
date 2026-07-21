"""
Модуль для работы с базой данных (SQLite).
Управляет поездками и расходами пользователя.

Таблицы:
- trips: поездки с двумя валютами и балансами
- expenses: записи о расходах в каждой поездке
"""

import sqlite3
import os

# Путь к файлу базы данных (создается рядом с этим скриптом)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wallet.db')


def get_conn():
    """
    Создает соединение с базой данных.
    Использует row_factory для доступа к полям по имени.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """
    Инициализирует базу данных: создает таблицы, если они не существуют.
    
    Таблица trips:
        - id: уникальный идентификатор поездки
        - user_id: ID пользователя Telegram
        - name: название поездки
        - home_currency: код валюты "дома" (например, RUB)
        - away_currency: код валюты "за границей" (например, EUR)
        - rate: обменный курс между валютами
        - home_balance: баланс в домашней валюте
        - away_balance: баланс в иностранной валюте
        - is_active: флаг активной поездки (1 = активна)
        - created_at: дата создания
    
    Таблица expenses:
        - id: уникальный идентификатор записи
        - trip_id: ID поездки (внешний ключ)
        - user_id: ID пользователя Telegram
        - amount_away: сумма расхода в иностранной валюте
        - amount_home: сумма расхода в домашней валюте
        - created_at: дата создания
    """
    conn = get_conn()
    conn.execute('''CREATE TABLE IF NOT EXISTS trips (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        home_currency TEXT NOT NULL,
        away_currency TEXT NOT NULL,
        rate REAL NOT NULL,
        home_balance REAL NOT NULL DEFAULT 0,
        away_balance REAL NOT NULL DEFAULT 0,
        is_active INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trip_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        amount_away REAL NOT NULL,
        amount_home REAL NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (trip_id) REFERENCES trips(id)
    )''')
    conn.commit()
    conn.close()


def create_trip(user_id, name, home_currency, away_currency, rate, home_balance, away_balance):
    """
    Создает новую поездку и делает ее активной.
    
    Args:
        user_id: ID пользователя Telegram
        name: название поездки
        home_currency: код валюты "дома" (например, "RUB")
        away_currency: код валюты "за границей" (например, "EUR")
        rate: обменный курс между валютами
        home_balance: начальный баланс в домашней валюте
        away_balance: начальный баланс в иностранной валюте
    
    Returns:
        int: ID созданной поездки
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        'INSERT INTO trips (user_id, name, home_currency, away_currency, rate, home_balance, away_balance, is_active) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, 1)',
        (user_id, name, home_currency, away_currency, rate, home_balance, away_balance)
    )
    trip_id = cur.lastrowid
    # Деактивируем все остальные поездки пользователя
    cur.execute('UPDATE trips SET is_active = 0 WHERE user_id = ? AND id != ?', (user_id, trip_id))
    conn.commit()
    conn.close()
    return trip_id


def get_trips(user_id):
    """
    Получает список всех поездок пользователя.
    
    Args:
        user_id: ID пользователя Telegram
    
    Returns:
        list: список поездок, отсортированных по дате создания (новые первые)
    """
    conn = get_conn()
    trips = conn.execute('SELECT * FROM trips WHERE user_id = ? ORDER BY created_at DESC', (user_id,)).fetchall()
    conn.close()
    return trips


def get_trip(trip_id):
    """
    Получает одну поездку по её ID.
    
    Args:
        trip_id: ID поездки
    
    Returns:
        Row: данные поездки или None, если не найдена
    """
    conn = get_conn()
    trip = conn.execute('SELECT * FROM trips WHERE id = ?', (trip_id,)).fetchone()
    conn.close()
    return trip


def get_active_trip(user_id):
    """
    Получает активную поездку пользователя.
    
    Args:
        user_id: ID пользователя Telegram
    
    Returns:
        Row: активная поездка или None, если нет активных
    """
    conn = get_conn()
    trip = conn.execute('SELECT * FROM trips WHERE user_id = ? AND is_active = 1', (user_id,)).fetchone()
    conn.close()
    return trip


def switch_trip(user_id, trip_id):
    """
    Переключает активную поездку пользователя.
    Все остальные поездки деактивируются.
    
    Args:
        user_id: ID пользователя Telegram
        trip_id: ID поездки для активации
    """
    conn = get_conn()
    # Сначала деактивируем все поездки пользователя
    conn.execute('UPDATE trips SET is_active = 0 WHERE user_id = ?', (user_id,))
    # Затем активируем выбранную поездку
    conn.execute('UPDATE trips SET is_active = 1 WHERE id = ? AND user_id = ?', (trip_id, user_id))
    conn.commit()
    conn.close()


def update_rate(trip_id, rate):
    """
    Обновляет обменный курс для поездки.
    
    Args:
        trip_id: ID поездки
        rate: новый обменный курс
    """
    conn = get_conn()
    conn.execute('UPDATE trips SET rate = ? WHERE id = ?', (rate, trip_id))
    conn.commit()
    conn.close()


def add_expense(trip_id, user_id, amount_away, amount_home):
    """
    Добавляет запись о расходе и обновляет балансы поездки.
    
    Args:
        trip_id: ID поездки
        user_id: ID пользователя Telegram
        amount_away: сумма расхода в иностранной валюте
        amount_home: сумма расхода в домашней валюте
    """
    conn = get_conn()
    # Добавляем запись о расходе
    conn.execute(
        'INSERT INTO expenses (trip_id, user_id, amount_away, amount_home) VALUES (?, ?, ?, ?)',
        (trip_id, user_id, amount_away, amount_home)
    )
    # Вычитаем расходы из балансов поездки
    conn.execute(
        'UPDATE trips SET home_balance = home_balance - ?, away_balance = away_balance - ? WHERE id = ?',
        (amount_home, amount_away, trip_id)
    )
    conn.commit()
    conn.close()


def get_expenses(trip_id, limit=20):
    """
    Получает последние расходы по поездке.
    
    Args:
        trip_id: ID поездки
        limit: максимальное количество записей (по умолчанию 20)
    
    Returns:
        list: список расходов, отсортированных по дате (новые первые)
    """
    conn = get_conn()
    expenses = conn.execute(
        'SELECT * FROM expenses WHERE trip_id = ? ORDER BY created_at DESC LIMIT ?',
        (trip_id, limit)
    ).fetchall()
    conn.close()
    return expenses


def get_total_expenses(trip_id):
    """
    Получает суммарные расходы по поездке.
    
    Args:
        trip_id: ID поездки
    
    Returns:
        tuple: (total_away, total_home) - суммы расходов в обеих валютах
    """
    conn = get_conn()
    result = conn.execute(
        'SELECT COALESCE(SUM(amount_away), 0) as total_away, COALESCE(SUM(amount_home), 0) as total_home '
        'FROM expenses WHERE trip_id = ?',
        (trip_id,)
    ).fetchone()
    conn.close()
    return result['total_away'], result['total_home']
