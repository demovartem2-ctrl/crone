import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import random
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

# ======================= НАСТРОЙКИ =======================
TOKEN = os.environ.get("TOKEN", "269:5Ms0gyoR1wqqRnoDGhTuCB5WxGV2SEfJtQ4")
API_BASE = os.environ.get("API_BASE", "https://31.76.29.36:8081")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
# Публичный HTTPS-адрес, по которому открывается этот сервис (он же отдаёт мини-апп), без слеша в конце.
# Пример: https://my-bot.onrender.com
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").strip().rstrip("/")
INDEX_FILE = Path(__file__).resolve().parent / "index.html"
INITDATA_MAX_AGE = 24 * 3600

ADMIN_USERNAME = "sardelka"
DEFAULT_ADMINS = {1780243634}

START_BALANCE = 1000      # сколько крон получает новый игрок
MIN_BET = 10              # минимальная ставка
MAX_AMOUNT = 10 ** 12     # максимум для любых вводимых сумм
BET_PRESETS = (10, 50, 100, 500)

# Мгновенные игры. mult_pm — множитель в промилле (1900 = x1.9), чтобы не было ошибок float.
# Баскетбол/футбол: шанс 50%, x1.9  -> небольшое преимущество казино (ожидание 0.95)
# Апгрейдер: шанс не ниже 75%
INSTANT = {
    "basket": dict(title="🏀 Баскетбол", chance=0.50, mult_pm=1900, back="games_menu",
                   win=["🏀 Мяч влетел в кольцо!", "🏀 Точный бросок из-за дуги!"],
                   lose=["🏀 Мимо кольца…", "🏀 Мяч отскочил от щита."]),
    "football": dict(title="⚽ Футбол", chance=0.50, mult_pm=1900, back="games_menu",
                     win=["⚽ ГОООЛ!", "⚽ Мяч в девятке!"],
                     lose=["⚽ Вратарь поймал мяч.", "⚽ Штанга!"]),
    "upsafe": dict(title="📈 Апгрейдер · Надёжный", chance=0.80, mult_pm=1200, back="game_upgrader",
                   win=["📈 Апгрейд удался!"], lose=["📉 Апгрейд сорвался."]),
    "uprisk": dict(title="📈 Апгрейдер · Смелый", chance=0.75, mult_pm=1300, back="game_upgrader",
                   win=["📈 Апгрейд удался!"], lose=["📉 Апгрейд сорвался."]),
}

MINES_LEVELS = (1, 3, 5, 10, 24)
MINES_EDGE = 0.97  # RTP мин

rng = random.SystemRandom()
db_pool: asyncpg.Pool = None
bg_tasks: set = set()

# --- онлайн: считаем пользователей, активных за последние ONLINE_WINDOW секунд ---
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


# ======================= ВЕБ-СЕРВЕР =======================
async def healthcheck(request):
    return web.Response(text="OK")


async def start_web_server():
    app = build_web_app()
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info(f"Web server started on port {port}")


# ======================= БАЗА ДАННЫХ =======================
async def init_db():
    global db_pool
    if not DATABASE_URL:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL")
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    db_pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10, ssl=ctx)

    async with db_pool.acquire() as c:
        await c.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY, username TEXT, balance BIGINT DEFAULT 0,
            spent BIGINT DEFAULT 0, is_banned BOOLEAN DEFAULT FALSE, ban_until TIMESTAMP,
            registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        await c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_banned BOOLEAN DEFAULT FALSE")
        await c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS ban_until TIMESTAMP")
        await c.execute("CREATE TABLE IF NOT EXISTS admins (user_id BIGINT PRIMARY KEY)")
        await c.execute("""CREATE TABLE IF NOT EXISTS promocodes (
            code TEXT PRIMARY KEY, reward BIGINT, limit_uses INTEGER, current_uses INTEGER DEFAULT 0)""")
        await c.execute("""CREATE TABLE IF NOT EXISTS user_promo_uses (
            user_id BIGINT, code TEXT, PRIMARY KEY (user_id, code))""")
        await c.execute("""CREATE TABLE IF NOT EXISTS mines_games (
            user_id BIGINT PRIMARY KEY, bet BIGINT NOT NULL, diff INTEGER NOT NULL,
            mines INTEGER[] NOT NULL, opened INTEGER[] NOT NULL DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        for aid in DEFAULT_ADMINS:
            await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", aid)


async def wipe_database():
    async with db_pool.acquire() as c:
        async with c.transaction():
            await c.execute("TRUNCATE TABLE users, promocodes, user_promo_uses, mines_games, admins")
            for aid in DEFAULT_ADMINS:
                await c.execute("INSERT INTO admins (user_id) VALUES ($1)", aid)


async def touch_user(uid: int, username: Optional[str]):
    """Регистрирует пользователя (если нового) и возвращает статус бана."""
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            """INSERT INTO users (user_id, username, balance, spent) VALUES ($1,$2,$3,0)
               ON CONFLICT (user_id) DO UPDATE SET username=EXCLUDED.username
               RETURNING is_banned, ban_until""",
            uid, username, START_BALANCE)


async def get_user_info(uid: int):
    async with db_pool.acquire() as c:
        return await c.fetchrow(
            "SELECT user_id, username, balance, spent, is_banned, ban_until, registered_at "
            "FROM users WHERE user_id=$1", uid)


async def get_balance(uid: int) -> int:
    async with db_pool.acquire() as c:
        return await c.fetchval("SELECT balance FROM users WHERE user_id=$1", uid) or 0


async def admin_adjust(uid: int, delta: int):
    """Атомарно меняет баланс (не ниже 0). Возвращает (новый_баланс, фактическое_изменение) или None."""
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
    async with db_pool.acquire() as c:
        return [r["user_id"] for r in await c.fetch("SELECT user_id FROM users")]


async def get_total_users_count() -> int:
    async with db_pool.acquire() as c:
        return await c.fetchval("SELECT COUNT(*) FROM users") or 0


async def find_user_id(identifier: str) -> Optional[int]:
    ident = (identifier or "").strip().lstrip("@")
    if not ident:
        return None
    async with db_pool.acquire() as c:
        if ident.isascii() and ident.isdigit() and len(ident) <= 18:
            return await c.fetchval("SELECT user_id FROM users WHERE user_id=$1", int(ident))
        return await c.fetchval("SELECT user_id FROM users WHERE LOWER(username)=$1", ident.lower())


async def get_top(limit: int = 10):
    async with db_pool.acquire() as c:
        return await c.fetch(
            "SELECT user_id, username, balance FROM users WHERE balance>0 "
            "ORDER BY balance DESC, user_id LIMIT $1", limit)


def display_name(username, user_id) -> str:
    return f"@{esc(username)}" if username else f"id {user_id}"


# ======================= ПРОМОКОДЫ =======================
async def redeem_promo(uid: int, code: str):
    """Всё в одной транзакции: нельзя ни продублировать, ни превысить лимит."""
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


class _Rollback(Exception):
    pass


async def redeem_promo_safe(uid: int, code: str):
    try:
        return await redeem_promo(uid, code)
    except _Rollback:
        return "exhausted", 0, 0


# ======================= МИНЫ (состояние в БД) =======================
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


# ======================= СТЕЙТЫ =======================
class InstantGame(StatesGroup):
    bet = State()


class MinesGame(StatesGroup):
    bet = State()


class PromoEnter(StatesGroup):
    code = State()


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
    """Возвращает 'ok' / 'blocked' / 'failed'."""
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
        rows.append(1)
    for t, c in [("🎮 Мини-игры в чате", "games_menu"), ("🎟️ Промокод", "enter_promo"),
                 ("📊 Профиль", "show_profile"), ("🏆 Таблица лидеров", "show_top"),
                 ("🆔 Мой ID", "show_my_id"), ("🆘 Поддержка", "support_menu")]:
        b.button(text=t, callback_data=c)
    rows += [1, 2, 2, 1]
    if is_admin:
        b.button(text="💀 Админ панель", callback_data="admin_panel")
        rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


def back_kb(target: str = "back_to_main") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="🔙 Назад", callback_data=target)
    return b.as_markup()


def cancel_kb(target: str = "admin_panel") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="❌ Отмена", callback_data=target)
    return b.as_markup()


def games_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for t, c in [("💣 Мины", "mines_menu"), ("📈 Апгрейдер", "game_upgrader"),
                 ("🏀 Баскетбол", "ig:basket:menu"), ("⚽ Футбол", "ig:football:menu"),
                 ("🔙 Назад", "back_to_main")]:
        b.button(text=t, callback_data=c)
    b.adjust(2, 2, 1)
    return b.as_markup()


def bet_kb(prefix: str, back: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for amt in BET_PRESETS:
        b.button(text=f"{amt} 🪙", callback_data=f"{prefix}:{amt}")
    b.button(text="✍️ Своя ставка", callback_data=f"{prefix}:custom")
    b.button(text="🔙 Назад", callback_data=back)
    b.adjust(4, 1, 1)
    return b.as_markup()


def upgrader_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for key in ("upsafe", "uprisk"):
        g = INSTANT[key]
        b.button(text=f"{int(g['chance'] * 100)}% · x{g['mult_pm'] / 1000:g}", callback_data=f"ig:{key}:menu")
    b.button(text="🔙 Назад", callback_data="games_menu")
    b.adjust(2, 1)
    return b.as_markup()


def mines_difficulty_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for n in MINES_LEVELS:
        icon = {1: "🟢", 3: "🟡", 5: "🟠", 10: "🔴", 24: "💀"}[n]
        b.button(text=f"{icon} {n} мин", callback_data=f"mines_diff_{n}")
    b.button(text="🔙 Назад", callback_data="games_menu")
    b.adjust(2, 2, 1, 1)
    return b.as_markup()


def mines_active_kb(opened: list, payout: int, mult: float) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for i in range(25):
        if i in opened:
            b.button(text="🟩", callback_data="noop")
        else:
            b.button(text="⬜️", callback_data=f"mines_open_{i}")
    rows = [5] * 5
    if opened:
        b.button(text=f"💰 Забрать {fmt(payout)} 🪙 (x{mult:.2f})", callback_data="mines_cashout")
        rows.append(1)
    b.adjust(*rows)
    return b.as_markup()


def mines_final_kb(opened: list, mines: list, hit: Optional[int] = None) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for i in range(25):
        if i in mines:
            b.button(text="💥" if i == hit else "💣", callback_data="noop")
        elif i in opened:
            b.button(text="🟩", callback_data="noop")
        else:
            b.button(text="⬜️", callback_data="noop")
    b.button(text="🔄 Играть снова", callback_data="mines_menu")
    b.button(text="🔙 Игры", callback_data="games_menu")
    b.adjust(5, 5, 5, 5, 5, 2)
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


# ======================= ЗАЩИТА / MIDDLEWARE =======================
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


session = AiohttpSession(api=TelegramAPIServer.from_base(API_BASE))
bot = Bot(token=TOKEN, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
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
            f"🟢 Онлайн: <b>{online_count()}</b>")


# ======================= СТАРТ / НАВИГАЦИЯ =======================
@router.message(Command("start", "menu"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    await message.answer(
        f"👋 Привет, {esc(message.from_user.first_name)}!\n\n"
        f"Добро пожаловать в мир азарта. 🪙\n\n{await menu_text(uid)}",
        reply_markup=main_menu_kb(await is_admin_db(uid)))


@router.callback_query(F.data == "back_to_main")
async def back_to_main(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    uid = cb.from_user.id
    await safe_edit(cb.message, await menu_text(uid), main_menu_kb(await is_admin_db(uid)))
    await cb.answer()


@router.callback_query(F.data == "noop")
async def noop_cb(cb: types.CallbackQuery):
    await cb.answer()


@router.callback_query(F.data == "show_my_id")
async def show_my_id(cb: types.CallbackQuery):
    await safe_edit(cb.message, f"🆔 Твой ID: <code>{cb.from_user.id}</code>", back_kb())
    await cb.answer()


@router.callback_query(F.data == "support_menu")
async def show_support(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder()
    b.button(text="👻 @sardelka", url="https://t.me/sardelka")
    b.button(text="🔙 Назад", callback_data="back_to_main")
    b.adjust(1)
    await safe_edit(cb.message, "🆘 <b>Поддержка</b>\n\nПо всем вопросам пиши сюда:", b.as_markup())
    await cb.answer()


# ======================= ПРОФИЛЬ / ЛИДЕРЫ =======================
@router.callback_query(F.data == "show_profile")
async def show_profile(cb: types.CallbackQuery):
    info = await get_user_info(cb.from_user.id)
    if not info:
        return await cb.answer("Ошибка", show_alert=True)
    reg = info["registered_at"].strftime("%d.%m.%Y") if info["registered_at"] else "—"
    await safe_edit(
        cb.message,
        f"📊 <b>Профиль</b>\n\n👤 {display_name(info['username'], info['user_id']) if info['username'] else 'без username'}\n"
        f"🆔 <code>{info['user_id']}</code>\n📅 С нами с: {reg}\n\n"
        f"🪙 Баланс: <b>{fmt(info['balance'])}</b>\n🎲 Поставлено всего: <b>{fmt(info['spent'])}</b>",
        back_kb())
    await cb.answer()


@router.callback_query(F.data == "show_top")
async def show_top(cb: types.CallbackQuery):
    rows = await get_top(10)
    text = "🏆 <b>Таблица лидеров</b>\n\n"
    if not rows:
        text += "Пока никого нет."
    medals = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    for i, r in enumerate(rows):
        text += f"{medals[i]} {i + 1}. {display_name(r['username'], r['user_id'])} — {fmt(r['balance'])} 🪙\n"
    await safe_edit(cb.message, text, back_kb())
    await cb.answer()


# ======================= ПРОМОКОДЫ =======================
PROMO_ERRORS = {
    "none": "❌ Такого промокода нет.",
    "exhausted": "❌ Промокод исчерпан.",
    "used": "❌ Ты уже использовал этот промокод.",
}


async def handle_promo(message: types.Message, state: FSMContext, code: str):
    await state.clear()
    uid = message.from_user.id
    status, reward, bal = await redeem_promo_safe(uid, code)
    if status != "ok":
        return await message.answer(PROMO_ERRORS[status], reply_markup=back_kb())
    await message.answer(f"🎉 Промокод активирован!\n+{fmt(reward)} 🪙\nБаланс: <b>{fmt(bal)}</b>",
                         reply_markup=main_menu_kb(await is_admin_db(uid)))


@router.message(Command("promo"))
async def cmd_promo(message: types.Message, state: FSMContext):
    args = (message.text or "").split(maxsplit=1)
    if len(args) < 2:
        return await message.answer("❌ Использование: <code>/promo КОД</code>")
    await handle_promo(message, state, args[1].strip().upper())


@router.callback_query(F.data == "enter_promo")
async def enter_promo_cb(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(PromoEnter.code)
    await safe_edit(cb.message, "🎟️ Введи промокод:", cancel_kb("back_to_main"))
    await cb.answer()


@router.message(PromoEnter.code, F.text)
async def enter_promo_input(message: types.Message, state: FSMContext):
    await handle_promo(message, state, message.text.strip().upper())


# ======================= ИГРЫ: МЕНЮ =======================
@router.callback_query(F.data == "games_menu")
async def show_games(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(cb.message, "🎮 <b>Игровой зал</b>\n\nВыбирай игру:", games_menu_kb())
    await cb.answer()


# ======================= МГНОВЕННЫЕ ИГРЫ (баскет / футбол / апгрейдер) =======================
def instant_prompt(key: str) -> str:
    g = INSTANT[key]
    return (f"<b>{g['title']}</b>\n\nШанс победы: <b>{int(g['chance'] * 100)}%</b>\n"
            f"Выигрыш: <b>x{g['mult_pm'] / 1000:g}</b>\nМин. ставка: {MIN_BET} 🪙\n\n"
            f"Выбери ставку:")


async def roll_instant(uid: int, key: str, bet: int):
    """Списание и выплата одним атомарным запросом.
    Возвращает (win, payout, balance) или None, если не хватает крон."""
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


async def play_instant(uid: int, key: str, bet: int):
    g = INSTANT[key]
    roll = await roll_instant(uid, key, bet)
    if roll is None:
        return None
    win, payout, bal = roll
    phrase = rng.choice(g["win"] if win else g["lose"])
    if win:
        text = (f"{phrase}\n\n🏆 <b>Победа!</b> +{fmt(payout - bet)} 🪙 (x{g['mult_pm'] / 1000:g})\n"
                f"🪙 Баланс: <b>{fmt(bal)}</b>")
    else:
        text = f"{phrase}\n\n💀 <b>Проигрыш.</b> -{fmt(bet)} 🪙\n🪙 Баланс: <b>{fmt(bal)}</b>"
    b = InlineKeyboardBuilder()
    b.button(text=f"🔄 Ещё раз ({fmt(bet)})", callback_data=f"ig:{key}:{bet}")
    b.button(text="✏️ Другая ставка", callback_data=f"ig:{key}:menu")
    b.button(text="🔙 Игры", callback_data="games_menu")
    b.adjust(1)
    return text, b.as_markup()


@router.callback_query(F.data == "game_upgrader")
async def upgrader_menu(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    lines = []
    for key in ("upsafe", "uprisk"):
        g = INSTANT[key]
        lines.append(f"• Шанс <b>{int(g['chance'] * 100)}%</b> → x{g['mult_pm'] / 1000:g}")
    await safe_edit(cb.message, "📈 <b>Апгрейдер</b>\n\nВыбери режим:\n" + "\n".join(lines), upgrader_menu_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("ig:"))
async def instant_cb(cb: types.CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    if len(parts) != 3 or parts[1] not in INSTANT:
        return await cb.answer()
    key, arg = parts[1], parts[2]
    g = INSTANT[key]

    if arg == "menu":
        await state.clear()
        await safe_edit(cb.message, instant_prompt(key), bet_kb(f"ig:{key}", g["back"]))
        return await cb.answer()

    if arg == "custom":
        await state.clear()
        await state.set_state(InstantGame.bet)
        await state.update_data(key=key)
        await safe_edit(cb.message, f"✍️ Введи сумму ставки (от {MIN_BET}):", cancel_kb(f"ig:{key}:menu"))
        return await cb.answer()

    bet = parse_amount(arg, MIN_BET)
    if bet is None:
        return await cb.answer("Неверная ставка", show_alert=True)
    await state.clear()
    res = await play_instant(cb.from_user.id, key, bet)
    if res is None:
        return await cb.answer("❌ Недостаточно крон!", show_alert=True)
    await safe_edit(cb.message, *res)
    await cb.answer()


@router.message(InstantGame.bet, F.text)
async def instant_bet_input(message: types.Message, state: FSMContext):
    key = (await state.get_data()).get("key")
    if key not in INSTANT:
        await state.clear()
        return await message.answer("Сессия устарела.", reply_markup=games_menu_kb())
    bet = parse_amount(message.text, MIN_BET)
    if bet is None:
        return await message.answer(f"❌ Введи целое число от {MIN_BET}.")
    res = await play_instant(message.from_user.id, key, bet)
    if res is None:
        return await message.answer("❌ Недостаточно крон! Введи другую сумму.")
    await state.clear()
    await message.answer(*res)


# ======================= МИНЫ =======================
def mines_text(g: dict) -> str:
    n = len(g["opened"])
    mult = mines_multiplier(n, g["diff"])
    text = (f"💣 <b>Мины</b> · мин: {g['diff']}\n💰 Ставка: {fmt(g['bet'])} 🪙\n"
            f"📈 Множитель: <b>x{mult:.2f}</b>\n")
    if n:
        text += f"💵 Забрать сейчас: <b>{fmt(mines_payout(g['bet'], n, g['diff']))}</b> 🪙"
    else:
        text += "Открывай клетки!"
    return text


def mines_active_view(g: dict):
    n = len(g["opened"])
    mult = mines_multiplier(n, g["diff"])
    return mines_text(g), mines_active_kb(g["opened"], mines_payout(g["bet"], n, g["diff"]), mult)


@router.callback_query(F.data == "mines_menu")
async def mines_menu(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    g = await fetch_mines(cb.from_user.id)
    if g:
        await safe_edit(cb.message, *mines_active_view(g))
    else:
        await safe_edit(cb.message, "💣 <b>Игра «Мины»</b>\n\nВыбери сложность:", mines_difficulty_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("mines_diff_"))
async def mines_difficulty(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        diff = int(cb.data.replace("mines_diff_", ""))
    except ValueError:
        return await cb.answer()
    if diff not in MINES_LEVELS:
        return await cb.answer()
    g = await fetch_mines(cb.from_user.id)
    if g:
        await safe_edit(cb.message, *mines_active_view(g))
        return await cb.answer("У тебя уже есть активная игра!", show_alert=True)
    await safe_edit(cb.message, f"💣 Режим: <b>{diff} мин</b>\nМин. ставка: {MIN_BET} 🪙\n\nВыбери ставку:",
                    bet_kb(f"mb:{diff}", "mines_menu"))
    await cb.answer()


async def begin_mines(uid: int, diff: int, bet: int):
    """Возвращает (текст, клавиатура) или строку-ошибку."""
    res = await start_mines(uid, diff, bet)
    if res == "funds":
        return "funds"
    if res == "active":
        g = await fetch_mines(uid)
        return mines_active_view(g) if g else "funds"
    return mines_active_view(res)


@router.callback_query(F.data.startswith("mb:"))
async def mines_bet_cb(cb: types.CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    if len(parts) != 3 or not parts[1].isdigit() or int(parts[1]) not in MINES_LEVELS:
        return await cb.answer()
    diff, arg = int(parts[1]), parts[2]

    if arg == "custom":
        await state.clear()
        await state.set_state(MinesGame.bet)
        await state.update_data(diff=diff)
        await safe_edit(cb.message, f"✍️ Введи сумму ставки (от {MIN_BET}):", cancel_kb("mines_menu"))
        return await cb.answer()

    bet = parse_amount(arg, MIN_BET)
    if bet is None:
        return await cb.answer("Неверная ставка", show_alert=True)
    await state.clear()
    res = await begin_mines(cb.from_user.id, diff, bet)
    if res == "funds":
        return await cb.answer("❌ Недостаточно крон!", show_alert=True)
    await safe_edit(cb.message, *res)
    await cb.answer()


@router.message(MinesGame.bet, F.text)
async def mines_bet_input(message: types.Message, state: FSMContext):
    diff = (await state.get_data()).get("diff")
    if diff not in MINES_LEVELS:
        await state.clear()
        return await message.answer("Сессия устарела.", reply_markup=games_menu_kb())
    bet = parse_amount(message.text, MIN_BET)
    if bet is None:
        return await message.answer(f"❌ Введи целое число от {MIN_BET}.")
    res = await begin_mines(message.from_user.id, diff, bet)
    if res == "funds":
        return await message.answer("❌ Недостаточно крон! Введи другую сумму.")
    await state.clear()
    await message.answer(*res)


@router.callback_query(F.data.startswith("mines_open_"))
async def mines_open_cell(cb: types.CallbackQuery):
    uid = cb.from_user.id
    try:
        idx = int(cb.data.replace("mines_open_", ""))
    except ValueError:
        return await cb.answer()
    if not 0 <= idx < 25:
        return await cb.answer()

    status, g, extra = await mines_open(uid, idx)

    if status == "none":
        await safe_edit(cb.message, "🎮 <b>Игровой зал</b>", games_menu_kb())
        return await cb.answer("Игра не найдена или уже завершена.", show_alert=True)
    if status == "dup":
        return await cb.answer("Уже открыто.")
    if status == "boom":
        await safe_edit(
            cb.message,
            f"💥 <b>БАБАХ!</b>\n\nСтавка {fmt(g['bet'])} 🪙 сгорела.\n🪙 Баланс: <b>{fmt(extra)}</b>",
            mines_final_kb(g["opened"], g["mines"], hit=idx))
        return await cb.answer("Взрыв!")
    if status == "win":
        payout, bal = extra
        await safe_edit(
            cb.message,
            f"🎉 <b>ПОБЕДА!</b> Ты открыл все безопасные клетки.\n\nВыигрыш: <b>{fmt(payout)}</b> 🪙\n"
            f"🪙 Баланс: <b>{fmt(bal)}</b>",
            mines_final_kb(g["opened"], g["mines"]))
        return await cb.answer("Максимум!")
    await safe_edit(cb.message, *mines_active_view(g))
    await cb.answer("Безопасно!")


@router.callback_query(F.data == "mines_cashout")
async def mines_cashout_cb(cb: types.CallbackQuery):
    status, g, extra = await mines_cashout(cb.from_user.id)
    if status == "none":
        await safe_edit(cb.message, "🎮 <b>Игровой зал</b>", games_menu_kb())
        return await cb.answer("Игра не найдена или уже завершена.", show_alert=True)
    if status == "empty":
        return await cb.answer("Открой хотя бы одну клетку!", show_alert=True)
    payout, bal = extra
    mult = mines_multiplier(len(g["opened"]), g["diff"])
    await safe_edit(
        cb.message,
        f"💰 <b>Забрано!</b>\n\nМножитель: <b>x{mult:.2f}</b>\nВыигрыш: <b>{fmt(payout)}</b> 🪙\n"
        f"🪙 Баланс: <b>{fmt(bal)}</b>",
        mines_final_kb(g["opened"], g["mines"]))
    await cb.answer("Успел!")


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
                    f"🟢 Онлайн сейчас: <b>{online_count()}</b>",
                    admin_kb())
    await cb.answer()


# ---- выдать / отобрать ----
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


# ---- всем ----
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
    await message.answer(f"✅ Начислено по {fmt(a)} 🪙 для {len(users)} пользователей.", reply_markup=admin_kb())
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
    await message.answer(f"✅ Списано до {fmt(a)} 🪙 у {len(users)} пользователей.", reply_markup=admin_kb())
    spawn(mass_send(users, f"🪓 Администрация списала с баланса до {fmt(a)} 🪙"))


# ---- бан / разбан ----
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


# ---- рассылка ----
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
    await message.answer("📝 <b>Предпросмотр:</b>", reply_markup=None)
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


# ---- создание промокода ----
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


# ---- баланс / профиль ----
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
    await message.answer(
        f"📊 <b>Профиль игрока</b>\n\n👤 {uname}\n🆔 <code>{t}</code>\n📅 Регистрация: {reg}\n\n"
        f"🪙 Баланс: <b>{fmt(info['balance'])}</b>\n🎲 Поставлено всего: <b>{fmt(info['spent'])}</b>\n"
        f"🚦 Статус: {status}",
        reply_markup=admin_kb())


# ---- выдать админку ----
@admin_router.callback_query(F.data == "admin_grant")
async def admin_grant(cb: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(GrantAdmin.target_id)
    await safe_edit(cb.message, "👑 ID/username нового админа:", cancel_kb())
    await cb.answer()


@admin_router.message(GrantAdmin.target_id, F.text)
async def admin_grant_input(message: types.Message, state: FSMContext):
    t = await find_user_id(message.text)
    if not t:
        return await message.answer("❌ Не найден в базе (пользователь должен запустить бота).",
                                    reply_markup=cancel_kb())
    await state.clear()
    async with db_pool.acquire() as c:
        await c.execute("INSERT INTO admins (user_id) VALUES ($1) ON CONFLICT DO NOTHING", t)
    await message.answer(f"✅ <code>{t}</code> теперь админ!", reply_markup=admin_kb())


# ---- снос БД ----
@admin_router.callback_query(F.data == "admin_wipe_db")
async def admin_wipe_db(cb: types.CallbackQuery):
    b = InlineKeyboardBuilder()
    b.button(text="⚠️ ДА, СНЕСТИ ВСЁ", callback_data="admin_wipe_db_confirm")
    b.button(text="❌ Отмена", callback_data="admin_panel")
    b.adjust(1)
    await safe_edit(cb.message, "💣 <b>ВНИМАНИЕ!</b>\n\nВсе данные (игроки, балансы, промокоды) будут удалены. Ты уверен?",
                    b.as_markup())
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
    """Старые/удалённые кнопки (квесты, ракета и т.д.) и админ-кнопки у не-админов."""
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


# ======================= WEB API ДЛЯ MINI APP =======================
class ApiError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_init_data(init_data: str) -> Optional[dict]:
    """Проверка подписи Telegram WebApp initData. Возвращает dict пользователя или None."""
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


def api_route(fn):
    async def wrapper(request: web.Request):
        user = validate_init_data(request.headers.get("X-Init-Data", ""))
        if not user:
            return web.json_response({"error": "auth"}, status=401)
        uid = int(user["id"])
        mark_online(uid)
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        try:
            row = await touch_user(uid, user.get("username"))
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
        "online": online_count(),
        "total": await get_total_users_count(),
    }


async def api_ping(uid: int, body: dict):
    """Лёгкий «пульс»: держит пользователя онлайн и отдаёт счётчики."""
    return {"online": online_count(), "total": await get_total_users_count(),
            "balance": await get_balance(uid)}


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


async def index_page(request: web.Request):
    if INDEX_FILE.exists():
        return web.FileResponse(INDEX_FILE, headers={"Cache-Control": "no-cache"})
    return web.Response(text="OK")


def build_web_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", index_page)
    app.router.add_get("/healthcheck", healthcheck)
    for name, fn in (("me", api_me), ("ping", api_ping), ("instant", api_instant), ("mines/state", api_mines_state),
                     ("mines/start", api_mines_start), ("mines/open", api_mines_open),
                     ("mines/cashout", api_mines_cashout), ("top", api_top), ("promo", api_promo)):
        app.router.add_post(f"/api/{name}", api_route(fn))
    return app


# ======================= MAIN =======================
async def main():
    await start_web_server()
    log.info("Подключение к БД...")
    await init_db()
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
