-- Выполни этот скрипт в Supabase -> SQL Editor -> New query -> Run
-- Все команды безопасны и НЕ удаляют существующие данные.

-- 1. Таблица транзакций (доходы и расходы)
CREATE TABLE IF NOT EXISTS public.transactions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('income', 'expense')),
    category TEXT NOT NULL,
    amount BIGINT NOT NULL CHECK (amount > 0),
    comment TEXT DEFAULT '',
    period_month TEXT NOT NULL, -- Формат: YYYY-MM, например '2026-12'
    period_half SMALLINT NOT NULL CHECK (period_half IN (1, 2)), -- 1 (1-15: Зарплата + Премия KPI), 2 (16-31: Аванс + Премия KPI)
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_transactions_user_period
    ON public.transactions (user_id, period_month, period_half);

CREATE INDEX IF NOT EXISTS idx_transactions_created_at
    ON public.transactions (created_at DESC);

-- 2. Настройки пользователя (активный месяц)
CREATE TABLE IF NOT EXISTS public.user_settings (
    user_id BIGINT PRIMARY KEY,
    active_month TEXT NOT NULL, -- например '2026-12'
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Меню пользователей и ролей (user / admin / owner)
-- Чтобы сменить роль вручную: Table Editor -> users -> колонка role ('user' / 'admin' / 'owner')
CREATE TABLE IF NOT EXISTS public.users (
    user_id BIGINT PRIMARY KEY,
    username TEXT DEFAULT '',
    first_name TEXT DEFAULT '',
    last_name TEXT DEFAULT '',
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin', 'owner')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.users
    DROP CONSTRAINT IF EXISTS users_role_check;

ALTER TABLE public.users
    ADD CONSTRAINT users_role_check
    CHECK (role IN ('user', 'admin', 'owner'));

CREATE INDEX IF NOT EXISTS idx_users_role
    ON public.users (role);

CREATE INDEX IF NOT EXISTS idx_users_last_seen
    ON public.users (last_seen_at DESC);

-- 4. Логи сообщений пользователей и системных событий (user_message / system_message)
CREATE TABLE IF NOT EXISTS public.user_messages (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    username TEXT DEFAULT '',
    message_kind TEXT NOT NULL CHECK (message_kind IN ('user_message', 'system_message')),
    event TEXT DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_messages_created_at
    ON public.user_messages (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_user_messages_user_id
    ON public.user_messages (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_user_messages_kind
    ON public.user_messages (message_kind, created_at DESC);

-- 5. Настройки и пороги KPI для /premium (редактируются прямо в Table Editor)
CREATE TABLE IF NOT EXISTS public.kpi_settings (
    kpi_role TEXT PRIMARY KEY CHECK (kpi_role IN ('specialist', 'senior')),
    hourly_rate NUMERIC NOT NULL DEFAULT 28017,
    fp_coeff NUMERIC NOT NULL DEFAULT 0.5,
    tax_rate NUMERIC NOT NULL DEFAULT 0.12,
    compliance_bonus_rate NUMERIC NOT NULL DEFAULT 0.10,
    shift_hours NUMERIC NOT NULL DEFAULT 8,
    payout_scale JSONB NOT NULL DEFAULT '[60.0, 100.0, 150.0, 200.0]'::jsonb,
    aht_weight NUMERIC NOT NULL DEFAULT 0.30,
    aht_levels JSONB NOT NULL,
    csi_weight NUMERIC NOT NULL DEFAULT 0.30,
    csi_levels JSONB NOT NULL,
    grad_weight NUMERIC NOT NULL DEFAULT 0.40,
    grad_levels JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. История расчётов премии (/premium)
CREATE TABLE IF NOT EXISTS public.kpi_calculations (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    period_month TEXT NOT NULL,
    period_half SMALLINT NOT NULL CHECK (period_half IN (1, 2)),
    kpi_role TEXT NOT NULL CHECK (kpi_role IN ('specialist', 'senior')),
    is_full BOOLEAN NOT NULL DEFAULT FALSE,
    period_days SMALLINT,
    rest_days SMALLINT,
    hours NUMERIC NOT NULL,
    aht_input TEXT NOT NULL,
    aht_sec INTEGER NOT NULL,
    csi NUMERIC NOT NULL,
    grad NUMERIC NOT NULL,
    has_compliance_bonus BOOLEAN NOT NULL DEFAULT TRUE,
    adherence NUMERIC,
    adherence_coeff NUMERIC NOT NULL DEFAULT 1.0,
    fp_total NUMERIC NOT NULL,
    p_kpi1 NUMERIC NOT NULL,
    p_kpi2 NUMERIC NOT NULL,
    p_kpi3 NUMERIC NOT NULL,
    bonus_kpi1 BIGINT NOT NULL,
    bonus_kpi2 BIGINT NOT NULL,
    bonus_kpi3 BIGINT NOT NULL,
    kpi_bonus_total BIGINT NOT NULL,
    kpi_pct_total NUMERIC NOT NULL,
    compliance_bonus NUMERIC NOT NULL,
    bonus_gross BIGINT NOT NULL,
    bonus_pct_final NUMERIC NOT NULL,
    bonus_net BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.kpi_calculations
    ADD COLUMN IF NOT EXISTS adherence NUMERIC;

ALTER TABLE public.kpi_calculations
    ADD COLUMN IF NOT EXISTS adherence_coeff NUMERIC NOT NULL DEFAULT 1.0;

CREATE INDEX IF NOT EXISTS idx_kpi_calculations_user_created
    ON public.kpi_calculations (user_id, created_at DESC);

-- Включаем RLS на всех таблицах (бот работает через secret / service_role ключ)
ALTER TABLE public.transactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kpi_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.kpi_calculations ENABLE ROW LEVEL SECURITY;

-- Добавляем стартовые аккаунты (существующие роли НЕ перезаписываются)
INSERT INTO public.users (user_id, first_name, role)
VALUES
    (8476738296, 'Owner', 'owner'),
    (8775076007, 'Admin', 'admin')
ON CONFLICT (user_id) DO NOTHING;

-- Добавляем точные ставки и пороги KPI (существующие ручные правки НЕ перезаписываются)
INSERT INTO public.kpi_settings (
    kpi_role, hourly_rate, fp_coeff, tax_rate, compliance_bonus_rate, shift_hours,
    payout_scale, aht_weight, aht_levels, csi_weight, csi_levels, grad_weight, grad_levels
)
VALUES
    (
        'specialist', 28017, 0.5, 0.12, 0.10, 8,
        '[60.0, 100.0, 150.0, 200.0]'::jsonb,
        0.30, '[550, 455, 290, 270]'::jsonb,
        0.30, '[3.80, 3.90, 4.20, 4.30]'::jsonb,
        0.40, '[145.0, 147.0, 149.0, 150.0]'::jsonb
    ),
    (
        'senior', 28017, 0.5, 0.12, 0.10, 8,
        '[60.0, 100.0, 150.0, 200.0]'::jsonb,
        0.30, '[360, 310, 260, 210]'::jsonb,
        0.30, '[4.10, 4.20, 4.50, 4.60]'::jsonb,
        0.40, '[147.0, 148.0, 149.0, 150.0]'::jsonb
    )
ON CONFLICT (kpi_role) DO NOTHING;

-- ============================================================
-- 7. ПРЕДСТАВЛЕНИЯ (VIEWS) ДЛЯ ПОЛНОГО МОНИТОРИНГА В SUPABASE
-- Все представления безопасны, данные НЕ изменяют и НЕ удаляют.
-- После выполнения они появятся прямо в Table Editor -> Views!
-- ============================================================

-- 7.1. Общая сводка по боту (одна строка)
CREATE OR REPLACE VIEW public.v_bot_dashboard AS
SELECT
    (SELECT COUNT(*) FROM public.users) AS total_users,
    (SELECT COUNT(*) FROM public.users WHERE role = 'owner') AS owners,
    (SELECT COUNT(*) FROM public.users WHERE role = 'admin') AS admins,
    (SELECT COUNT(*) FROM public.users
        WHERE last_seen_at >= (date_trunc('day', NOW() AT TIME ZONE 'Asia/Tashkent') AT TIME ZONE 'Asia/Tashkent')) AS active_today,
    (SELECT COUNT(*) FROM public.users WHERE last_seen_at >= NOW() - INTERVAL '7 days') AS active_7d,
    (SELECT COUNT(*) FROM public.transactions) AS total_transactions,
    (SELECT COALESCE(SUM(amount), 0) FROM public.transactions WHERE type = 'income') AS total_income_sum,
    (SELECT COALESCE(SUM(amount), 0) FROM public.transactions WHERE type = 'expense') AS total_expense_sum,
    (SELECT COALESCE(SUM(CASE WHEN type = 'income' THEN amount ELSE -amount END), 0) FROM public.transactions) AS net_balance_sum,
    (SELECT COUNT(*) FROM public.kpi_calculations) AS total_kpi_calculations,
    (SELECT COUNT(*) FROM public.user_messages) AS total_logs,
    (SELECT COUNT(*) FROM public.user_messages WHERE message_kind = 'user_message') AS user_messages_count,
    (SELECT COUNT(*) FROM public.user_messages WHERE message_kind = 'system_message') AS system_messages_count;

-- 7.2. Активность каждого пользователя
CREATE OR REPLACE VIEW public.v_users_activity AS
SELECT
    u.user_id,
    NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '') AS full_name,
    u.username,
    u.role,
    us.active_month,
    COALESCE(tx.tx_count, 0) AS tx_count,
    COALESCE(tx.income_sum, 0) AS income_sum,
    COALESCE(tx.expense_sum, 0) AS expense_sum,
    COALESCE(tx.income_sum, 0) - COALESCE(tx.expense_sum, 0) AS balance_sum,
    COALESCE(kc.kpi_count, 0) AS kpi_count,
    COALESCE(um.msg_count, 0) AS user_msg_count,
    to_char(u.started_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS started_at_uz,
    to_char(u.last_seen_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS last_seen_uz,
    u.last_seen_at
FROM public.users u
LEFT JOIN public.user_settings us ON us.user_id = u.user_id
LEFT JOIN (
    SELECT
        user_id,
        COUNT(*) AS tx_count,
        SUM(CASE WHEN type = 'income' THEN amount ELSE 0 END) AS income_sum,
        SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END) AS expense_sum
    FROM public.transactions
    GROUP BY user_id
) tx ON tx.user_id = u.user_id
LEFT JOIN (
    SELECT user_id, COUNT(*) AS kpi_count
    FROM public.kpi_calculations
    GROUP BY user_id
) kc ON kc.user_id = u.user_id
LEFT JOIN (
    SELECT user_id, COUNT(*) AS msg_count
    FROM public.user_messages
    WHERE message_kind = 'user_message'
    GROUP BY user_id
) um ON um.user_id = u.user_id
ORDER BY u.last_seen_at DESC;

-- 7.3. Все операции (доходы и расходы) с данными пользователя
CREATE OR REPLACE VIEW public.v_all_transactions_detailed AS
SELECT
    t.id,
    to_char(t.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS created_at_uz,
    t.user_id,
    NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '') AS full_name,
    u.username,
    u.role,
    t.type,
    t.category,
    t.amount,
    t.comment,
    t.period_month,
    t.period_half,
    CASE WHEN t.period_half = 1 THEN '1-15 (Зарплата + KPI)' ELSE '16-31 (Аванс + KPI)' END AS period_label,
    t.created_at
FROM public.transactions t
LEFT JOIN public.users u ON u.user_id = t.user_id
ORDER BY t.created_at DESC;

-- 7.4. Все расчёты премии (/premium) с налогом 12% и Adherence
CREATE OR REPLACE VIEW public.v_kpi_calculations_detailed AS
SELECT
    k.id,
    to_char(k.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS created_at_uz,
    k.user_id,
    NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '') AS full_name,
    u.username,
    k.period_month,
    k.period_half,
    k.kpi_role,
    k.is_full,
    k.period_days,
    k.rest_days,
    k.hours,
    k.aht_input,
    k.csi,
    k.grad,
    k.adherence,
    k.adherence_coeff,
    k.has_compliance_bonus,
    k.fp_total,
    k.p_kpi1,
    k.p_kpi2,
    k.p_kpi3,
    k.kpi_bonus_total,
    k.compliance_bonus,
    k.bonus_gross,
    (k.bonus_gross - k.bonus_net) AS tax_12_deducted,
    k.bonus_net,
    k.created_at
FROM public.kpi_calculations k
LEFT JOIN public.users u ON u.user_id = k.user_id
ORDER BY k.created_at DESC;

-- 7.5. Все логи сообщений (user_message / system_message) с данными пользователя
CREATE OR REPLACE VIEW public.v_all_logs_detailed AS
SELECT
    m.id,
    to_char(m.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS created_at_uz,
    m.user_id,
    NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '') AS full_name,
    COALESCE(NULLIF(m.username, ''), u.username) AS username,
    u.role,
    m.message_kind,
    m.event,
    m.content,
    m.created_at
FROM public.user_messages m
LEFT JOIN public.users u ON u.user_id = m.user_id
ORDER BY m.created_at DESC;

-- 7.6. Единая живая лента всех событий бота (сообщения + операции + расчёты KPI)
CREATE OR REPLACE VIEW public.v_live_feed AS
SELECT
    m.created_at,
    to_char(m.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS time_uz,
    m.user_id,
    COALESCE(NULLIF(m.username, ''), u.username, '') AS username,
    m.message_kind AS source_type,
    COALESCE(NULLIF(m.event, ''), m.message_kind) AS event_type,
    m.content AS details
FROM public.user_messages m
LEFT JOIN public.users u ON u.user_id = m.user_id

UNION ALL

SELECT
    t.created_at,
    to_char(t.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS time_uz,
    t.user_id,
    COALESCE(u.username, '') AS username,
    'transaction' AS source_type,
    t.type AS event_type,
    CONCAT(
        CASE WHEN t.type = 'income' THEN '+' ELSE '-' END,
        t.amount, ' сум — ', t.category,
        CASE WHEN COALESCE(t.comment, '') <> '' THEN ' (' || t.comment || ')' ELSE '' END,
        ' [', t.period_month, ', half ', t.period_half, ']'
    ) AS details
FROM public.transactions t
LEFT JOIN public.users u ON u.user_id = t.user_id

UNION ALL

SELECT
    k.created_at,
    to_char(k.created_at AT TIME ZONE 'Asia/Tashkent', 'YYYY-MM-DD HH24:MI:SS') AS time_uz,
    k.user_id,
    COALESCE(u.username, '') AS username,
    'kpi_calculation' AS source_type,
    k.kpi_role AS event_type,
    CONCAT(
        'AHT=', k.aht_input,
        ', CSI=', k.csi,
        ', ГРО=', k.grad,
        ', ч=', k.hours,
        CASE WHEN k.adherence IS NOT NULL THEN ', Adherence=' || k.adherence || '% (x' || k.adherence_coeff || ')' ELSE '' END,
        ' -> Gross ', k.bonus_gross, ' | Налог ', (k.bonus_gross - k.bonus_net), ' | Net ', k.bonus_net, ' сум'
    ) AS details
FROM public.kpi_calculations k
LEFT JOIN public.users u ON u.user_id = k.user_id
ORDER BY created_at DESC;


-- Включаем security_invoker, чтобы Views уважали RLS (убирает красный значок UNRESTRICTED)
ALTER VIEW public.v_bot_dashboard SET (security_invoker = true);
ALTER VIEW public.v_users_activity SET (security_invoker = true);
ALTER VIEW public.v_all_transactions_detailed SET (security_invoker = true);
ALTER VIEW public.v_kpi_calculations_detailed SET (security_invoker = true);
ALTER VIEW public.v_all_logs_detailed SET (security_invoker = true);
ALTER VIEW public.v_live_feed SET (security_invoker = true);

-- ============================================================
-- Полезные SQL-запросы для быстрой слежки (копируй и запускай в SQL Editor):
--
-- 1) Общая сводка по боту:
--    SELECT * FROM public.v_bot_dashboard;
--
-- 2) Живая лента всего, что происходит (последние 50 событий):
--    SELECT time_uz, user_id, username, source_type, event_type, details
--    FROM public.v_live_feed
--    LIMIT 50;
--
-- 3) Все пользователи и их статистика:
--    SELECT * FROM public.v_users_activity;
--
-- 4) Все операции за сегодня (по Ташкенту):
--    SELECT * FROM public.v_all_transactions_detailed
--    WHERE created_at >= (date_trunc('day', NOW() AT TIME ZONE 'Asia/Tashkent') AT TIME ZONE 'Asia/Tashkent');
--
-- 5) Все расчёты премии KPI (с налогом 12% и Adherence):
--    SELECT * FROM public.v_kpi_calculations_detailed LIMIT 30;
--
-- 6) Подозрительные попытки доступа к /admin или /setrole:
--    SELECT * FROM public.v_all_logs_detailed
--    WHERE event IN ('unauthorized_admin', 'unauthorized_owner')
--    ORDER BY created_at DESC;
--
-- 7) Всё по конкретному пользователю (подставь нужный user_id):
--    SELECT time_uz, source_type, event_type, details
--    FROM public.v_live_feed
--    WHERE user_id = 8476738296
--    LIMIT 100;
--
-- 8) Управление ролями и ставками:
--    UPDATE public.users SET role = 'owner' WHERE user_id = 8476738296;
--    UPDATE public.users SET role = 'admin' WHERE user_id = 123456789;
--    UPDATE public.users SET role = 'user'  WHERE user_id = 123456789;
--    UPDATE public.kpi_settings SET hourly_rate = 30000, updated_at = NOW();
--    UPDATE public.kpi_settings SET tax_rate = 0.12, updated_at = NOW();
-- ============================================================
