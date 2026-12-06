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

import asyncpg
from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import (TelegramBadRequest, TelegramForbiddenError,
                                TelegramRetryAfter)
from aiogram.filters import Command, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardMarkup, MenuButtonWebApp, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiohttp import web

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

# ======================= НАСТРОЙКИ (всё через переменные окружения) =======================
TOKEN = os.environ.get("TOKEN", "").strip()
if not TOKEN:
    raise RuntimeError("Не задана переменная окружения TOKEN")
API_BASE = os.environ.get("API_BASE", "").strip()          # пусто = обычный api.telegram.org
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip().rstrip("/")
BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"
SCHEMA_FILE = BASE_DIR / "schema.sql"
INITDATA_MAX_AGE = 24 * 3600
SESSION_DAYS = 30

ADMIN_USERNAME = "sardelka"
DEFAULT_ADMINS = {1780243634}

START_BALANCE = 1000
MIN_BET = 10
MAX_AMOUNT = 10 ** 12
BET_PRESETS = (10, 50, 100, 500)

DAILY_COOLDOWN = 20 * 3600     # раз в 20 часов
DAILY_RESET = 48 * 3600        # если пропустил больше — серия сбрасывается
DAILY_BASE, DAILY_STEP = 100, 50

# mult_pm — множитель в промилле (1900 = x1.9)
INSTANT = {
    "basket": dict(title="🏀 Баскетбол", chance=0.50, mult_pm=1900),
    "football": dict(title="⚽ Футбол", chance=0.50, mult_pm=1900),
    "upsafe": dict(title="📈 Апгрейдер · Надёжный", chance=0.80, mult_pm=1200),
    "uprisk": dict(title="📈 Апгрейдер · Смелый", chance=0.75, mult_pm=1300),
    "dice": dict(title="🎲 Кости", chance=0.30, mult_pm=3100),
}

MINES_LEVELS = (1, 3, 5, 10, 24)
MINES_EDGE = 0.97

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


# ======================= БАЗА ДАННЫХ =======================
async def init_db():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    # statement_cache_size=0 — обязательно для пулера Supabase (pgbouncer)
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10, ssl=ctx,
                                        statement_cache_size=0)
    async with db_pool.acquire() as c:
        if SCHEMA_FILE.exists():
            await c.execute(SCHEMA_FILE.read_text("utf-8"))
        for aid in DEFAULT_ADMINS:
            await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", aid)


async def wipe_database():
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.execute("TRUNCATE TABLE users, promocodes, user_promo_uses, mines_games, admins, "
                            "web_accounts, web_sessions")
            await c.execute("ALTER SEQUENCE web_user_seq RESTART")
            for aid in DEFAULT_ADMINS:
                await c.execute("INSERT INTO admins (user_id) VALUES ($1)", aid)


async def touch_user(uid: int, username: Optional[str]):
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            """INSERT INTO users (user_id, username, balance, spent) VALUES ($1,$2,$3,0)
               ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username
               RETURNING is_banned, ban_until""",
            uid, username, START_BALANCE)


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


async def is_admin_db(uid: int) -> bool:
    if uid in DEFAULT_ADMINS:
        return True
    async with db_pool.acquire() as c:
        return bool(await c.fetchval("SELECT 1 FROM admins WHERE user_id=$1", uid))


async def get_all_users() -> list:
    """Только настоящие Telegram-пользователи (id > 0) — им можно слать сообщения."""
    async with db_pool.acquire() as c:
        return [r["user_id"] for r in await c.fetch("SELECT user_id FROM users WHERE user_id>0")]


async def get_total_users_count() -> int:
    async with db_pool.acquire() as c:
        return await c.fetchval("SELECT COUNT(*) FROM users") or 0


async def find_user_id(identifier: str) -> Optional[int]:
    ident = (identifier or "").strip().lstrip("@")
    if not ident:
        return None
    async with db_pool.acquire() as c:
        if re.fullmatch(r"-?\d{1,18}", ident):
            return await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", int(ident))
        return await c.fetchval("SELECT user_id FROM users WHERE LOWER(username)=$1", ident.lower())


async def get_top(limit: int = 10):
    async with db_pool.acquire() as c:
        return await c.fetch(
            "SELECT user_id, username, balance FROM users WHERE balance>0 "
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
    """Возвращает user_id или строку-ошибку."""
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
                    return "funds"
                await c.execute(
                    "INSERT INTO mines_games (user_id, bet, diff, mines, opened) VALUES ($1,$2,$3,$4,$5)",
                    uid, bet, diff, mines, [])
    except asyncpg.UniqueViolationError:
        return "active"
    return {"bet": bet, "diff": diff, "mines": mines, "opened": []}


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


async def roll_instant(uid: int, key: str, bet: int):
    g = INSTANT[key]
    win = rng.random() < g["chance"]
    payout = bet * g["mult_pm"] // 1000 if win else 0
    async with db_pool.acquire() as c:
        bal = await c.fetchval(
            "UPDATE users SET balance=balance-$1+$2, spent=spent+$1 "
            "WHERE user_id=$3 AND balance>=$1 RETURNING balance", bet, payout, uid)
    if bal is None:
        return None
    return win, payout, bal


# ======================= СТЕЙТЫ =======================
class PromoCreate(StatesGroup):
    name = State()
    reward = State()
    limit = State()


class AdminAmount(StatesGroup):
    target_id = State()
    amount = State()


class AdminGiveAll(StatesGroup):
    amount = State()


class AdminTakeAll(StatesGroup):
    amount = State()


class AdminBan(StatesGroup):
    target_id = State()
    minutes = State()


class AdminUnban(StatesGroup):
    target_id = State()


class AdminViewBalance(StatesGroup):
    target = State()


class AdminViewProfile(StatesGroup):
    target = State()


class GrantAdmin(StatesGroup):
    target_id = State()


class Broadcast(StatesGroup):
    text = State()
    confirm = State()


# ======================= УТИЛИТЫ ОТПРАВКИ =======================
async def safe_edit(msg, text: str, kb=None):
    try:
        await msg.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "message is not modified" in str(e).lower():
            return
        try:
            await msg.answer(text, reply_markup=kb)
        except Exception as e2:
            log.warning(f"safe_edit fail: {e2}")
    except Exception as e:
        log.warning(f"safe_edit fail: {e}")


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
            if "chat not found" in str(e).lower():
                return "blocked"
            return "failed"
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


# ======================= КЛАВИАТУРЫ =======================
def main_menu_kb(is_admin: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    rows = []
    if WEBAPP_URL:
        b.button(text="🚀 Открыть мини-апп", web_app=WebAppInfo(url=WEBAPP_URL))
        b.button(text="🌐 Открыть в браузере", url=WEBAPP_URL)
        rows += [1, 1]
    b.button(text="🆘 Поддержка", url=f"https://t.me/{ADMIN_USERNAME}")
    rows.append(1)
    if is_admin:
        b.button(text="💀 Админ панель", callback_data="admin_panel")
        rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


def cancel_kb(target: str = "admin_panel") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="❌ Отмена", callback_data=target)
    return b.as_markup()


def admin_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for t, c in [("🪄 Выдать", "admin_give"), ("🪓 Отобрать", "admin_take"),
                 ("🪄 Начислить всем", "admin_give_all"), ("🪓 Отобрать у всех", "admin_take_all"),
                 ("🔨 Забанить", "admin_ban"), ("🕊️ Разбанить", "admin_unban"),
                 ("✉️ Рассылка", "admin_broadcast"), ("🎟️ Создать промокод", "admin_create_promo"),
                 ("👤 Профиль", "admin_check_profile"), ("👁 Баланс", "admin_check_bal"),
                 ("👥 Всего юзеров", "admin_users_count"), ("👑 Выдать админку", "admin_grant"),
                 ("💣 Снести БД", "admin_wipe_db"), ("🔙 В меню", "back_to_main")]:
        b.button(text=t, callback_data=c)
    b.adjust(2)
    return b.as_markup()


# ======================= MIDDLEWARE / БОТ =======================
async def access_middleware(handler, event, data):
    user = getattr(event, "from_user", None)
    if user is None or user.is_bot:
        return await handler(event, data)

    mark_online(user.id)
    row = await touch_user(user.id, user.username)
    if row["is_banned"]:
        if row["ban_until"] and datetime.now() > row["ban_until"]:
            await set_ban_status(user.id, False)
        elif not await is_admin_db(user.id):
            if isinstance(event, types.CallbackQuery):
                await event.answer("🚫 Ты забанен!", show_alert=True)
            else:
                text = "🚫 <b>Ты забанен!</b>\n"
                if row["ban_until"]:
                    mins = int((row["ban_until"] - datetime.now()).total_seconds() // 60) + 1
                    text += f"Осталось: <b>{mins} мин.</b>\n"
                text += f"Для разбана напиши: @{ADMIN_USERNAME}"
                await event.answer(text)
            return
    return await handler(event, data)


class IsAdmin(Filter):
    async def __call__(self, event: types.TelegramObject) -> bool:
        u = getattr(event, "from_user", None)
        return bool(u) and await is_admin_db(u.id)


_props = DefaultBotProperties(parse_mode=ParseMode.HTML)
if API_BASE:
    bot = Bot(token=TOKEN, session=AiohttpSession(api=TelegramAPIServer.from_base(API_BASE)), default=_props)
else:
    bot = Bot(token=TOKEN, default=_props)
dp = Dispatcher(storage=MemoryStorage())
dp.message.outer_middleware(access_middleware)
dp.callback_query.outer_middleware(access_middleware)

router = Router()
admin_router = Router()
fallback_router = Router()
admin_router.message.filter(IsAdmin())
admin_router.callback_query.filter(IsAdmin())


async def menu_text(uid: int) -> str:
    return (f"🔮 <b>Главное меню</b>\n\n"
            f"🪙 Баланс: <b>{fmt(await get_balance(uid))}</b>\n"
            f"🟢 Онлайн: <b>{online_count()}</b>\n\n"
            f"Все игры — в мини-приложении 👇")


@router.message(Command("start", "menu"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    await message.answer(
        f"👋 Привет, {esc(message.from_user.first_name)}!\n\n{await menu_text(uid)}",
        reply_markup=main_menu_kb(await is_admin_db(uid)))


@router.callback_query(F.data == "back_to_main")
async def back_to_main(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    uid = cb.from_user.id
    await safe_edit(cb.message, await menu_text(uid), main_menu_kb(await is_admin_db(uid)))
    await cb.answer()


# ======================= АДМИН ПАНЕЛЬ =======================
@admin_router.callback_query(F.data == "admin_panel")
async def admin_panel(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(cb.message, "💀 <b>Админ панель</b>", admin_kb())
    await cb.answer()


@admin_router.callback_query(F.data == "admin_users_count")
async def admin_users_count(cb: types.CallbackQuery):
    await safe_edit(cb.message,
                    f"👥 <b>Статистика</b>\n\nВсего пользователей: <b>{await get_total_users_count()}</b>\n"
                    f"🟢 Онлайн сейчас: <b>{online_count()}</b>", admin_kb())
    await cb.answer()


@admin_router.callback_query(F.data.in_({"admin_give", "admin_take"}))
async def admin_give_take(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.update_data(action=cb.data)
    await state.set_state(AdminAmount.target_id)
    await safe_edit(cb.message, "🪄 Кому выдать (ID/username):" if cb.data == "admin_give"
                    else "🪓 У кого отобрать (ID/username):", cancel_kb())
    await cb.answer()


@admin_router.message(AdminAmount.target_id, F.text)
async def admin_target_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе. Попробуй ещё раз.", reply_markup=cancel_kb())
    await state.update_data(target=t)
    await state.set_state(AdminAmount.amount)
    await message.answer("Сколько крон?", reply_markup=cancel_kb())


@admin_router.message(AdminAmount.amount, F.text)
async def admin_amount_input(message: types.Message, state: FSMContext):
    a = parse_amount(message.text)
    if a is None:
        return await message.answer("❌ Введи целое число больше 0.", reply_markup=cancel_kb())
    d = await state.get_data()
    await state.clear()
    sign = 1 if d.get("action") == "admin_give" else -1
    res = await admin_adjust(d["target"], sign * a)
    if res is None:
        return await message.answer("❌ Пользователь не найден.", reply_markup=admin_kb())
    new, actual = res
    await message.answer(f"✅ Готово. Изменение: <b>{actual:+d}</b> 🪙\nБаланс: <b>{fmt(new)}</b>",
                         reply_markup=admin_kb())
    if actual > 0:
        await send_safe(d["target"], f"🎁 Твой баланс пополнен на {fmt(actual)} 🪙.")
    elif actual < 0:
        await send_safe(d["target"], f"🪓 С твоего баланса списано {fmt(-actual)} 🪙.")


@admin_router.callback_query(F.data == "admin_give_all")
async def admin_give_all(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminGiveAll.amount)
    await safe_edit(cb.message, "🪄 Сколько начислить ВСЕМ?", cancel_kb())
    await cb.answer()


@admin_router.message(AdminGiveAll.amount, F.text)
async def admin_give_all_input(message: types.Message, state: FSMContext):
    a = parse_amount(message.text)
    if a is None:
        return await message.answer("❌ Введи целое число больше 0.", reply_markup=cancel_kb())
    await state.clear()
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=balance+$1", a)
    users = await get_all_users()
    await message.answer(f"✅ Начислено по {fmt(a)} 🪙 всем ({await get_total_users_count()} игроков).",
                         reply_markup=admin_kb())
    spawn(mass_send(users, f"🎁 Дар! +{fmt(a)} 🪙"))


@admin_router.callback_query(F.data == "admin_take_all")
async def admin_take_all(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminTakeAll.amount)
    await safe_edit(cb.message, "🪓 Сколько отобрать У ВСЕХ?", cancel_kb())
    await cb.answer()


@admin_router.message(AdminTakeAll.amount, F.text)
async def admin_take_all_input(message: types.Message, state: FSMContext):
    a = parse_amount(message.text)
    if a is None:
        return await message.answer("❌ Введи целое число больше 0.", reply_markup=cancel_kb())
    await state.clear()
    async with db_pool.acquire() as c:
        await c.execute("UPDATE users SET balance=GREATEST(0, balance-$1)", a)
    users = await get_all_users()
    await message.answer(f"✅ Списано до {fmt(a)} 🪙 у всех.", reply_markup=admin_kb())
    spawn(mass_send(users, f"🪓 Администрация списала с баланса до {fmt(a)} 🪙"))


@admin_router.callback_query(F.data == "admin_ban")
async def admin_ban_start(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminBan.target_id)
    await safe_edit(cb.message, "🔨 Кого забанить? (ID/username):", cancel_kb())
    await cb.answer()


@admin_router.message(AdminBan.target_id, F.text)
async def admin_ban_target(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе.", reply_markup=cancel_kb())
    if await is_admin_db(t):
        return await message.answer("❌ Нельзя забанить админа!", reply_markup=cancel_kb())
    await state.update_data(target=t)
    await state.set_state(AdminBan.minutes)
    await message.answer("На сколько минут? (<code>0</code> — навсегда)", reply_markup=cancel_kb())


@admin_router.message(AdminBan.minutes, F.text)
async def admin_ban_minutes(message: types.Message, state: FSMContext):
    t = message.text.strip()
    if not (t.isascii() and t.isdigit()) or int(t) > 10 ** 7:
        return await message.answer("❌ Введи целое число (0 — навсегда).", reply_markup=cancel_kb())
    mins = int(t)
    target = (await state.get_data()).get("target")
    await state.clear()
    await set_ban_status(target, True, mins)
    time_str = "навсегда" if mins == 0 else f"на {mins} мин."
    await message.answer(f"✅ Пользователь <code>{target}</code> забанен {time_str}.", reply_markup=admin_kb())
    await send_safe(target, f"🚫 Ты забанен {time_str}! Для разбана напиши @{ADMIN_USERNAME}")


@admin_router.callback_query(F.data == "admin_unban")
async def admin_unban_start(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminUnban.target_id)
    await safe_edit(cb.message, "🕊️ Кого разбанить? (ID/username):", cancel_kb())
    await cb.answer()


@admin_router.message(AdminUnban.target_id, F.text)
async def admin_unban_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе.", reply_markup=cancel_kb())
    await state.clear()
    await set_ban_status(t, False)
    await message.answer(f"✅ Пользователь <code>{t}</code> разбанен.", reply_markup=admin_kb())
    await send_safe(t, "🕊️ Ты разбанен! Добро пожаловать обратно.")


@admin_router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(Broadcast.text)
    await safe_edit(cb.message, "✉️ <b>Рассылка</b>\n\nОтправь текст сообщения:", cancel_kb())
    await cb.answer()


@admin_router.message(Broadcast.text, F.text)
async def admin_broadcast_text(message: types.Message, state: FSMContext):
    await state.update_data(bc_text=message.text)
    await state.set_state(Broadcast.confirm)
    b = InlineKeyboardBuilder()
    b.button(text="✅ Отправить всем", callback_data="broadcast_confirm_yes")
    b.button(text="❌ Отмена", callback_data="admin_panel")
    b.adjust(1)
    await message.answer("📝 <b>Предпросмотр:</b>")
    await message.answer(message.text, parse_mode=None)
    await message.answer("Отправить всем?", reply_markup=b.as_markup())


@admin_router.callback_query(Broadcast.confirm, F.data == "broadcast_confirm_yes")
async def admin_broadcast_confirm(cb: types.CallbackQuery, state: FSMContext):
    text = (await state.get_data()).get("bc_text")
    await state.clear()
    if not text:
        return await cb.answer("Текст потерян.", show_alert=True)
    users = await get_all_users()
    await safe_edit(cb.message, f"🚀 Рассылка запущена на {len(users)} пользователей…", admin_kb())
    await cb.answer()
    spawn(run_broadcast(cb.from_user.id, text, users))


@admin_router.callback_query(F.data == "admin_create_promo")
async def admin_create_promo_start(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(PromoCreate.name)
    await safe_edit(cb.message, "🎟️ Введи название промокода (без пробелов, до 32 символов):", cancel_kb())
    await cb.answer()


@admin_router.message(PromoCreate.name, F.text)
async def promo_name(message: types.Message, state: FSMContext):
    name = message.text.strip().upper()
    if not name or len(name) > 32 or any(ch.isspace() for ch in name):
        return await message.answer("❌ Без пробелов, до 32 символов.", reply_markup=cancel_kb())
    await state.update_data(promo_name=name)
    await state.set_state(PromoCreate.reward)
    await message.answer("Сколько крон будет давать промокод?", reply_markup=cancel_kb())


@admin_router.message(PromoCreate.reward, F.text)
async def promo_reward(message: types.Message, state: FSMContext):
    r = parse_amount(message.text)
    if r is None:
        return await message.answer("❌ Введи целое число больше 0.", reply_markup=cancel_kb())
    await state.update_data(promo_reward=r)
    await state.set_state(PromoCreate.limit)
    await message.answer("Сколько раз можно использовать?", reply_markup=cancel_kb())


@admin_router.message(PromoCreate.limit, F.text)
async def promo_limit(message: types.Message, state: FSMContext):
    limit = parse_amount(message.text)
    if limit is None or limit > 10 ** 9:
        return await message.answer("❌ Введи целое число больше 0.", reply_markup=cancel_kb())
    data = await state.get_data()
    await state.clear()
    name, reward = data["promo_name"], data["promo_reward"]
    async with db_pool.acquire() as c:
        res = await c.execute(
            "INSERT INTO promocodes (code, reward, limit_uses) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
            name, reward, limit)
    if res.endswith(" 0"):
        return await message.answer(f"❌ Промокод <code>{esc(name)}</code> уже существует!", reply_markup=admin_kb())
    await message.answer(f"✅ Промокод <code>{esc(name)}</code> создан!\n+{fmt(reward)} 🪙\nЛимит: {limit}",
                         reply_markup=admin_kb())


@admin_router.callback_query(F.data == "admin_check_bal")
async def admin_check_bal(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminViewBalance.target)
    await safe_edit(cb.message, "👁 Введи ID/username:", cancel_kb())
    await cb.answer()


@admin_router.message(AdminViewBalance.target, F.text)
async def admin_check_bal_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе.", reply_markup=cancel_kb())
    await state.clear()
    await message.answer(f"👁 Баланс <code>{t}</code>: <b>{fmt(await get_balance(t))}</b> 🪙", reply_markup=admin_kb())


@admin_router.callback_query(F.data == "admin_check_profile")
async def admin_check_profile_start(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(AdminViewProfile.target)
    await safe_edit(cb.message, "👤 Введи ID или @username:", cancel_kb())
    await cb.answer()


@admin_router.message(AdminViewProfile.target, F.text)
async def admin_check_profile_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе.", reply_markup=cancel_kb())
    await state.clear()
    info = await get_user_info(t)
    status = "🚫 Забанен" if info["is_banned"] else "✅ Активен"
    reg = info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else "—"
    uname = f"@{esc(info['username'])}" if info["username"] else "без username"
    kind = "Telegram" if t > 0 else "Веб-аккаунт"
    await message.answer(
        f"📊 <b>Профиль игрока</b>\n\n👤 {uname} ({kind})\n🆔 <code>{t}</code>\n📅 Регистрация: {reg}\n\n"
        f"🪙 Баланс: <b>{fmt(info['balance'])}</b>\n🎲 Поставлено всего: <b>{fmt(info['spent'])}</b>\n"
        f"🚦 Статус: {status}", reply_markup=admin_kb())


@admin_router.callback_query(F.data == "admin_grant")
async def admin_grant(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(GrantAdmin.target_id)
    await safe_edit(cb.message, "👑 ID/username нового админа:", cancel_kb())
    await cb.answer()


@admin_router.message(GrantAdmin.target_id, F.text)
async def admin_grant_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t or t < 0:
        return await message.answer("❌ Не найден (нужен Telegram-пользователь, запускавший бота).",
                                    reply_markup=cancel_kb())
    await state.clear()
    async with db_pool.acquire() as c:
        await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", t)
    await message.answer(f"✅ <code>{t}</code> теперь админ!", reply_markup=admin_kb())


@admin_router.callback_query(F.data == "admin_wipe_db")
async def admin_wipe_db(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder()
    b.button(text="⚠️ ДА, СНЕСТИ ВСЁ", callback_data="admin_wipe_db_confirm")
    b.button(text="❌ Отмена", callback_data="admin_panel")
    b.adjust(1)
    await safe_edit(cb.message, "💣 <b>ВНИМАНИЕ!</b>\n\nВсе данные (игроки, балансы, промокоды, веб-аккаунты) "
                                "будут удалены. Ты уверен?", b.as_markup())
    await cb.answer()


@admin_router.callback_query(F.data == "admin_wipe_db_confirm")
async def admin_wipe_db_confirm(cb: types.CallbackQuery):
    try:
        await wipe_database()
        await safe_edit(cb.message, "✅ <b>БАЗА СНЕСЕНА!</b>", admin_kb())
    except Exception as e:
        log.error(f"Wipe: {e}")
        await safe_edit(cb.message, f"❌ Ошибка: {esc(e)}", admin_kb())
    await cb.answer()


# ======================= ЗАПАСНЫЕ ХЕНДЛЕРЫ =======================
@fallback_router.callback_query()
async def stale_callback(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    uid = cb.from_user.id
    await safe_edit(cb.message, await menu_text(uid), main_menu_kb(await is_admin_db(uid)))
    await cb.answer("Эта кнопка больше недоступна.", show_alert=True)


@fallback_router.message(F.chat.type == "private")
async def any_message(message: types.Message):
    await message.answer("Открой меню: /start")


dp.include_router(router)
dp.include_router(admin_router)
dp.include_router(fallback_router)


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
    """Возвращает (uid, username) или None. Telegram initData ИЛИ веб-токен."""
    init = request.headers.get("X-Init-Data", "")
    if init:
        u = validate_init_data(init)
        return (int(u["id"]), u.get("username")) if u else None
    tok = request.headers.get("X-Token", "")
    if tok:
        row = await session_user(tok)
        return (row["user_id"], row["login"]) if row else None
    return None


async def read_json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


def api_route(fn):
    async def wrapper(request: web.Request):
        try:
            auth = await authenticate(request)
            if not auth:
                return web.json_response({"error": "auth"}, status=401)
            uid, uname = auth
            mark_online(uid)
            body = await read_json(request)
            row = await touch_user(uid, uname)
            if row["is_banned"]:
                if row["ban_until"] and datetime.now() > row["ban_until"]:
                    await set_ban_status(uid, False)
                elif not await is_admin_db(uid):
                    return web.json_response({"error": "banned"}, status=403)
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
    info = await get_user_info(uid)
    g = await fetch_mines(uid)
    return {
        "user": {"id": uid, "username": info["username"], "balance": info["balance"],
                 "spent": info["spent"],
                 "registered": info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else None},
        "config": public_config(),
        "mines": mines_view(g) if g else None,
        "daily": daily_view(info),
        "online": online_count(),
        "total": await get_total_users_count(),
    }


async def api_ping(uid: int, body: dict):
    return {"online": online_count(), "total": await get_total_users_count(),
            "balance": await get_balance(uid)}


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
    res = await start_mines(uid, diff, bet)
    if res == "funds":
        raise ApiError("funds")
    if res == "active":
        raise ApiError("active")
    return {"game": mines_view(res), "balance": await get_balance(uid)}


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
    return {"top": [{"name": f"@{r['username']}" if r["username"] else f"id {r['user_id']}",
                     "balance": r["balance"], "me": r["user_id"] == uid} for r in rows]}


async def api_promo(uid: int, body: dict):
    code = str(body.get("code", "")).strip().upper()
    if not code or len(code) > 64:
        raise ApiError("bad_request")
    status, reward, bal = await redeem_promo_safe(uid, code)
    return {"status": status, "reward": reward, "balance": bal}


async def healthcheck(request):
    return web.Response(text="OK")


async def index_page(request: web.Request):
    if INDEX_FILE.exists():
        return web.FileResponse(INDEX_FILE, headers={"Cache-Control": "no-cache"})
    return web.Response(text="OK")


def build_web_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", index_page)
    app.router.add_get("/healthcheck", healthcheck)
    app.router.add_head("/healthcheck", healthcheck)
    app.router.add_post("/api/auth/register", auth_register)
    app.router.add_post("/api/auth/login", auth_login)
    app.router.add_post("/api/auth/logout", auth_logout)
    for name, fn in (("me", api_me), ("ping", api_ping), ("daily", api_daily), ("instant", api_instant),
                     ("mines/state", api_mines_state), ("mines/start", api_mines_start),
                     ("mines/open", api_mines_open), ("mines/cashout", api_mines_cashout),
                     ("top", api_top), ("promo", api_promo)):
        app.router.add_post(f"/api/{name}", api_route(fn))
    return app


async def start_web_server():
    runner = web.AppRunner(build_web_app())
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info(f"Web server started on port {port}")


# ======================= MAIN =======================
async def main():
    log.info("Подключение к БД...")
    await init_db()
    await start_web_server()
    log.info("Бот запущен!")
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
