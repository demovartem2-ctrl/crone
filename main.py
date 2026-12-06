import asyncio
import hashlib
import hmac
import html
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
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo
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
# Админом по СВОЕМУ НАСТОЯЩЕМУ Telegram-ID автоматически становится аккаунт с одним из этих username.
# Username берётся из подписанных данных Telegram, подделать его нельзя. ID запоминается в базе навсегда.
# Добавить ещё: переменная ADMIN_USERNAMES (через запятую). Выключить это правило: ADMIN_BY_USERNAME=0
ADMIN_USERNAMES = {ADMIN_USERNAME.lower()} | {
    x.lower() for x in re.findall(r"[A-Za-z0-9_]{4,32}", os.environ.get("ADMIN_USERNAMES", ""))}
ADMIN_BY_USERNAME = os.environ.get("ADMIN_BY_USERNAME", "1") != "0"
# Админы по ID: настоящий ID, который видит БОТ (у тебя это 26), веб-аккаунт 26 (в базе -26),
# плюс всё из переменной ADMIN_IDS (через запятую, можно с минусом для веб-аккаунтов)
DEFAULT_ADMINS = {1780243634, 26, -26} | {int(x) for x in re.findall(r"-?\d+", os.environ.get("ADMIN_IDS", ""))}

# Веб-аккаунты (вход по логину в браузере), которые должны работать под нужным ID.
# Переменная WEB_ALIAS на Render: логин:номер через запятую, например  sardelka:26
WEB_ALIASES = {"sardelka": -26}          # логин -> ID в базе (минус = веб-аккаунт)
WEB_ALIASES.update({m.group(1).lower(): -int(m.group(2))
                    for m in re.finditer(r"([A-Za-z0-9_]{3,20})\s*:\s*(\d{1,12})",
                                         os.environ.get("WEB_ALIAS", ""))})

# Жёсткая привязка «ID из мини-аппа -> настоящий ID». Переменная ID_ALIAS на Render: 5:26,7:31
FIXED_ALIASES = {int(a): int(b) for a, b in
                 re.findall(r"(-?\d+)\s*:\s*(-?\d+)", os.environ.get("ID_ALIAS", "5:26"))}

# Одноразовая полная очистка при запуске. Метка хранится в БД: пока она не меняется — очистка повторно не запускается.
# Хочешь снести всё ещё раз — поменяй строку и перезапусти.
WIPE_TAG = "wipe-2026-12-06"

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

# Апгрейдер: шанс в сотых долях процента (1 = 0.01%, 7500 = 75%), RTP 97%
UP_MIN_BP, UP_MAX_BP, UP_RTP = 1, 7500, 9700

MINES_LEVELS = (1, 3, 5, 10, 24)
MINES_BUFF = float(os.environ.get("MINES_BUFF", "10") or 10)   # бонус к иксам в процентах
MINES_EDGE = 0.97 * (1 + MINES_BUFF / 100)

rng = random.SystemRandom()
db_pool: asyncpg.Pool = None
bg_tasks: set = set()

ONLINE_WINDOW = 75
online_seen: dict = {}


def mark_online(uid: int):
    online_seen[uid] = time.time()


def online_count() -> int:
    cutoff = time.time() - ONLINE_WINDOW
    for k in [k for k, v in online_seen.items() if v < cutoff]:
        online_seen.pop(k, None)
    return len(online_seen)


def esc(s) -> str:
    return html.escape(str(s))


def fmt(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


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
admin_cache: set = set(DEFAULT_ADMINS)
status_cache: dict = {}      # uid -> (ts, is_banned, ban_until)
STATUS_TTL = 30
_total = [0.0, 0]


def is_admin(uid: int) -> bool:
    return uid in admin_cache


async def claim_admin_by_username(uid: int, username: Optional[str]) -> bool:
    """Telegram-аккаунт с username из ADMIN_USERNAMES получает админку по своему настоящему ID."""
    if not ADMIN_BY_USERNAME or uid <= 0 or not username or username.lower() not in ADMIN_USERNAMES:
        return False
    if uid not in admin_cache:
        try:
            async with db_pool.acquire() as c:
                await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", uid)
        except Exception:
            log.exception("claim_admin")
        admin_cache.add(uid)
        log.info("Админ по username @%s -> ID %s", username, uid)
    return True


def display_id(uid: int) -> int:
    """Настоящий ID для показа: у Telegram-игроков — их TG-ID, у веб-аккаунтов — положительный номер."""
    return abs(int(uid))


# ======================= ЕДИНЫЙ НАСТОЯЩИЙ ID (бот <-> мини-апп <-> сайт) =======================
# Бот видит человека под одним ID (у тебя 26), а мини-апп может получать из Telegram другой (у тебя 5).
# Чтобы везде был один настоящий ID, сервер помнит соответствие «ID из мини-аппа -> ID, который видит бот».
# Оно запоминается само:
#   1) личная кнопка меню / кнопки из чата с ботом открывают мини-апп с подписанной ссылкой,
#      внутри которой ID, который видит бот;
#   2) если ссылки нет, ищем в базе того, кто писал боту с таким же username (только если такой один);
#   3) веб-аккаунт привязывается к Telegram-ID командой /link логин пароль.
LINK_DAYS = 30
LINK_KEY = hashlib.sha256(b"link:" + TOKEN.encode()).digest()
alias_cache: dict = {}       # ID из мини-аппа -> настоящий ID
alias_miss: dict = {}        # uid -> время последней неудачной попытки поиска
bot_seen_ts: dict = {}       # uid -> (время, username) последней записи в bot_seen
web_links: dict = {}         # ID веб-аккаунта (с минусом) -> настоящий Telegram-ID
menu_set_ts: dict = {}       # uid -> когда последний раз ставили личную кнопку меню
link_try: dict = {}          # uid -> времена попыток /link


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


def app_url(uid: int, path: str = "") -> str:
    return f"{WEBAPP_URL}{path}?v={make_link(uid)}"


async def load_aliases():
    async with db_pool.acquire() as c:
        for r in await c.fetch("SELECT alias_id, user_id FROM id_alias"):
            alias_cache[r["alias_id"]] = r["user_id"]
    alias_cache.update(FIXED_ALIASES)


async def load_web_links():
    async with db_pool.acquire() as c:
        for r in await c.fetch("SELECT web_id, user_id FROM web_link"):
            web_links[r["web_id"]] = r["user_id"]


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


async def link_web(login: str, password: str, tg_id: int):
    """Привязка веб-аккаунта к Telegram-ID: на сайте будет показываться tg_id, баланс переносится."""
    web_id = await login_web(login, password)
    if web_id is None:
        return "wrong", 0
    async with db_pool.acquire() as c:
        async with c.transaction():
            moved = await c.fetchval("SELECT balance FROM users WHERE user_id=$1 FOR UPDATE", web_id) or 0
            await c.execute("UPDATE users SET balance=balance+$1 WHERE user_id=$2", moved, tg_id)
            await c.execute("UPDATE users SET balance=0 WHERE user_id=$1", web_id)
            await c.execute(
                "INSERT INTO web_link (web_id, user_id) VALUES ($1,$2) "
                "ON CONFLICT (web_id) DO UPDATE SET user_id=EXCLUDED.user_id", web_id, tg_id)
    web_links[web_id] = tg_id
    status_cache.pop(web_id, None)
    status_cache.pop(tg_id, None)
    return "ok", moved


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
    """Полная очистка: все игроки, промокоды, игры, сессии. Сохраняются только аккаунты админов (с нулевым балансом)."""
    keep = sorted(admin_cache)
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.execute("DELETE FROM mines_games")
            await c.execute("DELETE FROM user_promo_uses")
            await c.execute("DELETE FROM promocodes")
            await c.execute("DELETE FROM web_sessions WHERE user_id <> ALL($1::bigint[])", keep)
            await c.execute("DELETE FROM web_accounts WHERE user_id <> ALL($1::bigint[])", keep)
            await c.execute("DELETE FROM web_link WHERE web_id <> ALL($1::bigint[])", keep)
            await c.execute("DELETE FROM users WHERE user_id <> ALL($1::bigint[])", keep)
            await c.execute("UPDATE users SET balance=0, spent=0, streak=0, last_daily=NULL, "
                            "is_banned=FALSE, ban_until=NULL")
    status_cache.clear()
    online_seen.clear()
    web_links.clear()
    await load_web_links()
    _total[0] = 0.0


async def init_db():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10, ssl=ctx,
                                        statement_cache_size=0)
    async with db_pool.acquire() as c:
        if SCHEMA_FILE.exists():
            await c.execute(SCHEMA_FILE.read_text("utf-8"))
        await c.execute("CREATE TABLE IF NOT EXISTS app_meta (k TEXT PRIMARY KEY, v TEXT)")
        await c.execute("CREATE TABLE IF NOT EXISTS id_alias (alias_id BIGINT PRIMARY KEY, user_id BIGINT NOT NULL)")
        await c.execute("CREATE TABLE IF NOT EXISTS bot_seen (user_id BIGINT PRIMARY KEY, username TEXT, "
                        "seen_at TIMESTAMPTZ DEFAULT NOW())")
        await c.execute("CREATE TABLE IF NOT EXISTS web_link (web_id BIGINT PRIMARY KEY, user_id BIGINT NOT NULL)")
        for aid in DEFAULT_ADMINS:
            await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", aid)
        admin_cache.update(r["user_id"] for r in await c.fetch("SELECT user_id FROM admins"))
        done = await c.fetchval("SELECT v FROM app_meta WHERE k='wipe'")
    await load_aliases()
    await load_web_links()
    if done != WIPE_TAG:
        log.warning("Выполняю полную очистку базы (%s)", WIPE_TAG)
        await wipe_all()
        async with db_pool.acquire() as c:
            await c.execute("INSERT INTO app_meta (k, v) VALUES ('wipe', $1) "
                            "ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v", WIPE_TAG)


async def touch_user(uid: int, username: Optional[str]):
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            """INSERT INTO users (user_id, username, balance, spent) VALUES ($1,$2,$3,0)
               ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username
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
            "ELSE EXTRACT(EPOCH FROM (NOW()-last_daily))::float8 END AS ago "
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
            found = await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", n)
            if found is None and n > 0:
                # веб-аккаунты хранятся с минусом, а показываются положительным номером
                found = await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", -n)
            return found
        return await c.fetchval("SELECT user_id FROM users WHERE LOWER(username)=$1", ident.lower())


async def get_top(limit: int = 10):
    # только те, кто реально играл после обнуления
    async with db_pool.acquire() as c:
        return await c.fetch(
            "SELECT user_id, username, balance FROM users WHERE balance>0 AND spent>0 "
            "ORDER BY balance DESC, user_id LIMIT $1", limit)


# ======================= ВЕБ-АККАУНТЫ =======================
LOGIN_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")


def _hash_pw(password: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)
    return salt.hex() + ":" + h.hex()


def _check_pw(password: str, stored: str) -> bool:
    try:
        salt_hex, h_hex = stored.split(":")
        h = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2 ** 14, r=8, p=1)
        return hmac.compare_digest(h.hex(), h_hex)
    except Exception:
        return False


async def register_web(login: str, password: str):
    pw_hash = await asyncio.to_thread(_hash_pw, password)
    try:
        async with db_pool.acquire() as c:
            async with c.transaction():
                if await c.fetchval("SELECT 1 FROM users WHERE LOWER(username)=$1", login.lower()):
                    return "taken"
                uid = await c.fetchval("SELECT nextval('web_user_seq')")
                await c.execute(
                    "INSERT INTO web_accounts (user_id, login, login_lower, pw_hash) VALUES ($1,$2,$3,$4)",
                    uid, login, login.lower(), pw_hash)
                await c.execute("INSERT INTO users (user_id, username, balance, spent) VALUES ($1,$2,$3,0)",
                                uid, login, START_BALANCE)
                return uid
    except asyncpg.UniqueViolationError:
        return "taken"


async def login_web(login: str, password: str) -> Optional[int]:
    async with db_pool.acquire() as c:
        row = await c.fetchrow("SELECT user_id, pw_hash FROM web_accounts WHERE login_lower=$1", login.lower())
    if not row:
        return None
    ok = await asyncio.to_thread(_check_pw, password, row["pw_hash"])
    return row["user_id"] if ok else None


def _tok_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(uid: int) -> str:
    token = secrets.token_urlsafe(32)
    async with db_pool.acquire() as c:
        await c.execute("DELETE FROM web_sessions WHERE created_at < NOW() - make_interval(days => $1)",
                        SESSION_DAYS)
        await c.execute("INSERT INTO web_sessions (token_hash, user_id) VALUES ($1,$2)", _tok_hash(token), uid)
    return token


async def session_user(token: str):
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            "SELECT s.user_id, a.login FROM web_sessions s JOIN web_accounts a ON a.user_id=s.user_id "
            "WHERE s.token_hash=$1 AND s.created_at > NOW() - make_interval(days => $2)",
            _tok_hash(token), SESSION_DAYS)


async def drop_session(token: str):
    async with db_pool.acquire() as c:
        await c.execute("DELETE FROM web_sessions WHERE token_hash=$1", _tok_hash(token))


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
def main_menu_kb(uid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    if WEBAPP_URL:
        # в ссылке подписан настоящий ID (тот, что видит бот): так мини-апп узнаёт тебя под правильным ID
        b.button(text="🚀 Открыть мини-апп", web_app=WebAppInfo(url=app_url(uid, "/")))
        b.button(text="🌐 Открыть в браузере", url=WEBAPP_URL)
        rows += [1, 1]
        if is_admin(uid):
            b.button(text="💀 Админ-панель", web_app=WebAppInfo(url=app_url(uid, "/admin")))
            rows.append(1)
    b.button(text="🆘 Поддержка", url=f"https://t.me/{ADMIN_USERNAME}")
    rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


async def access_middleware(handler, event, data):
    user = getattr(event, "from_user", None)
    if user is None or user.is_bot:
        return await handler(event, data)
    mark_online(user.id)
    spawn(record_bot_seen(user.id, user.username))
    spawn(set_personal_menu(user.id))
    await claim_admin_by_username(user.id, user.username)
    banned, until = await user_status(user.id, user.username)
    if banned and not is_admin(user.id):
        if isinstance(event, types.CallbackQuery):
            await event.answer("🚫 Ты забанен!", show_alert=True)
        else:
            text = "🚫 <b>Ты забанен!</b>\n"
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
            f"🪙 Баланс: <b>{fmt(await get_balance(uid))}</b>\n"
            f"🟢 Онлайн: <b>{online_count()}</b>\n\n"
            f"Все игры — в мини-приложении 👇")


@router.message(Command("start", "menu"))
async def cmd_start(message: types.Message):
    uid = message.from_user.id
    await message.answer(f"👋 Привет, {esc(message.from_user.first_name)}!\n\n{await menu_text(uid)}",
                         reply_markup=main_menu_kb(uid))


@router.message(Command("id"))
async def cmd_id(message: types.Message):
    uid = message.from_user.id
    text = (f"🆔 Твой настоящий ID: <code>{uid}</code>\n"
            f"👑 Админ: <b>{'да' if is_admin(uid) else 'нет'}</b>")
    mine = sorted(a for a, r in alias_cache.items() if r == uid)
    if mine:
        text += "\n📱 В мини-приложении Telegram присылает тебя как: " + ", ".join(f"<code>{a}</code>" for a in mine)
    webs = sorted(abs(w) for w, r in web_links.items() if r == uid)
    if webs:
        text += "\n🌐 Привязанные веб-аккаунты: " + ", ".join(f"<code>{w}</code>" for w in webs)
    await message.answer(text)


@router.message(Command("link"))
async def cmd_link(message: types.Message):
    """/link логин пароль — привязывает веб-аккаунт к твоему Telegram-ID, баланс переносится."""
    uid = message.from_user.id
    now = time.time()
    tries = [t for t in link_try.get(uid, []) if now - t < 600]
    if len(tries) >= 5:
        await message.answer("⏳ Слишком много попыток, подожди 10 минут.")
        return
    link_try[uid] = tries + [now]
    if len(link_try) > 20000:
        link_try.clear()
    parts = (message.text or "").split(maxsplit=2)
    try:
        await message.delete()              # чтобы пароль не оставался в чате
    except Exception:
        pass
    if len(parts) < 3:
        await message.answer("Напиши: <code>/link логин пароль</code>\n"
                             "Веб-аккаунт привяжется к твоему Telegram-ID, баланс перенесётся.")
        return
    status, moved = await link_web(parts[1].strip(), parts[2].strip(), uid)
    if status != "ok":
        await message.answer("❌ Неверный логин или пароль.")
        return
    await message.answer(f"✅ Аккаунт привязан. Теперь на сайте у тебя ID <code>{uid}</code>.\n"
                         f"Перенесено крон: <b>{fmt(moved)}</b> 🪙\n"
                         f"Выйди и снова войди на сайте.")


@router.message(Command("admin"))
async def cmd_admin(message: types.Message):
    uid = message.from_user.id
    if not is_admin(uid):
        await message.answer(f"🚫 Нет доступа.\n\nТвой ID: <code>{uid}</code>\n"
                             f"Чтобы стать админом, добавь этот ID в переменную ADMIN_IDS на Render.")
        return
    if not WEBAPP_URL:
        await message.answer("⚠️ Не задан WEBAPP_URL, не могу открыть панель.")
        return
    b = InlineKeyboardBuilder()
    b.button(text="💀 Открыть админ-панель", web_app=WebAppInfo(url=app_url(uid, "/admin")))
    await message.answer("💀 <b>Админ-панель</b>", reply_markup=b.as_markup())


@router.callback_query()
async def stale_callback(cb: types.CallbackQuery):
    await cb.answer("Эта кнопка больше недоступна. Нажми /start", show_alert=True)


@router.message(F.chat.type == "private")
async def any_message(message: types.Message):
    await message.answer("Открой меню: /start")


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
    """(id, username, из_telegram). ID — настоящий (тот, что видит бот), даже если мини-апп получил другой."""
    init = request.headers.get("X-Init-Data", "")
    if init:
        u = validate_init_data(init)
        if not u:
            return None
        uid, uname = int(u["id"]), u.get("username")
        real = verify_link(request.headers.get("X-Link", ""))
        if real and real != uid and alias_cache.get(uid) != real:
            await set_alias(uid, real)                 # ссылка из чата с ботом: самый надёжный способ
        if uid not in alias_cache:
            guess = await find_alias(uid, uname)       # запасной способ: по username
            if guess:
                await set_alias(uid, guess)
        return alias_cache.get(uid, uid), uname, True
    tok = request.headers.get("X-Token", "")
    if tok:
        row = await session_user(tok)
        if not row:
            return None
        # привязка через /link -> фиксированный алиас по логину -> собственный номер веб-аккаунта
        real = web_links.get(row["user_id"]) or WEB_ALIASES.get(row["login"].lower()) or row["user_id"]
        return real, row["login"], False
    return None


async def read_json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def api_route(fn, admin: bool = False):
    async def wrapper(request: web.Request):
        try:
            auth = await authenticate(request)
            if not auth:
                return web.json_response({"error": "auth"}, status=401)
            uid, uname, from_tg = auth
            mark_online(uid)
            if from_tg:
                await claim_admin_by_username(uid, uname)
            body = await read_json(request)
            banned, _ = await user_status(uid, uname)
            if banned and not is_admin(uid):
                return web.json_response({"error": "banned"}, status=403)
            if admin and not is_admin(uid):
                return web.json_response({"error": "forbidden"}, status=403)
            data = await fn(uid, body)
        except ApiError as e:
            return web.json_response({"error": e.code}, status=400)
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


def err(code: str, status: int = 400):
    return web.json_response({"error": code}, status=status)


async def auth_register(request: web.Request):
    if not rate_ok(request):
        return err("rate", 429)
    b = await read_json(request)
    login, pw = str(b.get("login", "")).strip(), str(b.get("password", ""))
    if not LOGIN_RE.match(login):
        return err("bad_login")
    if not (6 <= len(pw) <= 64):
        return err("bad_password")
    try:
        res = await register_web(login, pw)
        if res == "taken":
            return err("taken")
        token = await create_session(res)
    except Exception:
        log.exception("register")
        return err("server", 500)
    return web.json_response({"token": token})


async def auth_login(request: web.Request):
    if not rate_ok(request):
        return err("rate", 429)
    b = await read_json(request)
    login, pw = str(b.get("login", "")).strip(), str(b.get("password", ""))
    if not LOGIN_RE.match(login) or not pw or len(pw) > 64:
        return err("wrong")
    try:
        uid = await login_web(login, pw)
        if uid is None:
            return err("wrong")
        token = await create_session(uid)
    except Exception:
        log.exception("login")
        return err("server", 500)
    return web.json_response({"token": token})


async def auth_logout(request: web.Request):
    tok = request.headers.get("X-Token", "")
    if tok:
        try:
            await drop_session(tok)
        except Exception:
            log.exception("logout")
    return web.json_response({"ok": True})


def public_config() -> dict:
    return {
        "min_bet": MIN_BET,
        "presets": list(BET_PRESETS),
        "mines_levels": list(MINES_LEVELS),
        "mines_buff": MINES_BUFF,
        "upgrader": {"min_bp": UP_MIN_BP, "max_bp": UP_MAX_BP, "rtp": UP_RTP},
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
    info, g, total = await asyncio.gather(get_user_info(uid), fetch_mines(uid), get_total_users_count())
    return {
        "user": {"id": uid, "display_id": display_id(uid), "kind": "tg" if uid > 0 else "web",
                 "username": info["username"],
                 "balance": info["balance"], "spent": info["spent"],
                 "registered": info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else None},
        "config": public_config(),
        "mines": mines_view(g) if g else None,
        "daily": daily_view(info),
        "is_admin": is_admin(uid),
        "online": online_count(),
        "total": total,
    }


async def api_ping(uid: int, body: dict):
    bal, total = await asyncio.gather(get_balance(uid), get_total_users_count())
    return {"online": online_count(), "total": total, "balance": bal}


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
    return {"win": win, "bet": bet, "payout": payout, "balance": bal}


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
    return {"status": "cashout", "payout": payout, "balance": bal, "bet": g["bet"],
            "mult": round(mines_multiplier(len(g["opened"]), g["diff"]), 4),
            "mines": g["mines"], "opened": g["opened"]}


async def api_top(uid: int, body: dict):
    rows = await get_top(10)
    return {"top": [{"name": f"@{r['username']}" if r["username"] else f"ID {display_id(r['user_id'])}",
                     "balance": r["balance"], "me": r["user_id"] == uid} for r in rows]}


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
            "kind": "tg" if t > 0 else "web", "admin": is_admin(t)}


async def adm_stats(uid: int, body: dict):
    async with db_pool.acquire() as c:
        r = await c.fetchrow(
            "SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE user_id>0) AS tg, "
            "COUNT(*) FILTER (WHERE user_id<0) AS web, COUNT(*) FILTER (WHERE is_banned) AS banned, "
            "COALESCE(SUM(balance),0)::bigint AS money FROM users")
    return {**dict(r), "online": online_count(), "me": display_id(uid)}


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
        spawn(send_safe(t, f"🎁 Твой баланс пополнен на {fmt(actual)} 🪙."))
    elif actual < 0:
        spawn(send_safe(t, f"🪓 С твоего баланса списано {fmt(-actual)} 🪙."))
    return {"balance": new, "delta": actual}


async def adm_giveall(uid: int, body: dict):
    a = parse_amount(str(body.get("amount", "")))
    if a is None:
        raise ApiError("bad_amount")
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=balance+$1", a)
    spawn(mass_send(await get_all_users(), f"🎁 Дар! +{fmt(a)} 🪙"))
    return {"players": await get_total_users_count()}


async def adm_takeall(uid: int, body: dict):
    a = parse_amount(str(body.get("amount", "")))
    if a is None:
        raise ApiError("bad_amount")
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=GREATEST(0, balance-$1)", a)
    spawn(mass_send(await get_all_users(), f"🪓 Администрация списала с баланса до {fmt(a)} 🪙"))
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
    spawn(send_safe(t, f"🚫 Ты забанен {ts}! Для разбана напиши @{ADMIN_USERNAME}"))
    return {"ok": True}


async def adm_unban(uid: int, body: dict):
    t = await need_target(body)
    await set_ban_status(t, False)
    spawn(send_safe(t, "🕊️ Ты разбанен! Добро пожаловать обратно."))
    return {"ok": True}


async def adm_broadcast(uid: int, body: dict):
    text = str(body.get("text", "")).strip()
    if not text or len(text) > 4000:
        raise ApiError("bad_request")
    users = await get_all_users()
    spawn(run_broadcast(uid, text, users))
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
    return {"ok": True}


async def adm_grant(uid: int, body: dict):
    t = await need_target(body)
    async with db_pool.acquire() as c:
        await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", t)
    admin_cache.add(t)
    return {"ok": True}


async def adm_revoke(uid: int, body: dict):
    t = await need_target(body)
    if t in DEFAULT_ADMINS:
        raise ApiError("protected")
    async with db_pool.acquire() as c:
        await c.execute("DELETE FROM admins WHERE user_id=$1", t)
    admin_cache.discard(t)
    return {"ok": True}


async def adm_wipe(uid: int, body: dict):
    if body.get("confirm") != "WIPE":
        raise ApiError("bad_request")
    await wipe_all()
    return {"ok": True}


# ======================= СТРАНИЦЫ / СЕРВЕР =======================
async def healthcheck(request):
    return web.Response(text="OK")


# Скрипт, который страница получает от сервера: запоминает подписанную ссылку из чата с ботом
# и добавляет её ко всем запросам. Благодаря этому правки в index.html и admin.html для ссылки не нужны.
LINK_JS = ("<script>(function(){var L=null;try{L=new URLSearchParams(location.search).get('v');"
           "if(L)localStorage.setItem('link',L);else L=localStorage.getItem('link')}catch(e){}"
           "if(!L)return;var f=window.fetch;window.fetch=function(u,o){o=o||{};"
           "var h=Object.assign({},o.headers||{});h['X-Link']=L;o.headers=h;return f.call(this,u,o)}})();</script>")


def _page(path: Path):
    async def handler(request: web.Request):
        if not path.exists():
            return web.Response(text="OK")
        text = path.read_text("utf-8").replace("</head>", LINK_JS + "</head>", 1)
        return web.Response(text=text, content_type="text/html", charset="utf-8",
                            headers={"Cache-Control": "no-cache"})
    return handler


def build_web_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", _page(INDEX_FILE))
    app.router.add_get("/admin", _page(ADMIN_FILE))
    app.router.add_get("/healthcheck", healthcheck)
    app.router.add_post("/api/auth/register", auth_register)
    app.router.add_post("/api/auth/login", auth_login)
    app.router.add_post("/api/auth/logout", auth_logout)
    for name, fn in (("me", api_me), ("ping", api_ping), ("daily", api_daily), ("instant", api_instant),
                     ("upgrade", api_upgrade), ("mines/state", api_mines_state),
                     ("mines/start", api_mines_start), ("mines/open", api_mines_open),
                     ("mines/cashout", api_mines_cashout), ("top", api_top), ("promo", api_promo)):
        app.router.add_post(f"/api/{name}", api_route(fn))
    for name, fn in (("stats", adm_stats), ("find", adm_find), ("adjust", adm_adjust),
                     ("giveall", adm_giveall), ("takeall", adm_takeall), ("ban", adm_ban),
                     ("unban", adm_unban), ("broadcast", adm_broadcast),
                     ("promo_create", adm_promo_create), ("promo_list", adm_promo_list),
                     ("promo_delete", adm_promo_delete), ("grant", adm_grant),
                     ("revoke", adm_revoke), ("wipe", adm_wipe)):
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
    await start_web_server()
    log.info("Подключение к БД...")
    await init_db()
    log.info("Бот запущен!")
    spawn(keepalive())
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
