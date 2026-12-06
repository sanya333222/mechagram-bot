import asyncio
import contextvars
import aiohttp
import logging
import os
import random
import sqlite3
import tempfile
import time
import uuid

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, FSInputFile, Message, PreCheckoutQuery, User
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ---------------- Настройки ----------------
BOT_TOKEN = os.getenv("BOT_TOKEN", "") or input("Вставь токен бота и нажми Enter: ").strip()
# Для Мехаграмма укажи адрес его Bot API, например https://api.mehagram.example
# Если пусто, используется обычный Telegram.
API_BASE = os.getenv("API_BASE", "https://mechagram.dev").rstrip("/")
OWNER_ADMINS = {1780292212, 1780293850}  # главные админы: выдают админку другим, снять их нельзя
ADMIN_IDS = set(OWNER_ADMINS)  # все админы: главные + выданные через админ-панель (хранятся в базе)
# Кому приходят уведомления (заходы, выигрыши, проигрыши). Это НЕ права админа, только получатели.
NOTIFY_IDS = set(OWNER_ADMINS) | {1780293850}
SUB_CHANNEL = "@casinoflash"               # канал с обязательной подпиской (бот должен быть админом канала)
SUB_URL = "https://t.me/casinoflash"
SUB_NOTIFY_ID = 1780292212                 # кому приходят уведомления о подписке на канал (он должен написать боту /start)
SUPPORT_USERNAME = "@workaem"
SUPPORT_URL = "https://t.me/workaem"  # куда писать по вопросам оплаты
TOPUP_AMOUNTS = [50, 100, 500, 1000]  # быстрые кнопки пополнения
TOPUP_MAX = 100_000                   # лимит Mechagram на один счёт
OWNER_ID = 1780293850                 # кому должны приходить звёзды (владелец бота в @BotFather)
CURRENCY = "⭐"
START_BALANCE = 500
DAILY_BONUS = 100
REF_BONUS = 150
CASES = {  # ключ: (название, цена, [(предмет, цена продажи, вес шанса)]). Порядок = порядок кнопок.
    # Шансы и цены как в RubUp. Сумма весов в каждом кейсе 100, поэтому вес = шанс в процентах.
    "start": ("📦 Стартовый ящик", 10, [
        ("📅 Desk Calendar", 3, 28), ("🍭 Lol Pop", 4, 22), ("🍬 Candy Cane", 5, 18),
        ("🍦 Ice Cream", 6, 12), ("🧁 Whip Cupcake", 12, 8), ("🍜 Instant Ramen", 15, 6),
        ("🎊 Big Year", 18, 4), ("🐍 Pet Snake", 40, 1.5), ("📦 Snake Box", 120, 0.5)]),
    "party": ("🎉 Вечеринка", 25, [
        ("🍫 Happy Brownie", 8, 25), ("🍭 Hypno Lollipop", 9, 20), ("🥚 Easter Egg", 10, 15),
        ("🃏 Jester Hat", 22, 12), ("✨ Party Sparkler", 25, 10), ("🧦 Xmas Stocking", 28, 8),
        ("🤡 Jack-in-the-Box", 55, 5), ("🍹 Holiday Drink", 70, 3), ("🔔 Jingle Bells", 150, 1.5),
        ("🎅 Santa Hat", 400, 0.5)]),
    "street": ("🏙 Уличный дроп", 50, [
        ("🔥 Chill Flame", 15, 28), ("🍨 Vice Cream", 16, 22), ("🛟 Pool Float", 18, 15),
        ("🗽 Liberty Figure", 45, 12), ("🎤 Snoop Dogg", 50, 9), ("🚬 Snoop Cigar", 100, 6),
        ("🛍 Swag Bag", 120, 4), ("✋ Westside Sign", 280, 2.5), ("🚗 Low Rider", 400, 1),
        ("🛹 Surge Board", 900, 0.5)]),
    "magic": ("🔮 Магический сундук", 100, [
        ("🌙 Lunar Snake", 30, 25), ("📱 Tama Gadget", 35, 20), ("🧪 Magic Potion", 80, 18),
        ("💘 Love Potion", 90, 12), ("🪔 Mirage Lamp", 160, 10), ("🧞 Genie Lamp", 180, 7),
        ("🎭 Myth Mask", 350, 4), ("👜 Loot Bag", 450, 2.5), ("🔮 Crystal Ball", 900, 1),
        ("🐸 Plush Pepe", 2500, 0.5)]),
    "lux": ("💎 Люкс-контейнер", 250, [
        ("⌚ Swiss Watch", 80, 28), ("🎀 Bow Tie", 90, 20), ("💍 Diamond Ring", 180, 15),
        ("💍 Bonded Ring", 200, 12), ("📿 Nail Bracelet", 350, 9), ("💠 Gem Signet", 400, 7),
        ("🧢 Durov's Cap", 700, 4), ("🕶 Durov's Glasses", 900, 3), ("🪖 Heroic Helmet", 2000, 1.5),
        ("💖 Heart Locket", 4000, 0.5)]),
    "safe": ("🗄 Элитный сейф", 500, [
        ("🧸 Toy Bear", 150, 25), ("🙀 Scared Cat", 180, 20), ("😺 Neko Helmet", 350, 15),
        ("💪 Mighty Arm", 400, 12), ("⚔️ Light Sword", 700, 9), ("💎 Ion Gem", 800, 7),
        ("✨ Astral Shard", 1200, 5), ("🐕 Resistance Dog", 1800, 3.5), ("🏆 Mini Oscar", 3500, 2),
        ("🍑 Precious Peach", 5000, 1), ("🏆 Algorithm Cup", 8000, 0.5)]),
    "season": ("🌸 Сезонный пак", 75, [
        ("🎂 Homemade Cake", 20, 22), ("🕯 B-Day Candle", 22, 18), ("🍪 Cookie Heart", 25, 14),
        ("🍪 Ginger Cookie", 55, 11), ("🌹 Eternal Rose", 60, 9), ("💐 Pretty Posy", 65, 7),
        ("💐 Lush Bouquet", 120, 6), ("🌸 Sakura Flower", 130, 5), ("🕯 Eternal Candle", 280, 4),
        ("💝 Valentine Box", 350, 2.5), ("💘 Cupid Charm", 700, 1), ("💔 Trapped Heart", 1000, 0.5)]),
    "mystic": ("🧙 Мистический ящик", 150, [
        ("👁 Evil Eye", 45, 22), ("🏺 Hex Pot", 50, 18), ("🧹 Flying Broom", 100, 15),
        ("🧙 Witch Hat", 110, 12), ("🪆 Voodoo Doll", 200, 10), ("💀 Electric Skull", 220, 8),
        ("🎃 Mad Pumpkin", 240, 6), ("💀 Skull Flower", 450, 4), ("🍄 Spy Agaric", 500, 3),
        ("👅 Sharp Tongue", 1100, 1.5), ("🐸 Kissed Frog", 2000, 0.5)]),
}
CASE_DESC = {  # короткое описание под названием кейса
    "start": "Дешёвые подарки", "party": "Праздничные подарки", "street": "Снуп, флеймы, флоуты", "magic": "Зелья, маски, лампа", "lux": "Часы, кольца, шлемы", "safe": "Топ-коллекции", "season": "Цветы, торт, свечи", "mystic": "Черепа, метлы, куклы",
}
OPEN_COUNTS = [1, 3, 5, 25, 50, 100]  # сколько кейсов можно открыть за раз
# Старые предметы: остаются в инвентаре у тех, кто их уже выбил, и продаются как раньше
LEGACY_ITEMS = {
    "🪙 Монета": 20, "🔩 Железка": 40, "📦 Ящик": 70, "🍀 Клевер": 130, "💰 Мешок": 300,
    "🥉 Бронза": 50, "🥈 Серебро": 100, "🥇 Золото": 180, "💍 Кольцо": 400, "🏺 Реликвия": 900,
    "🔹 Осколок": 150, "💠 Кристалл": 320, "🔮 Шар": 600, "🏆 Кубок": 1200, "🐉 Дракон": 3000,
    "💎 Огранённый": 500, "💎 Чистый": 1000, "🌟 Звезда": 1800, "🚀 Ракета": 4000, "🌌 Галактика": 8000,
    "🔥 Пламя": 1500, "⚡ Молния": 3500, "🌠 Комета": 6000, "🪐 Планета": 12000, "👑 Корона": 30000,
    # убраны из кейсов, но у тех, кто успел выбить, остаются в инвентаре и продаются
    "🎁 Gift": 110, "🚀 Rocket": 350, "🐸 Kissed Frog (старый)": 1100, "🗡 Light Sword": 2500,
    "🐱 Scared Cat": 3200, "🍑 Precious Peach (старый)": 9000,
    # предметы из прошлых кейсов: у кого они уже выбиты, остаются в инвентаре и продаются по старой цене
    "🍭 Lol Pop (старый)": 15, "🎈 Balloon": 20, "💝 Heart": 25, "🍩 Donut": 32,
    "🧸 Bear": 40, "🍬 Candy Cane (старый)": 55, "🌹 Rose": 65, "🌷 Tulip": 75,
    "🐰 Jelly Bunny": 85, "🎅 Santa Hat (старый)": 45, "🎀 Gift Bow": 60, "🎂 Cake": 75,
    "🧪 Magic Potion (старый)": 105, "💐 Bouquet": 130, "🍾 Champagne": 200, "🥂 Cheers": 230,
    "💘 Love Potion (старый)": 260, "🍪 Cookie Heart (старый)": 90, "🍷 Spiced Wine": 130, "🪙 Gold Coin": 180,
    "🏆 Trophy": 230, "💍 Ring": 400, "💎 Diamond": 700, "🌟 Star Badge": 760,
    "🧿 Evil Eye": 850, "🕹 Tama Gadget": 350, "📻 Record Player": 600, "🎮 Retro Console": 700,
    "🎩 Top Hat": 800, "🔭 Telescope": 1100, "🕰 Swiss Watch": 1400, "🪔 Genie Lamp": 2000,
    "🛸 UFO Toy": 2400, "🪬 Hamsa": 3000, "👜 Loot Bag (старый)": 1700, "💠 Astral Shard": 2100,
    "🔮 Crystal Ball (старый)": 2700, "🦅 Golden Eagle": 3500, "💀 Electric Skull (старый)": 4300, "🗿 Moai": 4700,
    "⛑ Heroic Helmet": 5200, "🐲 Dragon Egg": 6000, "🐸 Plush Pepe (старый)": 7000,
}
UPGRADE_EDGE = 0.95     # шанс = цена_старого / цена_нового * 0.95 (5% в пользу бота). Выше 0.9 нужно, чтобы был вариант с шансом 90%
UPGRADE_MIN_CHANCE = 5  # цели с шансом ниже этого процента не показываем
UPGRADE_CHEAP_MAX = 15                # подарки до этой цены включительно считаются дешёвыми
UPGRADE_TIERS_CHEAP = [90, 80, 70, 60, 50, 40, 30, 20, 10]  # какие шансы предлагать на выбор для дешёвых подарков
UPGRADE_TIERS_HIGH = [65, 60, 50, 40, 30, 20, 10]           # и для всех, что дороже
UPGRADE_TIER_SPREAD = 5               # если ближайший подарок дальше этого числа процентов от нужного шанса, вариант не показываем
BOOST_MULT = 1.5        # во сколько раз буст из админки повышает шансы
WIN_LIMIT = 80          # потолок шанса выигрыша в играх, % (меняется в админке; на апгрейд не влияет)
MONITOR_INTERVAL = 300  # как часто обновляется монитор игроков, секунд
MONITOR_PAGE = 10       # игроков на одной странице монитора
ITEM_PRICES = {**LEGACY_ITEMS, **{n: v for _, _, items in CASES.values() for n, v, _ in items}}
ITEM_LIST = list(ITEM_PRICES)  # индексы для callback_data (там лимит 64 байта)
UPGRADE_TARGETS = [n for _, _, items in CASES.values() for n, _, _ in items]  # во что можно апгрейдить

# ---------------- База данных ----------------
DB_PATH = os.getenv("DB_PATH", "bot.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript(
    """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY, username TEXT, balance INTEGER DEFAULT 0,
    ref_by INTEGER, last_bonus REAL DEFAULT 0, banned INTEGER DEFAULT 0,
    created REAL);
CREATE TABLE IF NOT EXISTS inventory(
    user_id INTEGER, item TEXT, qty INTEGER, PRIMARY KEY(user_id, item));
CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY, amount INTEGER, uses_left INTEGER);
CREATE TABLE IF NOT EXISTS promo_used(code TEXT, user_id INTEGER, PRIMARY KEY(code, user_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS payments(
    payload TEXT PRIMARY KEY, user_id INTEGER, amount INTEGER, status TEXT,
    charge_id TEXT UNIQUE, created REAL);
"""
)
def get_user(uid):
    return db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def add_balance(uid, amount):
    db.execute("UPDATE users SET balance = MAX(0, balance + ?) WHERE id=?", (amount, uid))
    db.commit()


def balance(uid):
    return get_user(uid)["balance"]


def add_item(uid, item, qty=1):
    db.execute(
        "INSERT INTO inventory VALUES(?,?,?) ON CONFLICT(user_id,item) DO UPDATE SET qty=qty+?",
        (uid, item, qty, qty),
    )
    db.commit()


def remove_item(uid, item):
    """Забирает 1 штуку из инвентаря. True, если предмет был."""
    cur = db.execute(
        "UPDATE inventory SET qty = qty - 1 WHERE user_id=? AND item=? AND qty>0", (uid, item))
    db.commit()
    return cur.rowcount > 0


# ---------------- Настройки в базе, буст, техработы ----------------
def get_setting(key, default="0"):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES(?, ?)", (key, str(value)))
    db.commit()


def migrate_old_items():
    """Один раз при первом запуске с новыми кейсами: у кого лежат старые предметы с теми же названиями,
    что и в новых кейсах, они переименовываются в «… (старый)» и продаются по старой цене.
    Иначе их цена молча поменялась бы на новую (кому-то в плюс, кому-то в минус)."""
    if get_setting("cases_v2") == "1":
        return
    for name in OLD_SAME_NAME:
        new_name = name + " (старый)"
        for r in db.execute("SELECT user_id, qty FROM inventory WHERE item=?", (name,)).fetchall():
            db.execute("INSERT INTO inventory(user_id, item, qty) VALUES(?,?,?) "
                       "ON CONFLICT(user_id, item) DO UPDATE SET qty = qty + excluded.qty",
                       (r["user_id"], new_name, r["qty"]))
        db.execute("DELETE FROM inventory WHERE item=?", (name,))
    db.commit()
    set_setting("cases_v2", "1")


OLD_SAME_NAME = ['🍭 Lol Pop', '🍬 Candy Cane', '🎅 Santa Hat', '🧪 Magic Potion', '💘 Love Potion', '🍪 Cookie Heart', '👜 Loot Bag', '🔮 Crystal Ball', '💀 Electric Skull', '🐸 Plush Pepe', '🐸 Kissed Frog', '🍑 Precious Peach']
migrate_old_items()

# Админы, которых главный админ выдал через админ-панель. off = кнопки, скрытые у этого админа.
db.execute("CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY, added_by INTEGER, created REAL, off TEXT DEFAULT '')")
db.commit()
for _r in db.execute("SELECT user_id FROM admins"):
    ADMIN_IDS.add(_r["user_id"])

# Админы, которые временно выключили у себя режим админа (играют как обычные игроки).
ADMIN_OFF = set()
for _r in db.execute("SELECT key FROM settings WHERE key LIKE 'adm_off_%' AND value='1'"):
    try:
        ADMIN_OFF.add(int(_r["key"][8:]))
    except ValueError:
        pass


def set_admin_mode(uid, on):
    if on:
        ADMIN_OFF.discard(uid)
    else:
        ADMIN_OFF.add(uid)
    db.execute("INSERT OR REPLACE INTO settings VALUES(?, ?)", (f"adm_off_{uid}", "0" if on else "1"))
    db.commit()


def boost_on():
    if get_setting("boost") != "1":
        return False
    until = float(get_setting("boost_until"))
    return until == 0 or time.time() < until  # 0 = без ограничения по времени


def set_boost(on, minutes=0):
    set_setting("boost", "1" if on else "0")
    set_setting("boost_until", time.time() + minutes * 60 if on and minutes else 0)


def boost_minutes_left():
    until = float(get_setting("boost_until"))
    return max(1, int((until - time.time() + 59) // 60)) if boost_on() and until else 0


def boost_mult():
    """Во сколько раз буст меняет шансы (меняется в админке: 0.5, 1, 2 и т.д.)."""
    try:
        return float(get_setting("boost_mult", BOOST_MULT))
    except ValueError:
        return BOOST_MULT


def boost_label():
    if not boost_on():
        return ""
    left = boost_minutes_left()
    tail = f" (ещё {left} мин)" if left else ""
    return f"🔥 Действует буст: шансы ×{boost_mult():g}{tail}\n"


def event_val(key):
    """Значение временного события (множитель или процент). 0, если выключено или время вышло."""
    value = float(get_setting("ev_" + key, "0"))
    until = float(get_setting("ev_" + key + "_until", "0"))
    if value <= 0 or (until and time.time() >= until):
        return 0
    return value


def set_event(key, value, minutes=0):
    set_setting("ev_" + key, value)
    set_setting("ev_" + key + "_until", time.time() + minutes * 60 if value and minutes else 0)


def event_left(key):
    until = float(get_setting("ev_" + key + "_until", "0"))
    return max(1, int((until - time.time() + 59) // 60)) if event_val(key) and until else 0


def daily_bonus():
    return int(round(int(get_setting("daily_bonus", DAILY_BONUS)) * (event_val("dailyx") or 1)))


def ref_bonus():
    return int(round(int(get_setting("ref_bonus", REF_BONUS)) * (event_val("refx") or 1)))


def cashback_pct():
    return event_val("cashback")


def cashback_for(loss):
    """Кэшбэк с проигрыша (звёзд). Сразу зачисляется вызывающим кодом."""
    return int(loss * cashback_pct() // 100) if loss > 0 else 0


FEATURES = {  # ключ: (название, точные callback_data, префиксы)
    "case": ("📦 Кейсы", {"case"}, ("cs:", "co:")),
    "games": ("🎮 Мини-игры", {"games"}, ("g:", "b:", "p:", "cr:", "cw:")),
    "up": ("⬆️ Апгрейд", {"up"}, ("ups:", "upt:", "upg:")),
}


def feature_on(key):
    return get_setting("off_" + key) != "1"


def disabled_feature(data):
    """Название выключенного раздела, к которому относится кнопка, или None."""
    for key, (title, exact, prefixes) in FEATURES.items():
        if (data in exact or data.startswith(prefixes)) and not feature_on(key):
            return title
    return None


def win_limit():
    return int(get_setting("win_limit", WIN_LIMIT))


def topup_bonus_pct():
    """Действующий бонус к пополнению в процентах (0, если выключен или время вышло)."""
    pct = int(get_setting("topup_bonus", "0"))
    until = float(get_setting("topup_bonus_until", "0"))
    if pct <= 0 or (until and time.time() >= until):
        return 0
    return pct


def topup_bonus_label():
    pct = topup_bonus_pct()
    if not pct:
        return ""
    until = float(get_setting("topup_bonus_until", "0"))
    tail = f" (ещё {max(1, int((until - time.time() + 59) // 60))} мин)" if until else ""
    return f"🎉 Акция: +{pct}% звёзд к пополнению{tail}\n\n"


def maintenance_on():
    return get_setting("maintenance") == "1"


def case_weights(price, items):
    """Веса предметов кейса. При бусте шанс предметов дороже кейса растёт в BOOST_MULT раз,
    а шансы остальных пропорционально уменьшаются."""
    weights = [w for *_, w in items]
    if not boost_on():
        return weights
    total = sum(weights)
    good = sum(w for _, v, w in items if v > price)
    if good <= 0 or good >= total:
        return weights
    new_good = min(total, good * boost_mult())
    up, down = new_good / good, (total - new_good) / (total - good)
    return [w * (up if v > price else down) for _, v, w in items]


def nearest_target(src_price):
    """Ближайший по цене подарок дороже исходного (цель апгрейда выбирается сама)."""
    cands = [n for n in UPGRADE_TARGETS if ITEM_PRICES[n] > src_price
             and upgrade_chance(src_price, ITEM_PRICES[n]) >= UPGRADE_MIN_CHANCE]
    if not cands:
        return None
    return min(cands, key=lambda n: (ITEM_PRICES[n], ITEM_LIST.index(n)))


def upgrade_chance(src_price, tgt_price):
    """Шанс апгрейда зависит только от цен подарков. Буст и лимит шанса из админки на него не влияют."""
    return min(100.0, src_price / tgt_price * UPGRADE_EDGE * 100)


def upgrade_options(src_price):
    """Что можно выбрать при апгрейде подарка за src_price: [(режим, название цели)].
    Для дешёвых подарков (до UPGRADE_CHEAP_MAX) предлагаются шансы из UPGRADE_TIERS_CHEAP, для остальных из UPGRADE_TIERS_HIGH.
    Чем ниже шанс, тем дороже подарок. Первым идёт вариант «Авто» (самый высокий из доступных шансов)."""
    tiers = UPGRADE_TIERS_CHEAP if src_price <= UPGRADE_CHEAP_MAX else UPGRADE_TIERS_HIGH
    cands = [(n, upgrade_chance(src_price, ITEM_PRICES[n])) for n in UPGRADE_TARGETS
             if ITEM_PRICES[n] > src_price and upgrade_chance(src_price, ITEM_PRICES[n]) >= UPGRADE_MIN_CHANCE]
    chosen = []
    for tier in tiers:
        if not cands:
            break
        name, ch = min(cands, key=lambda x: (abs(x[1] - tier), ITEM_PRICES[x[0]], ITEM_LIST.index(x[0])))
        if abs(ch - tier) <= UPGRADE_TIER_SPREAD and name not in chosen:
            chosen.append(name)
    chosen.sort(key=lambda n: ITEM_PRICES[n])
    return [("auto" if k == 0 else "tier", n) for k, n in enumerate(chosen)]


# ---------------- Клавиатуры ----------------
def main_kb():
    b = InlineKeyboardBuilder()
    b.button(text="📦 Открыть кейс", callback_data="case")
    b.button(text="🎮 Мини-игры", callback_data="games")
    b.button(text="⬆️ Апгрейд", callback_data="up")
    b.button(text="🎁 Ежедневный бонус", callback_data="daily")
    b.button(text="👥 Рефералы", callback_data="refs")
    b.button(text="🎟 Ввести промокод", callback_data="promo")
    b.button(text="🎒 Инвентарь", callback_data="inv")
    b.button(text="👤 Профиль", callback_data="profile")
    b.button(text="🏆 Топы лидеров", callback_data="top")
    b.button(text="💳 Пополнить", callback_data="topup")
    b.button(text="📤 Вывести", callback_data="withdraw")
    b.adjust(1, 2, 2, 2, 2, 2)
    return b.as_markup()


def back_kb(extra=None):
    b = InlineKeyboardBuilder()
    for text, data in extra or []:
        b.button(text=text, callback_data=data)
    b.button(text="⬅️ В меню", callback_data="menu")
    b.adjust(1)
    return b.as_markup()


def menu_text(uid):
    return f"Главное меню.\nБаланс: {balance(uid)} {CURRENCY}"


# ---------------- Бан-проверка ----------------
CUR_UID = contextvars.ContextVar("cur_uid", default=0)


class BanMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user:
            CUR_UID.set(user.id)
        message = getattr(event, "message", None)
        if message and getattr(message, "successful_payment", None):
            return await handler(event, data)  # звёзды уже списаны, зачисляем всегда
        if user:
            row = get_user(user.id)
            if row and row["banned"]:
                return
            if user.id in ADMIN_IDS and message and (message.text or "").split("@")[0].strip() == "/adm":
                return await handler(event, data)  # /adm работает всегда, чтобы админ мог вернуть себе режим админа
            if maintenance_on() and not is_admin(user.id):
                text = "🛠 Идут технические работы. Загляни чуть позже."
                if getattr(event, "pre_checkout_query", None):
                    await event.pre_checkout_query.answer(ok=False, error_message=text)
                    return
                if getattr(event, "callback_query", None):
                    await event.callback_query.answer(text, show_alert=True)
                elif getattr(event, "message", None):
                    await event.message.answer(text)
                return
            query = getattr(event, "callback_query", None)
            if query and not is_admin(user.id):
                title = disabled_feature(query.data or "")
                if title:
                    await query.answer(f"{title}: временно выключено", show_alert=True)
                    return
            # обязательная подписка: пускаем только /start, проверку подписки и поддержку по оплате
            if (message or query) and not is_admin(user.id) and sub_required():
                text = (message.text or "") if message else ""
                free = text.startswith("/start") or text.startswith("/paysupport") or (query and query.data == "checksub")
                if not free and not await is_subscribed(data["bot"], user.id):
                    if query:
                        await query.answer()
                        if query.message:
                            await query.message.answer(sub_text(), reply_markup=sub_kb())
                    else:
                        await message.answer(sub_text(), reply_markup=sub_kb())
                    return
        return await handler(event, data)


router = Router()


class St(StatesGroup):
    promo = State()
    bet_coin = State()
    admin_input = State()
    topup = State()


# ---------------- Оплата звёздами (XTR) ----------------
async def api_call(bot, method, params):
    """Прямой запрос к Bot API Mechagram. Всегда возвращает словарь с ключом ok."""
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            async with http.post(f"{API_BASE}/bot{bot.token}/{method}", json=params) as r:
                return await r.json(content_type=None)
    except Exception as e:
        # текст исключения не показываем: в нём может быть адрес с токеном
        return {"ok": False, "description": f"нет связи с сервером ({type(e).__name__})"}


# ---------------- Обязательная подписка ----------------
_sub_cache = {}      # uid -> до какого времени считаем, что подписан (чтобы не дёргать API на каждый клик)
_sub_warn_at = 0.0   # когда последний раз предупреждали админов, что проверка не работает


def sub_required():
    return get_setting("off_sub") != "1"


def sub_text():
    return f"👋 Сначала подпишись на канал {SUB_CHANNEL}, потом нажми кнопку «Проверить» ниже."


def sub_kb():
    b = InlineKeyboardBuilder()
    b.button(text="📢 Подписаться", url=SUB_URL)
    b.button(text="✅ Проверить", callback_data="checksub")
    b.adjust(1)
    return b.as_markup()


async def is_subscribed(bot, uid, force=False):
    """Подписан ли игрок на канал. Админам и выключенной подписке всегда True."""
    global _sub_warn_at
    if is_admin(uid) or not sub_required():
        return True
    now = time.time()
    if not force and _sub_cache.get(uid, 0) > now:
        return True
    res = await api_call(bot, "getChatMember", {"chat_id": SUB_CHANNEL, "user_id": uid})
    if not res.get("ok"):
        desc = str(res.get("description", ""))
        if "user not found" in desc.lower():
            return False
        # проверить не вышло (например, бот не админ канала): никого не блокируем, но предупреждаем админов
        if now - _sub_warn_at > 1800:
            _sub_warn_at = now
            for admin_id in NOTIFY_IDS:
                try:
                    await bot.send_message(admin_id, f"⚠️ Не могу проверить подписку на {SUB_CHANNEL}: {desc}\n"
                                                     "Сделай бота админом канала. Пока подписка не проверяется.")
                except Exception:
                    pass
        return True
    r = res.get("result", {})
    status = r.get("status")
    ok = status in ("creator", "administrator", "member") or (status == "restricted" and r.get("is_member"))
    if ok:
        _sub_cache[uid] = now + 300
    return bool(ok)


async def send_topup_invoice(bot, uid, amount):
    """Выставляет счёт на amount звёзд. Возвращает None или текст ошибки."""
    payload = f"topup_{uuid.uuid4().hex}"
    db.execute("INSERT INTO payments VALUES(?,?,?,'created',NULL,?)", (payload, uid, amount, time.time()))
    db.commit()
    res = await api_call(bot, "sendInvoice", {
        "chat_id": uid,
        "title": f"Пополнение на {amount} {CURRENCY}",
        "description": f"{amount} игровых звёзд на баланс в боте. Вывести их из бота нельзя.",
        "payload": payload,
        "currency": "XTR",
        "provider_token": "",
        "prices": [{"label": "Пополнение", "amount": amount}],
    })
    if res.get("ok"):
        return None
    logging.warning("sendInvoice: %s", res.get("description"))
    return res.get("description", "неизвестная ошибка")


@router.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    row = db.execute("SELECT * FROM payments WHERE payload=?", (q.invoice_payload,)).fetchone()
    ok = (row is not None and row["user_id"] == q.from_user.id and row["amount"] == q.total_amount
          and q.currency == "XTR" and row["status"] == "created")
    if ok:
        await q.answer(ok=True)
    else:
        await q.answer(ok=False, error_message="Счёт недействителен. Создай новый через «Пополнить».")


def credit_payment(uid, payload, amount, charge_id):
    """Зачисляет оплату ровно один раз. Возвращает сумму зачисления с бонусом (0, если уже зачислено)."""
    with db:  # статус и баланс меняются одной транзакцией
        cur = db.execute(
            "UPDATE payments SET status='paid', charge_id=? "
            "WHERE payload=? AND user_id=? AND amount=? AND status='created'",
            (charge_id, payload, uid, amount))
        if cur.rowcount != 1:
            return 0
        db.execute("INSERT OR IGNORE INTO users(id, balance, created) VALUES(?,0,?)", (uid, time.time()))
        bonus = amount * topup_bonus_pct() // 100
        db.execute("UPDATE users SET balance = balance + ? WHERE id=?", (amount + bonus, uid))
    return amount + bonus


# ----- Вывод звёзд владельцу бота -----
withdraw_lock = asyncio.Lock()


def auto_withdraw_on():
    return get_setting("auto_withdraw_v2", "0") == "1"  # по умолчанию выключен


async def withdraw_stars(bot):
    """Переводит весь баланс бота владельцу. Возвращает текст результата (None, если выводить нечего).
    Получателя сервер выбирает сам: это всегда владелец бота."""
    async with withdraw_lock:
        pending = get_setting("withdraw_pending", "")
        if pending:  # прошлый запрос без ответа: повторяем с тем же ключом, чтобы не списать дважды
            request_id, amount = pending.split(":")
            amount = int(amount)
        else:
            res = await api_call(bot, "getMyStarBalance", {})
            if not res.get("ok"):
                return f"⚠️ Не удалось узнать баланс бота: {res.get('description')}"
            amount = res["result"]["amount"]
            if amount <= 0:
                return None
            request_id = f"withdraw-{uuid.uuid4().hex}"
            set_setting("withdraw_pending", f"{request_id}:{amount}")
        res = await api_call(bot, "withdrawStarBalance", {"amount": amount, "request_id": request_id})
        if not res.get("ok"):
            code = res.get("error_code")
            if code and code < 500:  # окончательный отказ, в следующий раз создаём новый запрос
                set_setting("withdraw_pending", "")
            return f"⚠️ Вывод {amount} {CURRENCY} не прошёл: {res.get('description')}"
        set_setting("withdraw_pending", "")
        owner = res["result"].get("owner_user_id")
        if owner != OWNER_ID:
            set_setting("auto_withdraw_v2", "0")
            return (f"⚠️ {amount} {CURRENCY} ушли владельцу бота с ID {owner}, а не {OWNER_ID}. "
                    f"Автовывод выключен. Получателя можно сменить только сменой владельца бота.")
        return f"📤 Выведено {amount} {CURRENCY} на ID {owner}"


async def report_withdraw(bot):
    text = await withdraw_stars(bot)
    if text:
        for uid in NOTIFY_IDS:
            try:
                await bot.send_message(uid, text)
            except Exception:
                pass


@router.message(F.successful_payment)
async def paid(m: Message, state: FSMContext):
    p = m.successful_payment
    uid = m.from_user.id
    credited = credit_payment(uid, p.invoice_payload, p.total_amount, p.telegram_payment_charge_id)
    if credited:
        await state.clear()
        bonus = credited - p.total_amount
        extra = f" (из них бонус акции +{bonus})" if bonus else ""
        await m.answer(f"✅ Оплата получена! +{credited} {CURRENCY}{extra}\nБаланс: {balance(uid)} {CURRENCY}",
                       reply_markup=main_kb())
        await notify_win(m.bot, m.from_user, f"💳 пополнил баланс на {p.total_amount} {CURRENCY}")
        if auto_withdraw_on():
            await report_withdraw(m.bot)
        return
    known = db.execute("SELECT 1 FROM payments WHERE charge_id=?", (p.telegram_payment_charge_id,)).fetchone()
    if not known:  # оплата без записи о счёте (например, подменили базу): нужен админ
        logging.error("Неопознанный платёж от %s: %s", uid, p.telegram_payment_charge_id)
        await m.answer(f"Оплата получена, но счёт не найден. Напиши в поддержку: {SUPPORT_URL}")
        await notify_win(m.bot, m.from_user, f"⚠️ неопознанный платёж {p.total_amount} {CURRENCY}, "
                                             f"charge_id: {p.telegram_payment_charge_id}")


@router.message(Command("paysupport"))
async def paysupport(m: Message):
    await m.answer(f"По вопросам оплаты и возврата напиши: {SUPPORT_URL}\nТвой ID: {m.from_user.id}")


@router.callback_query(F.data == "topup")
async def cb_topup(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(c, f"{topup_bonus_label()}💳 Пополнение\n\n{CURRENCY} в боте это игровая валюта, а не настоящие звёзды Telegram.\n\nДля пополнения пиши {SUPPORT_USERNAME}", back_kb())
    await c.answer()


@router.callback_query(F.data.startswith("pay:"))
async def cb_pay(c: CallbackQuery, state: FSMContext):
    try:
        amount = int(c.data.split(":")[1])
    except ValueError:
        amount = 0
    if amount not in TOPUP_AMOUNTS:
        await c.answer()
        return
    await state.clear()
    await c.answer()
    error = await send_topup_invoice(c.bot, c.from_user.id, amount)
    if error:
        await c.message.answer(f"Не удалось выставить счёт: {error}", reply_markup=back_kb())


# ---------------- Пользователь ----------------
@router.message(CommandStart())
async def start(m: Message, command: CommandObject):
    uid = m.from_user.id
    is_new = get_user(uid) is None
    if is_new:
        ref = None
        if command.args and command.args.isdigit():
            ref = int(command.args)
            if ref == uid or get_user(ref) is None:
                ref = None
        db.execute(
            "INSERT INTO users(id, username, balance, ref_by, created) VALUES(?,?,?,?,?)",
            (uid, m.from_user.username, START_BALANCE, ref, time.time()),
        )
        db.commit()
        if ref:
            add_balance(ref, ref_bonus())
            add_balance(uid, ref_bonus())
            try:
                await m.bot.send_message(ref, f"👥 По твоей ссылке пришёл друг! +{ref_bonus()} {CURRENCY}")
            except Exception:
                pass
    else:
        db.execute("UPDATE users SET username=? WHERE id=?", (m.from_user.username, uid))
        db.commit()
    ref_txt = f" по ссылке игрока {ref}" if is_new and ref else ""
    # Сначала меню, потом уведомление админам в фоне: если отправка админам зависнет,
    # пользователь всё равно сразу получит меню.
    if not await is_subscribed(m.bot, uid):
        await m.answer(sub_text(), reply_markup=sub_kb())
    else:
        await m.answer(menu_text(uid), reply_markup=main_kb())
    asyncio.create_task(notify_win(m.bot, m.from_user, ("🆕 впервые зашёл в бота" + ref_txt) if is_new else "зашёл в бота"))


@router.callback_query(F.data == "checksub")
async def cb_checksub(c: CallbackQuery, state: FSMContext):
    uid = c.from_user.id
    if not await is_subscribed(c.bot, uid, force=True):
        await c.answer(f"Ты ещё не подписан на {SUB_CHANNEL}", show_alert=True)
        return
    if get_user(uid) is None:
        await c.answer("Отправь боту /start", show_alert=True)
        return
    await state.clear()
    try:
        await c.message.edit_text(menu_text(uid), reply_markup=main_kb())
    except Exception:
        await c.message.answer(menu_text(uid), reply_markup=main_kb())
    await c.answer("Подписка подтверждена ✅")
    if not is_admin(uid) and get_setting(f"sub_{uid}", "") != "1":
        set_setting(f"sub_{uid}", "1")
        who = f"@{c.from_user.username}" if c.from_user.username else c.from_user.full_name
        try:
            await c.bot.send_message(SUB_NOTIFY_ID, f"🔔 {who} (ID {uid}) подписался на {SUB_CHANNEL}")
        except Exception:
            logging.warning("Не удалось отправить уведомление о подписке на %s", SUB_NOTIFY_ID)


@router.callback_query(F.data == "menu")
async def cb_menu(c: CallbackQuery, state: FSMContext):
    await state.clear()
    await c.message.edit_text(menu_text(c.from_user.id), reply_markup=main_kb())
    await c.answer()


@router.callback_query(F.data == "withdraw")
async def cb_withdraw(c: CallbackQuery):
    await c.message.edit_text(f"📤 Вывод\n\n{CURRENCY} в боте это игровая валюта, а не настоящие звёзды Telegram.\n\nДля вывода пиши {SUPPORT_USERNAME}", reply_markup=back_kb())
    await c.answer()


# ----- Уведомления админу о выигрышах -----
notify_on = True


async def notify_win(bot, user, text):
    if not notify_on:
        return
    who = f"@{user.username}" if user.username else user.full_name
    for admin_id in NOTIFY_IDS:
        try:
            await bot.send_message(admin_id, f"🔔 {who} (ID {user.id}) {text}")
        except Exception:
            pass  # получатель ещё не писал боту /start или заблокировал его


# ----- Кейсы -----
async def show(c: CallbackQuery, text: str, kb):
    try:
        await c.message.edit_text(text, reply_markup=kb)
    except Exception:
        await c.message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "case")
async def cb_case(c: CallbackQuery):
    b = InlineKeyboardBuilder()
    for key, (title, price, _) in CASES.items():
        b.button(text=f"{title} — {price} {CURRENCY}", callback_data=f"cs:{key}")
    b.button(text="⬅️ В меню", callback_data="menu")
    b.adjust(1)
    await show(c, f"📦 Кейсы\nВаш баланс: {balance(c.from_user.id)} {CURRENCY}", b.as_markup())
    await c.answer()


def open_kb(key, price, bal):
    """Кнопки открытия: ×1, ×3, ×5, ×25, ×50, ×100."""
    b = InlineKeyboardBuilder()
    for n in OPEN_COUNTS:
        mark = "" if bal >= price * n else "🔒 "
        b.button(text=f"{mark}×{n} — {price * n} {CURRENCY}", callback_data=f"co:{key}:{n}")
    if bal < price:
        b.button(text="➕ Пополнить", callback_data="topup")
    b.button(text="‹ Кейсы", callback_data="case")
    b.button(text="🏠 Меню", callback_data="menu")
    b.adjust(2, 2, 2, 1, 2) if bal < price else b.adjust(2, 2, 2, 2)
    return b.as_markup()


@router.callback_query(F.data.startswith("cs:"))
async def cb_case_info(c: CallbackQuery):
    key = c.data.split(":")[1]
    if key not in CASES:
        await c.answer()
        return
    title, price, items = CASES[key]
    weights = case_weights(price, items)
    total = sum(weights)
    lines = [f"{n} — {round(w * 100 / total, 2):g}% (≈{v} {CURRENCY})" for (n, v, _), w in zip(items, weights)]
    payback = sum(w for (_, v, _), w in zip(items, weights) if v >= price) * 100 / total
    bal = balance(c.from_user.id)
    desc = CASE_DESC.get(key, "")
    text = f"{boost_label()}{title} — {price} {CURRENCY}\n" + (f"{desc}\n" if desc else "")
    text += "\nЧто может выпасть:\n" + "\n".join(lines)
    text += f"\n\n✅ Шанс окупа: {payback:.1f}%\n\nВаш баланс: {bal} {CURRENCY}"
    if bal < price:
        text += f"\nНе хватает {price - bal} {CURRENCY}"
    text += "\n\nСколько открыть?"
    await show(c, text, open_kb(key, price, bal))
    await c.answer()


@router.callback_query(F.data.startswith("co:"))
async def cb_case_open(c: CallbackQuery):
    uid = c.from_user.id
    parts = c.data.split(":")
    key = parts[1] if len(parts) > 1 else ""
    try:
        count = int(parts[2]) if len(parts) > 2 else 1
    except ValueError:
        count = 1
    if key not in CASES or count not in OPEN_COUNTS:
        await c.answer()
        return
    title, price, items = CASES[key]
    cost = price * count
    if balance(uid) < cost:
        await c.answer(f"Недостаточно звёзд: нужно {cost} {CURRENCY}", show_alert=True)
        return
    add_balance(uid, -cost)
    drops = random.choices(items, weights=case_weights(price, items), k=count)
    got = {}  # название -> [сколько, цена за штуку]
    for name, value, _ in drops:
        add_item(uid, name)
        got.setdefault(name, [0, value])[0] += 1
    total_value = sum(v * q for q, v in got.values())
    bal = balance(uid)

    if count == 1:
        name, value, _ = drops[0]
        text = (
            f"{title}\n\n🎁 Тебе выпало: {name}\nЦена продажи: {value} {CURRENCY}\n"
            f"{'✅ Окуп!' if value >= price else '❌ Не окупил'}\n"
            f"Предмет лежит в инвентаре.\nБаланс: {bal} {CURRENCY}"
        )
    else:
        # сверху вниз от самого дорогого к самому дешёвому
        lines = [f"{n} × {q} ({v * q} {CURRENCY}) {'✅' if v >= price else '❌'}" for n, (q, v) in sorted(got.items(), key=lambda x: -x[1][1])]
        diff = total_value - cost
        sign = "+" if diff >= 0 else ""
        text = (
            f"{title} ×{count}\n\n🎁 Выпало:\n" + "\n".join(lines)
            + f"\n\nПотрачено: {cost} {CURRENCY}\nСтоимость выпавшего: {total_value} {CURRENCY} ({sign}{diff})"
            f"\nВсё лежит в инвентаре.\nБаланс: {bal} {CURRENCY}"
        )
    kb = InlineKeyboardBuilder()
    kb.button(text=f"📦 Ещё ×{count} — {cost} {CURRENCY}", callback_data=f"co:{key}:{count}")
    kb.button(text="🔢 Другое количество", callback_data=f"cs:{key}")
    kb.button(text="📦 Все кейсы", callback_data="case")
    kb.button(text="🎒 Инвентарь", callback_data="inv")
    kb.button(text="⬅️ В меню", callback_data="menu")
    kb.adjust(1)
    await show(c, text, kb.as_markup())
    await c.answer()
    diff = total_value - cost
    mark = "🟢 выигрыш" if diff > 0 else ("🔴 проигрыш" if diff < 0 else "⚪ в ноль")
    if count == 1:
        msg = f"{mark}: выбил {drops[0][0]} (стоит {drops[0][1]} {CURRENCY}) из кейса «{title}» за {price} {CURRENCY}"
    else:
        listing = ", ".join(f"{n} ×{q}" for n, (q, _) in sorted(got.items(), key=lambda x: -x[1][1]))
        msg = (f"{mark}: открыл кейс «{title}» ×{count} за {cost} {CURRENCY}, выпало на {total_value} {CURRENCY} "
               f"({'+' if diff >= 0 else '−'}{abs(diff)}). Выпало: {listing}")
    await notify_win(c.bot, c.from_user, msg + f"\nБаланс: {bal} {CURRENCY}")


# ----- Инвентарь -----
@router.callback_query(F.data == "inv")
async def cb_inv(c: CallbackQuery):
    rows = db.execute("SELECT item, qty FROM inventory WHERE user_id=? AND qty>0", (c.from_user.id,)).fetchall()
    prices = ITEM_PRICES
    if not rows:
        await c.message.edit_text("🎒 Инвентарь пуст.", reply_markup=back_kb())
    else:
        total = sum(prices.get(r["item"], 0) * r["qty"] for r in rows)
        text = "🎒 Инвентарь:\n" + "\n".join(f"{r['item']} × {r['qty']}" for r in rows)
        text += f"\n\nВсё можно продать за {total} {CURRENCY}"
        await c.message.edit_text(text, reply_markup=back_kb([("💰 Продать всё", "sell_all")]))
    await c.answer()


@router.callback_query(F.data == "sell_all")
async def cb_sell_all(c: CallbackQuery):
    uid = c.from_user.id
    rows = db.execute("SELECT item, qty FROM inventory WHERE user_id=? AND qty>0", (uid,)).fetchall()
    prices = ITEM_PRICES
    total = sum(prices.get(r["item"], 0) * r["qty"] for r in rows)
    db.execute("DELETE FROM inventory WHERE user_id=?", (uid,))
    db.commit()
    add_balance(uid, total)
    await c.message.edit_text(f"💰 Продано за {total} {CURRENCY}\nБаланс: {balance(uid)} {CURRENCY}", reply_markup=back_kb())
    await c.answer()


# ----- Апгрейд подарков -----
@router.callback_query(F.data == "up")
async def cb_up(c: CallbackQuery):
    rows = db.execute("SELECT item, qty FROM inventory WHERE user_id=? AND qty>0", (c.from_user.id,)).fetchall()
    rows = [r for r in rows if r["item"] in ITEM_PRICES]
    if not rows:
        await show(c, "⬆️ Апгрейд\n\nИнвентарь пуст. Выбей подарок в кейсе и возвращайся.",
                   back_kb([("📦 Открыть кейс", "case")]))
        await c.answer()
        return
    rows.sort(key=lambda r: ITEM_PRICES[r["item"]])
    b = InlineKeyboardBuilder()
    for r in rows:
        n = r["item"]
        if not upgrade_options(ITEM_PRICES[n]):
            continue  # для самых дорогих подарков цели нет
        b.button(text=f"{n} × {r['qty']} ({ITEM_PRICES[n]} {CURRENCY})", callback_data=f"ups:{ITEM_LIST.index(n)}")
    b.button(text="⬅️ В меню", callback_data="menu")
    b.adjust(1)
    await show(c, "⬆️ Апгрейд подарка\n\nВыбери подарок, потом шанс: «Авто» берёт самый высокий из доступных, "
                  "а шанс поменьше даёт подарок подороже. Получится — заберёшь его, нет — подарок сгорит.",
               b.as_markup())
    await c.answer()


def _idx(s):
    try:
        i = int(s)
        return i if 0 <= i < len(ITEM_LIST) else None
    except ValueError:
        return None


@router.callback_query(F.data.startswith("ups:"))
async def cb_up_pick(c: CallbackQuery):
    i = _idx(c.data.split(":")[1])
    if i is None:
        await c.answer()
        return
    src_name = ITEM_LIST[i]
    src_price = ITEM_PRICES[src_name]
    have = db.execute("SELECT qty FROM inventory WHERE user_id=? AND item=?", (c.from_user.id, src_name)).fetchone()
    if not have or have["qty"] < 1:
        await c.answer("Этого предмета уже нет", show_alert=True)
        return
    opts = upgrade_options(src_price)
    if not opts:
        await c.answer("Для этого подарка нет цели для апгрейда", show_alert=True)
        return
    b = InlineKeyboardBuilder()
    for mode, tgt in opts:
        tp = ITEM_PRICES[tgt]
        ch = upgrade_chance(src_price, tp)
        b.button(text=f"{'🎲 Авто · ' if mode == 'auto' else ''}{ch:.0f}% → {tgt} ({tp} {CURRENCY})",
                 callback_data=f"upg:{i}:{ITEM_LIST.index(tgt)}")
    b.button(text="⬆️ Другой подарок", callback_data="up")
    b.adjust(1)
    await show(c, f"⬆️ Апгрейд\n\n{src_name} ({src_price} {CURRENCY}) × {have['qty']}\n\nВыбери шанс. "
                  "Чем он ниже, тем дороже подарок. Не повезёт — подарок сгорит.", b.as_markup())
    await c.answer()


async def _show_up_confirm(c: CallbackQuery, i, j):
    src_name, tgt_name = ITEM_LIST[i], ITEM_LIST[j]
    sp, tp = ITEM_PRICES[src_name], ITEM_PRICES[tgt_name]
    ch = upgrade_chance(sp, tp)
    text = (f"⬆️ Апгрейд\n\n{src_name} ({sp} {CURRENCY}) → {tgt_name} ({tp} {CURRENCY})\n"
            f"Шанс успеха: {ch:.1f}%\n\nЕсли не повезёт, {src_name} сгорит.")
    await show(c, text, back_kb([("🎲 Крутить", f"upg:{i}:{j}"), ("⬆️ Другой подарок", "up")]))
    await c.answer()


@router.callback_query(F.data.startswith("upt:"))
async def cb_up_confirm(c: CallbackQuery):
    parts = c.data.split(":")
    i, j = (_idx(parts[1]), _idx(parts[2])) if len(parts) == 3 else (None, None)
    if i is None or j is None:
        await c.answer()
        return
    await run_upgrade(c, i, j)


@router.callback_query(F.data.startswith("upg:"))
async def cb_up_go(c: CallbackQuery):
    parts = c.data.split(":")
    i, j = (_idx(parts[1]), _idx(parts[2])) if len(parts) == 3 else (None, None)
    if i is None or j is None:
        await c.answer()
        return
    await run_upgrade(c, i, j)


async def run_upgrade(c: CallbackQuery, i, j):
    uid = c.from_user.id
    src_name, tgt_name = ITEM_LIST[i], ITEM_LIST[j]
    sp, tp = ITEM_PRICES[src_name], ITEM_PRICES[tgt_name]
    if tgt_name not in [t for _, t in upgrade_options(sp)]:  # цель можно взять только из предложенных вариантов
        await c.answer()
        return
    if not remove_item(uid, src_name):  # сначала забираем, чтобы нельзя было крутить дважды
        await c.answer("Этого предмета уже нет", show_alert=True)
        return
    ch = upgrade_chance(sp, tp)
    await c.answer()
    await show(c, f"⬆️ Апгрейд\n\n{src_name} → {tgt_name}\nШанс: {ch:.1f}%\n\n🎲 Крутим...", None)
    await asyncio.sleep(1.2)
    win = random.random() * 100 < ch
    if win:
        add_item(uid, tgt_name)
        text = f"✅ Получилось!\n\n{src_name} → {tgt_name} ({tp} {CURRENCY})\nПодарок лежит в инвентаре."
    else:
        text = f"❌ Не повезло.\n\n{src_name} сгорел. Шанс был {ch:.1f}%."
    left = db.execute("SELECT qty FROM inventory WHERE user_id=? AND item=?", (uid, src_name)).fetchone()
    extra = []
    if left and left["qty"] > 0:
        extra.append((f"🔁 Ещё раз ({src_name} × {left['qty']})", f"upt:{i}:{j}"))
    extra += [("⬆️ Другой апгрейд", "up"), ("🎒 Инвентарь", "inv")]
    await show(c, text, back_kb(extra))
    if win:
        await notify_win(c.bot, c.from_user, f"🟢 апгрейд удался: {src_name} ({sp} {CURRENCY}) → {tgt_name} ({tp} {CURRENCY}), шанс {ch:.1f}%")
    else:
        await notify_win(c.bot, c.from_user, f"🔴 апгрейд не удался: {src_name} ({sp} {CURRENCY}) сгорел, цель {tgt_name} ({tp} {CURRENCY}), шанс {ch:.1f}%")


# ----- Мини-игры -----
BETS = [10, 50, 100, 500, 1000]
RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
GAMES = {  # ключ: (название, варианты выбора или None)
    "coin": ("🪙 Монетка (x1.8)", [("🦅 Орёл", "h"), ("🌑 Решка", "t")]),
    "dice": ("🎲 Кубики против бота (x1.8)", None),
    "slots": ("🎰 Слоты (три в ряд x10, два в ряд возврат)", None),
    "roul": ("🎡 Рулетка (цвет x2, зеро x36)", [("🔴 Красное", "r"), ("⚫ Чёрное", "b"), ("🟢 Зеро", "z")]),
    "hilo": ("⬆️ Больше или меньше 50 (x1.9)", [("⬆️ Больше", "hi"), ("⬇️ Меньше", "lo")]),
    "guess": ("🎯 Угадай число от 1 до 5 (x4)", [(str(i), str(i)) for i in range(1, 6)]),
    "rps": ("✊ Камень, ножницы, бумага (x1.9)", [("✊ Камень", "r"), ("✌️ Ножницы", "s"), ("✋ Бумага", "p")]),
    "card": ("🃏 Старшая карта (x1.9)", None),
    "mines": ("💣 Сапёр: 9 клеток, 3 мины (x1.4)", [(f"⬜ {i}", str(i)) for i in range(1, 10)]),
    "sum7": ("🎲 Сумма двух кубиков (x2.2, семёрка x5)", [("⬇️ Меньше 7", "lo"), ("7️⃣ Ровно 7", "eq"), ("⬆️ Больше 7", "hi")]),
    "wheel": ("🎪 Колесо фортуны (до x5)", None),
    "darts": ("🏹 Дартс (до x5)", None),
}
# исходы без выбора: (подпись, множитель, вес шанса)
WHEEL = [("💀 Пусто", 0, 30), ("🥀 Половина ставки", 0.5, 20), ("↩️ Возврат", 1.0, 20),
         ("🍀 x1.5", 1.5, 18), ("🔥 x2", 2, 9), ("👑 x5", 5, 3)]
DARTS = [("💨 Мимо", 0, 50), ("🟡 Внешнее кольцо, x1.2", 1.2, 30), ("🟠 Внутреннее кольцо, x2", 2, 15),
         ("🔴 Яблочко, x5", 5, 5)]


def resolve(game, choice):
    """Возвращает (множитель выплаты, текст результата)."""
    if game == "coin":
        res = random.choice("ht")
        name = "🦅 Орёл" if res == "h" else "🌑 Решка"
        return (1.8 if res == choice else 0), f"Выпало: {name}"
    if game == "dice":
        me, bot = random.randint(1, 6), random.randint(1, 6)
        mult = 1.8 if me > bot else (1.0 if me == bot else 0)
        return mult, f"🎲 Ты: {me}, бот: {bot}"
    if game == "slots":
        syms = ["🍒", "🍋", "🔔", "💎", "7️⃣"]
        r = [random.choice(syms) for _ in range(3)]
        mult = 10 if len(set(r)) == 1 else (1.0 if len(set(r)) == 2 else 0)
        return mult, "🎰 " + " ".join(r)
    if game == "roul":
        n = random.randint(0, 36)
        color = "z" if n == 0 else ("r" if n in RED else "b")
        names = {"z": "🟢 зеро", "r": "🔴 красное", "b": "⚫ чёрное"}
        if choice == "z":
            mult = 36 if n == 0 else 0
        else:
            mult = 2 if color == choice else 0
        return mult, f"🎡 Выпало {n}, {names[color]}"
    if game == "hilo":
        n = random.randint(1, 100)
        win = (n > 50) if choice == "hi" else (n < 50)
        return (1.9 if win else 0), f"Число: {n}"
    if game == "guess":
        n = random.randint(1, 5)
        return (4 if str(n) == choice else 0), f"Загадано: {n}"
    if game == "rps":
        names = {"r": "✊ камень", "s": "✌️ ножницы", "p": "✋ бумага"}
        bot = random.choice("rsp")
        if bot == choice:
            mult = 1.0
        else:
            mult = 1.9 if (choice, bot) in {("r", "s"), ("s", "p"), ("p", "r")} else 0
        return mult, f"Ты: {names[choice]}\nБот: {names[bot]}"
    if game == "card":
        faces = {11: "В", 12: "Д", 13: "К", 14: "Т"}
        me, bot = random.randint(2, 14), random.randint(2, 14)
        mult = 1.9 if me > bot else (1.0 if me == bot else 0)
        return mult, f"🃏 Твоя карта: {faces.get(me, me)}\nКарта бота: {faces.get(bot, bot)}"
    if game == "mines":
        mines = random.sample(range(1, 10), 3)
        field = ""
        for i in range(1, 10):
            field += "💣" if i in mines else ("✅" if str(i) == choice else "⬜")
            if i % 3 == 0:
                field += "\n"
        hit = int(choice) in mines
        return (0 if hit else 1.4), f"Клетка {choice}: {'💥 мина!' if hit else 'чисто!'}\n\n{field.strip()}"
    if game == "sum7":
        a, b = random.randint(1, 6), random.randint(1, 6)
        res = "lo" if a + b < 7 else ("hi" if a + b > 7 else "eq")
        mult = (5 if res == "eq" else 2.2) if res == choice else 0
        return mult, f"🎲 {a} + {b} = {a + b}"
    if game in ("wheel", "darts"):
        table = WHEEL if game == "wheel" else DARTS
        label, mult, _ = random.choices(table, weights=[w for *_, w in table])[0]
        return mult, label
    return 0, ""


def win_chance(game, choice):
    """Обычная вероятность выигрыша (выплата больше ставки)."""
    if game == "coin":
        return 0.5
    if game == "dice":
        return 15 / 36
    if game == "slots":
        return 1 / 25
    if game == "roul":
        return 1 / 37 if choice == "z" else 18 / 37
    if game == "hilo":
        return 0.5 if choice == "hi" else 0.49
    if game == "guess":
        return 0.2
    if game == "rps":
        return 1 / 3
    if game == "card":
        return 6 / 13
    if game == "mines":
        return 2 / 3
    if game == "sum7":
        return 6 / 36 if choice == "eq" else 15 / 36
    if game in ("wheel", "darts"):
        table = WHEEL if game == "wheel" else DARTS
        return sum(w for _, m, w in table if m > 1) / sum(w for *_, w in table)
    return 0


def play(game, choice):
    """resolve() с учётом буста и лимита: часть исходов переигрывается так,
    чтобы итоговый шанс выигрыша был равен обычному (или ×BOOST_MULT), но не выше лимита."""
    mult, result = resolve(game, choice)
    p = win_chance(game, choice)
    if not 0 < p < 1:
        return mult, result
    target = min(p * boost_mult() if boost_on() else p, win_limit() / 100)
    if target > p and mult <= 1 and random.random() < (target - p) / (1 - p):
        while mult <= 1:
            mult, result = resolve(game, choice)
    elif target < p and mult > 1 and random.random() < (p - target) / p:
        while mult > 1:
            mult, result = resolve(game, choice)
    return mult, result


@router.callback_query(F.data == "games")
async def cb_games(c: CallbackQuery):
    b = InlineKeyboardBuilder()
    for key, (title, _) in GAMES.items():
        b.button(text=title, callback_data=f"g:{key}")
    b.button(text="🐄 Коровка", callback_data="cw:bets")
    b.button(text="🚀 Краш (ставка подарком)", callback_data="cr:list")
    b.button(text="⬅️ В меню", callback_data="menu")
    b.adjust(1)
    await show(c, f"{boost_label()}🎮 Мини-игры\nБаланс: {balance(c.from_user.id)} {CURRENCY}", b.as_markup())
    await c.answer()


@router.callback_query(F.data.startswith("g:"))
async def cb_game_bets(c: CallbackQuery):
    key = c.data.split(":")[1]
    if key not in GAMES:
        await c.answer()
        return
    b = InlineKeyboardBuilder()
    for amt in BETS:
        b.button(text=f"{amt} {CURRENCY}", callback_data=f"b:{key}:{amt}")
    b.button(text="⬅️ Игры", callback_data="games")
    b.adjust(3, 2, 1)
    await show(c, f"{GAMES[key][0]}\nБаланс: {balance(c.from_user.id)} {CURRENCY}\nВыбери ставку:", b.as_markup())
    await c.answer()


async def do_play(c: CallbackQuery, key: str, amt: int, choice: str):
    uid = c.from_user.id
    if balance(uid) < amt:
        await c.answer("Недостаточно звёзд", show_alert=True)
        return
    add_balance(uid, -amt)
    mult, result = play(key, choice)
    payout = int(round(amt * mult))
    add_balance(uid, payout)
    net = payout - amt
    if net > 0:
        head = f"✅ Выигрыш +{net}"
    elif net == 0:
        head = "↩️ Ставка возвращена"
    else:
        head = f"❌ Проигрыш −{-net}"
    back = cashback_for(-net) if net < 0 else 0
    if back:
        add_balance(uid, back)
        head += f" {CURRENCY}\n💸 Кэшбэк +{back}"
    text = f"{GAMES[key][0]}\n\n{result}\n\n{head} {CURRENCY}\nБаланс: {balance(uid)} {CURRENCY}"
    await show(c, text, back_kb([("🔁 Ещё раз", f"b:{key}:{amt}"), ("🎮 Игры", "games")]))
    await c.answer()
    if net > 0:
        res = f"🟢 выиграл +{net} {CURRENCY}"
    elif net < 0:
        res = f"🔴 проиграл −{-net} {CURRENCY}"
    else:
        res = f"⚪ ставка возвращена"
    await notify_win(c.bot, c.from_user, f"{res} в игре «{GAMES[key][0]}» (ставка {amt}). Баланс: {balance(uid)} {CURRENCY}")


@router.callback_query(F.data.startswith("b:"))
async def cb_game_bet(c: CallbackQuery):
    try:
        _, key, amt = c.data.split(":")
        amt = int(amt)
    except ValueError:
        await c.answer()
        return
    if key not in GAMES or amt not in BETS:
        await c.answer()
        return
    choices = GAMES[key][1]
    if choices is None:
        await do_play(c, key, amt, "")
        return
    b = InlineKeyboardBuilder()
    for label, code in choices:
        b.button(text=label, callback_data=f"p:{key}:{amt}:{code}")
    b.button(text="⬅️ Ставка", callback_data=f"g:{key}")
    b.adjust(*([3] * (len(choices) // 3) if len(choices) > 5 else [len(choices)]), 1)
    await show(c, f"{GAMES[key][0]}\nСтавка: {amt} {CURRENCY}\nСделай выбор:", b.as_markup())
    await c.answer()


@router.callback_query(F.data.startswith("p:"))
async def cb_game_play(c: CallbackQuery):
    try:
        _, key, amt, choice = c.data.split(":")
        amt = int(amt)
    except ValueError:
        await c.answer()
        return
    choices = GAMES.get(key, (None, None))[1]
    if not choices or amt not in BETS or choice not in [code for _, code in choices]:
        await c.answer()
        return
    await do_play(c, key, amt, choice)


# ----- Коровка: переведи корову через поле -----
COW_STEPS = 8        # клеток до финиша
COW_EDGE = 0.93      # возврат игроку (7% в пользу бота)
cow_games = {}       # uid -> {"bet", "n", "done"}


def cow_p():
    return 0.85 if boost_on() else 0.80  # шанс пройти один шаг


def cow_mult(n):
    return round(COW_EDGE / (cow_p() ** n), 2) if n else 1.0


def cow_field(n, dead=False):
    cells = ["🟩"] * n + ["⬜"] * (COW_STEPS - n)
    if n < COW_STEPS:
        cells[n] = "💥" if dead else "🐄"
        if dead:
            cells[n] = "💥"
    return "".join(cells) + ("🏁" if n < COW_STEPS else "🐄🏁")


def cow_kb(n):
    b = InlineKeyboardBuilder()
    b.button(text="➡️ Шаг вперёд", callback_data="cw:step")
    if n > 0:
        b.button(text=f"💰 Забрать x{cow_mult(n):.2f}", callback_data="cw:take")
    b.adjust(1)
    return b.as_markup()


@router.callback_query(F.data == "cw:bets")
async def cb_cow_bets(c: CallbackQuery):
    b = InlineKeyboardBuilder()
    for amt in BETS:
        b.button(text=f"{amt} {CURRENCY}", callback_data=f"cw:start:{amt}")
    b.button(text="⬅️ Игры", callback_data="games")
    b.adjust(3, 2, 1)
    await show(c, f"{boost_label()}🐄 Коровка\n\n{cow_field(0)}\n\n"
                  f"Веди корову к финишу {COW_STEPS} шагов. Каждый шаг растит множитель, "
                  f"но на клетке может быть ловушка 💥. Забери выигрыш, пока корова цела.\n"
                  f"Баланс: {balance(c.from_user.id)} {CURRENCY}\nВыбери ставку:", b.as_markup())
    await c.answer()


@router.callback_query(F.data.startswith("cw:start:"))
async def cb_cow_start(c: CallbackQuery):
    uid = c.from_user.id
    try:
        amt = int(c.data.split(":")[2])
    except ValueError:
        await c.answer()
        return
    if amt not in BETS:
        await c.answer()
        return
    if uid in cow_games and not cow_games[uid]["done"]:
        await c.answer("Корова уже идёт", show_alert=True)
        return
    if balance(uid) < amt:
        await c.answer("Недостаточно звёзд", show_alert=True)
        return
    add_balance(uid, -amt)
    cow_games[uid] = {"bet": amt, "n": 0, "done": False}
    await show(c, f"🐄 Коровка\nСтавка: {amt} {CURRENCY}\n\n{cow_field(0)}\n\nДелай первый шаг!", cow_kb(0))
    await c.answer()


async def cow_finish(c: CallbackQuery, state, won: bool, mult: float):
    uid = c.from_user.id
    bet, n = state["bet"], state["n"]
    state["done"] = True
    cow_games.pop(uid, None)
    again = [("🐄 Ещё раз", f"cw:start:{bet}"), ("🎮 Игры", "games")]
    if won:
        payout = int(round(bet * mult))
        add_balance(uid, payout)
        await show(c, f"🐄 Коровка\n\n{cow_field(n)}\n\n✅ Забрал на x{mult:.2f}: +{payout - bet} {CURRENCY}\n"
                      f"Выплата: {payout} {CURRENCY}\nБаланс: {balance(uid)} {CURRENCY}", back_kb(again))
        res = f"🟢 выиграл +{payout - bet} {CURRENCY}" if payout > bet else "⚪ вышел в ноль"
    else:
        back = cashback_for(bet)
        if back:
            add_balance(uid, back)
        extra = f"\n💸 Кэшбэк +{back} {CURRENCY}" if back else ""
        await show(c, f"🐄 Коровка\n\n{cow_field(n, dead=True)}\n\n💥 Ловушка! Корова не дошла.\n"
                      f"❌ Проигрыш −{bet} {CURRENCY}{extra}\nБаланс: {balance(uid)} {CURRENCY}", back_kb(again))
        res = f"🔴 проиграл −{bet} {CURRENCY}"
    await c.answer()
    await notify_win(c.bot, c.from_user, f"{res} в игре «🐄 Коровка» (ставка {bet}, шагов {n}). Баланс: {balance(uid)} {CURRENCY}")


@router.callback_query(F.data == "cw:step")
async def cb_cow_step(c: CallbackQuery):
    state = cow_games.get(c.from_user.id)
    if not state or state["done"]:
        await c.answer("Игра уже закончилась", show_alert=True)
        return
    if random.random() >= cow_p():
        await cow_finish(c, state, False, 0)
        return
    state["n"] += 1
    n = state["n"]
    if n >= COW_STEPS:
        await cow_finish(c, state, True, cow_mult(n))
        return
    await show(c, f"🐄 Коровка\nСтавка: {state['bet']} {CURRENCY}\n\n{cow_field(n)}\n\n"
                  f"Шагов: {n}/{COW_STEPS}, множитель x{cow_mult(n):.2f}\n"
                  f"Сейчас заберёшь: {int(round(state['bet'] * cow_mult(n)))} {CURRENCY}", cow_kb(n))
    await c.answer()


@router.callback_query(F.data == "cw:take")
async def cb_cow_take(c: CallbackQuery):
    state = cow_games.get(c.from_user.id)
    if not state or state["done"] or state["n"] < 1:
        await c.answer("Игра уже закончилась", show_alert=True)
        return
    await cow_finish(c, state, True, cow_mult(state["n"]))


# ----- Краш: ставка подарком -----
crash_games = {}  # uid -> состояние активной игры


def crash_point():
    """Точка краха. Чем выше множитель, тем реже. Небольшой перевес в пользу бота (7%, при бусте 3%)."""
    edge = 0.97 if boost_on() else 0.93
    return min(100.0, max(1.0, round(edge / (1 - random.random()), 2)))


def crash_mult(tick):
    return round(1 + 0.15 * tick + 0.02 * tick * tick, 2)


def crash_kb(extra=None):
    return back_kb(extra or [("🚀 Другой подарок", "cr:list"), ("🎮 Игры", "games")])


@router.callback_query(F.data == "cr:list")
async def cb_crash_list(c: CallbackQuery):
    rows = db.execute("SELECT item, qty FROM inventory WHERE user_id=? AND qty>0", (c.from_user.id,)).fetchall()
    rows = sorted((r for r in rows if r["item"] in ITEM_PRICES), key=lambda r: ITEM_PRICES[r["item"]])
    if not rows:
        await show(c, "🚀 Краш\n\nУ тебя нет подарков. Выбей их в кейсе и возвращайся.",
                   back_kb([("📦 Открыть кейс", "case")]))
        await c.answer()
        return
    b = InlineKeyboardBuilder()
    for r in rows:
        n = r["item"]
        b.button(text=f"{n} × {r['qty']} — {ITEM_PRICES[n]} {CURRENCY}", callback_data=f"cr:pick:{ITEM_LIST.index(n)}")
    b.button(text="⬅️ Игры", callback_data="games")
    b.adjust(1)
    await show(c, f"{boost_label()}🚀 Краш\n\nПоставь подарок: множитель растёт, и пока ракета летит, "
                  f"нажми «Забрать» и получи звёзды: цена подарка × множитель. "
                  f"Не успеешь до краха, подарок сгорит.", b.as_markup())
    await c.answer()


@router.callback_query(F.data.startswith("cr:pick:"))
async def cb_crash_pick(c: CallbackQuery):
    i = _idx(c.data.split(":")[2])
    if i is None:
        await c.answer()
        return
    name = ITEM_LIST[i]
    have = db.execute("SELECT qty FROM inventory WHERE user_id=? AND item=?", (c.from_user.id, name)).fetchone()
    if not have or have["qty"] < 1:
        await c.answer("Этого предмета уже нет", show_alert=True)
        return
    await show(c, f"🚀 Краш\n\nСтавка: {name} ({ITEM_PRICES[name]} {CURRENCY})\n"
                  f"Забираешь на x2 получишь {ITEM_PRICES[name] * 2} {CURRENCY}.\n\nЗапускаем?",
               back_kb([("🚀 Запуск", f"cr:go:{i}"), ("🚀 Другой подарок", "cr:list")]))
    await c.answer()


@router.callback_query(F.data.startswith("cr:go:"))
async def cb_crash_go(c: CallbackQuery):
    uid = c.from_user.id
    i = _idx(c.data.split(":")[2])
    if i is None:
        await c.answer()
        return
    if uid in crash_games:
        await c.answer("Ты уже летишь", show_alert=True)
        return
    name = ITEM_LIST[i]
    value = ITEM_PRICES[name]
    if not remove_item(uid, name):
        await c.answer("Этого предмета уже нет", show_alert=True)
        return
    state = {"mult": 1.0, "done": False, "name": name}
    crash_games[uid] = state
    crash_at = crash_point()
    await c.answer()
    tick = 0
    try:
        while True:
            if state["done"]:
                return  # забрали кнопкой, итог уже показан
            if crash_mult(tick + 1) >= crash_at or crash_at <= 1.0:
                state["done"] = True
                state["mult"] = crash_at
                await show(c, f"💥 КРАШ на x{crash_at:.2f}!\n\n{name} сгорел.",
                           crash_kb([("🚀 Ещё раз", "cr:list"), ("🎮 Игры", "games")]))
                await notify_win(c.bot, c.from_user,
                                 f"🔴 краш: {name} ({value} {CURRENCY}) сгорел, ракета упала на x{crash_at:.2f}")
                return
            tick += 1
            mult = crash_mult(tick)
            state["mult"] = mult
            kb = InlineKeyboardBuilder()
            kb.button(text=f"💰 Забрать {int(value * mult)} {CURRENCY} (x{mult:.2f})", callback_data="cr:take")
            try:
                await c.message.edit_text(
                    f"🚀 Ракета летит!\n\n{name} ({value} {CURRENCY})\n📈 x{mult:.2f}\n"
                    f"Сейчас заберёшь: {int(value * mult)} {CURRENCY}", reply_markup=kb.as_markup())
            except Exception:
                pass
            await asyncio.sleep(1)
    finally:
        crash_games.pop(uid, None)


@router.callback_query(F.data == "cr:take")
async def cb_crash_take(c: CallbackQuery):
    uid = c.from_user.id
    state = crash_games.get(uid)
    if not state or state["done"]:
        await c.answer("Игра уже закончилась", show_alert=True)
        return
    state["done"] = True
    mult = state["mult"]
    name = state["name"]
    value = ITEM_PRICES[name]
    payout = int(value * mult)
    add_balance(uid, payout)
    await show(c, f"✅ Забрал на x{mult:.2f}!\n\n{name} → +{payout} {CURRENCY}\nБаланс: {balance(uid)} {CURRENCY}",
               crash_kb([("🚀 Ещё раз", "cr:list"), ("🎮 Игры", "games")]))
    await c.answer()
    diff = payout - value
    mark = "🟢" if diff >= 0 else "🔴"
    await notify_win(c.bot, c.from_user,
                     f"{mark} краш: забрал на x{mult:.2f}, {name} ({value} {CURRENCY}) → {payout} {CURRENCY}")


# ----- Ежедневный бонус -----
@router.callback_query(F.data == "daily")
async def cb_daily(c: CallbackQuery):
    uid = c.from_user.id
    left = get_user(uid)["last_bonus"] + 86400 - time.time()
    if left > 0:
        h, mn = int(left // 3600), int(left % 3600 // 60)
        text = f"🎁 Бонус уже получен. Следующий через {h} ч {mn} мин."
    else:
        db.execute("UPDATE users SET last_bonus=? WHERE id=?", (time.time(), uid))
        db.commit()
        amount = daily_bonus()
        add_balance(uid, amount)
        text = f"🎁 Ты получил {amount} {CURRENCY}!\nБаланс: {balance(uid)} {CURRENCY}"
    await c.message.edit_text(text, reply_markup=back_kb())
    await c.answer()


# ----- Рефералы -----
@router.callback_query(F.data == "refs")
async def cb_refs(c: CallbackQuery):
    uid = c.from_user.id
    me = await c.bot.me()
    count = db.execute("SELECT COUNT(*) FROM users WHERE ref_by=?", (uid,)).fetchone()[0]
    text = (
        f"👥 За каждого друга ты и он получаете по {ref_bonus()} {CURRENCY}.\n"
        f"Приглашено: {count}\n\nТвоя ссылка:\nhttps://t.me/{me.username}?start={uid}"
    )
    await c.message.edit_text(text, reply_markup=back_kb())
    await c.answer()


# ----- Промокод -----
@router.callback_query(F.data == "promo")
async def cb_promo(c: CallbackQuery, state: FSMContext):
    await state.set_state(St.promo)
    await c.message.edit_text("🎟 Отправь промокод:", reply_markup=back_kb())
    await c.answer()


@router.message(St.promo)
async def promo_input(m: Message, state: FSMContext):
    code = (m.text or "").strip().upper()
    uid = m.from_user.id
    row = db.execute("SELECT * FROM promos WHERE code=?", (code,)).fetchone()
    used = db.execute("SELECT 1 FROM promo_used WHERE code=? AND user_id=?", (code, uid)).fetchone()
    if not row or row["uses_left"] <= 0:
        text = "❌ Промокод не найден или закончился."
    elif used:
        text = "❌ Ты уже использовал этот промокод."
    else:
        db.execute("UPDATE promos SET uses_left=uses_left-1 WHERE code=?", (code,))
        db.execute("INSERT INTO promo_used VALUES(?,?)", (code, uid))
        db.commit()
        add_balance(uid, row["amount"])
        text = f"✅ Промокод активирован! +{row['amount']} {CURRENCY}\nБаланс: {balance(uid)} {CURRENCY}"
    await state.clear()
    await m.answer(text, reply_markup=back_kb())


# ----- Ввод суммы пополнения -----
@router.message(St.topup)
async def topup_input(m: Message, state: FSMContext):
    text = (m.text or "").strip()
    if not (text.isascii() and text.isdigit() and 1 <= int(text) <= TOPUP_MAX):
        await m.answer(f"Напиши целое число от 1 до {TOPUP_MAX}.", reply_markup=back_kb())
        return
    await state.clear()
    error = await send_topup_invoice(m.bot, m.from_user.id, int(text))
    if error:
        await m.answer(f"Не удалось выставить счёт: {error}", reply_markup=back_kb())


# ----- Профиль и топ -----
@router.callback_query(F.data == "profile")
async def cb_profile(c: CallbackQuery):
    u = get_user(c.from_user.id)
    refs = db.execute("SELECT COUNT(*) FROM users WHERE ref_by=?", (u["id"],)).fetchone()[0]
    text = f"👤 Профиль\nID: {u['id']}\nБаланс: {u['balance']} {CURRENCY}\nРефералов: {refs}"
    await c.message.edit_text(text, reply_markup=back_kb())
    await c.answer()


@router.callback_query(F.data == "top")
async def cb_top(c: CallbackQuery):
    rows = db.execute("SELECT id, username, balance FROM users ORDER BY balance DESC LIMIT 10").fetchall()
    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"{medals[i] if i < 3 else str(i + 1) + '.'} {('@' + r['username']) if r['username'] else r['id']} — {r['balance']} {CURRENCY}"
        for i, r in enumerate(rows)
    ]
    await c.message.edit_text("🏆 Топ лидеров:\n\n" + "\n".join(lines), reply_markup=back_kb())
    await c.answer()


# ---------------- Админ-панель ----------------
ADMIN_ACTIONS = {
    "give": ("➕ Выдать баланс", "Отправь: ID сумма"),
    "take": ("➖ Забрать баланс", "Отправь: ID сумма"),
    "promo": ("🎟 Создать промокод", "Отправь: КОД сумма количество_активаций"),
    "ban": ("🚫 Бан", "Отправь ID"),
    "unban": ("✅ Разбан", "Отправь ID"),
    "info": ("🔎 Инфо о пользователе", "Отправь ID"),
    "item": ("🎁 Выдать подарок", "Отправь: ID номер_подарка количество"),
    "delpromo": ("🗑 Удалить промокод", "Отправь КОД"),
    "boosttime": ("⏱ Буст на время", "Отправь, на сколько минут включить буст"),
    "giveall": ("💸 Раздача всем", "Отправь сумму, которую получит каждый незабаненный игрок"),
    "viewinv": ("🎒 Инвентарь игрока", "Отправь ID"),
    "resetdaily": ("🔄 Сбросить бонус", "Отправь ID или слово: все"),
    "pm": ("✉️ Написать игроку", "Отправь: ID текст сообщения"),
    "bonuses": ("⚙️ Размер бонусов", "Отправь: ежедневный_бонус реферальный_бонус"),
    "refund": ("↩️ Возврат платежа", "Отправь номер платежа из списка"),
    "takeitem": ("📤 Забрать подарок", "Отправь: ID номер_подарка количество"),
    "winlimit": ("🎚 Лимит шанса", "Отправь максимальный шанс выигрыша в процентах (1-100)"),
    "cast": ("📢 Рассылка", "Отправь текст рассылки"),
    "dailyx": ("🎁 Бонус дня ×N", "Отправь: множитель минуты\nНапример: 2 60 (ежедневный бонус ×2 на час)\nБез минут бессрочно: 2\nВыключить: 0"),
    "refx": ("👥 Рефбонус ×N", "Отправь: множитель минуты\nНапример: 2 120 (бонус за друга ×2 на 2 часа)\nВыключить: 0"),
    "cashback": ("💸 Кэшбэк проигрышей", "Отправь: процент минуты\nНапример: 10 60 (10% проигрыша в играх возвращается, на час)\nВыключить: 0"),
    "lottery": ("🎰 Розыгрыш", "Отправь: сколько_победителей сумма_каждому\nНапример: 3 500 (3 случайных игрока получат по 500)"),
    "boostmult": ("⚙️ Сила буста", "Отправь множитель шансов от 0.1 до 10\nНапример: 0.5 (шансы вдвое ниже), 1 (без изменений), 1.5, 2"),
    "find": ("🔍 Найти по нику", "Отправь ник или его часть (можно с @)"),
    "giftall": ("🎁 Подарок всем", "Отправь: номер_подарка количество (каждому незабаненному игроку)"),
    "topupbonus": ("🎉 Акция на пополнение", "Отправь: процент минуты\nНапример: 20 60 (+20% на час)\nБез минут акция бессрочная: 20\nВыключить: 0"),
    "addadmin": ("➕ Добавить админа", "Отправь ID пользователя, которому выдать админку (число).\nПосле этого можно включать и выключать ему отдельные кнопки."),
    "massgive": ("📋 Выдать списком", "Отправь столбиком, каждая строка: ID сумма\nНапример:\n123456789 100\n987654321 500\n(минус перед суммой забирает звёзды)"),
}


def is_admin(uid):
    return uid in ADMIN_IDS and uid not in ADMIN_OFF


def is_owner(uid):
    return uid in OWNER_ADMINS


# Кнопки, которые видит только главный админ.
OWNER_ONLY = {"admins", "addadmin", "ad", "at", "ar", "aall"}
# Новому админу эти кнопки выключены по умолчанию (деньги бота). Главный админ может включить.
SENSITIVE_DEFAULT_OFF = {"withdraw", "autowd", "botstars", "refund", "finance", "backup"}


def admin_off(uid):
    """Кнопки, выключенные у админа."""
    row = db.execute("SELECT off FROM admins WHERE user_id=?", (uid,)).fetchone()
    return {k for k in (row["off"] or "").split(",") if k} if row else set()


def save_admin_off(uid, off):
    db.execute("UPDATE admins SET off=? WHERE user_id=?", (",".join(sorted(off)), uid))
    db.commit()


def can_use(uid, key):
    """Можно ли админу нажимать эту кнопку. Главные админы могут всё."""
    if uid in OWNER_ADMINS or key == "admmode":
        return True
    if key in OWNER_ONLY:
        return False
    return key not in admin_off(uid)


def all_admin_keys():
    return ["mon"] + [k for _, keys in ADMIN_SECTIONS.values() for k in keys if k not in OWNER_ONLY and k != "admmode"]


def perm_label(key):
    """Название кнопки без статуса (для настройки прав админа)."""
    if key == "mon":
        return "📺 Монитор игроков"
    if key == "boost":
        return "🔥 Буст вкл/выкл"
    if key == "maint":
        return "🛠 Техработы"
    if key == "autowd":
        return "🔁 Автовывод"
    if key.startswith("f_"):
        return "Вкл/выкл: " + FEATURES[key[2:]][0]
    if key in ADMIN_ACTIONS:
        return ADMIN_ACTIONS[key][0]
    return admin_button(key)


def person_name(uid):
    u = get_user(uid)
    return f"@{u['username']}" if u and u["username"] else "-"


def admins_text():
    owners = ", ".join(str(i) for i in sorted(OWNER_ADMINS))
    n = db.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
    return (f"👑 Админы\n\nГлавные (снять нельзя): {owners}\nВыданных админов: {n}\n\n"
            "Нажми на админа, чтобы настроить его кнопки или снять админку.")


def admins_kb():
    b = InlineKeyboardBuilder()
    for r in db.execute("SELECT user_id FROM admins ORDER BY created").fetchall():
        b.button(text=f"👤 {person_name(r['user_id'])} ({r['user_id']})", callback_data=f"adm:ad:{r['user_id']}")
    b.button(text="➕ Добавить админа", callback_data="adm:addadmin")
    b.button(text="⬅️ В админ-панель", callback_data="adm:panel")
    b.adjust(1)
    return b.as_markup()


def admin_detail_text(target):
    return (f"👤 Админ {person_name(target)} (ID {target})\n\n"
            "Нажимай на кнопки: ✅ у него есть, ❌ скрыта и не работает.")


def admin_detail_kb(target):
    off = admin_off(target)
    b = InlineKeyboardBuilder()
    for key in all_admin_keys():
        b.button(text=f"{'❌' if key in off else '✅'} {perm_label(key)}", callback_data=f"adm:at:{target}:{key}")
    b.button(text="✅ Включить все", callback_data=f"adm:aall:{target}:1")
    b.button(text="❌ Выключить все", callback_data=f"adm:aall:{target}:0")
    b.button(text="🗑 Снять админку", callback_data=f"adm:ar:{target}")
    b.button(text="⬅️ К списку админов", callback_data="adm:admins")
    n = len(all_admin_keys())
    b.adjust(*([2] * (n // 2) + ([1] if n % 2 else [])), 2, 1, 1)
    return b.as_markup()


ADMIN_SECTIONS = {  # ключ: (название, кнопки)
    "players": ("👥 Игроки", ["info", "viewinv", "give", "take", "item", "takeitem",
                             "find", "massgive", "ban", "unban", "pm", "rich", "new"]),
    "econ": ("💰 Экономика", ["promo", "promos", "delpromo", "giveall", "bonuses",
                              "resetdaily", "boost", "boosttime", "winlimit", "refund", "botstars", "withdraw", "autowd", "finance", "topupbonus", "giftall", "dailyx", "refx", "cashback", "lottery", "boostmult"]),
    "bot": ("🤖 Бот", ["stats", "cast", "backup", "maint", "f_case", "f_games", "f_up", "admmode", "admins"]),
}


def admin_button(key):
    on_off = lambda on: "ВКЛ ✅" if on else "ВЫКЛ ❌"
    if key == "autowd":
        return f"🔁 Автовывод: {on_off(auto_withdraw_on())}"
    if key == "boostmult":
        return f"⚙️ Сила буста: ×{boost_mult():g}"
    if key in ("dailyx", "refx", "cashback"):
        v = event_val(key)
        left = event_left(key)
        name = ADMIN_ACTIONS[key][0].split(" ×N")[0].split(" проигрышей")[0]
        shown = (f"{v:g}%" if key == "cashback" else f"×{v:g}") if v else "ВЫКЛ ❌"
        return f"{name}: {shown}" + (" ✅" if v else "") + (f" ({left} мин)" if left else "")
    if key == "topupbonus":
        pct = topup_bonus_pct()
        return f"🎉 Акция пополнения: {'+' + str(pct) + '% ✅' if pct else 'ВЫКЛ ❌'}"
    if key == "winlimit":
        return f"{ADMIN_ACTIONS[key][0]}: {win_limit()}%"
    if key in ADMIN_ACTIONS:
        return ADMIN_ACTIONS[key][0]
    if key == "boost":
        left = boost_minutes_left()
        return f"🔥 Буст ×{boost_mult():g}: {on_off(boost_on())}" + (f" ({left} мин)" if left else "")
    if key == "maint":
        return f"🛠 Техработы: {on_off(maintenance_on())}"
    if key == "admmode":
        return f"👑 Режим админа: {on_off(CUR_UID.get() not in ADMIN_OFF)}"
    if key.startswith("f_"):
        return f"{FEATURES[key[2:]][0]}: {on_off(feature_on(key[2:]))}"
    return {"stats": "📊 Статистика", "promos": "📋 Промокоды", "backup": "💾 Бэкап базы",
            "rich": "💰 Богачи", "finance": "💹 Финансы", "botstars": "🏦 Звёзды бота", "withdraw": "📤 Вывести звёзды", "new": "🆕 Новички", "admins": "👑 Админы"}[key]


# ----- Монитор игроков -----
def monitor_view(page=0):
    """Текст и клавиатура монитора. Возвращает (текст, клавиатура, номер страницы)."""
    users = {r["id"]: {"row": r, "items": [], "worth": 0, "count": 0}
             for r in db.execute("SELECT id, username, balance, banned FROM users")}
    for r in db.execute("SELECT user_id, item, qty FROM inventory WHERE qty>0"):
        u = users.get(r["user_id"])
        if u:
            price = ITEM_PRICES.get(r["item"], 0)
            u["items"].append((price, r["item"], r["qty"]))
            u["worth"] += price * r["qty"]
            u["count"] += r["qty"]
    ranked = sorted(users.values(), key=lambda u: -(u["row"]["balance"] + u["worth"]))
    pages = max(1, (len(ranked) + MONITOR_PAGE - 1) // MONITOR_PAGE)
    page = min(max(page, 0), pages - 1)
    stars = sum(u["row"]["balance"] for u in ranked)
    gifts = sum(u["count"] for u in ranked)
    worth = sum(u["worth"] for u in ranked)
    blocks = [f"📺 Монитор игроков\nИгроков: {len(ranked)}\nЗвёзд на балансах: {stars} {CURRENCY}\n"
              f"Подарков: {gifts} на {worth} {CURRENCY}"]
    start = page * MONITOR_PAGE
    for k, u in enumerate(ranked[start:start + MONITOR_PAGE], start + 1):
        r = u["row"]
        who = "@" + r["username"] if r["username"] else "без ника"
        items = sorted(u["items"], reverse=True)  # сначала дорогие
        listing = ", ".join(f"{n} ×{q}" for _, n, q in items[:6]) or "нет"
        if len(items) > 6:
            listing += f" и ещё видов: {len(items) - 6}"
        blocks.append(f"{k}. {who} (ID {r['id']}){' 🚫' if r['banned'] else ''}\n"
                      f"Баланс: {r['balance']} {CURRENCY} | подарков: {u['count']} на {u['worth']} {CURRENCY}\n"
                      f"🎁 {listing}")
    blocks.append(f"Страница {page + 1}/{pages}\nОбновлено {time.strftime('%d.%m %H:%M:%S')}, "
                  f"следующее обновление через {MONITOR_INTERVAL // 60} мин")
    b = InlineKeyboardBuilder()
    b.button(text="◀️", callback_data=f"adm:mon:{(page - 1) % pages}")
    b.button(text="🔄 Обновить", callback_data=f"adm:mon:{page}")
    b.button(text="▶️", callback_data=f"adm:mon:{(page + 1) % pages}")
    b.button(text="⏹ Остановить", callback_data="adm:monoff")
    b.button(text="⬅️ Разделы", callback_data="adm:monback")
    b.adjust(3, 2)
    return "\n\n".join(blocks)[:4096], b.as_markup(), page


def save_monitor(admin_id, message_id, page):
    set_setting(f"monitor_{admin_id}", f"{message_id}:{page}:{time.time()}")


def stop_monitor(admin_id):
    db.execute("DELETE FROM settings WHERE key=?", (f"monitor_{admin_id}",))
    db.commit()


async def update_monitors(bot):
    """Обновляет мониторы, у которых прошло MONITOR_INTERVAL секунд."""
    for admin_id in list(ADMIN_IDS):
        value = get_setting(f"monitor_{admin_id}", "")
        if not value:
            continue
        message_id, page, last = value.split(":")
        if time.time() - float(last) < MONITOR_INTERVAL:
            continue
        text, kb, page = monitor_view(int(page))
        message_id = int(message_id)
        try:
            await bot.edit_message_text(text=text, chat_id=admin_id, message_id=message_id, reply_markup=kb)
        except Exception as e:
            logging.warning("Монитор: не удалось изменить сообщение: %s", e)
            try:  # сообщение удалено или не редактируется: присылаем новое
                message_id = (await bot.send_message(admin_id, text, reply_markup=kb)).message_id
            except Exception as e2:
                logging.warning("Монитор: не удалось отправить сообщение: %s", e2)
        save_monitor(admin_id, message_id, page)


async def monitor_loop(bot):
    last_retry = 0
    while True:
        if time.time() - last_retry >= 300 and auto_withdraw_on():
            last_retry = time.time()
            try:  # добираем то, что не вывелось сразу после оплаты
                if get_setting("withdraw_pending", ""):
                    await report_withdraw(bot)
            except Exception:
                logging.exception("Ошибка автовывода")
        try:
            await update_monitors(bot)
        except Exception:
            logging.exception("Ошибка обновления монитора")
        await asyncio.sleep(10)


def admin_kb(section=None):
    """Одно общее меню: все кнопки админки сразу, без разделов."""
    b = InlineKeyboardBuilder()
    uid = CUR_UID.get()
    if can_use(uid, "mon"):
        b.button(text="📺 Монитор игроков", callback_data="adm:mon:0")
    for _, keys in ADMIN_SECTIONS.values():
        for key in keys:
            if can_use(uid, key):
                b.button(text=admin_button(key), callback_data=f"adm:{key}")
    b.adjust(1, 2)
    return b.as_markup()


@router.message(Command("admin"))
async def admin_cmd(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        return
    await state.clear()
    await m.answer("🛠 Админ-панель", reply_markup=admin_kb())


@router.message(Command("adm"))
async def adm_cmd(m: Message, state: FSMContext):
    """Вкл/выкл режим админа у себя. Работает, даже когда админка выключена."""
    uid = m.from_user.id
    if uid not in ADMIN_IDS:
        return
    await state.clear()
    if uid in ADMIN_OFF:
        set_admin_mode(uid, True)
        await m.answer("👑 Режим админа включён.", reply_markup=admin_kb())
    else:
        set_admin_mode(uid, False)
        await m.answer("👑 Режим админа выключен: ты как обычный игрок (нужна подписка, действуют техработы).\n"
                       "Чтобы вернуть админку, отправь /adm")


@router.message(Command("notify"))
async def notify_cmd(m: Message):
    global notify_on
    if not is_admin(m.from_user.id):
        return
    notify_on = not notify_on
    await m.answer("🔔 Уведомления о событиях " + ("включены" if notify_on else "выключены"))


@router.callback_query(F.data.startswith("adm:"))
async def admin_cb(c: CallbackQuery, state: FSMContext):
    if not is_admin(c.from_user.id):
        await c.answer()
        return
    key = c.data.split(":")[1]
    if not can_use(c.from_user.id, key):
        await c.answer("Нет доступа к этой кнопке", show_alert=True)
        return
    if key == "panel":
        await state.clear()
        await show(c, "🛠 Админ-панель", admin_kb())
        await c.answer()
        return
    if key == "admins":
        await state.clear()
        await show(c, admins_text(), admins_kb())
        await c.answer()
        return
    if key in ("ad", "at", "ar", "aall"):
        parts = c.data.split(":")
        target = int(parts[2])
        if target in OWNER_ADMINS or not db.execute("SELECT 1 FROM admins WHERE user_id=?", (target,)).fetchone():
            await c.answer("Этого админа нельзя менять", show_alert=True)
            return
        if key == "ad":
            await show(c, admin_detail_text(target), admin_detail_kb(target))
        elif key == "ar":
            db.execute("DELETE FROM admins WHERE user_id=?", (target,))
            db.commit()
            ADMIN_IDS.discard(target)
            stop_monitor(target)
            try:
                await c.bot.send_message(target, "Доступ к админ-панели снят.")
            except Exception:
                pass
            await show(c, admins_text(), admins_kb())
            await c.answer("Админка снята", show_alert=True)
            return
        else:
            if key == "at":
                k = parts[3]
                if k not in all_admin_keys():
                    await c.answer()
                    return
                off = admin_off(target) ^ {k}
            else:
                off = set() if parts[3] == "1" else set(all_admin_keys())
            save_admin_off(target, off)
            try:
                await c.message.edit_reply_markup(reply_markup=admin_detail_kb(target))
            except Exception:
                pass
        await c.answer()
        return
    if key == "mon":
        await state.clear()
        text, kb, page = monitor_view(int(c.data.split(":")[2]))
        message_id = c.message.message_id
        try:
            await c.message.edit_text(text, reply_markup=kb)
        except Exception as e:
            if "not modified" not in str(e):
                message_id = (await c.message.answer(text, reply_markup=kb)).message_id
        save_monitor(c.from_user.id, message_id, page)
        await c.answer()
        return
    if key in ("monoff", "monback"):
        stop_monitor(c.from_user.id)
        await show(c, "🛠 Админ-панель", admin_kb())
        await c.answer("Монитор остановлен")
        return
    if key == "sec":
        await state.clear()
        await c.message.edit_reply_markup(reply_markup=admin_kb(c.data.split(":")[2]))
        await c.answer()
        return
    if key.startswith("f_") and key[2:] in FEATURES:
        on = not feature_on(key[2:])
        set_setting("off_" + key[2:], "0" if on else "1")
        await c.message.edit_reply_markup(reply_markup=admin_kb("bot"))
        await c.answer(f"{FEATURES[key[2:]][0]}: " + ("включено" if on else "выключено для игроков"), show_alert=True)
        return
    if key == "boost":
        on = not boost_on()
        set_boost(on)
        await c.message.edit_reply_markup(reply_markup=admin_kb("econ"))
        await c.answer(f"Шансы ×{boost_mult():g} для всех " + ("включены" if on else "выключены"), show_alert=True)
        return
    if key == "admmode":
        set_admin_mode(c.from_user.id, False)
        text = ("👑 Режим админа выключен: ты как обычный игрок (нужна подписка, действуют техработы).\n"
                "Чтобы вернуть админку, отправь /adm")
        try:
            await c.message.edit_text(text)
        except Exception:
            await c.message.answer(text)
        await c.answer()
        return
    if key == "maint":
        on = not maintenance_on()
        set_setting("maintenance", "1" if on else "0")
        await c.message.edit_reply_markup(reply_markup=admin_kb("bot"))
        await c.answer("Техработы " + ("включены: бот доступен только админам" if on else "выключены"), show_alert=True)
        return
    if key == "backup":
        await c.answer()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, time.strftime("bot-%Y%m%d-%H%M.db"))
                copy = sqlite3.connect(path)
                try:
                    db.backup(copy)
                finally:
                    copy.close()
                await c.bot.send_document(c.from_user.id, FSInputFile(path))
        except Exception as e:
            await c.message.answer(f"Не удалось отправить бэкап: {e}")
        return
    if key == "withdraw":
        await c.answer()
        await c.message.answer(await withdraw_stars(c.bot) or "На балансе бота нет звёзд.")
        return
    if key == "autowd":
        on = not auto_withdraw_on()
        set_setting("auto_withdraw_v2", "1" if on else "0")
        await c.message.edit_reply_markup(reply_markup=admin_kb("bot"))
        await c.answer("Автовывод " + ("включён" if on else "выключен"), show_alert=True)
        return
    if key == "botstars":
        await c.answer()
        res = await api_call(c.bot, "getMyStarBalance", {})
        if res.get("ok"):
            await c.message.answer(f"🏦 На балансе бота: {res['result']['amount']} {CURRENCY}")
        else:
            await c.message.answer(f"Ошибка: {res.get('description')}")
        return
    if key == "rich":
        worth = {r["id"]: [r["balance"], 0, r["username"]] for r in db.execute("SELECT id, balance, username FROM users")}
        for r in db.execute("SELECT user_id, item, qty FROM inventory WHERE qty>0"):
            if r["user_id"] in worth:
                worth[r["user_id"]][1] += ITEM_PRICES.get(r["item"], 0) * r["qty"]
        top = sorted(worth.items(), key=lambda x: -(x[1][0] + x[1][1]))[:10]
        lines = [f"{k}. {'@' + name if name else '-'} (ID {uid}): {bal + inv} {CURRENCY} (баланс {bal}, подарки {inv})"
                 for k, (uid, (bal, inv, name)) in enumerate(top, 1)]
        await c.message.answer("💰 Богачи:\n" + "\n".join(lines) if lines else "Игроков нет.")
    elif key == "finance":
        now = time.time()
        def paid_sum(since=0, status="paid"):
            r = db.execute("SELECT COALESCE(SUM(amount),0), COUNT(*) FROM payments WHERE status=? AND created>?",
                           (status, since)).fetchone()
            return r[0], r[1]
        all_s, all_n = paid_sum()
        day_s, day_n = paid_sum(now - 86400)
        week_s, week_n = paid_sum(now - 7 * 86400)
        ref_s, ref_n = paid_sum(0, "refunded")
        payers = db.execute("SELECT COUNT(DISTINCT user_id) FROM payments WHERE status='paid'").fetchone()[0]
        users_n = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        balances = db.execute("SELECT COALESCE(SUM(balance),0) FROM users").fetchone()[0]
        gifts = sum(ITEM_PRICES.get(r["item"], 0) * r["qty"]
                    for r in db.execute("SELECT item, qty FROM inventory WHERE qty>0"))
        top = db.execute("SELECT p.user_id, u.username, SUM(p.amount) s, COUNT(*) n FROM payments p "
                         "LEFT JOIN users u ON u.id=p.user_id WHERE p.status='paid' "
                         "GROUP BY p.user_id ORDER BY s DESC LIMIT 5").fetchall()
        top_lines = [f"{k}. {'@' + r['username'] if r['username'] else '-'} (ID {r['user_id']}): "
                     f"{r['s']} {CURRENCY} за {r['n']} пополн." for k, r in enumerate(top, 1)]
        conv = f"{payers * 100 / users_n:.1f}%" if users_n else "0%"
        avg = f"{all_s / all_n:.0f}" if all_n else "0"
        await c.message.answer(
            "💹 Финансы\n\n"
            f"Пополнений за 24ч: {day_s} {CURRENCY} ({day_n} шт)\n"
            f"За 7 дней: {week_s} {CURRENCY} ({week_n} шт)\n"
            f"Всего: {all_s} {CURRENCY} ({all_n} шт), средний чек {avg} {CURRENCY}\n"
            f"Возвраты: {ref_s} {CURRENCY} ({ref_n} шт)\n\n"
            f"Платящих игроков: {payers} из {users_n} ({conv})\n"
            f"Звёзд на балансах игроков: {balances} {CURRENCY}\n"
            f"Подарков на руках: {gifts} {CURRENCY}\n\n"
            "🏅 Топ донатеров:\n" + ("\n".join(top_lines) or "пока никого"))
    elif key == "new":
        rows = db.execute("SELECT id, username, created, ref_by FROM users ORDER BY created DESC LIMIT 10").fetchall()
        lines = []
        for r in rows:
            when = time.strftime("%d.%m %H:%M", time.localtime(r["created"] or 0))
            who = "@" + r["username"] if r["username"] else "-"
            ref = f", пригласил {r['ref_by']}" if r["ref_by"] else ""
            lines.append(f"{when} {who} (ID {r['id']}){ref}")
        await c.message.answer("🆕 Последние игроки:\n" + "\n".join(lines) if lines else "Игроков нет.")
    elif key == "promos":
        rows = db.execute("SELECT * FROM promos ORDER BY code LIMIT 50").fetchall()
        lines = [f"{r['code']}: {r['amount']} {CURRENCY}, осталось активаций {r['uses_left']}" for r in rows]
        await c.message.answer("📋 Промокоды:\n" + "\n".join(lines) if lines else "Промокодов нет.")
    elif key == "stats":
        n = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        total = db.execute("SELECT COALESCE(SUM(balance),0) FROM users").fetchone()[0]
        banned = db.execute("SELECT COUNT(*) FROM users WHERE banned=1").fetchone()[0]
        day = db.execute("SELECT COUNT(*) FROM users WHERE created>?", (time.time() - 86400,)).fetchone()[0]
        await c.message.answer(
            f"📊 Пользователей: {n}\nНовых за 24ч: {day}\nЗабанено: {banned}\nВсего звёзд: {total}"
        )
    else:
        await state.set_state(St.admin_input)
        await state.update_data(action=key)
        prompt = ADMIN_ACTIONS[key][1]
        if key == "refund":
            rows = db.execute("SELECT rowid, * FROM payments WHERE status='paid' "
                              "ORDER BY created DESC LIMIT 15").fetchall()
            prompt += "\n\n" + ("\n".join(
                f"№{r['rowid']}: ID {r['user_id']}, {r['amount']} {CURRENCY}, "
                f"{time.strftime('%d.%m %H:%M', time.localtime(r['created']))}" for r in rows)
                or "Платежей пока нет.")
        if key in ("item", "takeitem", "giftall"):
            prompt += "\n\n" + "\n".join(
                f"{k}. {n} ({ITEM_PRICES[n]} {CURRENCY})" for k, n in enumerate(UPGRADE_TARGETS, 1))
        await c.message.answer(prompt)
    await c.answer()


@router.message(St.admin_input)
async def admin_input(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        return
    action = (await state.get_data())["action"]
    if not can_use(m.from_user.id, action):
        await state.clear()
        await m.answer("Нет доступа к этой кнопке.")
        return
    parts = (m.text or "").split()
    try:
        if action in ("give", "take"):
            uid, amount = int(parts[0]), int(parts[1])
            if get_user(uid) is None:
                raise ValueError("Пользователь не найден")
            add_balance(uid, amount if action == "give" else -amount)
            await m.answer(f"Готово. Баланс {uid}: {balance(uid)} {CURRENCY}")
        elif action == "promo":
            db.execute(
                "INSERT OR REPLACE INTO promos VALUES(?,?,?)", (parts[0].upper(), int(parts[1]), int(parts[2]))
            )
            db.commit()
            await m.answer(f"Промокод {parts[0].upper()} создан: {parts[1]} {CURRENCY}, активаций {parts[2]}")
        elif action in ("ban", "unban"):
            db.execute("UPDATE users SET banned=? WHERE id=?", (1 if action == "ban" else 0, int(parts[0])))
            db.commit()
            await m.answer("Готово.")
        elif action == "info":
            u = get_user(int(parts[0]))
            if not u:
                raise ValueError("Пользователь не найден")
            await m.answer(
                f"ID {u['id']} @{u['username']}\nБаланс: {u['balance']}\nБан: {bool(u['banned'])}\nПригласил: {u['ref_by']}"
            )
        elif action == "item":
            uid, num = int(parts[0]), int(parts[1])
            qty = int(parts[2]) if len(parts) > 2 else 1
            if get_user(uid) is None:
                raise ValueError("Пользователь не найден")
            if not 1 <= num <= len(UPGRADE_TARGETS) or not 1 <= qty <= 1000:
                raise ValueError("Неверный номер подарка или количество (1-1000)")
            name = UPGRADE_TARGETS[num - 1]
            add_item(uid, name, qty)
            await m.answer(f"Выдано {uid}: {name} × {qty}")
        elif action == "delpromo":
            code = parts[0].upper()
            cur = db.execute("DELETE FROM promos WHERE code=?", (code,))
            db.execute("DELETE FROM promo_used WHERE code=?", (code,))
            db.commit()
            if not cur.rowcount:
                raise ValueError("Такого промокода нет")
            await m.answer(f"Промокод {code} удалён.")
        elif action == "boosttime":
            minutes = int(parts[0])
            if not 1 <= minutes <= 10080:
                raise ValueError("Укажи от 1 до 10080 минут")
            set_boost(True, minutes)
            await m.answer(f"🔥 Буст включён на {minutes} мин.", reply_markup=admin_kb("econ"))
        elif action == "giveall":
            amount = int(parts[0])
            if not 1 <= amount <= 1_000_000:
                raise ValueError("Сумма от 1 до 1000000")
            cur = db.execute("UPDATE users SET balance = balance + ? WHERE banned=0", (amount,))
            db.commit()
            await m.answer(f"💸 Начислено по {amount} {CURRENCY} игрокам: {cur.rowcount}")
        elif action == "viewinv":
            uid = int(parts[0])
            if get_user(uid) is None:
                raise ValueError("Пользователь не найден")
            rows = db.execute("SELECT item, qty FROM inventory WHERE user_id=? AND qty>0", (uid,)).fetchall()
            total = sum(ITEM_PRICES.get(r["item"], 0) * r["qty"] for r in rows)
            listing = "\n".join(f"{r['item']} × {r['qty']}" for r in rows) or "пусто"
            await m.answer(f"🎒 Инвентарь {uid}:\n{listing}\n\nСтоимость: {total} {CURRENCY}")
        elif action == "massgive":
            done, errors, total = [], [], 0
            for n, line in enumerate((m.text or "").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    uid_s, amount_s = line.replace(",", " ").split()[:2]
                    uid, amount = int(uid_s), int(amount_s)
                    if get_user(uid) is None:
                        errors.append(f"строка {n}: ID {uid} не найден")
                        continue
                    add_balance(uid, amount)
                    total += amount
                    done.append(f"{uid}: {'+' if amount >= 0 else ''}{amount} → {balance(uid)} {CURRENCY}")
                except ValueError:
                    errors.append(f"строка {n}: «{line.strip()[:30]}» не разобрана")
            text = f"📋 Готово: {len(done)} игрокам, всего {total} {CURRENCY}"
            if done:
                text += "\n\n" + "\n".join(done)
            if errors:
                text += "\n\n⚠️ Пропущено:\n" + "\n".join(errors)
            await m.answer(text[:4096])
        elif action == "topupbonus":
            pct = int(parts[0])
            minutes = int(parts[1]) if len(parts) > 1 else 0
            if not 0 <= pct <= 500 or not 0 <= minutes <= 43200:
                raise ValueError("Процент от 0 до 500, минуты от 0 до 43200")
            set_setting("topup_bonus", pct)
            set_setting("topup_bonus_until", time.time() + minutes * 60 if pct and minutes else 0)
            if not pct:
                await m.answer("🎉 Акция на пополнение выключена.", reply_markup=admin_kb("econ"))
            else:
                when = f"на {minutes} мин" if minutes else "бессрочно"
                await m.answer(f"🎉 Акция включена: +{pct}% к каждому пополнению {when}.", reply_markup=admin_kb("econ"))
        elif action == "find":
            q = (parts[0] if parts else "").lstrip("@").lower()
            if len(q) < 2:
                raise ValueError("Введи минимум 2 символа ника")
            rows = db.execute("SELECT id, username, balance, banned FROM users "
                              "WHERE LOWER(username) LIKE ? ORDER BY balance DESC LIMIT 15", (f"%{q}%",)).fetchall()
            if not rows:
                raise ValueError("Никого не нашёл")
            await m.answer("🔍 Найдено:\n" + "\n".join(
                f"@{r['username']} (ID {r['id']}): {r['balance']} {CURRENCY}{' 🚫' if r['banned'] else ''}" for r in rows))
        elif action == "giftall":
            num = int(parts[0])
            qty = int(parts[1]) if len(parts) > 1 else 1
            if not 1 <= num <= len(UPGRADE_TARGETS) or not 1 <= qty <= 100:
                raise ValueError("Неверный номер подарка или количество (1-100)")
            name = UPGRADE_TARGETS[num - 1]
            ids = [r[0] for r in db.execute("SELECT id FROM users WHERE banned=0")]
            for uid in ids:
                db.execute("INSERT INTO inventory VALUES(?,?,?) ON CONFLICT(user_id,item) DO UPDATE SET qty=qty+?",
                           (uid, name, qty, qty))
            db.commit()
            await m.answer(f"🎁 Выдано {name} × {qty} игрокам: {len(ids)}")
        elif action in ("dailyx", "refx", "cashback"):
            value = float(parts[0].replace(",", "."))
            minutes = int(parts[1]) if len(parts) > 1 else 0
            top = 100 if action == "cashback" else 20
            if not 0 <= value <= top or not 0 <= minutes <= 43200:
                raise ValueError(f"Значение от 0 до {top}, минуты от 0 до 43200")
            set_event(action, value, minutes)
            title = ADMIN_ACTIONS[action][0]
            if not value:
                await m.answer(f"{title}: выключено.", reply_markup=admin_kb())
            else:
                when = f"на {minutes} мин" if minutes else "бессрочно"
                shown = f"{value:g}%" if action == "cashback" else f"×{value:g}"
                await m.answer(f"{title}: {shown} {when}.", reply_markup=admin_kb())
        elif action == "lottery":
            count, amount = int(parts[0]), int(parts[1])
            if not 1 <= count <= 100 or not 1 <= amount <= 1_000_000:
                raise ValueError("Победителей от 1 до 100, сумма от 1 до 1000000")
            pool = [r for r in db.execute("SELECT id, username FROM users WHERE banned=0")]
            if not pool:
                raise ValueError("Игроков нет")
            winners = random.sample(pool, min(count, len(pool)))
            lines = []
            for r in winners:
                add_balance(r["id"], amount)
                lines.append(f"{'@' + r['username'] if r['username'] else '-'} (ID {r['id']})")
                try:
                    await m.bot.send_message(r["id"], f"🎰 Ты выиграл в розыгрыше: +{amount} {CURRENCY}!\n"
                                                      f"Баланс: {balance(r['id'])} {CURRENCY}")
                except Exception:
                    pass
            await m.answer(f"🎰 Розыгрыш: {len(winners)} победителей по {amount} {CURRENCY}\n\n" + "\n".join(lines))
        elif action == "boostmult":
            value = float(parts[0].replace(",", "."))
            if not 0.1 <= value <= 10:
                raise ValueError("Множитель от 0.1 до 10")
            set_setting("boost_mult", value)
            note = "" if boost_on() else "\nБуст сейчас выключен, включи его кнопкой «Буст»."
            await m.answer(f"⚙️ Сила буста: ×{value:g}{note}", reply_markup=admin_kb())
        elif action == "resetdaily":
            if parts[0].lower() in ("все", "всем"):
                cur = db.execute("UPDATE users SET last_bonus=0")
            else:
                cur = db.execute("UPDATE users SET last_bonus=0 WHERE id=?", (int(parts[0]),))
            db.commit()
            if not cur.rowcount:
                raise ValueError("Пользователь не найден")
            await m.answer(f"🔄 Бонус сброшен игрокам: {cur.rowcount}")
        elif action == "pm":
            pieces = (m.text or "").split(maxsplit=1)
            uid, message = int(pieces[0]), pieces[1]
            try:
                await m.bot.send_message(uid, f"✉️ Сообщение от администрации:\n\n{message}")
                await m.answer("Отправлено.")
            except Exception as e:
                await m.answer(f"Не доставлено: {e}")
        elif action == "bonuses":
            daily, ref = int(parts[0]), int(parts[1])
            if not (0 <= daily <= 1_000_000 and 0 <= ref <= 1_000_000):
                raise ValueError("Значения от 0 до 1000000")
            set_setting("daily_bonus", daily)
            set_setting("ref_bonus", ref)
            await m.answer(f"⚙️ Ежедневный бонус: {daily} {CURRENCY}, за друга: {ref} {CURRENCY}")
        elif action == "takeitem":
            uid, num = int(parts[0]), int(parts[1])
            qty = int(parts[2]) if len(parts) > 2 else 1
            if not 1 <= num <= len(UPGRADE_TARGETS) or qty < 1:
                raise ValueError("Неверный номер подарка или количество")
            name = UPGRADE_TARGETS[num - 1]
            cur = db.execute(
                "UPDATE inventory SET qty = qty - ? WHERE user_id=? AND item=? AND qty>=?", (qty, uid, name, qty))
            db.commit()
            if not cur.rowcount:
                raise ValueError("У игрока нет столько таких подарков")
            await m.answer(f"Забрано у {uid}: {name} × {qty}")
        elif action == "winlimit":
            value = int(parts[0].rstrip("%"))
            if not 1 <= value <= 100:
                raise ValueError("Укажи число от 1 до 100")
            set_setting("win_limit", value)
            await m.answer(f"🎚 Шанс выигрыша теперь не выше {value}%", reply_markup=admin_kb("econ"))
        elif action == "addadmin":
            target = int(parts[0])
            if target <= 0:
                raise ValueError("ID должен быть положительным числом")
            if target in ADMIN_IDS:
                raise ValueError("Он уже админ")
            db.execute("INSERT INTO admins(user_id, added_by, created, off) VALUES(?,?,?,?)",
                       (target, m.from_user.id, time.time(), ",".join(sorted(SENSITIVE_DEFAULT_OFF))))
            db.commit()
            ADMIN_IDS.add(target)
            try:
                await m.bot.send_message(target, "👑 Тебе выдали доступ к админ-панели. Открой её командой /admin")
            except Exception:
                pass
            await m.answer(f"👑 Админ {target} добавлен. Деньги бота (вывод, возврат, финансы, бэкап) ему выключены, "
                           "остальное включено. Настрой кнопки:", reply_markup=admin_detail_kb(target))
        elif action == "refund":
            number = int(parts[0].lstrip("№"))
            row = db.execute("SELECT * FROM payments WHERE rowid=? AND status='paid'", (number,)).fetchone()
            if not row:
                raise ValueError("Оплаченный платёж с таким номером не найден")
            res = await api_call(m.bot, "refundStarPayment", {
                "user_id": row["user_id"], "telegram_payment_charge_id": row["charge_id"]})
            if res.get("ok") or res.get("description", "").startswith("CHARGE_ALREADY_REFUNDED"):
                with db:
                    cur = db.execute("UPDATE payments SET status='refunded' WHERE rowid=? AND status='paid'", (number,))
                    if cur.rowcount == 1:
                        db.execute("UPDATE users SET balance = MAX(0, balance - ?) WHERE id=?",
                                   (row["amount"], row["user_id"]))
                await m.answer(f"↩️ Возвращено {row['amount']} {CURRENCY}. "
                               f"Баланс игрока в боте: {balance(row['user_id'])} {CURRENCY}")
            else:
                await m.answer(f"Возврат не прошёл: {res.get('description')}")
        elif action == "cast":
            ids = [r[0] for r in db.execute("SELECT id FROM users WHERE banned=0")]
            ok = 0
            for uid in ids:
                try:
                    await m.bot.send_message(uid, m.text)
                    ok += 1
                except Exception:
                    pass
                await asyncio.sleep(0.05)
            await m.answer(f"Отправлено: {ok}/{len(ids)}")
    except (IndexError, ValueError) as e:
        await m.answer(f"Ошибка ввода: {e}. Попробуй снова или /admin.")
        return
    await state.clear()


# ---------------- Запуск ----------------
async def main():
    logging.basicConfig(level=logging.INFO)
    if not BOT_TOKEN:
        raise SystemExit("Токен не указан.")
    session = AiohttpSession(api=TelegramAPIServer.from_base(API_BASE))
    bot = Bot(BOT_TOKEN, session=session)
    try:
        # Mechagram возвращает в getMe не все поля, которых ждёт aiogram,
        # поэтому проверяем токен напрямую и кладём бота в кэш.
        try:
            async with aiohttp.ClientSession() as http:
                async with http.get(f"{API_BASE}/bot{BOT_TOKEN}/getMe") as r:
                    data = await r.json(content_type=None)
        except Exception as e:
            raise SystemExit(f"Нет связи с {API_BASE}: {e}")
        if not data.get("ok"):
            raise SystemExit(f"Сервер не принял токен: {data.get('description')}")
        info = data["result"]
        bot._me = User(
            id=info["id"],
            is_bot=True,
            first_name=info.get("first_name", "bot"),
            username=info.get("username"),
        )
        print(f"Бот @{info.get('username')} запущен. Напиши ему /start")
        # Кнопка Telegram Mini App (задаётся через MINI_APP_URL после публикации HTTPS-сайта)
        MINI_APP_URL = os.getenv("MINI_APP_URL", "https://mechagram-bot.onrender.com/") ("MINI_APP_URL", "").strip()
        if mini_app_url:
            res = await api_call(bot, "setChatMenuButton", {
                "menu_button": {"type": "web_app", "text": "Открыть приложение",
                                "web_app": {"url": mini_app_url}}
            })
            print("Кнопка Mini App:", "установлена" if res.get("ok") else res.get("description"))
        else:
            print("MINI_APP_URL не задан: кнопка Mini App не менялась.")
        # снимаем webhook, если он был: иначе getUpdates отвечает 409
        await api_call(bot, "deleteWebhook", {"drop_pending_updates": False})
        dp = Dispatcher(storage=MemoryStorage())
        dp.update.outer_middleware(BanMiddleware())
        dp.include_router(router)

        @dp.errors()
        async def on_error(event):
            logging.exception("Ошибка в обработчике: %s", event.exception)
            return True
        monitor = asyncio.create_task(monitor_loop(bot))
        try:
            await dp.start_polling(bot)
        finally:
            monitor.cancel()
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
