import datetime
from typing import Dict, List, Optional, Tuple
from supabase import create_client, Client
from config import SUPABASE_URL, SUPABASE_KEY, INITIAL_OWNER_IDS, INITIAL_ADMIN_IDS
from kpi_calc import build_default_kpi_config

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

TABLE_NAME = "transactions"
SETTINGS_TABLE = "user_settings"
USERS_TABLE = "users"
MESSAGES_TABLE = "user_messages"
KPI_SETTINGS_TABLE = "kpi_settings"
KPI_CALCS_TABLE = "kpi_calculations"

VALID_ROLES = {"user", "admin", "owner"}
TASHKENT_TZ = datetime.timezone(datetime.timedelta(hours=5))


def now_utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def get_next_month(month_str: str) -> str:
    """Превращает '2026-12' -> '2027-01'."""
    year, month = map(int, month_str.split("-"))
    if month == 12:
        return f"{year + 1}-01"
    return f"{year}-{month + 1:02d}"


def _clean_text(value: Optional[str]) -> str:
    return (value or "").strip()


def _default_role_for(user_id: int) -> str:
    if user_id in INITIAL_OWNER_IDS:
        return "owner"
    if user_id in INITIAL_ADMIN_IDS:
        return "admin"
    return "user"


# --- Пользователи и роли (public.users) ---
def upsert_user(
    user_id: int,
    username: Optional[str] = "",
    first_name: Optional[str] = "",
    last_name: Optional[str] = "",
) -> Tuple[bool, str]:
    uname = _clean_text(username)
    fname = _clean_text(first_name)
    lname = _clean_text(last_name)
    now_iso = now_utc_iso()

    resp = (
        supabase.table(USERS_TABLE)
        .select("user_id, role")
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if resp.data:
        existing_role = resp.data[0].get("role") or "user"
        supabase.table(USERS_TABLE).update(
            {
                "username": uname,
                "first_name": fname,
                "last_name": lname,
                "last_seen_at": now_iso,
            }
        ).eq("user_id", user_id).execute()
        return False, existing_role

    default_role = _default_role_for(user_id)
    supabase.table(USERS_TABLE).insert(
        {
            "user_id": user_id,
            "username": uname,
            "first_name": fname,
            "last_name": lname,
            "role": default_role,
            "started_at": now_iso,
            "last_seen_at": now_iso,
        }
    ).execute()
    return True, default_role


def get_user_role(user_id: int) -> str:
    resp = (
        supabase.table(USERS_TABLE)
        .select("role")
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if resp.data and resp.data[0].get("role"):
        return resp.data[0]["role"]
    return _default_role_for(user_id)


def get_user_record(user_id: int) -> Optional[dict]:
    resp = (
        supabase.table(USERS_TABLE)
        .select("user_id, username, first_name, last_name, role")
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    return resp.data[0] if resp.data else None


def is_owner_role(user_id: int) -> bool:
    return get_user_role(user_id) == "owner"


def is_admin(user_id: int) -> bool:
    return get_user_role(user_id) in {"admin", "owner"}


def get_staff_rows() -> List[dict]:
    resp = (
        supabase.table(USERS_TABLE)
        .select("user_id, role")
        .in_("role", ["admin", "owner"])
        .execute()
    )
    return resp.data or []


def get_admin_ids() -> List[int]:
    return [int(r["user_id"]) for r in get_staff_rows()]


def set_user_role(target_user_id: int, new_role: str) -> Optional[dict]:
    if new_role not in VALID_ROLES:
        raise ValueError(f"Недопустимая роль: {new_role}")
    resp = (
        supabase.table(USERS_TABLE)
        .update({"role": new_role})
        .eq("user_id", target_user_id)
        .execute()
    )
    return resp.data[0] if resp.data else None


def get_users_map(user_ids: List[int]) -> Dict[int, dict]:
    unique_ids = list({int(uid) for uid in user_ids})
    if not unique_ids:
        return {}
    resp = (
        supabase.table(USERS_TABLE)
        .select("user_id, username, first_name, last_name, role")
        .in_("user_id", unique_ids)
        .execute()
    )
    return {int(r["user_id"]): r for r in (resp.data or [])}


def _count_rows(table_name: str, filters: Optional[List[Tuple[str, str, object]]] = None) -> int:
    q = supabase.table(table_name).select("id", count="exact")
    for op, col, val in filters or []:
        if op == "eq":
            q = q.eq(col, val)
        elif op == "gte":
            q = q.gte(col, val)
    resp = q.limit(1).execute()
    if resp.count is not None:
        return int(resp.count)
    return len(resp.data or [])


def _count_users(filters: Optional[List[Tuple[str, str, object]]] = None) -> int:
    q = supabase.table(USERS_TABLE).select("user_id", count="exact")
    for op, col, val in filters or []:
        if op == "eq":
            q = q.eq(col, val)
        elif op == "gte":
            q = q.gte(col, val)
    resp = q.limit(1).execute()
    if resp.count is not None:
        return int(resp.count)
    return len(resp.data or [])


# --- KPI настройки и история расчётов (/premium) ---
def get_kpi_config(kpi_role: str = "specialist") -> Tuple[dict, bool]:
    """
    Загружает ставки и пороги из public.kpi_settings.
    Возвращает (config_dict, from_db).
    Если таблица ещё не создана в Supabase — использует встроенные ставки из kpi_calc.py.
    """
    role_key = kpi_role if kpi_role in {"specialist", "senior"} else "specialist"
    try:
        resp = (
            supabase.table(KPI_SETTINGS_TABLE)
            .select("*")
            .eq("kpi_role", role_key)
            .limit(1)
            .execute()
        )
        if resp.data:
            r = resp.data[0]
            return {
                "kpi_role": role_key,
                "hourly_rate": float(r["hourly_rate"]),
                "fp_coeff": float(r["fp_coeff"]),
                "tax_rate": float(r["tax_rate"]),
                "compliance_bonus_rate": float(r["compliance_bonus_rate"]),
                "shift_hours": float(r["shift_hours"]),
                "payout_scale": tuple(float(x) for x in r["payout_scale"]),
                "aht": {
                    "weight": float(r["aht_weight"]),
                    "levels": tuple(float(x) for x in r["aht_levels"]),
                    "lower_is_better": True,
                },
                "csi": {
                    "weight": float(r["csi_weight"]),
                    "levels": tuple(float(x) for x in r["csi_levels"]),
                    "lower_is_better": False,
                },
                "grad": {
                    "weight": float(r["grad_weight"]),
                    "levels": tuple(float(x) for x in r["grad_levels"]),
                    "lower_is_better": False,
                },
            }, True
    except Exception as exc:
        print(f"[KPI CONFIG FALLBACK] Используются встроенные ставки ({exc})")
    return build_default_kpi_config(role_key), False


def save_kpi_calculation(
    user_id: int,
    period_month: str,
    period_half: int,
    is_full: bool,
    period_days: Optional[int],
    rest_days: Optional[int],
    aht_input: str,
    csi: float,
    grad: float,
    has_compliance_bonus: bool,
    result: dict,
    adherence: Optional[float] = None,
) -> Optional[dict]:
    payload = {
        "user_id": user_id,
        "period_month": period_month,
        "period_half": int(period_half),
        "kpi_role": result["kpi_role"],
        "is_full": bool(is_full),
        "period_days": int(period_days) if period_days is not None else None,
        "rest_days": int(rest_days) if rest_days is not None else None,
        "hours": float(result["hours"]),
        "aht_input": aht_input,
        "aht_sec": int(result["aht_sec"]),
        "csi": float(csi),
        "grad": float(grad),
        "has_compliance_bonus": bool(has_compliance_bonus),
        "adherence": float(adherence) if adherence is not None else None,
        "adherence_coeff": float(result.get("adherence_coeff", 1.0)),
        "fp_total": float(result["fp_total"]),
        "p_kpi1": float(result["p_kpi1"]),
        "p_kpi2": float(result["p_kpi2"]),
        "p_kpi3": float(result["p_kpi3"]),
        "bonus_kpi1": int(result["bonus_kpi1"]),
        "bonus_kpi2": int(result["bonus_kpi2"]),
        "bonus_kpi3": int(result["bonus_kpi3"]),
        "kpi_bonus_total": int(result["kpi_bonus_total"]),
        "kpi_pct_total": float(result["kpi_pct_total"]),
        "compliance_bonus": float(result["compliance_bonus"]),
        "bonus_gross": int(result["bonus_gross"]),
        "bonus_pct_final": float(result["bonus_pct_final"]),
        "bonus_net": int(result["bonus_net"]),
    }
    try:
        resp = supabase.table(KPI_CALCS_TABLE).insert(payload).execute()
        return resp.data[0] if resp.data else payload
    except Exception as exc:
        # Фоллбек, если в Supabase ещё не добавлены колонки adherence / adherence_coeff
        fallback_payload = {k: v for k, v in payload.items() if k not in {"adherence", "adherence_coeff"}}
        try:
            resp = supabase.table(KPI_CALCS_TABLE).insert(fallback_payload).execute()
            return resp.data[0] if resp.data else fallback_payload
        except Exception as exc2:
            print(f"[KPI SAVE ERROR] Не удалось сохранить в kpi_calculations: {exc} / {exc2}")
            return None


def get_recent_kpi_calculations(user_id: int, limit: int = 5) -> List[dict]:
    try:
        resp = (
            supabase.table(KPI_CALCS_TABLE)
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


# --- Логи (public.user_messages) ---
def log_message(
    user_id: int,
    message_kind: str,
    content: str,
    username: Optional[str] = "",
    event: str = "",
) -> None:
    try:
        supabase.table(MESSAGES_TABLE).insert(
            {
                "user_id": user_id,
                "username": _clean_text(username),
                "message_kind": message_kind,
                "event": event,
                "content": (content or "")[:2000],
            }
        ).execute()
    except Exception as exc:
        print(f"[LOG ERROR] Не удалось записать в user_messages: {exc}")


# --- Активный месяц (public.user_settings) ---
def get_active_month(user_id: int) -> str:
    resp = (
        supabase.table(SETTINGS_TABLE)
        .select("active_month")
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if resp.data and resp.data[0].get("active_month"):
        return resp.data[0]["active_month"]
    return datetime.datetime.now(TASHKENT_TZ).strftime("%Y-%m")


def set_active_month(user_id: int, month_str: str) -> str:
    payload = {
        "user_id": user_id,
        "active_month": month_str,
        "updated_at": now_utc_iso(),
    }
    supabase.table(SETTINGS_TABLE).upsert(payload).execute()
    return month_str


def start_new_month(user_id: int) -> Tuple[str, str]:
    old_month = get_active_month(user_id)
    new_month = get_next_month(old_month)
    set_active_month(user_id, new_month)
    return old_month, new_month


def get_current_period(user_id: int) -> Tuple[str, int]:
    """Возвращает (активный_YYYY-MM, половина_месяца: 1 для 1-15, 2 для 16-30/31)."""
    active_month = get_active_month(user_id)
    now = datetime.datetime.now(TASHKENT_TZ)
    half = 1 if now.day <= 15 else 2
    return active_month, half


# --- Транзакции (public.transactions) ---
def add_transaction(
    user_id: int,
    tx_type: str,
    category: str,
    amount: int,
    period_month: str,
    period_half: int,
    comment: str = "",
) -> dict:
    payload = {
        "user_id": user_id,
        "type": tx_type,
        "category": category,
        "amount": amount,
        "comment": comment,
        "period_month": period_month,
        "period_half": period_half,
    }
    resp = supabase.table(TABLE_NAME).insert(payload).execute()
    return resp.data[0] if resp.data else payload


def get_period_summary(user_id: int, period_month: str, period_half: int) -> dict:
    resp = (
        supabase.table(TABLE_NAME)
        .select("type, category, amount")
        .eq("user_id", user_id)
        .eq("period_month", period_month)
        .eq("period_half", period_half)
        .execute()
    )
    rows = resp.data or []
    income = 0
    expense = 0
    income_by_cat: Dict[str, int] = {}
    expense_by_cat: Dict[str, int] = {}

    for r in rows:
        amt = int(r["amount"])
        cat = r["category"]
        if r["type"] == "income":
            income += amt
            income_by_cat[cat] = income_by_cat.get(cat, 0) + amt
        else:
            expense += amt
            expense_by_cat[cat] = expense_by_cat.get(cat, 0) + amt

    return {
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "income_by_cat": sorted(income_by_cat.items(), key=lambda x: x[1], reverse=True),
        "expense_by_cat": sorted(expense_by_cat.items(), key=lambda x: x[1], reverse=True),
    }


def get_month_summary(user_id: int, period_month: str) -> dict:
    p1 = get_period_summary(user_id, period_month, 1)
    p2 = get_period_summary(user_id, period_month, 2)
    total_income = p1["income"] + p2["income"]
    total_expense = p1["expense"] + p2["expense"]
    return {
        "month": period_month,
        "p1": p1,
        "p2": p2,
        "total_income": total_income,
        "total_expense": total_expense,
        "total_balance": total_income - total_expense,
    }


def get_recent_transactions(user_id: int, limit: int = 5) -> List[dict]:
    resp = (
        supabase.table(TABLE_NAME)
        .select("*")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return resp.data or []


def delete_transaction(user_id: int, tx_id: int) -> Optional[dict]:
    resp = (
        supabase.table(TABLE_NAME)
        .delete()
        .eq("id", tx_id)
        .eq("user_id", user_id)
        .execute()
    )
    if resp.data:
        return resp.data[0]
    return None


# --- Очистка (/clear) строго для конкретного user_id ---
def get_user_months_breakdown(user_id: int) -> Dict[str, dict]:
    all_rows: List[dict] = []
    chunk = 1000
    offset = 0
    while True:
        resp = (
            supabase.table(TABLE_NAME)
            .select("period_month, period_half, type, amount")
            .eq("user_id", user_id)
            .range(offset, offset + chunk - 1)
            .execute()
        )
        batch = resp.data or []
        all_rows.extend(batch)
        if len(batch) < chunk:
            break
        offset += chunk

    breakdown: Dict[str, dict] = {}
    for r in all_rows:
        m = r["period_month"]
        h = int(r["period_half"])
        amt = int(r["amount"])
        if m not in breakdown:
            breakdown[m] = {
                "total_cnt": 0,
                "total_inc": 0,
                "total_exp": 0,
                "p1_cnt": 0,
                "p1_inc": 0,
                "p1_exp": 0,
                "p2_cnt": 0,
                "p2_inc": 0,
                "p2_exp": 0,
            }
        b = breakdown[m]
        b["total_cnt"] += 1
        prefix = "p1" if h == 1 else "p2"
        b[f"{prefix}_cnt"] += 1
        if r["type"] == "income":
            b["total_inc"] += amt
            b[f"{prefix}_inc"] += amt
        else:
            b["total_exp"] += amt
            b[f"{prefix}_exp"] += amt

    return dict(sorted(breakdown.items(), key=lambda x: x[0], reverse=True))


def clear_user_transactions(
    user_id: int,
    period_month: str,
    target: str,
) -> int:
    q = supabase.table(TABLE_NAME).delete().eq("user_id", user_id)
    if period_month != "ALL":
        q = q.eq("period_month", period_month)
        if target in {"1", "2"}:
            q = q.eq("period_half", int(target))
    resp = q.execute()
    return len(resp.data or [])


# --- Функции для /admin ---
def get_admin_stats() -> dict:
    now_uz = datetime.datetime.now(TASHKENT_TZ)
    start_today_uz = now_uz.replace(hour=0, minute=0, second=0, microsecond=0)
    start_today_utc = start_today_uz.astimezone(datetime.timezone.utc).isoformat()
    seven_days_utc = (now_uz - datetime.timedelta(days=7)).astimezone(datetime.timezone.utc).isoformat()

    try:
        kpi_count = _count_rows(KPI_CALCS_TABLE)
    except Exception:
        kpi_count = 0

    return {
        "total_users": _count_users(),
        "total_owners": _count_users([("eq", "role", "owner")]),
        "total_admins": _count_users([("eq", "role", "admin")]),
        "active_today": _count_users([("gte", "last_seen_at", start_today_utc)]),
        "active_7d": _count_users([("gte", "last_seen_at", seven_days_utc)]),
        "total_txs": _count_rows(TABLE_NAME),
        "income_txs": _count_rows(TABLE_NAME, [("eq", "type", "income")]),
        "expense_txs": _count_rows(TABLE_NAME, [("eq", "type", "expense")]),
        "kpi_calcs": kpi_count,
        "total_logs": _count_rows(MESSAGES_TABLE),
        "user_msgs": _count_rows(MESSAGES_TABLE, [("eq", "message_kind", "user_message")]),
        "sys_msgs": _count_rows(MESSAGES_TABLE, [("eq", "message_kind", "system_message")]),
    }


def get_admin_users_page(page: int = 0, page_size: int = 8) -> Tuple[List[dict], int]:
    total = _count_users()
    start = page * page_size
    end = start + page_size - 1
    resp = (
        supabase.table(USERS_TABLE)
        .select("user_id, username, first_name, last_name, role, started_at, last_seen_at")
        .order("last_seen_at", desc=True)
        .range(start, end)
        .execute()
    )
    users = resp.data or []
    for u in users:
        uid = int(u["user_id"])
        u["tx_count"] = _count_rows(TABLE_NAME, [("eq", "user_id", uid)])
    return users, total


def get_admin_watch_page(page: int = 0, page_size: int = 10) -> Tuple[List[dict], Dict[int, dict], int]:
    total = _count_rows(TABLE_NAME)
    start = page * page_size
    end = start + page_size - 1
    resp = (
        supabase.table(TABLE_NAME)
        .select("*")
        .order("created_at", desc=True)
        .range(start, end)
        .execute()
    )
    rows = resp.data or []
    users_map = get_users_map([int(r["user_id"]) for r in rows])
    return rows, users_map, total


def get_admin_logs_page(
    page: int = 0,
    page_size: int = 10,
    kind_filter: str = "all",
) -> Tuple[List[dict], Dict[int, dict], int]:
    filters = []
    if kind_filter in {"user_message", "system_message"}:
        filters.append(("eq", "message_kind", kind_filter))
    total = _count_rows(MESSAGES_TABLE, filters)

    start = page * page_size
    end = start + page_size - 1
    q = supabase.table(MESSAGES_TABLE).select("*")
    if kind_filter in {"user_message", "system_message"}:
        q = q.eq("message_kind", kind_filter)
    resp = q.order("created_at", desc=True).range(start, end).execute()
    rows = resp.data or []
    users_map = get_users_map([int(r["user_id"]) for r in rows])
    return rows, users_map, total
