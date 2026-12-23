from typing import Dict, List
from aiogram.types import (
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Доход"), KeyboardButton(text="➖ Расход")],
            [KeyboardButton(text="🏆 Премия KPI"), KeyboardButton(text="📊 Текущий период")],
            [KeyboardButton(text="📅 Итог за месяц"), KeyboardButton(text="🧾 Последние операции")],
            [KeyboardButton(text="🔄 Новый месяц"), KeyboardButton(text="🧹 Очистить")],
            [KeyboardButton(text="ℹ️ Как вводить")],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]]
    )


def income_type_kb(half: int) -> InlineKeyboardMarkup:
    """Кнопки типа дохода по периоду: 1–15 (Зарплата / Премия KPI), 16–31 (Аванс / Премия KPI)."""
    if half == 1:
        first_btn = InlineKeyboardButton(text="💼 Зарплата", callback_data="inc:cat:salary")
    else:
        first_btn = InlineKeyboardButton(text="💳 Аванс", callback_data="inc:cat:advance")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                first_btn,
                InlineKeyboardButton(text="🏆 Премия (KPI)", callback_data="inc:cat:kpi"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
        ]
    )


def delete_tx_kb(tx_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🗑 Удалить #{tx_id}", callback_data=f"del:{tx_id}")]
        ]
    )


def confirm_new_month_kb(new_month: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"✅ Да, начать {new_month}",
                    callback_data=f"confirm_new_month:{new_month}",
                ),
                InlineKeyboardButton(text="❌ Отмена", callback_data="cancel"),
            ]
        ]
    )


# --- Клавиатуры /premium ---
def premium_hours_mode_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Фулл", callback_data="prem:mode:full"),
                InlineKeyboardButton(text="❌ Нет", callback_data="prem:mode:custom"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
        ]
    )


def premium_period_kb(p1_days: int, p2_days: int, last_day: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"1–15 ({p1_days} дн. — Зарплата + KPI)",
                    callback_data="prem:half:1",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"16–{last_day} ({p2_days} дн. — Аванс + KPI)",
                    callback_data="prem:half:2",
                )
            ],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="prem:back:mode"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="cancel"),
            ],
        ]
    )


def premium_result_kb(
    kpi_role: str,
    has_compliance: bool,
    bonus_net: int,
    saved: bool = False,
    adherence_coeff: float = 1.0,
) -> InlineKeyboardMarkup:
    role_label = "👤 Роль: Specialist (→ Senior)" if kpi_role == "specialist" else "⭐ Роль: Senior (→ Specialist)"
    coeff_str = f"{adherence_coeff:.1f}".replace(".", ",")
    comp_label = f"✅ Соответствие (×{coeff_str}): ВКЛ" if has_compliance else "➖ Соответствие (×1,0): ВЫКЛ"

    rows: List[List[InlineKeyboardButton]] = []
    if saved:
        rows.append([InlineKeyboardButton(text="✅ Уже записано в Доход", callback_data="prem:saved")])
    elif bonus_net > 0:
        rows.append(
            [InlineKeyboardButton(text="💾 Записать в Доход (Премия KPI)", callback_data="prem:save:income")]
        )
    rows.append([InlineKeyboardButton(text=role_label, callback_data="prem:tog:role")])
    rows.append([InlineKeyboardButton(text=comp_label, callback_data="prem:tog:comp")])
    rows.append(
        [
            InlineKeyboardButton(text="🔄 Новый расчёт", callback_data="prem:restart"),
            InlineKeyboardButton(text="📜 История KPI", callback_data="prem:history"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def premium_dept_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏢 Сотрудник НЦО", callback_data="prem:dept:nco")],
            [InlineKeyboardButton(text="📞 Сотрудник линии (ОООК, ООВК)", callback_data="prem:dept:line")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
        ]
    )


def premium_line_role_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Новый сотрудник 2 (ОООК)", callback_data="prem:lrole:new2")],
            [InlineKeyboardButton(text="Новый сотрудник 3-4 (ОООК)", callback_data="prem:lrole:new34")],
            [InlineKeyboardButton(text="Специалист ГООК (ОООК)", callback_data="prem:lrole:gook")],
            [InlineKeyboardButton(text="Специалист ГООВК (ООВК)", callback_data="prem:lrole:goovk")],
            [InlineKeyboardButton(text="Старший специалист", callback_data="prem:lrole:senior_line")],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="prem:back:dept"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="cancel"),
            ],
        ]
    )


def premium_line_result_kb(
    has_compliance: bool,
    bonus_net: int,
    saved: bool = False,
    adherence_coeff: float = 1.0,
) -> InlineKeyboardMarkup:
    coeff_str = f"{adherence_coeff:.1f}".replace(".", ",")
    comp_label = f"✅ Соответствие (×{coeff_str}): ВКЛ" if has_compliance else "➖ Соответствие (×1,0): ВЫКЛ"

    rows: List[List[InlineKeyboardButton]] = []
    if saved:
        rows.append([InlineKeyboardButton(text="✅ Уже записано в Доход", callback_data="prem:saved")])
    elif bonus_net > 0:
        rows.append(
            [InlineKeyboardButton(text="💾 Записать в Доход (Премия KPI)", callback_data="prem:save:income")]
        )
    rows.append([InlineKeyboardButton(text=comp_label, callback_data="prem:tog:comp")])
    rows.append([InlineKeyboardButton(text="🔄 Новый расчёт", callback_data="prem:restart")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Клавиатуры /clear ---
def clear_months_kb(breakdown: Dict[str, dict]) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    for month, b in breakdown.items():
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"📅 {month} ({b['total_cnt']} зап.)",
                    callback_data=f"clear:month:{month}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🗑 Очистить ВСЁ (все месяцы)",
                callback_data="clear:ask:ALL:all",
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def clear_periods_kb(month: str, last_day: int, b: dict) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    if b["p1_cnt"] > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"1–15 (Зарплата + KPI) — {b['p1_cnt']} зап.",
                    callback_data=f"clear:ask:{month}:1",
                )
            ]
        )
    if b["p2_cnt"] > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"16–{last_day} (Аванс + KPI) — {b['p2_cnt']} зап.",
                    callback_data=f"clear:ask:{month}:2",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=f"🗑 Весь месяц {month} ({b['total_cnt']} зап.)",
                callback_data=f"clear:ask:{month}:all",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="clear:months"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def clear_confirm_kb(month: str, target: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, удалить",
                    callback_data=f"clear:do:{month}:{target}",
                ),
                InlineKeyboardButton(text="❌ Отмена", callback_data="cancel"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад к месяцам", callback_data="clear:months")],
        ]
    )


# --- Клавиатуры /admin ---
def admin_menu_kb(is_owner: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats"),
            InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users:0"),
        ],
        [
            InlineKeyboardButton(text="👁 Слежка", callback_data="admin:watch:0"),
            InlineKeyboardButton(text="📜 Логи", callback_data="admin:logs:all:0"),
        ],
    ]
    if is_owner:
        rows.append(
            [InlineKeyboardButton(text="👑 Управление ролями", callback_data="admin:roles:0")]
        )
    rows.append([InlineKeyboardButton(text="❌ Закрыть", callback_data="admin:close")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Обновить", callback_data="admin:stats"),
                InlineKeyboardButton(text="🔙 В админ-меню", callback_data="admin:menu"),
            ]
        ]
    )


def admin_users_kb(page: int, has_prev: bool, has_next: bool) -> InlineKeyboardMarkup:
    nav = []
    if has_prev:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin:users:{page - 1}"))
    nav.append(InlineKeyboardButton(text="🔄", callback_data=f"admin:users:{page}"))
    if has_next:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"admin:users:{page + 1}"))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            nav,
            [InlineKeyboardButton(text="🔙 В админ-меню", callback_data="admin:menu")],
        ]
    )


def admin_roles_kb(users: List[dict], page: int, has_prev: bool, has_next: bool) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    for u in users:
        uid = int(u["user_id"])
        role = u.get("role") or "user"
        if role == "owner":
            continue
        name = (u.get("first_name") or "").strip() or (u.get("username") or "").strip() or str(uid)
        short_name = name[:14]
        if role == "admin":
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"🛡 {short_name} ({uid}) → 👤 user",
                        callback_data=f"admin:sr:{uid}:u:{page}",
                    )
                ]
            )
        else:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"👤 {short_name} ({uid}) → 🛡 admin",
                        callback_data=f"admin:sr:{uid}:a:{page}",
                    )
                ]
            )

    nav = []
    if has_prev:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin:roles:{page - 1}"))
    nav.append(InlineKeyboardButton(text="🔄", callback_data=f"admin:roles:{page}"))
    if has_next:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"admin:roles:{page + 1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton(text="🔙 В админ-меню", callback_data="admin:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_watch_kb(page: int, has_prev: bool, has_next: bool) -> InlineKeyboardMarkup:
    nav = []
    if has_prev:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin:watch:{page - 1}"))
    nav.append(InlineKeyboardButton(text="🔄", callback_data=f"admin:watch:{page}"))
    if has_next:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"admin:watch:{page + 1}"))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            nav,
            [
                InlineKeyboardButton(text="📜 Логи сообщений", callback_data="admin:logs:all:0"),
                InlineKeyboardButton(text="🔙 В админ-меню", callback_data="admin:menu"),
            ],
        ]
    )


def admin_logs_kb(page: int, has_prev: bool, has_next: bool, kind_filter: str) -> InlineKeyboardMarkup:
    def label(code: str, title: str) -> str:
        return f"• {title}" if kind_filter == code else title

    filters_row = [
        InlineKeyboardButton(text=label("all", "Все"), callback_data="admin:logs:all:0"),
        InlineKeyboardButton(text=label("user_message", "User"), callback_data="admin:logs:user_message:0"),
        InlineKeyboardButton(text=label("system_message", "System"), callback_data="admin:logs:system_message:0"),
    ]
    nav = []
    if has_prev:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin:logs:{kind_filter}:{page - 1}"))
    nav.append(InlineKeyboardButton(text="🔄", callback_data=f"admin:logs:{kind_filter}:{page}"))
    if has_next:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"admin:logs:{kind_filter}:{page + 1}"))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            filters_row,
            nav,
            [
                InlineKeyboardButton(text="👁 Слежка", callback_data="admin:watch:0"),
                InlineKeyboardButton(text="🔙 В админ-меню", callback_data="admin:menu"),
            ],
        ]
    )
