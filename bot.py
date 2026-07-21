"""
Главный модуль Telegram-бота «Миникошелёк путешественника».
Управляет поездками с двумя валютами, расходами и конвертацией.

Функции:
- Управление поездками (создание, выбор, переключение)
- Запись и подтверждение расходов
- Просмотр баланса и истории
- Изменение обменного курса
- Конвертация валют через api.exchangerate.host
"""

import telebot
from telebot import types
import telebot.apihelper
import os
import re
import logging
import requests
from dotenv import load_dotenv
import db
from current_api import convert_currency

# Настройка логирования — подавляем вывод от pyTelegramBotAPI и urllib3
telebot.logger.setLevel(logging.CRITICAL)
telebot.logger.propagate = False
logging.getLogger("urllib3").setLevel(logging.CRITICAL)

# Загружаем переменные окружения из .env файла
load_dotenv()

# Токен Telegram бота
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# Настройки прокси для обхода блокировок (опционально)
PROXY_HOST = os.getenv("PROXY_HOST")
PROXY_PORT = os.getenv("PROXY_PORT")
PROXY_USER = os.getenv("PROXY_USER")
PROXY_PASS = os.getenv("PROXY_PASS")

# URL Cloudflare Worker для проксирования запросов к Telegram API
WORKER_URL = os.getenv("TELEGRAM_WORKER_URL")

# Если настроен Worker, перенаправляем все запросы к Telegram API через него
# Это обходит блокировку Telegram API в некоторых регионах
if WORKER_URL:
    telebot.apihelper.API_URL = f"{WORKER_URL.rstrip('/')}/" + "bot{0}/{1}"
    telebot.apihelper.FILE_URL = f"{WORKER_URL.rstrip('/')}/" + "file/bot{0}/{1}"
    # Увеличиваем таймауты для работы через прокси
    telebot.apihelper.READ_TIMEOUT = 60
    telebot.apihelper.CONNECT_TIMEOUT = 15
    print(f"Cloudflare Worker подключён: {WORKER_URL}")

# Если настроен прокси, устанавливаем переменные окружения
if PROXY_HOST and PROXY_PORT:
    proxy_url = f"socks5h://{PROXY_HOST}:{PROXY_PORT}"
    if PROXY_USER and PROXY_PASS:
        proxy_url = f"socks5h://{PROXY_USER}:{PROXY_PASS}@{PROXY_HOST}:{PROXY_PORT}"
    os.environ["http_proxy"] = proxy_url
    os.environ["https_proxy"] = proxy_url
    print(f"Прокси подключён: {PROXY_HOST}:{PROXY_PORT}")


class SilentExceptionHandler(telebot.ExceptionHandler):
    """
    Обработчик исключений, подавляющий некритические ошибки.
    Например: "message is not modified", "query is too old", таймауты.
    Это предотвращает спам в логах от фоновых операций long polling.
    """
    def handle(self, exception):
        msg = str(exception)
        # Список некритических ошибок, которые можно игнорировать
        suppress = ["message is not modified", "query is too old", "query ID is invalid",
                     "terminated by other getUpdates", "Read timed out",
                     "Remote end closed connection"]
        for s in suppress:
            if s in msg:
                return
        # Остальные ошибки выводим в консоль
        print(f"Bot error: {exception}")


# Создаем экземпляр бота с HTML-разметкой и тихим обработчиком ошибок
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", exception_handler=SilentExceptionHandler())

# Словарь соответствия стран кодам валют (русские названия → ISO коды)
# Используется для выбора валют при создании поездки
COUNTRIES = {
    "Россия": "RUB", "Российская Федерация": "RUB",
    "Китай": "CNY",
    "Турция": "TRY",
    "Таиланд": "THB", "Тайланд": "THB",
    "ОАЭ": "AED",
    "Египет": "EGP",
    "Индия": "INR",
    "Япония": "JPY",
    "США": "USD", "Америка": "USD",
    "Европа": "EUR",
    "Великобритания": "GBP", "Англия": "GBP",
    "Казахстан": "KZT",
    "Беларусь": "BYN",
    "Узбекистан": "UZS",
    "Грузия": "GEL",
    "Армения": "AMD",
    "Кыргызстан": "KGS",
    "Монголия": "MNT",
    "Вьетнам": "VND",
    "Индонезия": "IDR",
    "Малайзия": "MYR",
    "Южная Корея": "KRW", "Корея": "KRW",
    "Израиль": "ILS",
    "Марокко": "MAD",
    "Тунис": "TND",
    "Куба": "CUP",
    "Мексика": "MXN",
    "Бразилия": "BRL",
    "ЮАР": "ZAR",
    "Австралия": "AUD",
    "Канада": "CAD",
    "Швейцария": "CHF",
    "Польша": "PLN",
    "Чехия": "CZK",
    "Венгрия": "HUF",
    "Румыния": "RON",
    "Сербия": "RSD",
    "Болгария": "BGN",
    "Непал": "NPR",
    "Шри-Ланка": "LKR",
    "Мьянма": "MMK",
    "Камбоджа": "KHR",
    "Филиппины": "PHP",
    "Тайвань": "TWD",
    "Гонконг": "HKD",
    "Сингапур": "SGD",
    "Новая Зеландия": "NZD",
    "Перу": "PEN",
    "Чили": "CLP",
    "Колумбия": "COP",
    "Аргентина": "ARS",
}

# Хранилище состояний пользователей для многошаговых диалогов
# Формат: {user_id: {"step": "await_...", "data": {...}}}
user_states = {}


def get_state(user_id):
    """Получает текущее состояние пользователя (шаг диалога и накопленные данные)"""
    return user_states.get(user_id)


def set_state(user_id, step, data=None):
    """Устанавливает состояние пользователя для многошагового диалога"""
    user_states[user_id] = {"step": step, "data": data or {}}


def clear_state(user_id):
    """Очищает состояние пользователя (завершение диалога)"""
    user_states.pop(user_id, None)


def fmt_amount(amount):
    """
    Форматирует число для вывода: целые числа без дробной части,
    дробные — с двумя знаками. Пробелы как разделитель тысяч.
    """
    if amount == int(amount):
        return f"{int(amount):,}".replace(",", " ")
    return f"{amount:,.2f}".replace(",", " ")


def main_menu_markup():
    """Создает клавиатуру главного меню с основными действиями"""
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("Создать путешествие ✈️", callback_data="ntrip"),
        types.InlineKeyboardButton("Мои путешествия 🌍", callback_data="trips"),
        types.InlineKeyboardButton("Баланс 💰", callback_data="bal"),
        types.InlineKeyboardButton("История расходов 📋", callback_data="hist"),
        types.InlineKeyboardButton("Изменить курс 📊", callback_data="rate"),
    )
    return kb


def send_main_menu(chat_id, text="Главное меню:"):
    """Отправляет сообщение с главным меню"""
    bot.send_message(chat_id, text, reply_markup=main_menu_markup())


def country_keyboard(prefix, exclude=None):
    """
    Создает клавиатуру со списком стран для выбора валюты.
    Args:
        prefix: префикс callback_data (например, "sethc" для домашней валюты)
        exclude: список стран для исключения (чтобы нельзя было выбрать одну страну дважды)
    """
    exclude = exclude or []
    kb = types.InlineKeyboardMarkup(row_width=2)
    buttons = []
    for name in COUNTRIES:
        if name not in exclude:
            buttons.append(types.InlineKeyboardButton(name, callback_data=f"{prefix}_{name}"))
    # Разбиваем кнопки на ряды по 2
    for i in range(0, len(buttons), 2):
        row = buttons[i:i + 2]
        kb.row(*row)
    return kb


def parse_number(text):
    """
    Парсит число из текста сообщения.
    Поддерживает пробелы, запятые как разделитель тысяч и десятичный разделитель.
    Возвращает float или None, если число некорректно.
    """
    text = text.strip().replace(" ", "").replace("\u00a0", "")
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


# ==================== ОБРАБОТЧИКИ КОМАНД ====================

@bot.message_handler(commands=["start", "menu"])
def cmd_start(message):
    """Обработчик команд /start и /menu — показывает главное меню"""
    db.init_db()
    clear_state(message.from_user.id)
    send_main_menu(message.chat.id, "💰 Добро пожаловать в миникошелёк путешественника!\nВыберите действие:")


@bot.message_handler(commands=["newtrip"])
def cmd_newtrip(message):
    """Обработчик команды /newtrip — начало создания новой поездки"""
    clear_state(message.from_user.id)
    start_new_trip(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["switch"])
def cmd_switch(message):
    """Обработчик команды /switch — показ списка поездок для переключения"""
    clear_state(message.from_user.id)
    show_trips_list(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["balance"])
def cmd_balance(message):
    """Обработчик команды /balance — показ текущего баланса"""
    clear_state(message.from_user.id)
    show_balance(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["history"])
def cmd_history(message):
    """Обработчик команды /history — показ истории расходов"""
    clear_state(message.from_user.id)
    show_history(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["setrate"])
def cmd_setrate(message):
    """Обработчик команды /setrate — ручное изменение курса валют"""
    clear_state(message.from_user.id)
    start_rate_change(message.chat.id, message.from_user.id)


# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================

def start_new_trip(chat_id, user_id):
    """Начинает процесс создания новой поездки — запрос домашней валюты"""
    set_state(user_id, "await_home_currency")
    bot.send_message(
        chat_id,
        "✈️ Создание нового путешествия\n\n"
        "Выберите страну отправления (домашняя валюта):",
        reply_markup=country_keyboard("sethc")
    )


def show_trips_list(chat_id, user_id):
    """Показывает список всех поездок пользователя с индикатором активной"""
    trips = db.get_trips(user_id)
    if not trips:
        bot.send_message(chat_id, "У пока нет путешествий. Создайте первое!", reply_markup=main_menu_markup())
        return
    kb = types.InlineKeyboardMarkup(row_width=1)
    for t in trips:
        # 🟢 — активная поездка, ⚪ — неактивная
        marker = "🟢 " if t["is_active"] else "⚪ "
        label = f"{marker}{t['name']}  ({t['home_currency']}/{t['away_currency']})"
        kb.add(types.InlineKeyboardButton(label, callback_data=f"sw_{t['id']}"))
    kb.add(types.InlineKeyboardButton("◀️ Назад", callback_data="menu"))
    bot.send_message(chat_id, "Ваши путешествия:", reply_markup=kb)


def show_balance(chat_id, user_id):
    """Показывает текущий баланс активной поездки"""
    trip = db.get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Нет активного путешествия. Сначала создайте или выберите его.", reply_markup=main_menu_markup())
        return
    bot.send_message(
        chat_id,
        f"💰 <b>{trip['name']}</b>\n\n"
        f"Остаток: <b>{fmt_amount(trip['away_balance'])} {trip['away_currency']}</b> = "
        f"<b>{fmt_amount(trip['home_balance'])} {trip['home_currency']}</b>\n"
        f"Курс: 1 {trip['away_currency']} = {trip['rate']:.4f} {trip['home_currency']}",
        parse_mode="HTML",
        reply_markup=main_menu_markup()
    )


def show_history(chat_id, user_id):
    """Показывает последние расходы по активной поездке"""
    trip = db.get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Нет активного путешествия.", reply_markup=main_menu_markup())
        return
    expenses = db.get_expenses(trip["id"], limit=20)
    total_away, total_home = db.get_total_expenses(trip["id"])
    if not expenses:
        bot.send_message(
            chat_id,
            f"📋 История расходов — {trip['name']}\n\nПока нет расходов.",
            reply_markup=main_menu_markup()
        )
        return
    # Формируем список расходов
    lines = [f"📋 <b>{trip['name']}</b> — последние {len(expenses)} операций\n"]
    for e in expenses:
        date_str = e["created_at"][:16] if e["created_at"] else "?"
        lines.append(
            f"  {date_str}  —  {fmt_amount(e['amount_away'])} {trip['away_currency']} "
            f"(= {fmt_amount(e['amount_home'])} {trip['home_currency']})"
        )
    lines.append(f"\nИтого потрачено: {fmt_amount(total_away)} {trip['away_currency']} = {fmt_amount(total_home)} {trip['home_currency']}")
    bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML", reply_markup=main_menu_markup())


def start_rate_change(chat_id, user_id):
    """Начинает процесс изменения обменного курса"""
    trip = db.get_active_trip(user_id)
    if not trip:
        bot.send_message(chat_id, "Нет активного путешествия.", reply_markup=main_menu_markup())
        return
    set_state(user_id, "await_rate_manual", {"trip_id": trip["id"]})
    bot.send_message(
        chat_id,
        f"📊 Текущий курс: 1 {trip['away_currency']} = {trip['rate']:.4f} {trip['home_currency']}\n\n"
        f"Введите новый курс (1 {trip['away_currency']} = ? {trip['home_currency']}):"
    )


# ==================== ОБРАБОТЧИК CALLBACK (ИНЛАЙН-КНОПКИ) ====================

@bot.callback_query_handler(func=lambda c: True)
def on_callback(query):
    """Главный обработчик всех callback-запросов от инлайн-кнопок"""
    try:
        _on_callback_impl(query)
    except Exception:
        try:
            bot.answer_callback_query(query.id, "⚠️ Ошибка, попробуйте снова")
        except Exception:
            pass


def _on_callback_impl(query):
    """Реализация обработки callback-запросов"""
    data = query.data
    chat_id = query.message.chat.id
    user_id = query.from_user.id

    # --- Возврат в главное меню ---
    if data == "menu":
        clear_state(user_id)
        bot.edit_message_text("Главное меню:", chat_id, query.message.message_id, reply_markup=main_menu_markup())
        bot.answer_callback_query(query.id)
        return

    # --- Создание новой поездки ---
    if data == "ntrip":
        clear_state(user_id)
        bot.answer_callback_query(query.id)
        set_state(user_id, "await_home_currency")
        bot.edit_message_text(
            "✈️ Создание нового путешествия\n\nВыберите страну отправления (домашняя валюта):",
            chat_id, query.message.message_id,
            reply_markup=country_keyboard("sethc")
        )
        return

    # --- Выбор домашней валюты (шаг 1) ---
    if data.startswith("sethc_"):
        country_name = data[len("sethc_"):]
        currency = COUNTRIES.get(country_name)
        if not currency:
            bot.answer_callback_query(query.id, "Страна не найдена", show_alert=True)
            return
        state = get_state(user_id) or {}
        state_data = state.get("data", {})
        state_data["home_currency"] = currency
        state_data["home_country"] = country_name
        set_state(user_id, "await_away_currency", state_data)
        bot.answer_callback_query(query.id)
        exclude = [country_name]
        bot.edit_message_text(
            f"✅ Домашняя валюта: {currency} ({country_name})\n\n"
            "Выберите страну назначения:",
            chat_id, query.message.message_id,
            reply_markup=country_keyboard("setac", exclude=exclude)
        )
        return

    # --- Выбор иностранной валюты (шаг 2) ---
    if data.startswith("setac_"):
        country_name = data[len("setac_"):]
        currency = COUNTRIES.get(country_name)
        if not currency:
            bot.answer_callback_query(query.id, "Страна не найдена", show_alert=True)
            return
        state = get_state(user_id) or {}
        state_data = state.get("data", {})
        state_data["away_currency"] = currency
        state_data["away_country"] = country_name
        set_state(user_id, "await_start_amount", state_data)
        bot.answer_callback_query(query.id)
        hc = state_data["home_currency"]
        hc_name = state_data["home_country"]
        bot.edit_message_text(
            f"✅ {hc_name} ({hc}) → {country_name} ({currency})\n\n"
            f"Введите начальную сумму в {hc} (сколько денег вы берёте с собой):",
            chat_id, query.message.message_id
        )
        return

    # --- Список поездок ---
    if data == "trips":
        bot.answer_callback_query(query.id)
        show_trips_list(chat_id, user_id)
        return

    # --- Переключение поездки ---
    if data.startswith("sw_"):
        trip_id = int(data[3:])
        db.switch_trip(user_id, trip_id)
        trip = db.get_trip(trip_id)
        bot.answer_callback_query(query.id, f"Активно: {trip['name']}")
        bot.edit_message_text(
            f"✅ Выбрано путешествие: <b>{trip['name']}</b>\n\n"
            f"Остаток: <b>{fmt_amount(trip['away_balance'])} {trip['away_currency']}</b> = "
            f"<b>{fmt_amount(trip['home_balance'])} {trip['home_currency']}</b>\n"
            f"Курс: 1 {trip['away_currency']} = {trip['rate']:.4f} {trip['home_currency']}",
            chat_id, query.message.message_id,
            parse_mode="HTML",
            reply_markup=main_menu_markup()
        )
        return

    # --- Просмотр баланса ---
    if data == "bal":
        bot.answer_callback_query(query.id)
        show_balance(chat_id, user_id)
        return

    # --- Просмотр истории ---
    if data == "hist":
        bot.answer_callback_query(query.id)
        show_history(chat_id, user_id)
        return

    # --- Изменение курса ---
    if data == "rate":
        bot.answer_callback_query(query.id)
        start_rate_change(chat_id, user_id)
        return

    # --- Подтверждение курса при создании поездки ---
    if data in ("rconf_y", "rconf_n"):
        on_rate_confirm(query)
        return

    # Если callback не распознан — просто подтверждаем получение
    bot.answer_callback_query(query.id)


# ==================== ОБРАБОТЧИК ТЕКСТОВЫХ СООБЩЕНИЙ ====================

@bot.message_handler(content_types=["text"])
def on_text(message):
    """Главный обработчик текстовых сообщений"""
    try:
        _on_text_impl(message)
    except Exception:
        try:
            bot.send_message(message.chat.id, "⚠️ Произошла ошибка. Попробуйте /menu", reply_markup=main_menu_markup())
        except Exception:
            pass


def _on_text_impl(message):
    """Реализация обработки текстовых сообщений"""
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text.strip()
    state = get_state(user_id)

    # --- Шаг: ожидание выбора домашней страны (текстовый ввод) ---
    if state and state["step"] == "await_home_currency":
        country_name = text
        currency = COUNTRIES.get(country_name)
        if not currency:
            bot.send_message(chat_id, f"Страна «{country_name}» не найдена. Выберите из списка кнопок below.",
                             reply_markup=country_keyboard("sethc"))
            return
        state["data"]["home_currency"] = currency
        state["data"]["home_country"] = country_name
        set_state(user_id, "await_away_currency", state["data"])
        bot.send_message(
            chat_id,
            f"✅ Домашняя валюта: {currency} ({country_name})\n\nВыберите страну назначения:",
            reply_markup=country_keyboard("setac", exclude=[country_name])
        )
        return

    # --- Шаг: ожидание выбора иностранной страны (текстовый ввод) ---
    if state and state["step"] == "await_away_currency":
        country_name = text
        currency = COUNTRIES.get(country_name)
        if not currency:
            bot.send_message(chat_id, f"Страна «{country_name}» не найдена. Выберите из списка кнопок.",
                             reply_markup=country_keyboard("setac", exclude=[state["data"]["home_country"]]))
            return
        state["data"]["away_currency"] = currency
        state["data"]["away_country"] = country_name
        set_state(user_id, "await_start_amount", state["data"])
        hc = state["data"]["home_currency"]
        bot.send_message(chat_id, f"✅ {country_name} ({currency})\n\nВведите начальную сумму в {hc}:")
        return

    # --- Шаг: ввод начальной суммы ---
    if state and state["step"] == "await_start_amount":
        amount = parse_number(text)
        if amount is None or amount <= 0:
            bot.send_message(chat_id, "Введите положительное число.")
            return
        state["data"]["start_amount"] = amount
        hc = state["data"]["home_currency"]
        ac = state["data"]["away_currency"]
        bot.send_message(chat_id, f"⏳ Получаю курс {hc} → {ac}...")
        # Запрашиваем курс из API
        try:
            resp = convert_currency(1, ac, hc)
            if not resp.get("success"):
                bot.send_message(chat_id, "❌ API не вернул данные. Попробуйте позже.", reply_markup=main_menu_markup())
                clear_state(user_id)
                return
            rate = resp["result"]
        except Exception:
            bot.send_message(chat_id, "❌ Ошибка при запросе к API. Попробуйте позже.", reply_markup=main_menu_markup())
            clear_state(user_id)
            return
        state["data"]["rate"] = rate
        away_amount = amount / rate
        set_state(user_id, "await_rate_confirm", state["data"])
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.row(
            types.InlineKeyboardButton("✅ Да, подходит", callback_data="rconf_y"),
            types.InlineKeyboardButton("✏️ Ввести вручную", callback_data="rconf_n")
        )
        bot.send_message(
            chat_id,
            f"📊 Текущий курс: 1 {ac} = {rate:.4f} {hc}\n\n"
            f"При начальной сумме {fmt_amount(amount)} {hc} вы получите ≈ {fmt_amount(away_amount)} {ac}\n\n"
            "Подходит этот курс?",
            reply_markup=kb
        )
        return

    # --- Шаг: ввод курса вручную (после нажатия "Ввести вручную") ---
    if state and state["step"] == "await_rate_confirm_manual":
        rate = parse_number(text)
        if rate is None or rate <= 0:
            bot.send_message(chat_id, "Введите положительное число (курс).")
            return
        state["data"]["rate"] = rate
        amount = state["data"]["start_amount"]
        away_amount = amount / rate
        hc = state["data"]["home_currency"]
        ac = state["data"]["away_currency"]
        set_state(user_id, "await_rate_confirm", state["data"])
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.row(
            types.InlineKeyboardButton("✅ Да, подходит", callback_data="rconf_y"),
            types.InlineKeyboardButton("✏️ Ввести заново", callback_data="rconf_n")
        )
        bot.send_message(
            chat_id,
            f"📊 Курс: 1 {ac} = {rate:.4f} {hc}\n\n"
            f"При начальной сумме {fmt_amount(amount)} {hc} вы получите ≈ {fmt_amount(away_amount)} {ac}\n\n"
            "Подходит этот курс?",
            reply_markup=kb
        )
        return

    # --- Шаг: изменение курса существующей поездки ---
    if state and state["step"] == "await_rate_manual":
        rate = parse_number(text)
        if rate is None or rate <= 0:
            bot.send_message(chat_id, "Введите положительное число.")
            return
        trip = db.get_trip(state["data"]["trip_id"])
        if trip:
            db.update_rate(trip["id"], rate)
            bot.send_message(
                chat_id,
                f"✅ Курс обновлён!\n\n"
                f"1 {trip['away_currency']} = {rate:.4f} {trip['home_currency']}",
                reply_markup=main_menu_markup()
            )
        clear_state(user_id)
        return

    # --- Если нет активного состояния — записываем расход автоматически ---
    # Если сообщение содержит число, сразу сохраняем расход с текущей датой
    number = parse_number(text)
    if number is not None and number > 0:
        trip = db.get_active_trip(user_id)
        if not trip:
            bot.send_message(chat_id, "Нет активного путешествия. Создайте или выберите его.", reply_markup=main_menu_markup())
            return
        amount_away = number
        # Конвертируем сумму по текущему курсу
        amount_home = amount_away * trip["rate"]
        # Сразу записываем расход в базу (дата проставляется автоматически)
        db.add_expense(trip["id"], user_id, amount_away, amount_home)
        # Получаем обновлённый баланс
        trip = db.get_trip(trip["id"])
        bot.send_message(
            chat_id,
            f"✅ Расход записан!\n\n"
            f"Потрачено: {fmt_amount(amount_away)} {trip['away_currency']} "
            f"(= {fmt_amount(amount_home)} {trip['home_currency']})\n\n"
            f"Остаток: {fmt_amount(trip['away_balance'])} {trip['away_currency']} = "
            f"{fmt_amount(trip['home_balance'])} {trip['home_currency']}",
            reply_markup=main_menu_markup()
        )
        return

    # --- Если число не распознано — подсказка ---
    if state:
        bot.send_message(chat_id, "Не понял. Отправьте число или используйте /menu для навигации.")
    else:
        bot.send_message(chat_id, "Отправьте число для записи расхода или /menu для навигации.")


def on_rate_confirm(query):
    """
    Обработчик подтверждения/отмены курса при создании поездки.
    rconf_y — курс подходит, создаём поездку
    rconf_n — курс не подходит, вводим вручную
    """
    user_id = query.from_user.id
    chat_id = query.message.chat.id
    state = get_state(user_id)

    if not state or state["step"] != "await_rate_confirm":
        bot.answer_callback_query(query.id)
        return

    # Пользователь выбрал ручной ввод курса
    if query.data == "rconf_n":
        bot.answer_callback_query(query.id)
        set_state(user_id, "await_rate_confirm_manual", state["data"])
        hc = state["data"]["home_currency"]
        ac = state["data"]["away_currency"]
        bot.edit_message_text(
            f"✏️ Введите курс вручную (1 {ac} = ? {hc}):",
            chat_id, query.message.message_id
        )
        return

    # Курс подходит — создаём поездку
    bot.answer_callback_query(query.id, "Путешествие создано!")
    d = state["data"]
    amount = d["start_amount"]
    rate = d["rate"]
    away_amount = amount / rate
    hc = d["home_currency"]
    ac = d["away_currency"]
    name = f"{d['home_country']} → {d['away_country']}"
    # Создаём поездку в базе данных
    trip_id = db.create_trip(user_id, name, hc, ac, rate, amount, away_amount)
    clear_state(user_id)
    bot.edit_message_text(
        f"🎉 Путешествие создано!\n\n"
        f"<b>{name}</b>\n"
        f"Начальная сумма: {fmt_amount(amount)} {hc}\n"
        f"Получено: {fmt_amount(away_amount)} {ac}\n"
        f"Курс: 1 {ac} = {rate:.4f} {hc}\n\n"
        f"Отправляйте числа — бот будет записывать расходы в {ac}.",
        chat_id, query.message.message_id,
        parse_mode="HTML",
        reply_markup=main_menu_markup()
    )


# ==================== ТОЧКА ВХОДА ====================

if __name__ == "__main__":
    # Инициализируем базу данных
    db.init_db()
    print("Бот запущен!")
    # Запускаем long polling с таймаутами для стабильной работы через Worker
    bot.infinity_polling(timeout=10, long_polling_timeout=5)
