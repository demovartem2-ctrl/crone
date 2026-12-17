-- Создание недостающих таблиц. Существующие данные не удаляет.
CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT PRIMARY KEY,
    username TEXT,
    balance BIGINT NOT NULL DEFAULT 1000,
    spent BIGINT NOT NULL DEFAULT 0,
    is_banned BOOLEAN NOT NULL DEFAULT FALSE,
    ban_until TIMESTAMPTZ,
    registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    streak INTEGER NOT NULL DEFAULT 0,
    last_daily TIMESTAMPTZ,
    ref_by BIGINT
);
ALTER TABLE users ADD COLUMN IF NOT EXISTS ref_by BIGINT;
CREATE INDEX IF NOT EXISTS users_username_idx ON users (LOWER(username));
CREATE INDEX IF NOT EXISTS users_ref_idx ON users (ref_by) WHERE ref_by IS NOT NULL;

CREATE TABLE IF NOT EXISTS mines_games (
    user_id BIGINT PRIMARY KEY,
    bet BIGINT NOT NULL,
    diff INTEGER NOT NULL,
    mines INTEGER[] NOT NULL,
    opened INTEGER[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS promocodes (
    code TEXT PRIMARY KEY,
    reward BIGINT NOT NULL,
    limit_uses INTEGER NOT NULL,
    current_uses INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS user_promo_uses (
    user_id BIGINT NOT NULL,
    code TEXT NOT NULL,
    PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS rocket_games (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    round_id TEXT NOT NULL,
    start_ms DOUBLE PRECISION NOT NULL,
    bet BIGINT NOT NULL CHECK (bet > 0),
    crash INTEGER NOT NULL CHECK (crash BETWEEN 97 AND 2000),
    status TEXT NOT NULL CHECK (status IN ('flying', 'cashout', 'crash')),
    settled INTEGER NOT NULL DEFAULT 0,
    payout BIGINT NOT NULL DEFAULT 0
);
-- Точка краша не должна читаться через публичный Supabase Data API.
ALTER TABLE rocket_games ENABLE ROW LEVEL SECURITY;
