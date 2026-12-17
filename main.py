import asyncio
import collections
import hashlib
import hmac
import html
import math
import json
import logging
import os
import random
import re
import secrets
import ssl
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl

import aiohttp
import asyncpg
from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import (TelegramBadRequest, TelegramForbiddenError,
                                TelegramRetryAfter)
from aiogram.filters import Command, CommandObject
from aiogram.types import (BotCommand, BotCommandScopeChat, InlineKeyboardMarkup, MenuButtonWebApp,
                           WebAppInfo)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiohttp import web

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

# ======================= НАСТРОЙКИ =======================
# Токен НЕ храни в коде: задай переменную TOKEN на Render. Здесь оставь пустым.
BOT_TOKEN = ""        # токен из @BotFather
DB_URL = ""           # строка подключения из Supabase (URI)
WEBAPP = ""           # адрес сервиса, например "https://crone.onrender.com"
API_SERVER = "https://31.76.29.36:8081/bot"   # свой сервер Bot API (оставь "" для обычного Telegram)


def _clean(v: str) -> str:
    return (v or "").strip().strip('"').strip("'").strip()


TOKEN = _clean(os.environ.get("TOKEN", "") or BOT_TOKEN)
if not TOKEN:
    raise RuntimeError("Не задан токен: задай переменную TOKEN на Render (или впиши в BOT_TOKEN)")
API_BASE = _clean(os.environ.get("API_BASE", "") or API_SERVER).rstrip("/")
if API_BASE.endswith("/bot"):          # aiogram сам добавляет /bot<токен>, лишнее убираем
    API_BASE = API_BASE[:-4]
DATABASE_URL = _clean(os.environ.get("DATABASE_URL", "") or DB_URL)
WEBAPP_URL = _clean(os.environ.get("WEBAPP_URL", "") or WEBAPP).rstrip("/")
BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
ADMIN_FILE = BASE_DIR / "admin.html"
SCHEMA_FILE = BASE_DIR / "schema.sql"
INITDATA_MAX_AGE = 24 * 3600
SESSION_DAYS = 30

ADMIN_USERNAME = "sardelka"

# Наш главный чат и канал: показываются в меню бота и мини-приложения. Бот работает во ВСЕХ чатах.
# Поменять можно переменными CHAT_USERNAME / CHANNEL_USERNAME на Render.
# LOCK_CHAT=1 — разрешить бота только в главном чате (в чужих группах он будет выходить сам).
CHAT_USERNAME = _clean(os.environ.get("CHAT_USERNAME", "")).lstrip("@") or "cron_chat"
CHANNEL_USERNAME = _clean(os.environ.get("CHANNEL_USERNAME", "")).lstrip("@") or "cron_channel"
CHAT_URL = f"https://t.me/{CHAT_USERNAME}"
CHANNEL_URL = f"https://t.me/{CHANNEL_USERNAME}"
LOCK_CHAT = os.environ.get("LOCK_CHAT", "0") == "1"
MAIN_CHAT_ID: Optional[int] = None        # ID чата, узнаётся при запуске по @username (или задай CHAT_ID вручную)
allowed_chats: set = set()                # чат + канал
# Админ-панель только у аккаунта с username @sardelka (по его НАСТОЯЩЕМУ Telegram-ID).
# Username берётся из подписанных данных Telegram, подделать его нельзя.
# У остальных игроков панели нет, и открыть её они не могут.
ADMIN_USERNAMES = {ADMIN_USERNAME.lower()}
# Вход в админку из браузера (без Telegram): ключ вводится один раз на странице /admin.
# Задай отдельный постоянный ключ переменной ADMIN_KEY на Render.
ADMIN_KEY = _clean(os.environ.get("ADMIN_KEY", "")) or hashlib.sha256(b"admin:" + TOKEN.encode()).hexdigest()[:20]

# Жёсткая привязка «ID из мини-аппа -> настоящий ID». Переменная ID_ALIAS на Render: 5:26,7:31
FIXED_ALIASES = {int(a): int(b) for a, b in
                 re.findall(r"(-?\d+)\s*:\s*(-?\d+)", os.environ.get("ID_ALIAS", "5:26"))}


START_BALANCE = 1000
MIN_BET = 10
MAX_AMOUNT = 10 ** 12
BET_PRESETS = (10, 50, 100, 500)

DAILY_COOLDOWN = 20 * 3600
DAILY_RESET = 48 * 3600
DAILY_BASE, DAILY_STEP = 100, 50

INSTANT = {
    "basket": dict(title="🏀 Баскетбол", chance=0.50, mult_pm=1900),
    "football": dict(title="⚽ Футбол", chance=0.50, mult_pm=1900),
    "dice": dict(title="🎲 Кости", chance=0.30, mult_pm=3100),
}

# Колесо фортуны: (икс, вес из 1000). Возврат игроку 97.5%. Сектора на колесе — только для красоты.
WHEEL = [(0.0, 355), (0.5, 220), (1.5, 240), (2.0, 115), (3.0, 50), (5.0, 15), (10.0, 5)]
WHEEL_SECTORS = [0.0, 1.5, 0.5, 2.0, 0.0, 1.5, 0.5, 3.0, 0.0, 2.0, 5.0, 10.0]

# Апгрейдер: шанс в сотых долях процента (1 = 0.01%, 7500 = 75%), RTP 97%
UP_MIN_BP, UP_MAX_BP, UP_RTP = 1, 7500, 9700

# Рыбалка: (икс в промилле, вес из 10000). Возврат игроку 96.35%.
FISH = [(0, 3000), (0, 1500), (500, 2000), (1200, 1800), (1500, 900), (2500, 450),
        (5000, 200), (10000, 100), (25000, 40), (100000, 10)]
assert sum(w for _, w in FISH) == 10000

MINES_LEVELS = (1, 3, 5, 10, 24)
MINES_BUFF = float(os.environ.get("MINES_BUFF", "0") or 0)    # бонус к иксам в процентах (0 = честные 97%)
MINES_EDGE = 0.97 * (1 + MINES_BUFF / 100)
if MINES_EDGE >= 1:      # возврат больше 100% = бесконечные деньги: берём забрать после первого камня
    log.warning("MINES_BUFF=%s даёт возврат %.1f%% — игроки смогут печатать кроны!", MINES_BUFF, MINES_EDGE * 100)

rng = random.SystemRandom()
db_pool: asyncpg.Pool = None
bg_tasks: set = set()

ONLINE_WINDOW = 75
online_seen: dict = {}


def mark_online(uid: int):
    online_seen[uid] = time.time()


# Кто сейчас в какой игре: клиент присылает свой экран с пингом. Показываем только настоящие цифры.
GAME_KEYS = ("mines", "fish", "wheel", "upgrader", "basket", "football", "rocket", "dice")
game_seen: dict = {}      # uid -> (игра, время)


def mark_game(uid: int, game):
    if game in GAME_KEYS:
        game_seen[uid] = (game, time.time())
    else:
        game_seen.pop(uid, None)


def games_online() -> dict:
    cutoff = time.time() - ONLINE_WINDOW
    for k in [k for k, v in game_seen.items() if v[1] < cutoff]:
        game_seen.pop(k, None)
    out = {g: 0 for g in GAME_KEYS}
    for g, _ in game_seen.values():
        out[g] += 1
    return out


def online_count() -> int:
    cutoff = time.time() - ONLINE_WINDOW
    for k in [k for k, v in online_seen.items() if v < cutoff]:
        online_seen.pop(k, None)
    return len(online_seen)


def esc(s) -> str:
    return html.escape(str(s))


def fmt(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


def kr(n: int) -> str:
    """Валюта CRON — «кроны»: 1 крона, 2 кроны, 5 крон."""
    n = abs(int(n))
    a, b = n % 10, n % 100
    word = "крона" if a == 1 and b != 11 else "кроны" if 2 <= a <= 4 and not 12 <= b <= 14 else "крон"
    return f"{fmt(n)} {word}"


def parse_amount(text: Optional[str], minimum: int = 1) -> Optional[int]:
    t = (text or "").strip().replace(" ", "")
    if not (t.isascii() and t.isdigit()):
        return None
    v = int(t)
    if v < minimum or v > MAX_AMOUNT:
        return None
    return v


def spawn(coro):
    t = asyncio.create_task(coro)
    bg_tasks.add(t)
    t.add_done_callback(bg_tasks.discard)


# ======================= КЭШИ (скорость) =======================
# Админ: только ID из ADMIN_IDS (по умолчанию 26 — настоящий ID владельца). По username админ не выдаётся.
ADMIN_IDS = {26} | {int(x) for x in re.findall(r"\d+", os.environ.get("ADMIN_IDS", ""))}
admin_cache: set = set(ADMIN_IDS)   # владельцы (ADMIN_IDS) + выданные админы (таблица extra_admins)
TRANSFER_FEE_PCT = max(0, min(50, int(os.environ.get("TRANSFER_FEE_PCT", "0") or 0)))   # комиссия за перевод, %
TRANSFER_MIN_SPENT = max(0, int(os.environ.get("TRANSFER_MIN_SPENT", "0") or 0))        # сколько надо поставить, чтобы переводить
TOP_HIDE_ADMIN = os.environ.get("TOP_HIDE_ADMIN", "1") != "0"                           # прятать владельцев из топа
transfer_busy: dict = {}
status_cache: dict = {}      # uid -> (ts, is_banned, ban_until)
STATUS_TTL = 30
_total = [0.0, 0]


def is_admin(uid: int) -> bool:
    return uid in admin_cache


def is_owner(uid: int) -> bool:
    """Владелец: только ID из ADMIN_IDS. Только владелец выдаёт и забирает админку."""
    return uid in ADMIN_IDS


async def claim_admin_by_username(uid: int, username: Optional[str]) -> bool:
    """Админ определяется ТОЛЬКО по ID (ADMIN_IDS, по умолчанию 26). Username и прочее права не дают."""
    return uid in ADMIN_IDS


# Гости (аккаунты без Telegram) хранятся с отрицательным ID. Показываемый номер гостя НИКОГДА не совпадает
# с ID Telegram-игроков (раньше гость №26 показывался как «26» — как у админа, и казалось, что в аккаунте чужой).
GUEST_OFFSET = 1_000_000_000          # новые гости: -(1e9 + n), показ 1000000001, 1000000002...
LEGACY_SHIFT = 2 * GUEST_OFFSET       # старые гости: -m, показ 2000000000 + m


def display_id(uid: int) -> int:
    uid = int(uid)
    if uid >= 0:
        return uid
    if uid <= -GUEST_OFFSET:
        return -uid
    return LEGACY_SHIFT - uid


def uid_from_display(n: int) -> list:
    """Возможные внутренние ID для показанного номера (по порядку проверки)."""
    if n >= LEGACY_SHIFT:
        return [-(n - LEGACY_SHIFT)]
    if n >= GUEST_OFFSET:
        return [-n]
    return [n]


# ======================= ЕДИНЫЙ НАСТОЯЩИЙ ID (бот <-> мини-апп <-> сайт) =======================
# Бот видит человека под одним ID (у тебя 26), а мини-апп может получать из Telegram другой (у тебя 5).
# Чтобы везде был один настоящий ID, сервер помнит соответствие «ID из мини-аппа -> ID, который видит бот».
# Оно запоминается само (регистрации нет: аккаунт = твой Telegram, ID один и тот же везде):
#   1) личная кнопка меню / кнопки из чата с ботом открывают мини-апп с подписанной ссылкой,
#      внутри которой ID, который видит бот;
#   2) если ссылки нет, ищем в базе того, кто писал боту с таким же username (только если такой один);
LINK_DAYS = 7
LINK_KEY = hashlib.sha256(b"link:" + TOKEN.encode()).digest()
alias_cache: dict = {}       # ID из мини-аппа -> настоящий ID
alias_miss: dict = {}        # uid -> время последней неудачной попытки поиска
bot_username: Optional[str] = None   # username бота (для ссылки «исправить ID»)
bot_seen_ts: dict = {}       # uid -> (время, username) последней записи в bot_seen
menu_set_ts: dict = {}       # uid -> когда последний раз ставили личную кнопку меню


def make_link(uid: int) -> str:
    exp = int(time.time()) + LINK_DAYS * 86400
    msg = f"{uid}.{exp}"
    return msg + "." + hmac.new(LINK_KEY, msg.encode(), hashlib.sha256).hexdigest()[:32]


def verify_link(v: str) -> Optional[int]:
    try:
        uid_s, exp_s, sig = (v or "").split(".")
        good = hmac.new(LINK_KEY, f"{uid_s}.{exp_s}".encode(), hashlib.sha256).hexdigest()[:32]
        if hmac.compare_digest(sig, good) and int(exp_s) > time.time():
            return int(uid_s)
    except Exception:
        pass
    return None


def make_pair(uid: int) -> str:
    """Короткий подписанный код (10 минут): ID из мини-аппа. Бот по нему узнаёт настоящий ID человека."""
    exp = int(time.time()) + 600
    sig = hmac.new(LINK_KEY, f"pair:{uid}:{exp}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"{uid}_{exp}_{sig}"


def verify_pair(code: str) -> Optional[int]:
    try:
        uid_s, exp_s, sig = (code or "").split("_")
        good = hmac.new(LINK_KEY, f"pair:{uid_s}:{exp_s}".encode(), hashlib.sha256).hexdigest()[:24]
        if hmac.compare_digest(sig, good) and int(exp_s) > time.time():
            return int(uid_s)
    except Exception:
        pass
    return None


def app_url(uid: int, path: str = "", game: str = "") -> str:
    u = f"{WEBAPP_URL}{path}?v={make_link(uid)}"
    return u + (f"&g={game}" if game else "")


async def load_aliases():
    async with db_pool.acquire() as c:
        # Чистка: к админским ID (26 и др.) не должно быть «приклеенных» чужих ID — кроме закреплённых в ID_ALIAS.
        # Так всех, кого раньше по ошибке перекидывало на аккаунт 26, вернёт на их собственные ID.
        bad = [a for a, r in [(r["alias_id"], r["user_id"]) for r in await c.fetch("SELECT alias_id, user_id FROM id_alias")]
               if r in ADMIN_IDS and FIXED_ALIASES.get(a) != r]
        if bad:
            await c.execute("DELETE FROM id_alias WHERE alias_id = ANY($1::bigint[])", bad)
            log.warning("Удалены ошибочные привязки к админским ID: %s", bad)
        for r in await c.fetch("SELECT alias_id, user_id FROM id_alias"):
            alias_cache[r["alias_id"]] = r["user_id"]
    alias_cache.update(FIXED_ALIASES)


async def set_alias(alias: int, real: int):
    if alias == real:
        return
    async with db_pool.acquire() as c:
        await c.execute(
            "INSERT INTO id_alias (alias_id, user_id) VALUES ($1,$2) "
            "ON CONFLICT (alias_id) DO UPDATE SET user_id=EXCLUDED.user_id", alias, real)
    alias_cache[alias] = real
    status_cache.pop(alias, None)
    status_cache.pop(real, None)
    log.info("ID %s из мини-аппа -> настоящий ID %s", alias, real)


async def set_personal_menu(uid: int):
    """Личная кнопка меню с подписанной ссылкой: мини-апп сразу узнаёт настоящий ID."""
    if not WEBAPP_URL or uid <= 0:
        return
    now = time.time()
    if now - menu_set_ts.get(uid, 0) < 3600:
        return
    menu_set_ts[uid] = now
    if len(menu_set_ts) > 20000:
        menu_set_ts.clear()
    try:
        await bot.set_chat_menu_button(
            chat_id=uid,
            menu_button=MenuButtonWebApp(text="🎮 Играть", web_app=WebAppInfo(url=app_url(uid, "/"))))
    except Exception as e:
        log.warning("menu button %s: %s", uid, e)


async def record_bot_seen(uid: int, username: Optional[str]):
    """Запоминаем ID и username так, как их видит бот (из обычных сообщений)."""
    now = time.time()
    prev = bot_seen_ts.get(uid)
    if prev and prev[1] == username and now - prev[0] < 3600:
        return
    bot_seen_ts[uid] = (now, username)
    try:
        async with db_pool.acquire() as c:
            await c.execute(
                "INSERT INTO bot_seen (user_id, username) VALUES ($1,$2) "
                "ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username, seen_at=NOW()", uid, username)
    except Exception:
        log.exception("bot_seen")


async def find_alias(uid: int, username: Optional[str]) -> Optional[int]:
    if not username:
        return None
    now = time.time()
    if now - alias_miss.get(uid, 0) < 120:
        return None
    async with db_pool.acquire() as c:
        if await c.fetchval("SELECT 1 FROM bot_seen WHERE user_id=$1", uid):
            alias_miss[uid] = now          # этот ID бот уже знает: он и есть настоящий
            return None
        rows = await c.fetch("SELECT user_id FROM bot_seen WHERE LOWER(username)=$1 LIMIT 2", username.lower())
    if len(rows) == 1:
        return rows[0]["user_id"]
    if len(alias_miss) > 20000:
        alias_miss.clear()
    alias_miss[uid] = now
    return None


# ======================= БАЗА ДАННЫХ =======================
async def wipe_all():
    """Полный снос: ВСЕ аккаунты (и админов тоже), промокоды, игры, сессии, привязки ID. Ничего не сохраняется.
    Каждый, кто зайдёт после этого, получает новый чистый аккаунт со своим ID (админ — тоже, по username/ID)."""
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.execute("DELETE FROM rocket_games")
            await c.execute("DELETE FROM mines_games")
            await c.execute("DELETE FROM snake_games")
            await c.execute("DELETE FROM user_promo_uses")
            await c.execute("DELETE FROM promocodes")
            await c.execute("DELETE FROM acc_ip")
            await c.execute("DELETE FROM web_links")
            await c.execute("DELETE FROM dev_sessions")
            await c.execute("DELETE FROM id_alias")
            await c.execute("DELETE FROM bot_seen")
            await c.execute("DELETE FROM transfers")
            await c.execute("DELETE FROM web_sessions")
            await c.execute("DELETE FROM web_accounts")
            await c.execute("DELETE FROM users")
    known_uids.clear()
    sess_cache.clear()
    alias_cache.clear()
    alias_cache.update(FIXED_ALIASES)       # закреплённые вручную (ID_ALIAS) остаются, остальное — с нуля
    alias_miss.clear()
    bot_seen_ts.clear()
    menu_set_ts.clear()
    status_cache.clear()
    online_seen.clear()
    game_seen.clear()
    _total[0] = 0.0


async def init_db():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10, ssl=ctx,
                                        statement_cache_size=0, timeout=20, command_timeout=20,
                                        max_inactive_connection_lifetime=40)
    async with db_pool.acquire() as c:
        if SCHEMA_FILE.exists():
            await c.execute(SCHEMA_FILE.read_text("utf-8"))
        await c.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
        await c.execute("CREATE TABLE IF NOT EXISTS id_alias (alias_id BIGINT PRIMARY KEY, user_id BIGINT NOT NULL)")
        await c.execute("CREATE TABLE IF NOT EXISTS acc_ip (user_id BIGINT PRIMARY KEY, ip_hash TEXT NOT NULL, "
                        "created_at TIMESTAMPTZ DEFAULT NOW())")
        await c.execute("CREATE INDEX IF NOT EXISTS acc_ip_idx ON acc_ip (ip_hash, created_at)")
        await c.execute("CREATE SEQUENCE IF NOT EXISTS guest_seq")
        await c.execute("CREATE TABLE IF NOT EXISTS web_links (token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL, "
                        "exp TIMESTAMPTZ NOT NULL)")
        await c.execute("CREATE TABLE IF NOT EXISTS dev_sessions (token_hash TEXT PRIMARY KEY, user_id BIGINT NOT NULL, "
                        "created_at TIMESTAMPTZ DEFAULT NOW())")
        await c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS ref_by BIGINT")
        await c.execute("CREATE TABLE IF NOT EXISTS admin_log (id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ DEFAULT NOW(), "
                        "admin_id BIGINT, action TEXT, target BIGINT, detail TEXT)")
        await c.execute("CREATE TABLE IF NOT EXISTS bot_seen (user_id BIGINT PRIMARY KEY, username TEXT, "
                        "seen_at TIMESTAMPTZ DEFAULT NOW())")
        await c.execute("CREATE TABLE IF NOT EXISTS snake_games (user_id BIGINT PRIMARY KEY, bet BIGINT NOT NULL, "
                        "steps INT NOT NULL DEFAULT 0)")
        await c.execute("CREATE TABLE IF NOT EXISTS extra_admins (user_id BIGINT PRIMARY KEY, added_by BIGINT, "
                        "created_at TIMESTAMPTZ DEFAULT NOW())")
        await c.execute("CREATE TABLE IF NOT EXISTS transfers (id BIGSERIAL PRIMARY KEY, src BIGINT, dst BIGINT, "
                        "amount BIGINT, fee BIGINT DEFAULT 0, created_at TIMESTAMPTZ DEFAULT NOW())")
        for r in await c.fetch("SELECT user_id FROM extra_admins"):
            admin_cache.add(int(r["user_id"]))
    await load_aliases()


async def touch_user(uid: int, username: Optional[str]):
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            """INSERT INTO users (user_id, username, balance, spent) VALUES ($1,$2,$3,0)
               ON CONFLICT (user_id) DO UPDATE SET username=COALESCE(EXCLUDED.username, users.username)
               RETURNING is_banned, ban_until""",
            uid, username, START_BALANCE)


async def user_status(uid: int, username: Optional[str]):
    """(забанен?, до когда). Кэш на 30 сек — не бьём в БД на каждый запрос."""
    now = time.time()
    c = status_cache.get(uid)
    if c and now - c[0] < STATUS_TTL:
        banned, until = c[1], c[2]
    else:
        row = await touch_user(uid, username)
        banned, until = row["is_banned"], row["ban_until"]
        if len(status_cache) > 20000:
            status_cache.clear()
        status_cache[uid] = (now, banned, until)
    if banned and until and datetime.now() > until:
        await set_ban_status(uid, False)
        banned, until = False, None
    return banned, until


USER_SQL = ("SELECT user_id, username, balance, spent, is_banned, ban_until, registered_at, streak, "
            "CASE WHEN last_daily IS NULL THEN NULL "
            "ELSE EXTRACT(EPOCH FROM (NOW()-last_daily))::float8 END AS ago, "
            "EXTRACT(EPOCH FROM (NOW()-registered_at))::float8 AS age "
            "FROM users WHERE user_id=$1")


async def get_user_info(uid: int):
    async with db_pool.acquire() as c:
        return await c.fetchrow(USER_SQL, uid)


async def get_balance(uid: int) -> int:
    async with db_pool.acquire() as c:
        return await c.fetchval("SELECT balance FROM users WHERE user_id=$1", uid) or 0


async def admin_adjust(uid: int, delta: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            row = await c.fetchrow("SELECT balance FROM users WHERE user_id=$1 FOR UPDATE", uid)
            if not row:
                return None
            new = max(0, row["balance"] + delta)
            await c.execute("UPDATE users SET balance=$1 WHERE user_id=$2", new, uid)
            return new, new - row["balance"]


async def set_ban_status(uid: int, status: bool, minutes: int = 0):
    async with db_pool.acquire() as c:
        if status:
            until = datetime.now() + timedelta(minutes=minutes) if minutes > 0 else None
            await c.execute("UPDATE users SET is_banned=TRUE, ban_until=$1 WHERE user_id=$2", until, uid)
        else:
            await c.execute("UPDATE users SET is_banned=FALSE, ban_until=NULL WHERE user_id=$1", uid)
    status_cache.pop(uid, None)


REF_BONUS = 500


async def ref_count(uid: int) -> int:
    async with db_pool.acquire() as c:
        return await c.fetchval("SELECT COUNT(*) FROM users WHERE ref_by=$1", uid) or 0


async def apply_referral(new_uid: int, ref_uid: int) -> bool:
    """Приглашение: оба получают бонус. Только для нового игрока и только один раз."""
    if new_uid <= 0 or ref_uid <= 0 or new_uid == ref_uid:
        return False
    async with db_pool.acquire() as c:
        async with c.transaction():
            row = await c.fetchrow(
                "SELECT ref_by, EXTRACT(EPOCH FROM (NOW()-registered_at))::float8 AS age "
                "FROM users WHERE user_id=$1 FOR UPDATE", new_uid)
            if not row or row["ref_by"] is not None or row["age"] is None or row["age"] > 600:
                return False
            if not await c.fetchval("SELECT 1 FROM users WHERE user_id=$1", ref_uid):
                return False
            await c.execute("UPDATE users SET ref_by=$1, balance=balance+$2 WHERE user_id=$3", ref_uid, REF_BONUS, new_uid)
            await c.execute("UPDATE users SET balance=balance+$1 WHERE user_id=$2", REF_BONUS, ref_uid)
    status_cache.pop(new_uid, None)
    return True


def ref_link(uid: int) -> Optional[str]:
    return f"https://t.me/{bot_username}?start=r{uid}" if bot_username and uid > 0 else None


async def log_admin(admin_id: int, action: str, target: Optional[int] = None, detail: str = ""):
    try:
        async with db_pool.acquire() as c:
            await c.execute("INSERT INTO admin_log (admin_id, action, target, detail) VALUES ($1,$2,$3,$4)",
                            admin_id, action, target, (detail or "")[:200])
    except Exception:
        log.exception("admin_log")


async def set_balance(uid: int, value: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            row = await c.fetchrow("SELECT balance FROM users WHERE user_id=$1 FOR UPDATE", uid)
            if not row:
                return None
            await c.execute("UPDATE users SET balance=$1 WHERE user_id=$2", value, uid)
            return row["balance"], value


async def reset_user(uid: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.fetchval("SELECT user_id FROM users WHERE user_id=$1 FOR UPDATE", uid)
            await c.execute("DELETE FROM mines_games WHERE user_id=$1", uid)
            await c.execute("DELETE FROM rocket_games WHERE user_id=$1", uid)
            return await c.fetchval(
                "UPDATE users SET balance=$1, spent=0, streak=0, last_daily=NULL WHERE user_id=$2 RETURNING balance",
                START_BALANCE, uid)


async def get_all_users() -> list:
    async with db_pool.acquire() as c:
        return [r["user_id"] for r in await c.fetch("SELECT user_id FROM users WHERE user_id>0")]


async def get_total_users_count() -> int:
    now = time.time()
    if now - _total[0] < 15:
        return _total[1]
    async with db_pool.acquire() as c:
        n = await c.fetchval("SELECT COUNT(*) FROM users") or 0
    _total[0], _total[1] = now, n
    return n


async def find_user_id(identifier: str) -> Optional[int]:
    ident = (identifier or "").strip().lstrip("@")
    if not ident:
        return None
    async with db_pool.acquire() as c:
        if re.fullmatch(r"-?\d{1,18}", ident):
            n = int(ident)
            if n < 0:
                return await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", n)
            for cand in uid_from_display(n):        # ID Telegram и ID гостей не пересекаются
                found = await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", cand)
                if found is not None:
                    return found
            return None
        return await c.fetchval("SELECT user_id FROM users WHERE LOWER(username)=$1", ident.lower())


async def get_top(limit: int = 10):
    # только те, кто реально играл после обнуления
    async with db_pool.acquire() as c:
        return await c.fetch(
            "SELECT user_id, username, balance FROM users WHERE balance>0 AND spent>0 "
            "AND NOT (user_id = ANY($2::bigint[])) ORDER BY balance DESC, user_id LIMIT $1",
            limit, list(ADMIN_IDS) if TOP_HIDE_ADMIN else [])


# ======================= ГОСТЕВЫЕ АККАУНТЫ (сайт без Telegram и без регистрации) =======================
# Заходишь на сайт, аккаунт создаётся сам, ID по порядку: 1, 2, 3... Привязан к браузеру (токен в localStorage).
# ======================= ОДИН TELEGRAM = ОДИН АККАУНТ =======================
# Регистрации, логинов, паролей и гостей нет. Аккаунт определяется ТОЛЬКО подписанными данными Telegram (initData).
# Вход в чужой аккаунт невозможен: подделать подпись без токена бота нельзя, а токены/сессии не выдаются вообще.
# Защита от мультиаккаунтов: с одного IP за 24 часа можно создать не больше ACC_PER_IP новых аккаунтов.
ACC_PER_IP = int(os.environ.get("ACC_PER_IP", "5") or 0)
known_uids: set = set()


def client_ip(request: web.Request) -> str:
    return (request.headers.get("CF-Connecting-Ip", "") or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote or "?")


def ip_hash(ip: str) -> str:
    return hashlib.sha256(b"ip:" + TOKEN.encode() + ip.encode()).hexdigest()[:32]


# ---- Вход из браузера/клиента без Telegram WebApp ----
# Ссылку выдаёт ТОЛЬКО бот (кнопка «Открыть в браузере»), а бот знает человека по Telegram. Ссылка одноразовая, живёт 10 минут.
# Страница меняет её на сессию устройства (не больше 3 устройств на аккаунт). Придумать или угадать вход нельзя.
sess_cache: dict = {}


def _th(t: str) -> str:
    return hashlib.sha256(b"tok:" + TOKEN.encode() + t.encode()).hexdigest()


async def make_web_link(uid: int) -> str:
    t = secrets.token_urlsafe(24)
    async with db_pool.acquire() as c:
        await c.execute("DELETE FROM web_links WHERE exp < NOW()")
        await c.execute("INSERT INTO web_links (token_hash, user_id, exp) VALUES ($1,$2,NOW() + INTERVAL '10 minutes')",
                        _th(t), uid)
    return f"{WEBAPP_URL}/?t={t}"


async def session_user(tok: str) -> Optional[int]:
    if not tok or len(tok) > 100:
        return None
    h = _th(tok)
    u = sess_cache.get(h)
    if u is not None:
        return u
    async with db_pool.acquire() as c:
        u = await c.fetchval("SELECT user_id FROM dev_sessions WHERE token_hash=$1 AND created_at > NOW() - INTERVAL '30 days'", h)
    if u is not None:
        if len(sess_cache) > 20000:
            sess_cache.clear()
        sess_cache[h] = u
    return u


async def api_new_device(request: web.Request):
    """Аккаунт для устройства без Telegram: создаётся при первом заходе, без форм и паролей.
    Секрет живёт только в этом браузере. Новые аккаунты ограничены по IP (ACC_PER_IP за 24 часа)."""
    if not rate_ok(request, 10, 3600):
        return web.json_response({"error": "rate"}, status=429)
    iph = ip_hash(client_ip(request))
    try:
        async with db_pool.acquire() as c:
            async with c.transaction():
                await c.execute("SELECT pg_advisory_xact_lock(7003)")
                if ACC_PER_IP > 0:
                    n = await c.fetchval("SELECT COUNT(*) FROM acc_ip WHERE ip_hash=$1 AND created_at > NOW() - INTERVAL '24 hours'", iph)
                    if n >= ACC_PER_IP:
                        log.warning("Лимит новых аккаунтов (устройство): ip_hash=%s", iph[:8])
                        return web.json_response({"error": "limit"}, status=403)
                uid = -GUEST_OFFSET - int(await c.fetchval("SELECT nextval('guest_seq')"))
                await c.execute("INSERT INTO users (user_id, username, balance, spent) VALUES ($1,NULL,$2,0)", uid, START_BALANCE)
                await c.execute("INSERT INTO acc_ip (user_id, ip_hash) VALUES ($1,$2)", uid, iph)
                tok = secrets.token_urlsafe(32)
                await c.execute("INSERT INTO dev_sessions (token_hash, user_id) VALUES ($1,$2)", _th(tok), uid)
    except Exception:
        log.exception("new_device")
        return web.json_response({"error": "server"}, status=500)
    return web.json_response({"token": tok})


async def api_claim(request: web.Request):
    if not rate_ok(request, 20, 300):
        return web.json_response({"error": "rate"}, status=429)
    body = await read_json(request)
    t = str(body.get("t", ""))
    if not t or len(t) > 100:
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        async with db_pool.acquire() as c:
            async with c.transaction():
                uid = await c.fetchval("DELETE FROM web_links WHERE token_hash=$1 AND exp > NOW() RETURNING user_id", _th(t))
                if uid is None:
                    return web.json_response({"error": "link"}, status=400)
                tok = secrets.token_urlsafe(32)
                await c.execute("INSERT INTO dev_sessions (token_hash, user_id) VALUES ($1,$2)", _th(tok), uid)
                await c.execute("DELETE FROM dev_sessions WHERE user_id=$1 AND token_hash NOT IN "
                                "(SELECT token_hash FROM dev_sessions WHERE user_id=$1 ORDER BY created_at DESC LIMIT 3)", uid)
        sess_cache.clear()
    except Exception:
        log.exception("claim")
        return web.json_response({"error": "server"}, status=500)
    return web.json_response({"token": tok})


async def account_gate(uid: int, request: web.Request) -> bool:
    """True — аккаунт уже есть или его можно создать. False — слишком много новых аккаунтов с этого IP."""
    if uid in known_uids:
        return True
    iph = ip_hash(client_ip(request))
    async with db_pool.acquire() as c:
        if await c.fetchval("SELECT 1 FROM users WHERE user_id=$1", uid):
            known_uids.add(uid)
            return True
        if ACC_PER_IP > 0 and not is_admin(uid):
            n = await c.fetchval("SELECT COUNT(*) FROM acc_ip WHERE ip_hash=$1 AND created_at > NOW() - INTERVAL '24 hours'", iph)
            if n >= ACC_PER_IP:
                log.warning("Лимит новых аккаунтов: ip_hash=%s uid=%s", iph[:8], uid)
                return False
        await c.execute("INSERT INTO acc_ip (user_id, ip_hash) VALUES ($1,$2) ON CONFLICT DO NOTHING", uid, iph)
    if len(known_uids) > 50000:
        known_uids.clear()
    known_uids.add(uid)
    return True


# ======================= ПРОМОКОДЫ =======================
class _Rollback(Exception):
    pass


async def redeem_promo(uid: int, code: str):
    async with db_pool.acquire() as c:
        async with c.transaction():
            p = await c.fetchrow(
                "SELECT reward, limit_uses, current_uses FROM promocodes WHERE code=$1 FOR UPDATE", code)
            if not p:
                return "none", 0, 0
            res = await c.execute(
                "INSERT INTO user_promo_uses (user_id, code) VALUES ($1,$2) ON CONFLICT DO NOTHING", uid, code)
            if res.endswith(" 0"):
                return "used", 0, 0
            if (p["current_uses"] or 0) >= (p["limit_uses"] or 0):
                raise _Rollback()
            await c.execute("UPDATE promocodes SET current_uses=current_uses+1 WHERE code=$1", code)
            bal = await c.fetchval(
                "UPDATE users SET balance=balance+$1 WHERE user_id=$2 RETURNING balance", p["reward"], uid)
            return "ok", p["reward"], bal


async def redeem_promo_safe(uid: int, code: str):
    try:
        return await redeem_promo(uid, code)
    except _Rollback:
        return "exhausted", 0, 0


# ======================= ЕЖЕДНЕВНЫЙ БОНУС =======================
def daily_reward(streak: int) -> int:
    return DAILY_BASE + DAILY_STEP * min(max(streak, 1) - 1, 6)


def daily_view(info) -> dict:
    ago = info["ago"]
    if ago is None:
        left, streak = 0, 0
    else:
        left = max(0, int(DAILY_COOLDOWN - ago))
        streak = info["streak"] if ago < DAILY_RESET else 0
    return {"left": left, "streak": streak, "reward": daily_reward(streak + 1)}


async def claim_daily(uid: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            r = await c.fetchrow(
                "SELECT streak, CASE WHEN last_daily IS NULL THEN NULL "
                "ELSE EXTRACT(EPOCH FROM (NOW()-last_daily))::float8 END AS ago "
                "FROM users WHERE user_id=$1 FOR UPDATE", uid)
            if not r:
                return "none", 0, 0, 0
            ago = r["ago"]
            if ago is not None and ago < DAILY_COOLDOWN:
                return "wait", int(DAILY_COOLDOWN - ago), 0, 0
            streak = (r["streak"] + 1) if (ago is not None and ago < DAILY_RESET) else 1
            reward = daily_reward(streak)
            bal = await c.fetchval(
                "UPDATE users SET balance=balance+$1, streak=$2, last_daily=NOW() "
                "WHERE user_id=$3 RETURNING balance", reward, streak, uid)
            return "ok", reward, bal, streak


# ======================= МИНЫ =======================
def mines_multiplier(opened: int, diff: int) -> float:
    mult = 1.0
    for i in range(opened):
        denom = 25 - diff - i
        if denom <= 0:
            break
        mult *= (25 - i) / denom
    return mult * MINES_EDGE


def mines_payout(bet: int, opened: int, diff: int) -> int:
    return int(bet * mines_multiplier(opened, diff))


async def fetch_mines(uid: int):
    async with db_pool.acquire() as c:
        g = await c.fetchrow("SELECT bet, diff, mines, opened FROM mines_games WHERE user_id=$1", uid)
    return None if not g else {"bet": g["bet"], "diff": g["diff"],
                               "mines": list(g["mines"]), "opened": list(g["opened"])}


async def start_mines(uid: int, diff: int, bet: int):
    mines = rng.sample(range(25), diff)
    try:
        async with db_pool.acquire() as c:
            async with c.transaction():
                bal = await c.fetchval(
                    "UPDATE users SET balance=balance-$1, spent=spent+$1 "
                    "WHERE user_id=$2 AND balance>=$1 RETURNING balance", bet, uid)
                if bal is None:
                    return "funds", None
                await c.execute(
                    "INSERT INTO mines_games (user_id, bet, diff, mines, opened) VALUES ($1,$2,$3,$4,$5)",
                    uid, bet, diff, mines, [])
    except asyncpg.UniqueViolationError:
        return "active", None
    return {"bet": bet, "diff": diff, "mines": mines, "opened": []}, bal


async def mines_open(uid: int, idx: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            g = await c.fetchrow(
                "SELECT bet, diff, mines, opened FROM mines_games WHERE user_id=$1 FOR UPDATE", uid)
            if not g:
                return "none", None, None
            st = {"bet": g["bet"], "diff": g["diff"], "mines": list(g["mines"]), "opened": list(g["opened"])}
            if idx in st["opened"]:
                return "dup", st, None
            if idx in st["mines"]:
                await c.execute("DELETE FROM mines_games WHERE user_id=$1", uid)
                bal = await c.fetchval("SELECT balance FROM users WHERE user_id=$1", uid)
                return "boom", st, bal
            st["opened"].append(idx)
            if len(st["opened"]) >= 25 - st["diff"]:
                payout = mines_payout(st["bet"], len(st["opened"]), st["diff"])
                await c.execute("DELETE FROM mines_games WHERE user_id=$1", uid)
                bal = await c.fetchval(
                    "UPDATE users SET balance=balance+$1 WHERE user_id=$2 RETURNING balance", payout, uid)
                return "win", st, (payout, bal)
            await c.execute("UPDATE mines_games SET opened=$1 WHERE user_id=$2", st["opened"], uid)
            return "safe", st, None


async def mines_cashout(uid: int):
    async with db_pool.acquire() as c:
        async with c.transaction():
            g = await c.fetchrow(
                "SELECT bet, diff, mines, opened FROM mines_games WHERE user_id=$1 FOR UPDATE", uid)
            if not g:
                return "none", None, None
            st = {"bet": g["bet"], "diff": g["diff"], "mines": list(g["mines"]), "opened": list(g["opened"])}
            if not st["opened"]:
                return "empty", st, None
            payout = mines_payout(st["bet"], len(st["opened"]), st["diff"])
            await c.execute("DELETE FROM mines_games WHERE user_id=$1", uid)
            bal = await c.fetchval(
                "UPDATE users SET balance=balance+$1 WHERE user_id=$2 RETURNING balance", payout, uid)
            return "ok", st, (payout, bal)


# ======================= МГНОВЕННЫЕ ИГРЫ / АПГРЕЙДЕР =======================
async def _settle(uid: int, bet: int, payout: int):
    async with db_pool.acquire() as c:
        return await c.fetchval(
            "UPDATE users SET balance=balance-$1+$2, spent=spent+$1 "
            "WHERE user_id=$3 AND balance>=$1 RETURNING balance", bet, payout, uid)


async def roll_instant(uid: int, key: str, bet: int):
    g = INSTANT[key]
    win = rng.random() < g["chance"]
    payout = bet * g["mult_pm"] // 1000 if win else 0
    bal = await _settle(uid, bet, payout)
    return None if bal is None else (win, payout, bal)


async def roll_wheel(uid: int, bet: int):
    r, acc, mult = rng.randrange(1000), 0, 0.0
    for m, w in WHEEL:
        acc += w
        if r < acc:
            mult = m
            break
    payout = int(bet * mult + 1e-9)
    bal = await _settle(uid, bet, payout)
    return None if bal is None else (mult, payout, bal)


async def roll_fish(uid: int, bet: int):
    r, acc, idx = rng.randrange(10000), 0, 0
    for i, (_, w) in enumerate(FISH):
        acc += w
        if r < acc:
            idx = i
            break
    mult_pm = FISH[idx][0]
    payout = bet * mult_pm // 1000
    bal = await _settle(uid, bet, payout)
    return None if bal is None else (idx, mult_pm / 1000, payout, bal)


async def roll_upgrade(uid: int, chance_bp: int, bet: int):
    roll = rng.randrange(10000)          # 0..9999, победа если roll < chance_bp
    win = roll < chance_bp
    payout = bet * UP_RTP // chance_bp if win else 0
    bal = await _settle(uid, bet, payout)
    return None if bal is None else (win, payout, bal, roll)


# ======================= ОТПРАВКА СООБЩЕНИЙ =======================
async def send_safe(uid: int, text: str, plain: bool = False) -> str:
    if uid <= 0:
        return "blocked"
    for _ in range(2):
        try:
            if plain:
                await bot.send_message(uid, text, parse_mode=None)
            else:
                await bot.send_message(uid, text)
            return "ok"
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            return "blocked"
        except TelegramBadRequest as e:
            return "blocked" if "chat not found" in str(e).lower() else "failed"
        except Exception:
            return "failed"
    return "failed"


async def mass_send(users: list, text: str, plain: bool = False):
    ok = blocked = failed = 0
    for uid in users:
        r = await send_safe(uid, text, plain)
        if r == "ok":
            ok += 1
        elif r == "blocked":
            blocked += 1
        else:
            failed += 1
        await asyncio.sleep(0.05)
    return ok, blocked, failed


async def run_broadcast(admin_id: int, text: str, users: list):
    ok, blocked, failed = await mass_send(users, text, plain=True)
    await send_safe(admin_id,
                    f"✅ <b>Рассылка завершена</b>\n\n📨 Доставлено: <b>{ok}</b>\n"
                    f"🚫 Заблокировали бота: <b>{blocked}</b>\n⚠️ Ошибок: <b>{failed}</b>")


# ======================= БОТ =======================
def group_menu_kb(uid: int) -> InlineKeyboardMarkup:
    """Меню для групп: в группах нельзя открывать мини-апп кнопкой, поэтому игры идут прямо в чате."""
    b = InlineKeyboardBuilder()
    for k in ("foot", "basket", "dice", "dart", "bowl", "slot"):
        g = CHAT_GAMES[k]
        b.button(text=f"{g['emoji']} {g['title']}", callback_data=f"cg:{k}:pick:0")
    b.button(text="🎁 Бонус", callback_data="m:daily")
    b.button(text="🏆 Топ", callback_data="m:top")
    b.button(text="👤 Профиль", callback_data="m:profile")
    b.button(text="🤝 Пригласить", callback_data="m:ref")
    b.button(text="📖 Команды", callback_data="m:help")
    b.button(text="💬 Чат", url=CHAT_URL)
    b.button(text="📢 Канал", url=CHANNEL_URL)
    rows = [3, 3, 3, 2, 2]
    if bot_username:
        b.button(text="🚀 Мини-приложение (в личке бота)", url=f"https://t.me/{bot_username}?start=app")
        rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


def main_menu_kb(uid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    if WEBAPP_URL:
        # в ссылке подписан настоящий ID (тот, что видит бот): так мини-апп узнаёт тебя под правильным ID
        b.button(text="🚀 Открыть мини-апп", web_app=WebAppInfo(url=app_url(uid, "/")))
        b.button(text="🌐 Открыть в браузере", callback_data="m:web")
        rows += [1, 1]
        if is_admin(uid):
            b.button(text="💀 Админ-панель", web_app=WebAppInfo(url=app_url(uid, "/admin")))
            rows.append(1)
    b.button(text="🎮 Игры в чате: ⚽ 🏀 🎲 🎯 🎳 🎰", callback_data="m:games")
    rows.append(1)
    b.button(text="🎁 Бонус", callback_data="m:daily")
    b.button(text="🏆 Топ", callback_data="m:top")
    b.button(text="👤 Профиль", callback_data="m:profile")
    rows.append(3)
    b.button(text="🤝 Пригласить друга · +500 крон", callback_data="m:ref")
    rows.append(1)
    b.button(text="💬 Чат", url=CHAT_URL)
    b.button(text="📢 Канал", url=CHANNEL_URL)
    rows.append(2)
    b.button(text="📖 Команды", callback_data="m:help")
    b.button(text="🆘 Поддержка", url=f"https://t.me/{ADMIN_USERNAME}")
    rows.append(2)
    b.adjust(*rows)
    return b.as_markup()


def chat_allowed(chat) -> bool:
    """Личка — всегда можно. Группы и каналы — только наш чат и канал (если мы смогли узнать их ID)."""
    if not LOCK_CHAT or MAIN_CHAT_ID is None or chat is None or chat.type == "private":
        return True
    return chat.id in allowed_chats


left_chats: dict = {}


async def leave_foreign(chat):
    now = time.time()
    if now - left_chats.get(chat.id, 0) < 60:
        return
    left_chats[chat.id] = now
    if len(left_chats) > 1000:
        left_chats.clear()
    if chat.type != "channel":
        try:
            await bot.send_message(chat.id, f"⚠️ Этот бот работает только в чате @{CHAT_USERNAME}. Выхожу.\n"
                                            f"Играть можно там или в личке бота.", parse_mode=None)
        except Exception:
            pass
    try:
        await bot.leave_chat(chat.id)
        log.info("Вышел из чужого чата %s (%s)", chat.id, chat.title)
    except Exception as e:
        log.warning("leave_chat %s: %s", chat.id, e)


async def resolve_allowed_chats():
    """Узнаём ID чата и канала по @username (бот и без членства видит публичные чаты)."""
    global MAIN_CHAT_ID
    for x in re.findall(r"-?\d+", os.environ.get("ALLOWED_CHAT_IDS", "")):
        allowed_chats.add(int(x))
    manual = _clean(os.environ.get("CHAT_ID", ""))
    if re.fullmatch(r"-?\d+", manual):
        MAIN_CHAT_ID = int(manual)
        allowed_chats.add(MAIN_CHAT_ID)
    for name, is_main in ((CHAT_USERNAME, True), (CHANNEL_USERNAME, False)):
        try:
            cid = (await bot.get_chat(f"@{name}")).id
        except Exception as e:
            log.warning("Не нашёл @%s: %s", name, e)
            continue
        allowed_chats.add(cid)
        if is_main:
            MAIN_CHAT_ID = cid
    if LOCK_CHAT and MAIN_CHAT_ID is None:
        log.warning("ID чата @%s не определён — ограничение по чату ВЫКЛЮЧЕНО (задай CHAT_ID на Render)", CHAT_USERNAME)
    else:
        log.info("Разрешённые чаты: %s", sorted(allowed_chats))


async def access_middleware(handler, event, data):
    chat = getattr(event, "chat", None) or getattr(getattr(event, "message", None), "chat", None)
    if chat is not None and not chat_allowed(chat):
        spawn(leave_foreign(chat))
        return
    user = getattr(event, "from_user", None)
    if user is None or user.is_bot:
        return await handler(event, data)
    if user.id in (1087968824, 136817688):     # «анонимный админ» группы и канал: у них общий ID на всех, аккаунт не создаём
        return
    mark_online(user.id)
    spawn(record_bot_seen(user.id, user.username))
    spawn(set_personal_menu(user.id))
    await claim_admin_by_username(user.id, user.username)
    if is_admin(user.id):
        spawn(set_admin_commands(user.id))
    banned, until = await user_status(user.id, user.username)
    if banned and not is_admin(user.id):
        if isinstance(event, types.CallbackQuery):
            await event.answer("🚫 Ты забанен!", show_alert=True)
        else:
            text = "🚫 <b>Доступ в CRON ограничен</b>\n"
            if until:
                mins = int((until - datetime.now()).total_seconds() // 60) + 1
                text += f"Осталось: <b>{mins} мин.</b>\n"
            text += f"Для разбана напиши: @{ADMIN_USERNAME}"
            await event.answer(text)
        return
    return await handler(event, data)


_props = DefaultBotProperties(parse_mode=ParseMode.HTML)
if API_BASE:
    _sess = AiohttpSession(api=TelegramAPIServer.from_base(API_BASE))
    if API_BASE.startswith("https://"):
        try:
            _sess._connector_init["ssl"] = False   # у сервера по IP обычно самоподписанный сертификат
        except Exception:
            pass
    bot = Bot(token=TOKEN, session=_sess, default=_props)
else:
    bot = Bot(token=TOKEN, default=_props)
dp = Dispatcher()
dp.message.outer_middleware(access_middleware)
dp.callback_query.outer_middleware(access_middleware)
router = Router()


async def menu_text(uid: int) -> str:
    return (f"🔮 <b>Главное меню</b>\n\n"
            f"🪙 Баланс: <b>{kr(await get_balance(uid))}</b>\n"
            f"🟢 Онлайн: <b>{online_count()}</b>\n\n"
            f"Все игры — в мини-приложении 👇")


def bar(v: int, n: int = 7) -> str:
    v = max(0, min(v, n))
    return "▰" * v + "▱" * (n - v)


async def home_text(uid: int, name: str, created: bool = False, group: bool = False) -> str:
    info = await get_user_info(uid)
    bal = info["balance"] if info else 0
    left = daily_view(info)["left"] if info else 0
    bonus = "готов ✅" if left == 0 else f"через {fmt_left(left)}"
    total = await get_total_users_count()
    head = "✅ <b>Аккаунт создан!</b>\n\n" if created else ""
    return (f"{head}👋 Привет, <b>{esc(name)}</b>!\n"
            f"🆔 Твой ID: <code>{display_id(uid)}</code>\n"
            "━━━━━━━━━━━━━━━\n"
            f"⚡ <b>CRON</b> · игровой клуб\n\n"
            f"🪙 Баланс   <b>{kr(bal)}</b>\n"
            f"🎁 Бонус    <b>{bonus}</b>\n"
            f"🟢 Онлайн   <b>{online_count()}</b>   👥 Игроков <b>{fmt(total)}</b>\n"
            "━━━━━━━━━━━━━━━\n"
            + ("Играй прямо в чате: <code>/foot 100</code>, <code>/basket 100</code>, <code>/dice 100</code> 👇" if group
               else "Выбирай, во что сыграем 👇"))


@router.message(Command("start", "menu"))
async def cmd_start(message: types.Message):
    uid = message.from_user.id
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("p"):          # /start p<код> из кнопки «ID не тот?»
        raw = verify_pair(parts[1][1:])
        if raw:
            if raw != uid and alias_cache.get(raw) in (None, uid) and uid not in alias_cache.values() and uid not in alias_cache and uid not in ADMIN_IDS:
                await set_alias(raw, uid)
            await message.answer(f"✅ Готово! В мини-приложении теперь показывается твой настоящий ID: "
                                 f"<code>{uid}</code>.\nЗакрой игру и открой снова.")
            return
    ref_note = ""
    if len(parts) == 2 and parts[1].startswith("r") and parts[1][1:].isdigit():          # /start r<ID>: приглашение
        ref = int(parts[1][1:])
        if await apply_referral(uid, ref):
            ref_note = f"🎉 Ты пришёл по приглашению! Бонус: <b>+{kr(REF_BONUS)}</b>\n\n"
            spawn(send_safe(ref, f"🤝 По твоей ссылке зашёл новый игрок! Бонус: <b>+{kr(REF_BONUS)}</b>"))
    info = await get_user_info(uid)
    created = bool(info and info["age"] is not None and info["age"] < 120)
    private = message.chat.type == "private"
    await message.answer(ref_note + await home_text(uid, message.from_user.first_name, created, group=not private),
                         reply_markup=main_menu_kb(uid) if private else group_menu_kb(uid))


@router.message(Command("web"))
async def cmd_web(message: types.Message):
    if not WEBAPP_URL:
        return
    if message.chat.type != "private":
        await message.answer("🔒 Ссылка для входа выдаётся только в личных сообщениях бота: по ней заходят в твой аккаунт."
                             + (f"\nОткрой @{bot_username} и напиши /web" if bot_username else ""))
        return
    link = await make_web_link(message.from_user.id)
    await message.answer("🌐 <b>Вход из браузера</b>\nСсылка одноразовая, действует 10 минут. "
                         "Никому её не отправляй: по ней заходят в твой аккаунт.\n\n" + html.escape(link),
                         disable_web_page_preview=True)


@router.message(Command("id"))
async def cmd_id(message: types.Message):
    u = message.from_user
    uid = u.id
    lines = [f"🆔 <b>Твой ID:</b> <code>{uid}</code>"]
    lines.append("👤 " + (f"@{esc(u.username)}" if u.username else esc(u.first_name or "без имени")))
    if is_admin(uid):
        lines.append("👑 Админ: <b>да</b>")
    try:
        lines.append(f"🪙 Баланс: <b>{kr(await get_balance(uid))}</b>")
    except Exception:
        pass
    mine = sorted(a for a, r in alias_cache.items() if r == uid)
    if mine:
        lines.append("📱 В мини-приложении Telegram присылает тебя как: " + ", ".join(f"<code>{a}</code>" for a in mine))
    if message.chat.type != "private":
        lines.append(f"💬 ID этого чата: <code>{message.chat.id}</code>")
    rp = message.reply_to_message
    if rp and rp.from_user and not rp.from_user.is_bot:
        lines.append(f"↪️ ID того, на чьё сообщение ты ответил: <code>{rp.from_user.id}</code>")
    await message.answer("\n".join(lines))


@router.message(Command("admin"))
async def cmd_admin(message: types.Message):
    uid = message.from_user.id
    if not is_admin(uid):
        await message.answer("🚫 Нет доступа.")
        return
    if not WEBAPP_URL:
        await message.answer("⚠️ Не задан WEBAPP_URL, не могу открыть панель.")
        return
    if message.chat.type != "private":
        await message.answer("💀 Админ-панель открывается только в личке бота" + (f": @{bot_username}" if bot_username else "") + ". Напиши /admin там.")
        return
    b = InlineKeyboardBuilder()
    b.button(text="💀 Открыть админ-панель", web_app=WebAppInfo(url=app_url(uid, "/admin")))
    await message.answer("💀 <b>Админ-панель</b>", reply_markup=b.as_markup())



# ======================= ИГРЫ В ЧАТЕ (анимированные кубики Telegram) =======================
# Бросок делает сам Telegram, поэтому шансы задаёт он. Выплаты подобраны так, чтобы возврат был около 92-94%.
CHAT_GAMES = {
    "foot":   {"emoji": "⚽", "title": "Футбол", "n": 5, "anim": 4.3, "feed": "football",
               "pay": {3: 1550, 4: 1550, 5: 1550}, "rule": "гол (3 исхода из 5) — x1.55",
               "ok": "ГОЛ!", "bad": "Мимо", "cmds": ("foot", "football", "fut"), "words": ("фут", "футбол")},
    "basket": {"emoji": "🏀", "title": "Баскетбол", "n": 5, "anim": 4.3, "feed": "basket",
               "pay": {4: 2300, 5: 2300}, "rule": "попадание (2 исхода из 5) — x2.3",
               "ok": "В КОЛЬЦО!", "bad": "Не попал", "cmds": ("basket", "basketball", "bask"), "words": ("баскет", "баскетбол")},
    "dice":   {"emoji": "🎲", "title": "Кубик", "n": 6, "anim": 3.4, "feed": "dice",
               "pay": {5: 2800, 6: 2800}, "rule": "выпало 5 или 6 — x2.8",
               "ok": "ВЫПАЛО!", "bad": "Не повезло", "cmds": ("dice", "cube"), "words": ("кубик", "кости")},
    "dart":   {"emoji": "🎯", "title": "Дартс", "n": 6, "anim": 3.4, "feed": "dart",
               "pay": {6: 5600}, "rule": "яблочко — x5.6",
               "ok": "В ЯБЛОЧКО!", "bad": "Мимо", "cmds": ("dart", "darts"), "words": ("дартс",)},
    "bowl":   {"emoji": "🎳", "title": "Боулинг", "n": 6, "anim": 4.3, "feed": "bowl",
               "pay": {6: 5600}, "rule": "страйк — x5.6",
               "ok": "СТРАЙК!", "bad": "Не страйк", "cmds": ("bowl", "bowling"), "words": ("боулинг",)},
    "slot":   {"emoji": "🎰", "title": "Слоты", "n": 64, "anim": 3.4, "feed": "slot",
               "pay": {1: 10000, 22: 10000, 43: 10000, 64: 30000}, "rule": "три в ряд — x10, три семёрки — x30",
               "ok": "ДЖЕКПОТ!", "bad": "Пусто", "cmds": ("slot", "slots", "casino"), "words": ("слот", "слоты", "казино")},
}
chat_busy: dict = {}          # uid -> до какого времени идёт бросок


def cg_mult(pm: int) -> str:
    return f"x{pm / 1000:g}"


def cg_menu_text() -> str:
    lines = ["🎮 <b>Игры в чате</b>", "━━━━━━━━━━━━━━━"]
    for k, g in CHAT_GAMES.items():
        ch = len(g["pay"]) / g["n"] * 100
        lines.append(f"{g['emoji']} /{g['cmds'][0]} — {g['rule']} · шанс {ch:.0f}%")
    lines += ["━━━━━━━━━━━━━━━", "Ставка: <code>/foot 100</code>, <code>/foot 1к</code>, <code>/foot все</code>",
              "Баланс общий с мини-приложением 🪙"]
    return "\n".join(lines)


def cg_menu_kb(uid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for k, g in CHAT_GAMES.items():
        b.button(text=f"{g['emoji']} {g['title']}", callback_data=f"cg:{k}:pick:{uid}")
    b.adjust(3, 3)
    return b.as_markup()


def cg_bet_kb(key: str, uid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for v in (10, 50, 100, 500, 1000):
        b.button(text=fmt(v), callback_data=f"cg:{key}:{v}:{uid}")
    b.button(text="🔥 Ва-банк", callback_data=f"cg:{key}:all:{uid}")
    b.button(text="‹ Игры", callback_data=f"cg:menu:x:{uid}")
    b.adjust(5, 2)
    return b.as_markup()


def cg_again_kb(key: str, uid: int, bet: int, private: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    b.button(text=f"🔁 Ещё раз · {fmt(bet)}", callback_data=f"cg:{key}:{bet}:{uid}")
    if bet * 2 <= MAX_AMOUNT:
        b.button(text=f"×2 · {fmt(bet * 2)}", callback_data=f"cg:{key}:{bet * 2}:{uid}")
        rows.append(2)
    else:
        rows.append(1)
    b.button(text="🔥 Ва-банк", callback_data=f"cg:{key}:all:{uid}")
    b.button(text="🎮 Игры", callback_data=f"cg:menu:x:{uid}")
    rows.append(2)
    if private and WEBAPP_URL:
        b.button(text="🚀 Мини-приложение", web_app=WebAppInfo(url=app_url(uid, "/")))
        rows.append(1)
    elif bot_username:
        b.button(text="🚀 Мини-приложение", url=f"https://t.me/{bot_username}")
        rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


async def _credit(uid: int, amount: int):
    async with db_pool.acquire() as c:
        return await c.fetchval("UPDATE users SET balance=balance+$1 WHERE user_id=$2 RETURNING balance", amount, uid)


async def _refund(uid: int, bet: int):
    async with db_pool.acquire() as c:
        return await c.fetchval(
            "UPDATE users SET balance=balance+$1, spent=GREATEST(0, spent-$1) WHERE user_id=$2 RETURNING balance", bet, uid)


async def parse_money(uid: int, text: str, minv: int) -> Optional[int]:
    """Сумма: 100, 1к, 2кк, «все». None — если непонятно или вне границ."""
    a = (text or "").strip().lower().replace(" ", "")
    if a in ("все", "всё", "all", "max", "allin", "вабанк", "ва-банк"):
        bal = await get_balance(uid)
        return min(bal, MAX_AMOUNT) if bal >= minv else None
    m = re.fullmatch(r"(\d{1,12})([кk]{1,3})?", a)
    if not m:
        return None
    v = int(m.group(1)) * 1000 ** len(m.group(2) or "")
    return v if minv <= v <= MAX_AMOUNT else None


async def cg_parse_bet(uid: int, text: str) -> Optional[int]:
    return await parse_money(uid, text, MIN_BET)


async def do_transfer(src: int, dst: int, amount: int) -> dict:
    """Перевод кронов игроку. Одна транзакция, строки блокируются в порядке ID. Лимита сверху нет: сколько есть на балансе."""
    if amount < 1 or amount > MAX_AMOUNT:
        raise ApiError("bad_amount")
    if src == dst:
        raise ApiError("self")
    now = time.time()
    if transfer_busy.get(src, 0) > now:
        raise ApiError("busy")
    transfer_busy[src] = now + 10
    try:
        fee = amount * TRANSFER_FEE_PCT // 100
        got = amount - fee
        async with db_pool.acquire() as c:
            async with c.transaction():
                rows = {r["user_id"]: r for r in await c.fetch(
                    "SELECT user_id, balance, spent, is_banned, ban_until FROM users "
                    "WHERE user_id = ANY($1::bigint[]) ORDER BY user_id FOR UPDATE", [src, dst])}
                if src not in rows:
                    raise ApiError("not_found")
                if dst not in rows:
                    raise ApiError("not_found")
                r_dst = rows[dst]
                if r_dst["is_banned"] and (not r_dst["ban_until"] or r_dst["ban_until"] > datetime.now()):
                    raise ApiError("banned_target")
                if rows[src]["spent"] < TRANSFER_MIN_SPENT and not is_admin(src):
                    raise ApiError("tx_locked")
                if rows[src]["balance"] < amount:
                    raise ApiError("funds")
                nb = await c.fetchval("UPDATE users SET balance=balance-$1 WHERE user_id=$2 RETURNING balance", amount, src)
                await c.execute("UPDATE users SET balance=balance+$1 WHERE user_id=$2", got, dst)
                await c.execute("INSERT INTO transfers (src, dst, amount, fee) VALUES ($1,$2,$3,$4)", src, dst, amount, fee)
    finally:
        transfer_busy.pop(src, None)
    status_cache.pop(src, None)
    return {"balance": nb, "sent": amount, "got": got, "fee": fee}


async def transfer_notify(src: int, dst: int, src_name: str, res: dict):
    note = f"💸 <b>Перевод!</b>\n{esc(src_name)} отправил тебе <b>{kr(res['got'])}</b>"
    if res["fee"]:
        note += f" (комиссия {kr(res['fee'])})"
    await send_safe(dst, note)
    await log_admin(src, "transfer", dst, f"{res['sent']} (получено {res['got']})")


async def cg_play(chat_id: int, uid: int, user: types.User, key: str, bet: int, private: bool) -> str:
    """Возвращает: ok / busy / funds / error. Ставка списывается до броска, выплата зачисляется сразу после него."""
    g = CHAT_GAMES[key]
    now = time.time()
    if chat_busy.get(uid, 0) > now:
        return "busy"
    chat_busy[uid] = now + 15
    took = False
    try:
        if await _settle(uid, bet, 0) is None:
            chat_busy.pop(uid, None)
            return "funds"
        took = True
        dm = await bot.send_dice(chat_id, emoji=g["emoji"])
        value = dm.dice.value
        payout = bet * g["pay"].get(value, 0) // 1000
        bal = await _credit(uid, payout) if payout else await get_balance(uid)
        took = False
        feed_add(uid, {"_name": user.username or user.first_name or f"ID{uid}"}, g["feed"], bet, payout)
        chat_busy[uid] = time.time() + g["anim"] + 1
        spawn(cg_result(dm, uid, user, key, bet, payout, bal, private))
        return "ok"
    except Exception as e:
        log.warning("cg_play: %r", e)
        chat_busy.pop(uid, None)
        if took:                       # бросок не состоялся: возвращаем ставку
            try:
                await _refund(uid, bet)
            except Exception:
                log.exception("cg_refund")
        return "error"


async def cg_result(dm: types.Message, uid: int, user: types.User, key: str, bet: int, payout: int, bal: int, private: bool):
    g = CHAT_GAMES[key]
    await asyncio.sleep(g["anim"])
    chat_busy.pop(uid, None)
    name = f"<b>{esc(user.first_name or user.username or 'Игрок')}</b>"
    if payout:
        net = payout - bet
        text = (f"{g['emoji']} <b>{g['ok']}</b> {name}\n"
                f"💰 Ставка {kr(bet)} → выплата <b>{kr(payout)}</b> ({cg_mult(payout * 1000 // bet)})\n"
                f"📈 Чистый плюс: <b>+{fmt(net)}</b>\n🪙 Баланс: <b>{kr(bal)}</b>")
    else:
        text = (f"{g['emoji']} {g['bad']}… {name}\n"
                f"💸 Ставка {kr(bet)} сгорела\n🪙 Баланс: <b>{kr(bal)}</b>")
    kb = cg_again_kb(key, uid, bet, private)
    try:
        await dm.reply(text, reply_markup=kb)
    except Exception:
        try:
            await bot.send_message(dm.chat.id, text, reply_markup=kb)
        except Exception as e:
            log.warning("cg_result: %s", e)


CG_FAIL = {"busy": "⏳ Подожди, предыдущий бросок ещё идёт", "funds": "❌ Не хватает крон на такую ставку",
           "error": "⚠️ Не получилось бросить, ставка возвращена. Попробуй ещё раз"}


async def cg_command(message: types.Message, key: str, args: Optional[str]):
    u = message.from_user
    g = CHAT_GAMES[key]
    if not (args or "").strip():
        await message.answer(f"{g['emoji']} <b>{g['title']}</b>\n{g['rule']}\n\nНапиши <code>/{g['cmds'][0]} 100</code> "
                             f"или выбери ставку 👇", reply_markup=cg_bet_kb(key, u.id))
        return
    bet = await cg_parse_bet(u.id, args.split()[0])
    if bet is None:
        await message.answer(f"❌ Ставка: число от {MIN_BET}, например <code>/{g['cmds'][0]} 100</code>, "
                             f"<code>/{g['cmds'][0]} 1к</code> или <code>/{g['cmds'][0]} все</code>")
        return
    st = await cg_play(message.chat.id, u.id, u, key, bet, message.chat.type == "private")
    if st != "ok":
        await message.answer(CG_FAIL[st])


def _cg_handler(key: str):
    async def h(message: types.Message, command: CommandObject):
        await cg_command(message, key, command.args)
    return h


for _k, _g in CHAT_GAMES.items():
    router.message.register(_cg_handler(_k), Command(*_g["cmds"]))

_CG_WORDS = {w: k for k, g in CHAT_GAMES.items() for w in g["words"]}
_CG_RE = re.compile(r"^\s*(" + "|".join(sorted(_CG_WORDS, key=len, reverse=True)) + r")(?:\s+(\S+))?\s*$", re.I)


@router.message(F.text.regexp(_CG_RE))
async def cg_text(message: types.Message):
    m = _CG_RE.match(message.text or "")
    if m:
        await cg_command(message, _CG_WORDS[m.group(1).lower()], m.group(2))


@router.message(Command("games"))
async def cmd_games(message: types.Message):
    await message.answer(cg_menu_text(), reply_markup=cg_menu_kb(message.from_user.id))


@router.callback_query(F.data.startswith("cg:"))
async def cg_callbacks(cb: types.CallbackQuery):
    try:
        _, key, b, owner = cb.data.split(":")
        owner = int(owner)
    except ValueError:
        await cb.answer()
        return
    anyone = owner == 0                       # кнопка общего меню в группе: работает для любого нажавшего
    if anyone:
        owner = cb.from_user.id
    if cb.from_user.id != owner:
        await cb.answer("Это чужая ставка. Напиши /games, чтобы сыграть самому", show_alert=True)
        return
    if not cb.message:
        await cb.answer()
        return
    if key == "menu":
        await cb.answer()
        try:
            if anyone:
                raise ValueError
            await cb.message.edit_text(cg_menu_text(), reply_markup=cg_menu_kb(owner))
        except Exception:
            await cb.message.answer(cg_menu_text(), reply_markup=cg_menu_kb(owner))
        return
    if key not in CHAT_GAMES:
        await cb.answer()
        return
    g = CHAT_GAMES[key]
    if b == "pick":
        await cb.answer()
        txt = f"{g['emoji']} <b>{g['title']}</b>\n{g['rule']}\n\nВыбери ставку 👇"
        try:
            if anyone:
                raise ValueError
            await cb.message.edit_text(txt, reply_markup=cg_bet_kb(key, owner))
        except Exception:
            await cb.message.answer(txt, reply_markup=cg_bet_kb(key, owner))
        return
    bet = await cg_parse_bet(owner, "все" if b == "all" else b)
    if bet is None:
        await cb.answer(CG_FAIL["funds"], show_alert=True)
        return
    st = await cg_play(cb.message.chat.id, owner, cb.from_user, key, bet, cb.message.chat.type == "private")
    if st != "ok":
        await cb.answer(CG_FAIL[st], show_alert=True)
        return
    await cb.answer("Бросаю…")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


@router.my_chat_member()
async def on_my_chat_member(event: types.ChatMemberUpdated):
    if event.new_chat_member.status in ("member", "administrator") and not chat_allowed(event.chat):
        await leave_foreign(event.chat)


@router.message(Command("chat", "channel"))
async def cmd_chat(message: types.Message):
    b = InlineKeyboardBuilder()
    b.button(text="💬 Чат", url=CHAT_URL)
    b.button(text="📢 Канал", url=CHANNEL_URL)
    b.adjust(2)
    await message.answer(f"💬 Чат: @{CHAT_USERNAME}\n📢 Канал: @{CHANNEL_USERNAME}", reply_markup=b.as_markup())


@dp.errors()
async def on_error(event: types.ErrorEvent):
    log.error("Ошибка обработчика: %r", event.exception, exc_info=event.exception)
    cbq = getattr(event.update, "callback_query", None)
    if cbq:
        try:
            await cbq.answer("Ошибка, попробуй ещё раз")
        except Exception:
            pass
    return True


# ---------- команды бота ----------
USER_COMMANDS = [
    BotCommand(command="start", description="🏠 Главное меню"),
    BotCommand(command="balance", description="🪙 Мой баланс"),
    BotCommand(command="daily", description="🎁 Ежедневный бонус"),
    BotCommand(command="top", description="🏆 Таблица лидеров"),
    BotCommand(command="games", description="🎮 Игры в чате"),
    BotCommand(command="foot", description="⚽ Футбол: /foot 100"),
    BotCommand(command="basket", description="🏀 Баскетбол: /basket 100"),
    BotCommand(command="dice", description="🎲 Кубик: /dice 100"),
    BotCommand(command="dart", description="🎯 Дартс: /dart 100"),
    BotCommand(command="bowl", description="🎳 Боулинг: /bowl 100"),
    BotCommand(command="slot", description="🎰 Слоты: /slot 100"),
    BotCommand(command="pay", description="💸 Перевод: /pay ID сумма"),
    BotCommand(command="promo", description="🎟 Активировать промокод"),
    BotCommand(command="profile", description="👤 Мой профиль"),
    BotCommand(command="invite", description="🤝 Пригласить друга (+500)"),
    BotCommand(command="id", description="🆔 Мой ID"),
    BotCommand(command="chat", description="💬 Наш чат и канал"),
    BotCommand(command="web", description="🌐 Вход из браузера"),
    BotCommand(command="help", description="📖 Список команд"),
]
ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand(command="admin", description="💀 Админ-панель"),
    BotCommand(command="give", description="🪄 Выдать кроны: ID сумма"),
    BotCommand(command="take", description="🪓 Отобрать кроны: ID сумма"),
    BotCommand(command="setbal", description="🎯 Установить баланс: ID сумма"),
    BotCommand(command="user", description="🔎 Профиль игрока: ID"),
    BotCommand(command="ban", description="🔨 Бан: ID [минут]"),
    BotCommand(command="unban", description="🕊 Разбан: ID"),
    BotCommand(command="reset", description="♻️ Сбросить игрока: ID"),
    BotCommand(command="msg", description="✉️ Написать игроку: ID текст"),
    BotCommand(command="giveall", description="👥 Выдать всем: сумма да"),
    BotCommand(command="stats", description="📊 Статистика"),
    BotCommand(command="broadcast", description="📣 Рассылка: текст"),
    BotCommand(command="promos", description="🎟 Список промокодов"),
    BotCommand(command="newpromo", description="➕ Новый промокод: КОД награда лимит"),
    BotCommand(command="delpromo", description="🗑 Удалить промокод: КОД"),
]
cmd_set_ts: dict = {}


async def setup_commands():
    try:
        await bot.set_my_commands(USER_COMMANDS)
    except Exception as e:
        log.warning("set_my_commands: %s", e)


async def set_admin_commands(uid: int):
    now = time.time()
    if uid <= 0 or now - cmd_set_ts.get(uid, 0) < 3600:
        return
    cmd_set_ts[uid] = now
    try:
        await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=uid))
    except Exception as e:
        if "SCOPE_UNSUPPORTED" in str(e):
            cmd_set_ts[uid] = now + 10 ** 9          # этот сервер Bot API так не умеет: больше не пробуем
            log.info("Личные команды админа не поддерживаются сервером Bot API, пропускаю")
        else:
            log.warning("admin commands %s: %s", uid, e)


MEDALS = ["🥇", "🥈", "🥉"]


def fmt_left(sec: int) -> str:
    h, m = sec // 3600, (sec % 3600) // 60
    return f"{h} ч {m} мин" if h else f"{max(1, m)} мин"


async def balance_text(uid: int) -> str:
    return f"🪙 Баланс: <b>{kr(await get_balance(uid))}</b>"


async def daily_text(uid: int) -> str:
    status, a, bal, streak = await claim_daily(uid)
    if status == "wait":
        return f"⏳ Следующий бонус через <b>{fmt_left(a)}</b>"
    if status != "ok":
        return "❌ Не удалось получить бонус, нажми /start"
    return (f"🎁 <b>Бонус получен!</b>\n━━━━━━━━━━━━━━━\n"
            f"➕ <b>+{kr(a)}</b>\n"
            f"🔥 Серия: <b>{streak}</b>  {bar(streak)}\n"
            f"🪙 Баланс: <b>{kr(bal)}</b>\n━━━━━━━━━━━━━━━\n"
            f"Завтра: <b>+{kr(daily_reward(streak + 1))}</b>")


async def top_text(uid: int) -> str:
    rows = await get_top(10)
    if not rows:
        return "🏆 Пока никого нет — стань первым!"
    lines = []
    for i, r in enumerate(rows):
        mark = MEDALS[i] if i < 3 else f"{i + 1}."
        name = f"@{esc(r['username'])}" if r["username"] else f"ID {display_id(r['user_id'])}"
        lines.append(f"{mark} {name} — <b>{fmt(r['balance'])}</b>" + (" 👈" if r["user_id"] == uid else ""))
    return "🏆 <b>Таблица лидеров</b>\n━━━━━━━━━━━━━━━\n" + "\n".join(lines)


async def profile_text(uid: int) -> str:
    info = await get_user_info(uid)
    if not info:
        return "❌ Профиль не найден, нажми /start"
    d = daily_view(info)
    reg = info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else "—"
    bonus = "готов — /daily" if d["left"] == 0 else f"через {fmt_left(d['left'])}"
    return (f"👤 <b>Профиль</b>\n━━━━━━━━━━━━━━━\n"
            f"🆔 ID: <code>{display_id(uid)}</code>\n"
            f"🪙 Баланс: <b>{kr(info['balance'])}</b>\n🎲 Поставлено: <b>{kr(info['spent'])}</b>\n"
            f"📅 С нами с: {reg}\n"
            f"🔥 Серия: <b>{d['streak']}</b>  {bar(d['streak'])}\n"
            f"🎁 Бонус: {bonus}")


async def ref_text(uid: int) -> str:
    link = ref_link(uid)
    if not link:
        return "🤝 Приглашения пока недоступны."
    n = await ref_count(uid)
    return (f"🤝 <b>Приглашай друзей</b>\n━━━━━━━━━━━━━━━\n"
            f"За каждого друга вы оба получаете <b>+{kr(REF_BONUS)}</b>\n\n"
            f"👥 Приглашено: <b>{n}</b>\n"
            f"💰 Заработано: <b>{kr(n * REF_BONUS)}</b>\n\n"
            f"🔗 Твоя ссылка:\n<code>{link}</code>")


USER_HELP = ("📖 <b>Команды</b>\n\n/start — главное меню\n/balance — баланс\n/daily — ежедневный бонус\n"
             "/top — таблица лидеров\n/pay ID сумма — перевести кроны игроку (или ответом на сообщение)\n/promo КОД — активировать промокод\n/profile — профиль\n/invite — пригласить друга (+500 крон)\n/id — твой ID\n\n🎮 <b>Игры в чате</b>\n/games — все игры\n/foot 100 — футбол ⚽\n/basket 100 — баскетбол 🏀\n/dice, /dart, /bowl, /slot — кубик, дартс, боулинг, слоты\nСтавка: число, 1к, или «все». Можно писать и словами: «фут 100»")
USER_HELP += f"\n\n💬 Чат: @{CHAT_USERNAME}\n📢 Канал: @{CHANNEL_USERNAME}"
ADMIN_HELP = ("\n\n💀 <b>Для админа</b>\n/give ID сумма — выдать\n/take ID сумма — отобрать\n"
              "/setbal ID сумма — установить баланс\n/user ID — профиль игрока\n/ban ID [минут] — бан (0 — навсегда)\n"
              "/unban ID — разбан\n/reset ID — сбросить игрока\n/msg ID текст — написать игроку\n"
              "/giveall сумма да — выдать всем\n/stats — статистика\n/broadcast текст — рассылка\n"
              "/promos — промокоды\n/newpromo КОД награда лимит — создать\n/delpromo КОД — удалить\n"
              "/admins — список админов\n/addadmin ID — выдать админку (владелец)\n/deladmin ID — снять админку (владелец)\n"
              "/admin — админ-панель\n\n<i>ID — число или @username</i>")


@router.message(Command("help"))
async def cmd_help(message: types.Message):
    uid = message.from_user.id
    await message.answer(USER_HELP + (ADMIN_HELP if is_admin(uid) else ""))


@router.message(Command("balance"))
async def cmd_balance(message: types.Message):
    await message.answer(await balance_text(message.from_user.id))


@router.message(Command("daily"))
async def cmd_daily(message: types.Message):
    await message.answer(await daily_text(message.from_user.id))


@router.message(Command("top"))
async def cmd_top(message: types.Message):
    await message.answer(await top_text(message.from_user.id))


@router.message(Command("invite"))
async def cmd_invite(message: types.Message):
    await message.answer(await ref_text(message.from_user.id))


@router.message(Command("profile"))
async def cmd_profile(message: types.Message):
    await message.answer(await profile_text(message.from_user.id))


@router.message(Command("pay", "send", "perevod"))
async def cmd_pay(message: types.Message, command: CommandObject):
    u = message.from_user
    if not u or u.id in (1087968824, 136817688):
        return
    a = (command.args or "").split()
    rp = message.reply_to_message
    if rp and rp.from_user and not rp.from_user.is_bot and len(a) == 1:
        to_ident, amount_txt = str(rp.from_user.id), a[0]
    elif len(a) == 2:
        to_ident, amount_txt = a[0], a[1]
    else:
        await message.answer("💸 Перевод: <code>/pay ID сумма</code> или ответом на сообщение <code>/pay сумма</code>\n"
                             "Сумма: <code>500</code>, <code>1к</code>, <code>все</code>. Лимита нет, кроме твоего баланса.")
        return
    try:
        amount = await parse_money(u.id, amount_txt, 1)
        if amount is None:
            raise ApiError("bad_amount")
        dst = await find_user_id(to_ident)
        if dst is None:
            raise ApiError("not_found")
        res = await do_transfer(u.id, dst, amount)
    except ApiError as e:
        await message.answer("❌ " + ERRTXT.get(e.code, e.code))
        return
    except Exception:
        log.exception("pay")
        await message.answer("❌ Ошибка сервера")
        return
    spawn(transfer_notify(u.id, dst, await user_label(u.id), res))
    fee = f"\nКомиссия: {kr(res['fee'])}" if res["fee"] else ""
    await message.answer(f"✅ Переведено <b>{kr(res['sent'])}</b> → {esc(await user_label(dst))}{fee}\n"
                         f"Твой баланс: <b>{kr(res['balance'])}</b>")


async def reply_target(message: types.Message, command: CommandObject) -> Optional[str]:
    rp = message.reply_to_message
    if rp and rp.from_user and not rp.from_user.is_bot:
        return str(rp.from_user.id)
    a = (command.args or "").split()
    return a[0] if a else None


@router.message(Command("addadmin", "deladmin"))
async def cmd_addadmin(message: types.Message, command: CommandObject):
    if message.chat.type != "private":
        await message.answer("Админку выдают только в личке с ботом.")
        return
    if not is_owner(message.from_user.id):
        await message.answer("🚫 Это может только владелец.")
        return
    t = await reply_target(message, command)
    if not t:
        await message.answer(f"Напиши: <code>/{command.command} ID</code> или <code>@username</code>")
        return
    add = command.command == "addadmin"
    await admin_run(message, adm_addadmin if add else adm_deladmin, {"target": t},
                    lambda d: ("👑 Админка выдана: " if add else "✅ Админка снята: ") + esc(d["label"]))


@router.message(Command("admins"))
async def cmd_admins(message: types.Message):
    if not await only_admin(message):
        return
    await admin_run(message, adm_admins, {}, lambda d: "👑 <b>Админы</b>\n" + "\n".join(
        f"• {'@' + a['username'] if a['username'] else 'ID ' + str(a['id'])}{' (владелец)' if a['owner'] else ''}"
        for a in d["admins"]))


@router.message(Command("promo"))
async def cmd_promo(message: types.Message, command: CommandObject):
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/promo КОД</code>")
        return
    status, reward, bal = await redeem_promo_safe(message.from_user.id, a[0].strip().upper()[:64])
    await message.answer({
        "ok": f"🎉 Промокод активирован: <b>+{kr(reward)}</b>\nБаланс: <b>{kr(bal)}</b>",
        "none": "❌ Такого промокода нет",
        "exhausted": "😔 Промокод исчерпан",
        "used": "⚠️ Ты уже использовал этот промокод",
    }.get(status, "❌ Ошибка"))


def screen_kb(uid: int, private: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    if not private:
        b.button(text="🎮 Игры", callback_data="m:games")
        b.button(text="‹ Меню", callback_data="m:home")
        b.adjust(2)
        return b.as_markup()
    if WEBAPP_URL:
        b.button(text="🚀 Играть", web_app=WebAppInfo(url=app_url(uid, "/")))
        rows.append(1)
    b.button(text="‹ В меню", callback_data="m:home")
    rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


async def show_screen(cb: types.CallbackQuery, text: str, kb: InlineKeyboardMarkup):
    """В личке меняем то же сообщение, в группе отвечаем новым: меню общее, его нажимают разные люди."""
    if cb.message.chat.type != "private":
        await cb.message.answer(text, reply_markup=kb)
        return
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return
        await cb.message.answer(text, reply_markup=kb)
    except Exception:
        await cb.message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("m:"))
async def menu_callbacks(cb: types.CallbackQuery):
    uid, what = cb.from_user.id, cb.data[2:]
    private = bool(cb.message) and cb.message.chat.type == "private"
    try:
        if what == "web" and not private:
            await cb.answer("Ссылка для входа выдаётся только в личке бота", show_alert=True)
            return
        await cb.answer()          # сразу убираем «часики» на кнопке, дальше можно не торопиться
    except Exception:
        pass
    if not cb.message:
        return
    if what == "games":
        await cb.message.answer(cg_menu_text(), reply_markup=cg_menu_kb(uid))
        return
    if what == "web":
        link = await make_web_link(uid)
        await cb.message.answer("🌐 <b>Вход из браузера</b>\nСсылка одноразовая, действует 10 минут. "
                                "Никому её не отправляй: по ней заходят в твой аккаунт.\n\n" + html.escape(link),
                                disable_web_page_preview=True)
        return
    if what == "home":
        text = await home_text(uid, cb.from_user.first_name, group=not private)
        kb = main_menu_kb(uid) if private else group_menu_kb(uid)
    elif what == "daily":
        text, kb = await daily_text(uid), screen_kb(uid, private)
    elif what == "top":
        text, kb = await top_text(uid), screen_kb(uid, private)
    elif what == "profile":
        text, kb = await profile_text(uid), screen_kb(uid, private)
    elif what == "ref":
        text, kb = await ref_text(uid), screen_kb(uid, private)
    elif what == "help":
        text, kb = USER_HELP + (ADMIN_HELP if is_admin(uid) else ""), screen_kb(uid, private)
    else:
        return
    await show_screen(cb, text, kb)


# ---------- админ-команды ----------
ERRTXT = {"not_found": "Игрок не найден в базе", "bad_amount": "Неверная сумма", "bad_request": "Неверные данные",
          "is_admin": "Нельзя банить админа", "exists": "Такой промокод уже есть",
          "bad_name": "Название: без пробелов, до 32 символов", "self": "Нельзя переводить самому себе",
          "banned_target": "Получатель заблокирован", "tx_locked": "Переводы откроются после первых игр",
          "funds": "Недостаточно кронов", "busy": "Подожди пару секунд", "owner_only": "Это может только владелец",
          "already_admin": "Он уже админ", "not_admin": "Он не админ", "is_owner": "Владельца нельзя снять"}


async def only_admin(message: types.Message) -> bool:
    if is_admin(message.from_user.id):
        return True
    await message.answer("🚫 Нет доступа.")
    return False


async def admin_run(message: types.Message, fn, body: dict, ok):
    try:
        d = await fn(message.from_user.id, body)
    except ApiError as e:
        await message.answer("❌ " + ERRTXT.get(e.code, e.code))
        return
    except Exception:
        log.exception("admin cmd")
        await message.answer("❌ Ошибка сервера")
        return
    await message.answer(ok(d))


def user_card(p: dict) -> str:
    tags = []
    if p["admin"]:
        tags.append("👑 админ")
    if p["banned"]:
        tags.append("🚫 бан" + (f" до {esc(p['until'])}" if p["until"] else ""))
    name = f"@{esc(p['username'])}" if p["username"] else "без username"
    return (f"👤 {name} {' '.join(tags)}\n🆔 <code>{p['display_id']}</code>\n"
            f"🪙 Баланс: <b>{kr(p['balance'])}</b>\n🎲 Поставлено: <b>{kr(p['spent'])}</b>\n"
            f"📅 {esc(p['registered'] or '—')}")


@router.message(Command("give", "take"))
async def cmd_give(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if len(a) != 2:
        await message.answer(f"Напиши: <code>/{command.command} ID сумма</code>")
        return
    act = command.command
    await admin_run(message, adm_adjust, {"target": a[0], "amount": a[1], "action": act},
                    lambda d: f"{'🪄 Выдано' if act == 'give' else '🪓 Отобрано'}: <b>{kr(abs(d['delta']))}</b>\n"
                              f"Баланс игрока: <b>{kr(d['balance'])}</b>")


@router.message(Command("setbal"))
async def cmd_setbal(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if len(a) != 2:
        await message.answer("Напиши: <code>/setbal ID сумма</code>")
        return
    await admin_run(message, adm_setbal, {"target": a[0], "amount": a[1]},
                    lambda d: f"🎯 Баланс установлен: <b>{kr(d['balance'])}</b> (было {kr(d['old'])})")


@router.message(Command("user"))
async def cmd_user(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/user ID</code>")
        return
    await admin_run(message, adm_find, {"target": a[0]}, user_card)


@router.message(Command("ban"))
async def cmd_ban(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/ban ID [минут]</code> (0 или без числа — навсегда)")
        return
    mins = a[1] if len(a) > 1 else "0"
    await admin_run(message, adm_ban, {"target": a[0], "minutes": mins},
                    lambda d: "🔨 Игрок забанен " + ("навсегда" if mins == "0" else f"на {esc(mins)} мин."))


@router.message(Command("unban"))
async def cmd_unban(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/unban ID</code>")
        return
    await admin_run(message, adm_unban, {"target": a[0]}, lambda d: "🕊️ Игрок разбанен")


@router.message(Command("reset"))
async def cmd_reset(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/reset ID</code> (баланс станет стартовым, серия и ставки обнулятся)")
        return
    await admin_run(message, adm_reset, {"target": a[0]}, lambda d: f"♻️ Игрок сброшен, баланс: <b>{kr(d['balance'])}</b>")


@router.message(Command("msg"))
async def cmd_msg(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши: <code>/msg ID текст</code>")
        return
    await admin_run(message, adm_pm, {"target": parts[0], "text": parts[1]},
                    lambda d: "✉️ Отправлено" if d["status"] == "ok" else "⚠️ Не доставлено (игрок не из Telegram или заблокировал бота)")


@router.message(Command("giveall"))
async def cmd_giveall(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if len(a) != 2 or a[1].lower() not in ("да", "yes"):
        await message.answer("Это выдаст кроны ВСЕМ игрокам. Подтверди: <code>/giveall сумма да</code>")
        return
    await admin_run(message, adm_giveall, {"amount": a[0]}, lambda d: f"🎁 Выдано всем. Игроков: <b>{d['players']}</b>")


@router.message(Command("stats"))
async def cmd_stats(message: types.Message):
    if not await only_admin(message):
        return
    await admin_run(message, adm_stats, {},
                    lambda d: (f"📊 <b>Статистика</b>\n\n👥 Всего: <b>{d['total']}</b>\n✈️ Telegram: <b>{d['tg']}</b>\n"
                               f"🌐 Сайт: <b>{d['web']}</b>\n🟢 Онлайн: <b>{d['online']}</b>\n"
                               f"🚫 Баны: <b>{d['banned']}</b>\n🪙 В обороте: <b>{kr(d['money'])}</b>"))


@router.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    if not command.args:
        await message.answer("Напиши: <code>/broadcast текст</code>")
        return
    await admin_run(message, adm_broadcast, {"text": command.args}, lambda d: f"🚀 Рассылка запущена на <b>{d['count']}</b> игроков")


@router.message(Command("promos"))
async def cmd_promos(message: types.Message):
    if not await only_admin(message):
        return
    await admin_run(message, adm_promo_list, {},
                    lambda d: "🎟 <b>Промокоды</b>\n\n" + ("\n".join(
                        f"<code>{esc(p['code'])}</code> — +{kr(p['reward'])} · {p['used']}/{p['limit']}"
                        for p in d["promos"]) or "Пока нет"))


@router.message(Command("newpromo"))
async def cmd_newpromo(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if len(a) != 3:
        await message.answer("Напиши: <code>/newpromo КОД награда лимит</code>")
        return
    await admin_run(message, adm_promo_create, {"name": a[0], "reward": a[1], "limit": a[2]},
                    lambda d: f"✅ Промокод <code>{esc(a[0].upper())}</code> создан")


@router.message(Command("delpromo"))
async def cmd_delpromo(message: types.Message, command: CommandObject):
    if not await only_admin(message):
        return
    a = (command.args or "").split()
    if not a:
        await message.answer("Напиши: <code>/delpromo КОД</code>")
        return
    await admin_run(message, adm_promo_delete, {"code": a[0]}, lambda d: "🗑 Промокод удалён")


@router.callback_query()
async def stale_callback(cb: types.CallbackQuery):
    await cb.answer("Эта кнопка больше недоступна. Нажми /start", show_alert=True)


@router.message(F.chat.type == "private")
async def any_message(message: types.Message):
    await message.answer("Не понял 🤔 Открой меню: /start или посмотри команды: /help")


dp.include_router(router)


# ======================= WEB API =======================
class ApiError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_init_data(init_data: str) -> Optional[dict]:
    if not init_data:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        return None
    try:
        if time.time() - int(pairs.get("auth_date", "0")) > INITDATA_MAX_AGE:
            return None
        user = json.loads(pairs.get("user", ""))
        int(user["id"])
    except (ValueError, KeyError, TypeError):
        return None
    return user


async def authenticate(request: web.Request):
    """(id, username). Личность = ТОЛЬКО подписанные данные Telegram. Никаких токенов, паролей и сессий."""
    u = validate_init_data(request.headers.get("X-Init-Data", ""))
    if not u:
        uid = await session_user(request.headers.get("X-Session", ""))
        if uid is None:
            return None
        request["sess"] = True
        return uid, None
    raw, name = int(u["id"]), u.get("username")
    if raw <= 0:
        return None
    real = verify_link(request.headers.get("X-Link", ""))
    # Привязка ID мини-аппа к ID, который видит бот. Только если Telegram-username из подписанных данных
    # совпадает с username, под которым этого человека знает бот (ссылку нельзя «одолжить» другому человеку).
    if (real and real > 0 and real != raw and raw not in alias_cache
            and request.headers.get("X-Link-Tg", "") == str(raw)
            and real not in alias_cache.values() and real not in ADMIN_IDS
            and await username_matches(real, name)):
        await set_alias(raw, real)
    request["raw_id"] = raw
    return alias_cache.get(raw, raw), name


async def username_matches(real: int, name: Optional[str]) -> bool:
    if not name:
        return False
    async with db_pool.acquire() as c:
        u = await c.fetchval("SELECT username FROM bot_seen WHERE user_id=$1", real)
    return bool(u) and u.lower() == name.lower()


async def read_json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def api_route(fn, admin: bool = False):
    async def wrapper(request: web.Request):
        try:
            if admin:
                akey = request.headers.get("X-Admin-Key", "")
                if akey:
                    if hmac.compare_digest(akey.encode(), ADMIN_KEY.encode()):
                        return web.json_response(await fn(0, await read_json(request)))
                    if not rate_ok(request, 10, 300):
                        return web.json_response({"error": "rate"}, status=429)
                    return web.json_response({"error": "forbidden"}, status=403)
            t_start = time.time()
            auth = await authenticate(request)
            if not auth:
                log.warning("API %s: нет авторизации (initData: %s, сессия: %s)", request.path,
                            "есть" if request.headers.get("X-Init-Data") else "нет",
                            "есть" if request.headers.get("X-Session") else "нет")
                return web.json_response({"error": "auth"}, status=401)
            uid, uname = auth
            if admin and (request.get("sess") or not is_admin(uid)):
                return web.json_response({"error": "forbidden"}, status=403)
            if not await account_gate(uid, request):
                return web.json_response({"error": "limit"}, status=403)
            mark_online(uid)
            body = await read_json(request)
            body["_raw"] = request.get("raw_id")
            body["_sess"] = bool(request.get("sess"))
            body["_name"] = uname
            banned, _ = await user_status(uid, uname)
            if banned and not is_admin(uid):
                return web.json_response({"error": "banned"}, status=403)
            data = await asyncio.wait_for(fn(uid, body), 25)
            if time.time() - t_start > 2:
                log.warning("API %s uid=%s: медленно, %.1f с", request.path, uid, time.time() - t_start)
        except ApiError as e:
            return web.json_response({"error": e.code}, status=400)
        except asyncio.TimeoutError:
            log.error("API timeout %s", request.path)
            return web.json_response({"error": "server"}, status=504)
        except Exception:
            log.exception("API error")
            return web.json_response({"error": "server"}, status=500)
        return web.json_response(data)
    return wrapper


auth_hits: dict = {}


def rate_ok(request: web.Request, limit: int = 10, window: int = 300) -> bool:
    ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote or "?")
    now = time.time()
    hits = [t for t in auth_hits.get(ip, []) if now - t < window]
    if len(hits) >= limit:
        auth_hits[ip] = hits
        return False
    hits.append(now)
    auth_hits[ip] = hits
    if len(auth_hits) > 5000:
        for k in [k for k, v in auth_hits.items() if not v or now - v[-1] > window]:
            auth_hits.pop(k, None)
    return True


def public_config() -> dict:
    return {
        "min_bet": MIN_BET,
        "rocket": {"rate": ROCKET_RATE, "max": ROCKET_MAX / 100},
        "max_amount": MAX_AMOUNT,
        "links": {"chat": CHAT_URL, "channel": CHANNEL_URL, "support": f"https://t.me/{ADMIN_USERNAME}"},
        "transfer": {"fee": TRANSFER_FEE_PCT, "min_spent": TRANSFER_MIN_SPENT},
        "presets": list(BET_PRESETS),
        "mines_levels": list(MINES_LEVELS),
        "mines_buff": MINES_BUFF,
        "upgrader": {"min_bp": UP_MIN_BP, "max_bp": UP_MAX_BP, "rtp": UP_RTP},
        "wheel": {"sectors": WHEEL_SECTORS},
        "fish": [m / 1000 for m, _ in FISH],
        "daily": {"base": DAILY_BASE, "step": DAILY_STEP},
        "games": {k: {"title": g["title"], "chance": g["chance"], "mult": g["mult_pm"] / 1000}
                  for k, g in INSTANT.items()},
    }


def mines_view(g: dict) -> dict:
    n = len(g["opened"])
    return {"bet": g["bet"], "diff": g["diff"], "opened": g["opened"],
            "mult": round(mines_multiplier(n, g["diff"]), 4),
            "payout": mines_payout(g["bet"], n, g["diff"]) if n else 0}


def read_bet(body: dict) -> int:
    bet = parse_amount(str(body.get("bet", "")), MIN_BET)
    if bet is None:
        raise ApiError("bad_bet")
    return bet


async def api_me(uid: int, body: dict):
    info, g, total, refs = await asyncio.gather(get_user_info(uid), fetch_mines(uid), get_total_users_count(),
                                                ref_count(uid))
    raw = body.get("_raw")
    pair = None
    if raw and bot_username and raw not in alias_cache:
        pair = f"https://t.me/{bot_username}?start=p{make_pair(raw)}"
    return {
        "pair": pair,
        "raw_id": raw,
        "ref": {"link": ref_link(uid), "count": refs, "bonus": REF_BONUS} if ref_link(uid) else None,
        "user": {"id": uid, "display_id": display_id(uid),                  "username": info["username"],
                 "balance": info["balance"], "spent": info["spent"],
                 "registered": info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else None},
        "config": public_config(),
        "mines": mines_view(g) if g else None,
        "daily": daily_view(info),
        "is_admin": is_admin(uid) and not body.get("_sess"),
        "guest": uid < 0,
        "feed": feed_list(),
        "online": online_count(),
        "total": total,
        "games": games_online(),
    }


WIN_FEED: collections.deque = collections.deque(maxlen=30)


def feed_add(uid: int, body: dict, game: str, bet: int, payout: int):
    """Лента крупных выигрышей: ник скрыт (две первые буквы), в памяти, без записи в БД."""
    if bet <= 0 or payout < bet * 3 or payout - bet < 500:
        return
    nm = body.get("_name") or f"ID{display_id(uid)}"
    WIN_FEED.appendleft({"n": nm[:2] + "***", "g": game, "m": round(payout / bet, 2), "p": payout, "t": int(time.time())})


def feed_list() -> list:
    return list(WIN_FEED)[:12]


async def api_ping(uid: int, body: dict):
    bal, total = await asyncio.gather(get_balance(uid), get_total_users_count())
    mark_game(uid, body.get("g"))
    return {"online": online_count(), "total": total, "balance": bal, "feed": feed_list(), "games": games_online()}


async def api_daily(uid: int, body: dict):
    status, a, bal, streak = await claim_daily(uid)
    if status == "wait":
        return {"status": "wait", "left": a}
    if status != "ok":
        raise ApiError("bad_request")
    return {"status": "ok", "reward": a, "balance": bal, "streak": streak,
            "left": DAILY_COOLDOWN, "next": daily_reward(streak + 1)}


async def api_instant(uid: int, body: dict):
    key = body.get("key")
    if key not in INSTANT:
        raise ApiError("bad_request")
    bet = read_bet(body)
    roll = await roll_instant(uid, key, bet)
    if roll is None:
        raise ApiError("funds")
    win, payout, bal = roll
    feed_add(uid, body, key, bet, payout)
    return {"win": win, "bet": bet, "payout": payout, "balance": bal}


async def api_wheel(uid: int, body: dict):
    bet = read_bet(body)
    res = await roll_wheel(uid, bet)
    if res is None:
        raise ApiError("funds")
    mult, payout, bal = res
    feed_add(uid, body, "wheel", bet, payout)
    return {"mult": mult, "bet": bet, "payout": payout, "balance": bal}


async def api_fish(uid: int, body: dict):
    bet = read_bet(body)
    res = await roll_fish(uid, bet)
    if res is None:
        raise ApiError("funds")
    idx, mult, payout, bal = res
    feed_add(uid, body, "fish", bet, payout)
    return {"fish": idx, "mult": mult, "bet": bet, "payout": payout, "balance": bal}


async def api_upgrade(uid: int, body: dict):
    try:
        bp = int(body.get("chance_bp"))
    except (TypeError, ValueError):
        raise ApiError("bad_request")
    if not UP_MIN_BP <= bp <= UP_MAX_BP:
        raise ApiError("bad_request")
    bet = read_bet(body)
    res = await roll_upgrade(uid, bp, bet)
    if res is None:
        raise ApiError("funds")
    win, payout, bal, roll = res
    feed_add(uid, body, "upgrader", bet, payout)
    return {"win": win, "bet": bet, "payout": payout, "balance": bal, "roll": roll, "bp": bp}


async def api_mines_state(uid: int, body: dict):
    g = await fetch_mines(uid)
    return {"game": mines_view(g) if g else None}


async def api_mines_start(uid: int, body: dict):
    try:
        diff = int(body.get("diff"))
    except (TypeError, ValueError):
        raise ApiError("bad_request")
    if diff not in MINES_LEVELS:
        raise ApiError("bad_request")
    bet = read_bet(body)
    res, bal = await start_mines(uid, diff, bet)
    if res == "funds":
        raise ApiError("funds")
    if res == "active":
        raise ApiError("active")
    return {"game": mines_view(res), "balance": bal}


async def api_mines_open(uid: int, body: dict):
    try:
        idx = int(body.get("idx"))
    except (TypeError, ValueError):
        raise ApiError("bad_request")
    if not 0 <= idx < 25:
        raise ApiError("bad_request")
    status, g, extra = await mines_open(uid, idx)
    if status == "none":
        raise ApiError("no_game")
    if status == "dup":
        return {"status": "dup", "game": mines_view(g)}
    if status == "boom":
        return {"status": "boom", "hit": idx, "mines": g["mines"], "opened": g["opened"],
                "bet": g["bet"], "balance": extra}
    if status == "win":
        payout, bal = extra
        feed_add(uid, body, "mines", g["bet"], payout)
        return {"status": "win", "payout": payout, "balance": bal, "mines": g["mines"],
                "opened": g["opened"], "bet": g["bet"]}
    return {"status": "safe", "game": mines_view(g)}


async def api_mines_cashout(uid: int, body: dict):
    status, g, extra = await mines_cashout(uid)
    if status == "none":
        raise ApiError("no_game")
    if status == "empty":
        raise ApiError("empty")
    payout, bal = extra
    feed_add(uid, body, "mines", g["bet"], payout)
    return {"status": "cashout", "payout": payout, "balance": bal, "bet": g["bet"],
            "mult": round(mines_multiplier(len(g["opened"]), g["diff"]), 4),
            "mines": g["mines"], "opened": g["opened"]}


async def api_top(uid: int, body: dict):
    rows = await get_top(20)
    top = [{"rank": i + 1,
            "name": f"@{r['username']}" if r["username"] else f"ID {display_id(r['user_id'])}",
            "balance": r["balance"], "me": r["user_id"] == uid} for i, r in enumerate(rows)]
    me = next((t for t in top if t["me"]), None)
    total = 0
    if me is None:
        # игрока нет в первой двадцатке: считаем его настоящее место
        async with db_pool.acquire() as c:
            row = await c.fetchrow("SELECT username, balance, spent FROM users WHERE user_id=$1", uid)
            if row and row["balance"] > 0 and row["spent"] > 0 and not (TOP_HIDE_ADMIN and is_owner(uid)):
                ahead = await c.fetchval(
                    "SELECT COUNT(*) FROM users WHERE balance>0 AND spent>0 AND NOT (user_id = ANY($3::bigint[])) "
                    "AND (balance>$1 OR (balance=$1 AND user_id<$2))", row["balance"], uid,
                    list(ADMIN_IDS) if TOP_HIDE_ADMIN else [])
                me = {"rank": int(ahead) + 1,
                      "name": f"@{row['username']}" if row["username"] else f"ID {display_id(uid)}",
                      "balance": row["balance"], "me": True}
    async with db_pool.acquire() as c:
        total = int(await c.fetchval("SELECT COUNT(*) FROM users WHERE balance>0 AND spent>0 "
                                     "AND NOT (user_id = ANY($1::bigint[]))", list(ADMIN_IDS) if TOP_HIDE_ADMIN else []) or 0)
    return {"top": top, "me": me, "total": total}


async def user_label(uid: int) -> str:
    async with db_pool.acquire() as c:
        u = await c.fetchval("SELECT username FROM users WHERE user_id=$1", uid)
    return f"@{u}" if u else f"ID {display_id(uid)}"


async def api_transfer(uid: int, body: dict):
    amount = await parse_money(uid, str(body.get("amount", "")), 1)
    if amount is None:
        raise ApiError("bad_amount")
    dst = await find_user_id(str(body.get("to", "")))
    if dst is None:
        raise ApiError("not_found")
    res = await do_transfer(uid, dst, amount)
    spawn(transfer_notify(uid, dst, await user_label(uid), res))
    return {**res, "to": await user_label(dst)}


async def api_promo(uid: int, body: dict):
    code = str(body.get("code", "")).strip().upper()
    if not code or len(code) > 64:
        raise ApiError("bad_request")
    status, reward, bal = await redeem_promo_safe(uid, code)
    return {"status": status, "reward": reward, "balance": bal}


# ======================= АДМИН API =======================
async def need_target(body: dict) -> int:
    t = await find_user_id(str(body.get("target", "")))
    if t is None:
        raise ApiError("not_found")
    return t


def profile_dict(t: int, info) -> dict:
    return {"id": t, "display_id": display_id(t), "username": info["username"], "balance": info["balance"],
            "spent": info["spent"],
            "registered": info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else None,
            "banned": bool(info["is_banned"]),
            "until": info["ban_until"].strftime("%d.%m %H:%M") if info["ban_until"] else None,
            "admin": is_admin(t)}


async def adm_stats(uid: int, body: dict):
    async with db_pool.acquire() as c:
        r = await c.fetchrow(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE user_id>0) AS tg, "
            "COUNT(*) FILTER (WHERE user_id<0) AS web, COUNT(*) FILTER (WHERE is_banned) AS banned, "
            "COALESCE(SUM(balance),0)::bigint AS money FROM users")
    return {**dict(r), "online": online_count(), "me": display_id(uid) if uid else None}


async def adm_find(uid: int, body: dict):
    t = await need_target(body)
    return profile_dict(t, await get_user_info(t))


async def adm_adjust(uid: int, body: dict):
    t = await need_target(body)
    a = parse_amount(str(body.get("amount", "")))
    act = body.get("action")
    if a is None:
        raise ApiError("bad_amount")
    if act not in ("give", "take"):
        raise ApiError("bad_request")
    res = await admin_adjust(t, a if act == "give" else -a)
    if res is None:
        raise ApiError("not_found")
    new, actual = res
    if actual > 0:
        spawn(send_safe(t, f"💸 Администрация CRON начислила тебе <b>{kr(actual)}</b>. Баланс: <b>{kr(new)}</b>"))
    elif actual < 0:
        spawn(send_safe(t, f"⚖️ Администрация CRON списала с твоего баланса <b>{kr(-actual)}</b>. Баланс: <b>{kr(new)}</b>"))
    await log_admin(uid, act, t, f"{actual:+d} -> {new}")
    return {"balance": new, "delta": actual}


async def adm_giveall(uid: int, body: dict):
    a = parse_amount(str(body.get("amount", "")))
    if a is None:
        raise ApiError("bad_amount")
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=balance+$1", a)
    spawn(mass_send(await get_all_users(), f"🎁 <b>Бонус для всех!</b>\nАдминистрация CRON начислила тебе <b>+{kr(a)}</b>. Приятной игры! ⚡"))
    await log_admin(uid, "giveall", None, f"+{a}")
    return {"players": await get_total_users_count()}


async def adm_takeall(uid: int, body: dict):
    a = parse_amount(str(body.get("amount", "")))
    if a is None:
        raise ApiError("bad_amount")
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=GREATEST(0, balance-$1)", a)
    spawn(mass_send(await get_all_users(), f"⚖️ Администрация CRON скорректировала баланс: <b>−{kr(a)}</b> (не больше, чем было на счёте)."))
    await log_admin(uid, "takeall", None, f"-{a}")
    return {"players": await get_total_users_count()}


async def adm_ban(uid: int, body: dict):
    t = await need_target(body)
    if is_admin(t):
        raise ApiError("is_admin")
    raw = str(body.get("minutes", "0")).strip() or "0"
    if not (raw.isascii() and raw.isdigit()) or int(raw) > 10 ** 7:
        raise ApiError("bad_request")
    mins = int(raw)
    await set_ban_status(t, True, mins)
    ts = "навсегда" if mins == 0 else f"на {mins} мин."
    spawn(send_safe(t, f"🚫 Доступ в CRON ограничен {ts}. Для разбана напиши @{ADMIN_USERNAME}"))
    await log_admin(uid, "ban", t, ts)
    return {"ok": True}


async def adm_unban(uid: int, body: dict):
    t = await need_target(body)
    await set_ban_status(t, False)
    spawn(send_safe(t, "🕊️ Доступ в CRON восстановлен — добро пожаловать обратно! ⚡"))
    await log_admin(uid, "unban", t)
    return {"ok": True}


async def adm_broadcast(uid: int, body: dict):
    text = str(body.get("text", "")).strip()
    if not text or len(text) > 4000:
        raise ApiError("bad_request")
    users = await get_all_users()
    spawn(run_broadcast(uid, text, users))
    await log_admin(uid, "broadcast", None, text[:80])
    return {"count": len(users)}


async def adm_promo_create(uid: int, body: dict):
    name = str(body.get("name", "")).strip().upper()
    if not name or len(name) > 32 or any(ch.isspace() for ch in name):
        raise ApiError("bad_name")
    reward = parse_amount(str(body.get("reward", "")))
    limit = parse_amount(str(body.get("limit", "")))
    if reward is None or limit is None or limit > 10 ** 9:
        raise ApiError("bad_amount")
    async with db_pool.acquire() as c:
        res = await c.execute(
            "INSERT INTO promocodes (code, reward, limit_uses) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
            name, reward, limit)
    if res.endswith(" 0"):
        raise ApiError("exists")
    await log_admin(uid, "promo+", None, f"{name} +{reward} x{limit}")
    return {"ok": True}


async def adm_promo_list(uid: int, body: dict):
    async with db_pool.acquire() as c:
        rows = await c.fetch("SELECT code, reward, limit_uses, current_uses FROM promocodes ORDER BY code LIMIT 50")
    return {"promos": [{"code": r["code"], "reward": r["reward"], "limit": r["limit_uses"],
                        "used": r["current_uses"]} for r in rows]}


async def adm_promo_delete(uid: int, body: dict):
    code = str(body.get("code", "")).strip().upper()
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.execute("DELETE FROM promocodes WHERE code=$1", code)
            await c.execute("DELETE FROM user_promo_uses WHERE code=$1", code)
    await log_admin(uid, "promo-", None, code)
    return {"ok": True}


async def adm_wipe(uid: int, body: dict):
    if body.get("confirm") != "WIPE":
        raise ApiError("bad_request")
    await wipe_all()
    await log_admin(uid, "WIPE")
    return {"ok": True}


async def adm_setbal(uid: int, body: dict):
    t = await need_target(body)
    v = parse_amount(str(body.get("amount", "")), 0)
    if v is None:
        raise ApiError("bad_amount")
    res = await set_balance(t, v)
    if res is None:
        raise ApiError("not_found")
    old, new = res
    await log_admin(uid, "setbal", t, f"{old} -> {new}")
    spawn(send_safe(t, f"🎯 Администрация CRON установила твой баланс: <b>{kr(new)}</b>"))
    return {"balance": new, "old": old}


async def adm_reset(uid: int, body: dict):
    t = await need_target(body)
    bal = await reset_user(t)
    if bal is None:
        raise ApiError("not_found")
    status_cache.pop(t, None)
    await log_admin(uid, "reset", t, f"balance {bal}")
    return {"balance": bal}


async def adm_pm(uid: int, body: dict):
    t = await need_target(body)
    text = str(body.get("text", "")).strip()
    if not text or len(text) > 3500:
        raise ApiError("bad_request")
    r = await send_safe(t, "✉️ Сообщение от администрации CRON:\n\n" + text, plain=True)
    await log_admin(uid, "pm", t, text[:80])
    return {"status": r}


async def adm_users(uid: int, body: dict):
    q = {"top": "SELECT user_id, username, balance FROM users ORDER BY balance DESC, user_id LIMIT 15",
         "new": "SELECT user_id, username, balance FROM users ORDER BY registered_at DESC NULLS LAST LIMIT 15"
         }.get(body.get("kind"))
    if not q:
        raise ApiError("bad_request")
    async with db_pool.acquire() as c:
        rows = await c.fetch(q)
    return {"users": [{"id": r["user_id"], "display_id": display_id(r["user_id"]), "username": r["username"],
                       "balance": r["balance"]} for r in rows]}


def need_owner(uid: int):
    if not (uid == 0 or is_owner(uid)):
        raise ApiError("owner_only")


async def adm_admins(uid: int, body: dict):
    async with db_pool.acquire() as c:
        extra = await c.fetch("SELECT e.user_id, e.added_by, u.username FROM extra_admins e "
                              "LEFT JOIN users u ON u.user_id=e.user_id ORDER BY e.created_at")
        owners = await c.fetch("SELECT user_id, username FROM users WHERE user_id = ANY($1::bigint[])", list(ADMIN_IDS))
    names = {r["user_id"]: r["username"] for r in owners}
    out = [{"id": display_id(i), "username": names.get(i), "owner": True} for i in sorted(ADMIN_IDS)]
    out += [{"id": display_id(r["user_id"]), "username": r["username"], "owner": False} for r in extra]
    return {"admins": out, "can_edit": uid == 0 or is_owner(uid)}


async def adm_addadmin(uid: int, body: dict):
    need_owner(uid)
    t = await need_target(body)
    if t in admin_cache:
        raise ApiError("already_admin")
    async with db_pool.acquire() as c:
        await c.execute("INSERT INTO extra_admins (user_id, added_by) VALUES ($1,$2) ON CONFLICT DO NOTHING", t, uid)
    admin_cache.add(t)
    spawn(send_safe(t, "👑 <b>Тебе выдали права админа!</b>\nКоманды: /admin, /help. Используй их ответственно."))
    await log_admin(uid, "addadmin", t, "")
    return {"ok": True, "label": await user_label(t)}


async def adm_deladmin(uid: int, body: dict):
    need_owner(uid)
    t = await need_target(body)
    if t in ADMIN_IDS:
        raise ApiError("is_owner")
    if t not in admin_cache:
        raise ApiError("not_admin")
    async with db_pool.acquire() as c:
        await c.execute("DELETE FROM extra_admins WHERE user_id=$1", t)
    admin_cache.discard(t)
    spawn(send_safe(t, "ℹ️ Права админа сняты."))
    await log_admin(uid, "deladmin", t, "")
    return {"ok": True, "label": await user_label(t)}


async def adm_logs(uid: int, body: dict):
    async with db_pool.acquire() as c:
        rows = await c.fetch("SELECT ts, admin_id, action, target, detail FROM admin_log ORDER BY id DESC LIMIT 25")
    return {"logs": [{"ts": r["ts"].strftime("%d.%m %H:%M"), "admin": display_id(r["admin_id"]) if r["admin_id"] else "ключ",
                      "action": r["action"], "target": display_id(r["target"]) if r["target"] else None,
                      "detail": r["detail"] or ""} for r in rows]}


# ======================= СТРАНИЦЫ / СЕРВЕР =======================
async def healthcheck(request):
    return web.Response(text="OK")


# Скрипт, который страница получает от сервера: запоминает подписанную ссылку из чата с ботом
# и добавляет её ко всем запросам. Благодаря этому правки в index.html и admin.html для ссылки не нужны.
LINK_JS = r"""<script>(function(){
var L=null,T='',cur='';
function tgid(){try{var w=window.Telegram&&Telegram.WebApp;if(w&&w.initDataUnsafe&&w.initDataUnsafe.user)return String(w.initDataUnsafe.user.id);}catch(e){}
try{var d=new URLSearchParams(location.hash.slice(1)).get('tgWebAppData');if(d){var u=new URLSearchParams(d).get('user');if(u)return String(JSON.parse(u).id);}}catch(e){}
try{var s=sessionStorage.getItem('tginit');if(s){var u2=new URLSearchParams(s).get('user');if(u2)return String(JSON.parse(u2).id);}}catch(e){}
return '';}
try{cur=tgid();var q=new URLSearchParams(location.search).get('v');
if(q){L=q;T=cur;localStorage.setItem('link',q);localStorage.setItem('link_tg',cur);}
else{L=localStorage.getItem('link');T=localStorage.getItem('link_tg')||'';
if(L&&cur&&T!==cur){L=null;localStorage.removeItem('link');localStorage.removeItem('link_tg');}}}catch(e){}
if(!L)return;var f=window.fetch;window.fetch=function(u,o){o=o||{};var h=Object.assign({},o.headers||{});h['X-Link']=L;h['X-Link-Tg']=T;o.headers=h;return f.call(this,u,o)}})();</script>"""


INCLUDE_RE = re.compile(r"<!--#include ([\w.-]+)-->")
PART_END_RE = re.compile(r"\n?[^\n]*КОНЕЦ ЧАСТИ (\d+) из (\d+)[^\n]*\n?\s*$")


def assemble_page(path: Path) -> str:
    """Страница может состоять из частей: в index.html стоят строки <!--#include файл-->, сервер подставляет файлы рядом.
    Каждая часть заканчивается строкой «КОНЕЦ ЧАСТИ n из N». Если часть обрезана при копировании, будет понятная ошибка."""
    def part(m):
        f = path.parent / m.group(1)
        if not f.exists():
            raise FileNotFoundError(f"нет файла {m.group(1)}")
        t = f.read_text("utf-8")
        e = PART_END_RE.search(t)
        if not e:
            raise ValueError(f"файл {m.group(1)} обрезан при копировании (нет строки «КОНЕЦ ЧАСТИ»). Загрузи его заново целиком")
        return t[:e.start()] + "\n"
    base = path.read_text("utf-8")
    multi = bool(INCLUDE_RE.search(base)) or path.name == "index.html"    # index.html всегда состоит из частей
    if not multi:
        return base
    e = PART_END_RE.search(base)
    if not e:
        raise ValueError(f"файл {path.name} обрезан при копировании (нет строки «КОНЕЦ ЧАСТИ»). Загрузи его заново целиком")
    return INCLUDE_RE.sub(part, base[:e.start()] + "\n")


def _page(path: Path):
    async def handler(request: web.Request):
        if not path.exists():
            return web.Response(text="OK")
        try:
            text = assemble_page(path).replace("</head>", LINK_JS + "</head>", 1)
        except Exception as e:
            log.error("страница %s: %s", path.name, e)
            return web.Response(text=f"Ошибка сборки страницы: {e}", status=500)
        resp = web.Response(text=text, content_type="text/html", charset="utf-8",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        resp.enable_compression()          # страница в 3-4 раза меньше: быстрее открывается на мобильном
        return resp
    return handler


ROCKET_RATE = .00023  # экспоненциальный рост за миллисекунду
ROCKET_MAX = 2000    # x20.00


def rocket_crash_point():
    return min(ROCKET_MAX, int(97 / max(rng.random(), 1e-12)))


def rocket_deadline_ms(crash: int) -> float:
    return math.log(max(100, crash) / 100) / ROCKET_RATE


async def rocket_round(uid: int, body: dict, op: str) -> dict:
    async with db_pool.acquire() as c, c.transaction():
        user = await c.fetchrow("SELECT balance, spent FROM users WHERE user_id=$1 FOR UPDATE", uid)
        if not user:
            raise ApiError("not_found")
        balance, spent = user["balance"], user["spent"]
        g = await c.fetchrow("SELECT * FROM rocket_games WHERE user_id=$1", uid)
        # Время берём после получения блокировки, а не до очереди или с устройства игрока.
        now_ms = await c.fetchval("SELECT EXTRACT(EPOCH FROM clock_timestamp())::double precision * 1000")
        feed_game = None
        if g:
            g = dict(g)
            elapsed = max(0, now_ms - g["start_ms"])
            if g["status"] == "flying":
                if elapsed >= rocket_deadline_ms(g["crash"]):
                    g.update(status="crash", settled=max(100, g["crash"]))
                elif op == "cashout" and body.get("round") == g["round_id"]:
                    mult = max(100, min(g["crash"] - 1, int(100 * math.exp(ROCKET_RATE * elapsed))))
                    payout = g["bet"] * mult // 100
                    g.update(status="cashout", settled=mult, payout=payout)
                    balance = await c.fetchval("UPDATE users SET balance=balance+$1 WHERE user_id=$2 RETURNING balance", payout, uid)
                    feed_game = g
                if g["status"] != "flying":
                    await c.execute("UPDATE rocket_games SET status=$2, settled=$3, payout=$4 WHERE user_id=$1",
                                    uid, g["status"], g["settled"], g["payout"])
        if op == "start":
            rid = body.get("round")
            if not isinstance(rid, str) or not re.fullmatch(r"[a-f0-9]{32}", rid):
                raise ApiError("bad_request")
            if not g or (g["round_id"] != rid and g["status"] != "flying"):
                bet = read_bet(body)
                if balance < bet:
                    # Не откатываем фиксацию краша предыдущего раунда из-за недостатка средств на следующий.
                    return {"error": "funds", "balance": balance, "spent": spent}
                crash = rocket_crash_point()
                g = dict(round_id=rid, start_ms=now_ms, bet=bet, crash=crash, status="flying" if crash > 100 else "crash",
                         settled=0 if crash > 100 else 100, payout=0)
                row = await c.fetchrow("UPDATE users SET balance=balance-$1, spent=spent+$1 WHERE user_id=$2 RETURNING balance, spent", bet, uid)
                balance, spent = row["balance"], row["spent"]
                await c.execute("INSERT INTO rocket_games (user_id,round_id,start_ms,bet,crash,status,settled,payout) VALUES ($1,$2,$3,$4,$5,$6,$7,0) "
                                "ON CONFLICT (user_id) DO UPDATE SET round_id=EXCLUDED.round_id, start_ms=EXCLUDED.start_ms, bet=EXCLUDED.bet, "
                                "crash=EXCLUDED.crash, status=EXCLUDED.status, settled=EXCLUDED.settled, payout=0",
                                uid, rid, now_ms, bet, crash, g["status"], g["settled"])
        if not g:
            data = None
        else:
            data = {"round": g["round_id"], "status": g["status"], "bet": g["bet"]}
            if g["status"] == "flying":
                data["elapsed"] = max(0, now_ms - g["start_ms"])
            else:
                data.update(mult=g["settled"] / 100, payout=g["payout"])
    if feed_game:
        feed_add(uid, body, "rocket", feed_game["bet"], feed_game["payout"])
    return {"game": data, "balance": balance, "spent": spent}


async def api_rocket_start(uid: int, body: dict):
    data = await rocket_round(uid, body, "start")
    if data.get("error"):
        raise ApiError(data["error"])
    return data


async def api_rocket_state(uid: int, body: dict):
    return await rocket_round(uid, body, "state")


async def api_rocket_cashout(uid: int, body: dict):
    return await rocket_round(uid, body, "cashout")


def build_web_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", _page(INDEX_FILE))
    app.router.add_get("/admin", _page(ADMIN_FILE))
    app.router.add_get("/healthcheck", healthcheck)
    app.router.add_post("/api/session/claim", api_claim)
    app.router.add_post("/api/session/new", api_new_device)
    for name, fn in (("me", api_me), ("ping", api_ping), ("daily", api_daily), ("instant", api_instant),
                     ("upgrade", api_upgrade), ("wheel", api_wheel), ("fish", api_fish), ("mines/state", api_mines_state),
                     ("mines/start", api_mines_start), ("mines/open", api_mines_open),
                     ("mines/cashout", api_mines_cashout), ("rocket/start", api_rocket_start),
                     ("rocket/state", api_rocket_state), ("rocket/cashout", api_rocket_cashout), ("top", api_top), ("promo", api_promo),
                     ("transfer", api_transfer)):
        app.router.add_post(f"/api/{name}", api_route(fn))
    for name, fn in (("stats", adm_stats), ("find", adm_find), ("adjust", adm_adjust),
                     ("giveall", adm_giveall), ("takeall", adm_takeall), ("ban", adm_ban),
                     ("unban", adm_unban), ("broadcast", adm_broadcast),
                     ("promo_create", adm_promo_create), ("promo_list", adm_promo_list),
                     ("promo_delete", adm_promo_delete), ("wipe", adm_wipe), ("setbal", adm_setbal),
                     ("reset", adm_reset), ("pm", adm_pm), ("users", adm_users), ("logs", adm_logs),
                     ("admins", adm_admins), ("addadmin", adm_addadmin), ("deladmin", adm_deladmin)):
        app.router.add_post(f"/api/admin/{name}", api_route(fn, admin=True))
    return app


async def start_web_server():
    runner = web.AppRunner(build_web_app())
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info(f"Web server started on port {port}")


async def keepalive():
    """Не даём бесплатному хостингу усыпить сервис — главная причина «лагов» после простоя."""
    if not WEBAPP_URL:
        return
    while True:
        await asyncio.sleep(240)
        try:
            async with aiohttp.ClientSession() as s:
                await s.get(WEBAPP_URL + "/healthcheck", timeout=aiohttp.ClientTimeout(total=10))
        except Exception:
            pass


async def main():
    global bot_username
    await start_web_server()
    log.info("Подключение к БД...")
    await init_db()
    log.info("Бот запущен!")
    if not os.environ.get("ADMIN_KEY"):
        log.info("ADMIN_KEY не задан: задай постоянный ключ на Render для входа в админку из браузера")
    spawn(keepalive())
    spawn(setup_commands())
    try:
        bot_username = (await bot.get_me()).username
    except Exception as e:
        log.warning(f"get_me: {e}")
    await resolve_allowed_chats()
    if WEBAPP_URL:
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL)))
        except Exception as e:
            log.warning(f"Не удалось поставить кнопку меню: {e}")
    else:
        log.warning("WEBAPP_URL не задан — кнопка мини-аппа в боте не показывается")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await db_pool.close()


if __name__ == "__main__":
    asyncio.run(main())
