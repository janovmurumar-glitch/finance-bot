import asyncio
import calendar
import datetime
import html
import re
from typing import Any, Awaitable, Callable, Dict, Optional

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    CallbackQuery,
    Message,
    TelegramObject,
)

from config import BOT_TOKEN
import database as db
import keyboards as kb
import kpi_calc

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

TASHKENT_TZ = datetime.timezone(datetime.timedelta(hours=5))

MENU_BUTTONS = {
    "➕ Доход",
    "➖ Расход",
    "🏆 Премия KPI",
    "📊 Текущий период",
    "📅 Итог за месяц",
    "🧾 Последние операции",
    "🔄 Новый месяц",
    "🧹 Очистить",
    "ℹ️ Как вводить",
}

ROLE_BADGES = {
    "owner": "👑 owner",
    "admin": "🛡 admin",
    "user": "👤 user",
}

INCOME_CATEGORY_MAP = {
    "salary": "Зарплата",
    "advance": "Аванс",
    "kpi": "Премия (KPI)",
}


class AddTxState(StatesGroup):
    entering_income = State()
    entering_expense = State()
    entering_expense_reason = State()


class PremiumState(StatesGroup):
    entering_aht = State()
    entering_csi = State()
    entering_grad = State()
    choosing_mode = State()
    choosing_period = State()
    entering_rest_days = State()
    entering_hours = State()
    entering_adherence = State()
    entering_line_prod = State()
    entering_line_grad = State()


def esc(value: object) -> str:
    return html.escape(str(value or ""))


def fmt_sum(value: float) -> str:
    return f"{int(round(value)):,}".replace(",", " ")


def fmt_num(value: float) -> str:
    v = round(float(value), 2)
    if v.is_integer():
        return str(int(v))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def fmt_dt_uz(iso_str: str) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(TASHKENT_TZ).strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(iso_str)[:16]


def fmt_role_badge(role: str) -> str:
    return ROLE_BADGES.get(role or "user", f"👤 {esc(role)}")


def fmt_user_label(user_id: int, user_info: dict = None) -> str:
    if not user_info:
        return f"ID <code>{user_id}</code>"
    name = f"{user_info.get('first_name', '')} {user_info.get('last_name', '')}".strip()
    uname = user_info.get("username", "")
    parts = []
    if name:
        parts.append(esc(name))
    if uname:
        parts.append(f"@{esc(uname)}")
    label = " ".join(parts) if parts else "Без имени"
    return f"{label} (<code>{user_id}</code>)"


def month_last_day(month_str: str) -> int:
    year, month = map(int, month_str.split("-"))
    return calendar.monthrange(year, month)[1]


def period_range_label(month_str: str, half: int) -> str:
    if int(half) == 1:
        return "1–15"
    return f"16–{month_last_day(month_str)}"


def period_days_count(month_str: str, half: int) -> int:
    if int(half) == 1:
        return 15
    return month_last_day(month_str) - 15


def period_title(month_str: str, half: int) -> str:
    rng = period_range_label(month_str, half)
    if int(half) == 1:
        return f"{rng} (Зарплата + Премия (KPI))"
    return f"{rng} (Аванс + Премия (KPI))"


def default_income_category(half: int) -> str:
    return "Зарплата" if int(half) == 1 else "Аванс"


def days_left_in_period(half: int) -> int:
    now = datetime.datetime.now(TASHKENT_TZ)
    if half == 1:
        return max(1, 15 - now.day + 1)
    last_day = calendar.monthrange(now.year, now.month)[1]
    return max(1, last_day - now.day + 1)


def parse_amount_and_text(text: Optional[str]):
    raw = (text or "").strip()
    match = re.match(r"^(\d{1,3}(?:\s\d{3})+|\d+)(?:\s+(.*))?$", raw)
    if not match:
        return None, ""
    amount_str = match.group(1).replace(" ", "")
    amount = int(amount_str)
    rest = (match.group(2) or "").strip()
    return amount, rest


def describe_message(message: Message) -> str:
    if message.text:
        return message.text
    if message.caption:
        return f"[медиа] {message.caption}"
    if message.photo:
        return "[фото]"
    if message.voice:
        return "[голосовое]"
    if message.document:
        return "[документ]"
    if message.sticker:
        return "[стикер]"
    return "[сообщение]"


# --- Команды Telegram по ролям ---
def get_user_commands():
    return [
        BotCommand(command="menu", description="Открыть главное меню"),
        BotCommand(command="premium", description="Рассчитать премию по KPI"),
        BotCommand(command="period", description="Сводка за текущий период"),
        BotCommand(command="month", description="Итог за активный месяц"),
        BotCommand(command="newmonth", description="Начать новый месяц с нуля"),
        BotCommand(command="recent", description="Последние операции"),
        BotCommand(command="clear", description="Очистить выбранный период или месяц"),
        BotCommand(command="commands", description="Список всех команд"),
        BotCommand(command="help", description="Как вводить доходы и расходы"),
    ]


def get_commands_for_role(role: str):
    cmds = get_user_commands()
    if role in {"admin", "owner"}:
        cmds.append(BotCommand(command="admin", description="Админ-панель и слежка"))
    if role == "owner":
        cmds.append(BotCommand(command="setrole", description="Выдать или снять права админа"))
    return cmds


async def sync_user_commands(user_id: int, role: str):
    try:
        await bot.set_my_commands(
            get_commands_for_role(role),
            scope=BotCommandScopeChat(chat_id=user_id),
        )
    except Exception:
        pass


async def setup_bot_commands():
    await bot.set_my_commands(get_user_commands(), scope=BotCommandScopeDefault())
    try:
        for row in db.get_staff_rows():
            await sync_user_commands(int(row["user_id"]), row.get("role") or "admin")
    except Exception as exc:
        print(f"[SETUP COMMANDS ERROR] {exc}")


# --- Middleware: регистрация всех пользователей и запись user_message / system_message ---
class TrackingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_user = None
        if isinstance(event, Message):
            tg_user = event.from_user
        elif isinstance(event, CallbackQuery):
            tg_user = event.from_user

        if tg_user and not tg_user.is_bot:
            try:
                is_new, _ = db.upsert_user(
                    user_id=tg_user.id,
                    username=tg_user.username,
                    first_name=tg_user.first_name,
                    last_name=tg_user.last_name,
                )
                if is_new:
                    full_name = f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip()
                    db.log_message(
                        user_id=tg_user.id,
                        username=tg_user.username,
                        message_kind="system_message",
                        event="new_user",
                        content=f"Новый пользователь запустил бота: {full_name or tg_user.id}",
                    )
            except Exception as exc:
                print(f"[USER TRACK ERROR] {exc}")

            if isinstance(event, Message):
                db.log_message(
                    user_id=tg_user.id,
                    username=tg_user.username,
                    message_kind="user_message",
                    event="command" if (event.text or "").startswith("/") else "message",
                    content=describe_message(event),
                )

        return await handler(event, data)


dp.message.outer_middleware(TrackingMiddleware())
dp.callback_query.outer_middleware(TrackingMiddleware())


# --- Управление активной панелью (удаление старой при переходе к новой) ---
ACTIVE_PANELS: Dict[int, int] = {}


async def safe_delete(message: Optional[Message]):
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


async def show_panel(
    chat_id: int,
    user_id: int,
    text: str,
    reply_markup=None,
    parse_mode: str = "HTML",
) -> Message:
    """Удаляет предыдущую открытую панель и отправляет новую."""
    old_msg_id = ACTIVE_PANELS.pop(user_id, None)
    if old_msg_id:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=old_msg_id)
        except Exception:
            pass
    sent = await bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
        parse_mode=parse_mode,
    )
    ACTIVE_PANELS[user_id] = sent.message_id
    return sent


async def safe_edit(message: Message, text: str, reply_markup=None):
    try:
        await message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


# --- Базовые команды ---
@dp.message(Command("start", "menu"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    role = db.get_user_role(message.from_user.id)
    await sync_user_commands(message.from_user.id, role)

    cmd_name = (message.text or "").split()[0].lower()
    if cmd_name == "/start":
        db.log_message(
            user_id=message.from_user.id,
            username=message.from_user.username,
            message_kind="system_message",
            event="bot_start",
            content="Пользователь нажал /start",
        )
    active_month, half = db.get_current_period(message.from_user.id)
    half_label = period_title(active_month, half)

    role_hint = ""
    if role == "owner":
        role_hint = "\n• /admin — админ-панель (👑 владелец)\n• /setrole — управление ролями админов"
    elif role == "admin":
        role_hint = "\n• /admin — админ-панель"

    await message.answer(
        f"💰 <b>Финансовый бот (Supabase)</b> готов к работе!\n"
        f"Активный месяц: <b>{active_month}</b>\n"
        f"Текущий период: <b>{half_label}</b>\n\n"
        "• <b>➕ Доход</b> — выбрать тип (Зарплата / Аванс / Премия KPI) и ввести сумму\n"
        "• <b>➖ Расход</b> — написать сумму и причину\n"
        "• <b>🏆 Премия KPI</b> (/premium) — рассчитать премию по AHT, CSI и ГРО\n\n"
        "Или пиши сразу в чат:\n"
        "<code>+4500000 зарплата</code>\n"
        "<code>+2500000 аванс</code>\n"
        "<code>+900000 премия</code>\n"
        f"<code>-45000 обед</code>{role_hint}",
        reply_markup=kb.main_menu_kb(),
        parse_mode="HTML",
    )


@dp.message(Command("commands"))
async def cmd_commands(message: Message, state: FSMContext):
    await state.clear()
    role = db.get_user_role(message.from_user.id)
    extra = ""
    if role in {"admin", "owner"}:
        extra += "\n/admin — админ-панель (статистика, пользователи, слежка, логи)"
    if role == "owner":
        extra += "\n/setrole &lt;ID&gt; &lt;admin|user&gt; — выдать или снять права админа"
    await message.answer(
        "<b>📋 Все команды бота:</b>\n\n"
        "/menu — открыть главное меню с кнопками\n"
        "/premium — рассчитать премию по KPI (AHT, CSI, ГРО)\n"
        "/period — сводка за текущий период\n"
        "/month — полный итог за активный месяц\n"
        "/newmonth — начать новый месяц с нуля (старые данные остаются в Supabase)\n"
        "/recent — последние 5 операций (с кнопкой удаления)\n"
        "/clear — выбрать месяц и период и очистить записи\n"
        "/commands — показать этот список команд\n"
        f"/help — инструкция по быстрому вводу текстом{extra}",
        parse_mode="HTML",
    )


@dp.message(Command("help"))
@dp.message(F.text == "ℹ️ Как вводить")
async def cmd_help(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "<b>Как пользоваться:</b>\n\n"
        "<b>Периоды выплат:</b>\n"
        "• <b>1–15</b>: Зарплата + Премия (KPI)\n"
        "• <b>16–30/31</b>: Аванс + Премия (KPI)\n\n"
        "• Нажми <b>➕ Доход</b> → выбери категорию (<i>Зарплата</i> / <i>Аванс</i> / <i>Премия (KPI)</i>) и введи сумму.\n"
        "• Нажми <b>➖ Расход</b> → напиши сумму и причину (например: <code>45000 обед</code>).\n"
        "• Нажми <b>🏆 Премия KPI</b> (/premium) → введи AHT, CSI, ГРО (Оценка) и режим работы (Фулл / Нет).\n\n"
        "<b>Или быстрый ввод прямо в чат:</b>\n"
        "• <code>+4500000 зарплата</code>\n"
        "• <code>+2500000 аванс</code>\n"
        "• <code>+750000 премия за KPI</code>\n"
        "• <code>-35000 такси на работу</code>\n\n"
        "Для очистки данных используй /clear или кнопку <b>🧹 Очистить</b>.",
        parse_mode="HTML",
    )


# --- Новый месяц (с сохранением истории в Supabase) ---
@dp.message(Command("newmonth"))
@dp.message(F.text == "🔄 Новый месяц")
async def ask_new_month(message: Message, state: FSMContext):
    await state.clear()
    old_month = db.get_active_month(message.from_user.id)
    new_month = db.get_next_month(old_month)
    await show_panel(
        message.chat.id,
        message.from_user.id,
        f"Сейчас активен месяц: <b>{old_month}</b>\n\n"
        f"Начать новый месяц <b>{new_month}</b> с нуля?\n"
        f"<i>Все старые записи за {old_month} останутся строго сохранёнными в Supabase.</i>",
        reply_markup=kb.confirm_new_month_kb(new_month),
    )


@dp.callback_query(F.data.startswith("confirm_new_month:"))
async def do_new_month(callback: CallbackQuery):
    old_month, new_month = db.start_new_month(callback.from_user.id)
    db.log_message(
        user_id=callback.from_user.id,
        username=callback.from_user.username,
        message_kind="system_message",
        event="new_month",
        content=f"Перешёл на новый месяц: {old_month} -> {new_month}",
    )
    await safe_edit(
        callback.message,
        f"✅ Готово! Открыт новый месяц: <b>{new_month}</b>\n"
        f"Баланс и периоды (1–15 / 16–{month_last_day(new_month)}) начаты с нуля.\n"
        f"Все данные за <b>{old_month}</b> сохранены в Supabase.",
    )
    await callback.answer()


# --- Отмена ---
@dp.callback_query(F.data == "cancel")
async def cancel_flow(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    ACTIVE_PANELS.pop(callback.from_user.id, None)
    await safe_delete(callback.message)
    await callback.answer("Закрыто")


# --- Доход (1–15: Зарплата / Премия KPI; 16–30/31: Аванс / Премия KPI) ---
@dp.message(F.text == "➕ Доход")
async def start_income_flow(message: Message, state: FSMContext):
    month, half = db.get_current_period(message.from_user.id)
    await state.set_state(AddTxState.entering_income)
    # income_category=None до нажатия кнопки: если пользователь сразу напишет "2500000 аванс", слово учтётся
    await state.update_data(income_category=None, period_month=month, period_half=half)
    await message.answer(
        f"📅 Период: <b>{month} | {period_title(month, half)}</b>\n\n"
        "Выберите тип дохода кнопкой ниже (или сразу напишите сумму):",
        reply_markup=kb.income_type_kb(half),
        parse_mode="HTML",
    )


@dp.callback_query(F.data.startswith("inc:cat:"))
async def pick_income_category(callback: CallbackQuery, state: FSMContext):
    cat_key = callback.data.split(":", 2)[2]
    category = INCOME_CATEGORY_MAP.get(cat_key)
    if not category:
        await callback.answer("Неизвестная категория", show_alert=True)
        return
    month, half = db.get_current_period(callback.from_user.id)
    await state.set_state(AddTxState.entering_income)
    await state.update_data(income_category=category, period_month=month, period_half=half)

    example = "950000" if cat_key == "kpi" else ("4500000" if cat_key == "salary" else "2500000")
    await safe_edit(
        callback.message,
        f"📅 Период: <b>{month} ({period_range_label(month, half)})</b>\n"
        f"Тип дохода: <b>{esc(category)}</b>\n\n"
        f"Введите сумму цифрами (например: <code>{example}</code> или <code>{example} комментарий</code>):",
        reply_markup=kb.cancel_kb(),
    )
    await callback.answer()


@dp.message(AddTxState.entering_income, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def save_income_flow(message: Message, state: FSMContext):
    amount, rest = parse_amount_and_text(message.text)
    if amount is None or amount <= 0:
        await message.answer(
            "Напишите сумму цифрами (например: <code>2500000</code>):",
            parse_mode="HTML",
            reply_markup=kb.cancel_kb(),
        )
        return

    data = await state.get_data()
    month, half = db.get_current_period(message.from_user.id)
    chosen_cat = data.get("income_category")

    if chosen_cat:
        category = chosen_cat
        comment = rest
    elif rest:
        parts = rest.split(" ", 1)
        category = parts[0].capitalize()
        comment = parts[1].strip() if len(parts) > 1 else ""
    else:
        category = default_income_category(half)
        comment = ""

    await state.clear()
    db.add_transaction(
        user_id=message.from_user.id,
        tx_type="income",
        category=category,
        amount=amount,
        period_month=month,
        period_half=half,
        comment=comment,
    )
    rng = period_range_label(month, half)
    comm_text = f" ({esc(comment)})" if comment else ""
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="income_added",
        content=f"Доход +{fmt_sum(amount)} сум — {category}" + (f" ({comment})" if comment else "") + f" [{month}, {rng}]",
    )
    await message.answer(
        f"✅ Сохранено в Supabase!\n"
        f"Период: <b>{month} ({rng})</b>\n"
        f"+{fmt_sum(amount)} сум — <b>{esc(category)}</b>{comm_text}",
        parse_mode="HTML",
    )


# --- Расход ---
@dp.message(F.text == "➖ Расход")
async def start_expense_flow(message: Message, state: FSMContext):
    await state.set_state(AddTxState.entering_expense)
    await message.answer(
        "Сколько потратили на сегодня и какая причина?\n"
        "Например: <code>45000 обед</code>",
        parse_mode="HTML",
        reply_markup=kb.cancel_kb(),
    )


@dp.message(AddTxState.entering_expense, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def save_expense_flow(message: Message, state: FSMContext):
    amount, rest = parse_amount_and_text(message.text)
    if amount is None or amount <= 0:
        await message.answer(
            "Напишите сумму и причину, например: <code>45000 обед</code>",
            parse_mode="HTML",
            reply_markup=kb.cancel_kb(),
        )
        return

    if not rest:
        await state.update_data(amount=amount)
        await state.set_state(AddTxState.entering_expense_reason)
        await message.answer(
            f"Сумма: <b>{fmt_sum(amount)} сум</b>\n"
            "Напишите причину (на что потратили):",
            parse_mode="HTML",
            reply_markup=kb.cancel_kb(),
        )
        return

    parts = rest.split(" ", 1)
    category = parts[0].capitalize()
    comment = parts[1].strip() if len(parts) > 1 else ""
    month, half = db.get_current_period(message.from_user.id)

    await state.clear()
    db.add_transaction(
        user_id=message.from_user.id,
        tx_type="expense",
        category=category,
        amount=amount,
        period_month=month,
        period_half=half,
        comment=comment,
    )
    rng = period_range_label(month, half)
    comm_text = f" ({esc(comment)})" if comment else ""
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="expense_added",
        content=f"Расход -{fmt_sum(amount)} сум — {category}" + (f" ({comment})" if comment else "") + f" [{month}, {rng}]",
    )
    await message.answer(
        f"💸 Сохранено в Supabase!\n"
        f"Период: <b>{month} ({rng})</b>\n"
        f"-{fmt_sum(amount)} сум — <b>{esc(category)}</b>{comm_text}",
        parse_mode="HTML",
    )


@dp.message(AddTxState.entering_expense_reason, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def save_expense_reason_flow(message: Message, state: FSMContext):
    reason = (message.text or "").strip()
    if not reason:
        await message.answer("Напишите причину (на что потратили):", reply_markup=kb.cancel_kb())
        return

    data = await state.get_data()
    amount = int(data["amount"])
    parts = reason.split(" ", 1)
    category = parts[0].capitalize()
    comment = parts[1].strip() if len(parts) > 1 else ""
    month, half = db.get_current_period(message.from_user.id)

    await state.clear()
    db.add_transaction(
        user_id=message.from_user.id,
        tx_type="expense",
        category=category,
        amount=amount,
        period_month=month,
        period_half=half,
        comment=comment,
    )
    rng = period_range_label(month, half)
    comm_text = f" ({esc(comment)})" if comment else ""
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="expense_added",
        content=f"Расход -{fmt_sum(amount)} сум — {category}" + (f" ({comment})" if comment else "") + f" [{month}, {rng}]",
    )
    await message.answer(
        f"💸 Сохранено в Supabase!\n"
        f"Период: <b>{month} ({rng})</b>\n"
        f"-{fmt_sum(amount)} сум — <b>{esc(category)}</b>{comm_text}",
        parse_mode="HTML",
    )


# --- Расчёт премии по KPI (/premium) ---
def render_premium_result(data: dict, res: dict, from_db: bool) -> str:
    month = data["period_month"]
    half = int(data["period_half"])
    rng = period_range_label(month, half)
    p_name = "Зарплата + Премия (KPI)" if half == 1 else "Аванс + Премия (KPI)"
    kpi_role_label = "Specialist" if res["kpi_role"] == "specialist" else "Senior"

    if data.get("is_full"):
        pd = int(data["period_days"])
        rd = int(data["rest_days"])
        wd = pd - rd
        shift_h = float(data.get("shift_hours", 8.0))
        work_line = f"Режим: <b>Фулл</b> ({pd} дн. − {rd} вых. = {wd} раб. дн. × {fmt_num(shift_h)} ч = <b>{fmt_num(res['hours'])} ч</b>)"
    else:
        work_line = f"Отработано часов: <b>{fmt_num(res['hours'])} ч</b>"

    adh_val = data.get("adherence")
    adh_coeff = float(res.get("adherence_coeff", 1.0))
    coeff_txt = f"{adh_coeff:.1f}".replace(".", ",")
    diff_sum = float(res.get("compliance_bonus", 0.0))
    sign_diff = "+" if diff_sum > 0 else ("−" if diff_sum < 0 else "")
    diff_str = f"{sign_diff}{fmt_sum(abs(diff_sum))} сум" if diff_sum != 0 else "0 сум"
    if adh_val is not None:
        if data.get("has_compliance_bonus", True):
            comp_line = (
                f"• Соответствие (Adherence) <code>{fmt_num(adh_val)}%</code> → "
                f"<b>×{coeff_txt}</b> ({esc(res.get('adherence_note', ''))}): <b>{diff_str}</b>\n"
            )
        else:
            comp_line = (
                f"• Соответствие (Adherence) <code>{fmt_num(adh_val)}%</code>: "
                f"<b>выкл (×1,0)</b>\n"
            )
    else:
        comp_line = (
            f"• Комплаенс (+{fmt_num(res['compliance_rate'] * 100)}%): <b>{fmt_sum(res['compliance_bonus'])} сум</b>\n"
            if data.get("has_compliance_bonus", True)
            else "• Комплаенс (+10%): <b>выкл</b>\n"
        )
    tax_pct = fmt_num(res["tax_rate"] * 100)
    src_note = "ставки из Supabase (kpi_settings)" if from_db else "встроенные ставки (запусти schema.sql для kpi_settings)"

    return (
        f"🏆 <b>Расчёт премии KPI</b>\n"
        f"Период: <b>{month} | {rng}</b> ({p_name})\n"
        f"Шкала: <b>{kpi_role_label}</b> | {work_line}\n"
        f"Фонд премии (ФП): <b>{fmt_sum(res['fp_total'])} сум</b> "
        f"<i>({fmt_num(res['fp_rate'])} сум/ч)</i>\n\n"
        f"<b>Показатели:</b>\n"
        f"• AHT <code>{esc(res['aht_formatted'])}</code> → <b>{res['p_kpi1']}%</b> = {fmt_sum(res['bonus_kpi1'])} сум\n"
        f"• CSI <code>{fmt_num(data['csi'])}</code> → <b>{res['p_kpi2']}%</b> = {fmt_sum(res['bonus_kpi2'])} сум\n"
        f"• ГРО <code>{fmt_num(data['grad'])}</code> → <b>{res['p_kpi3']}%</b> = {fmt_sum(res['bonus_kpi3'])} сум\n\n"
        f"Сумма KPI 1–3 ({res['kpi_pct_total']}%): <b>{fmt_sum(res['kpi_bonus_total'])} сум</b>\n"
        f"{comp_line}"
        f"━━━━━━━━━━━━━━━━\n"
        f"Gross (до налога, {res['bonus_pct_final']}%): <b>{fmt_sum(res['bonus_gross'])} сум</b>\n"
        f"• Налог (−{tax_pct}%): <b>−{fmt_sum(res['bonus_gross'] - res['bonus_net'])} сум</b>\n"
        f"💰 <b>На руки (Net, −{tax_pct}%): {fmt_sum(res['bonus_net'])} сум</b>\n\n"
        f"<i>Источник: {src_note}</i>"
    )


async def finalize_premium_calculation(
    target_message: Message,
    user_id: int,
    username: Optional[str],
    state: FSMContext,
    edit_mode: bool = False,
):
    data = await state.get_data()
    if data.get("dept") == "line":
        has_comp = bool(data.get("has_compliance_bonus", True))
        if data.get("is_full"):
            shift_hours = float(kpi_calc.SHIFT_HOURS)
            work_days = int(data["period_days"]) - int(data["rest_days"])
            hours = work_days * shift_hours
            await state.update_data(hours=hours, shift_hours=shift_hours)
        else:
            hours = float(data["hours"])

        adherence = data.get("adherence")
        res = kpi_calc.calculate_line_bonus_exact(
            hours=hours,
            productivity=float(data["line_prod"]),
            grad=float(data["grad"]),
            line_role=data.get("line_role", "gook"),
            adherence=float(adherence) if adherence is not None else None,
            has_compliance_bonus=has_comp,
        )
        await state.update_data(
            last_bonus_net=int(res["bonus_net"]),
            last_aht_formatted=f"Прод. {fmt_num(data['line_prod'])}",
            saved_to_income=False,
        )
        await state.set_state(None)

        month = data["period_month"]
        half = int(data["period_half"])
        rng = period_range_label(month, half)
        adh_coeff = float(res["adherence_coeff"])
        coeff_txt = f"{adh_coeff:.1f}".replace(".", ",")
        diff_sum = float(res["compliance_bonus"])
        sign_diff = "+" if diff_sum > 0 else ("−" if diff_sum < 0 else "")
        diff_str = f"{sign_diff}{fmt_sum(abs(diff_sum))} сум" if diff_sum != 0 else "0 сум"

        if data.get("is_full"):
            work_line = f"Режим: <b>Фулл</b> ({int(data['period_days']) - int(data['rest_days'])} дн. × 8 ч = <b>{fmt_num(hours)} ч</b>)"
        else:
            work_line = f"Отработано часов: <b>{fmt_num(hours)} ч</b>"

        adh_line = (
            f"• Соответствие (Adherence) <code>{fmt_num(adherence)}%</code> → <b>×{coeff_txt}</b> ({esc(res['adherence_note'])}): <b>{diff_str}</b>\n"
            if (adherence is not None and has_comp)
            else "• Соответствие (Adherence): <b>выкл (×1,0)</b>\n"
        )
        text = (
            f"🏆 <b>Расчёт премии KPI — Линия (ОООК, ООВК)</b>\n"
            f"Период: <b>{month} | {rng}</b>\n"
            f"Должность: <b>{esc(res['line_role_title'])}</b> | {work_line}\n"
            f"Фонд премии (ФП): <b>{fmt_sum(res['fp_total'])} сум</b> <i>({fmt_num(res['fp_rate'])} сум/ч)</i>\n\n"
            f"<b>Показатели (50% / 50%):</b>\n"
            f"• Продуктивность <code>{fmt_num(data['line_prod'])}</code> → <b>{res['p_prod']}%</b> = {fmt_sum(res['bonus_prod'])} сум\n"
            f"• ГРО (Градация) <code>{fmt_num(data['grad'])}</code> → <b>{res['p_grad']}%</b> = {fmt_sum(res['bonus_grad'])} сум\n\n"
            f"Сумма KPI ({res['kpi_pct_total']}%): <b>{fmt_sum(res['kpi_bonus_total'])} сум</b>\n"
            f"{adh_line}"
            f"━━━━━━━━━━━━━━━━\n"
            f"Gross (до налога, {res['bonus_pct_final']}%): <b>{fmt_sum(res['bonus_gross'])} сум</b>\n"
            f"• Налог (−12%): <b>−{fmt_sum(res['bonus_gross'] - res['bonus_net'])} сум</b>\n"
            f"💰 <b>На руки (Net, −12%): {fmt_sum(res['bonus_net'])} сум</b>"
        )
        markup = kb.premium_line_result_kb(has_comp, int(res["bonus_net"]), saved=False, adherence_coeff=adh_coeff)
        if edit_mode:
            await safe_edit(target_message, text, reply_markup=markup)
        else:
            await target_message.answer(text, reply_markup=markup, parse_mode="HTML")
        return

    kpi_role = data.get("kpi_role", "specialist")
    has_comp = bool(data.get("has_compliance_bonus", True))
    cfg, from_db = db.get_kpi_config(kpi_role)

    if data.get("is_full"):
        shift_hours = float(cfg.get("shift_hours", kpi_calc.SHIFT_HOURS))
        work_days = int(data["period_days"]) - int(data["rest_days"])
        hours = work_days * shift_hours
        await state.update_data(hours=hours, shift_hours=shift_hours)
        data["hours"] = hours
        data["shift_hours"] = shift_hours
    else:
        hours = float(data["hours"])

    adherence = data.get("adherence")
    res = kpi_calc.calculate_bonus_exact(
        hours=hours,
        aht=data["aht_input"],
        csi=float(data["csi"]),
        grad=float(data["grad"]),
        role=kpi_role,
        has_compliance_bonus=has_comp,
        adherence=float(adherence) if adherence is not None else None,
        kpi_config=cfg,
    )

    await state.update_data(
        last_bonus_net=int(res["bonus_net"]),
        last_aht_formatted=res["aht_formatted"],
        saved_to_income=False,
    )
    await state.set_state(None)

    db.save_kpi_calculation(
        user_id=user_id,
        period_month=data["period_month"],
        period_half=int(data["period_half"]),
        is_full=bool(data.get("is_full")),
        period_days=data.get("period_days"),
        rest_days=data.get("rest_days"),
        aht_input=res["aht_formatted"],
        csi=float(data["csi"]),
        grad=float(data["grad"]),
        has_compliance_bonus=has_comp,
        result=res,
        adherence=float(adherence) if adherence is not None else None,
    )
    db.log_message(
        user_id=user_id,
        username=username,
        message_kind="system_message",
        event="kpi_calculated",
        content=(
            f"KPI ({res['kpi_role']}, {data['period_month']} {period_range_label(data['period_month'], data['period_half'])}): "
            f"AHT={res['aht_formatted']}, CSI={data['csi']}, ГРО={data['grad']}, "
            f"часы={fmt_num(hours)}, Adherence={fmt_num(adherence) + '%' if adherence is not None else '—'} "
            f"(x{res.get('adherence_coeff', 1.0):.1f}) -> Net {fmt_sum(res['bonus_net'])} сум"
        ),
    )

    text = render_premium_result(data, res, from_db=from_db)
    markup = kb.premium_result_kb(
        kpi_role,
        has_comp,
        int(res["bonus_net"]),
        saved=False,
        adherence_coeff=float(res.get("adherence_coeff", 1.0)),
    )
    if edit_mode:
        await safe_edit(target_message, text, reply_markup=markup)
    else:
        await target_message.answer(text, reply_markup=markup, parse_mode="HTML")


async def start_premium_flow(message: Message, state: FSMContext, user_id: int):
    month, half = db.get_current_period(user_id)
    await state.clear()
    await state.update_data(
        period_month=month,
        period_half=half,
        kpi_role="specialist",
        has_compliance_bonus=True,
        saved_to_income=False,
    )
    await show_panel(
        message.chat.id,
        user_id,
        "🏆 <b>Расчёт премии по KPI</b>\n\n"
        "Выберите ваш отдел:",
        reply_markup=kb.premium_dept_kb(),
    )


@dp.message(Command("premium"))
@dp.message(F.text == "🏆 Премия KPI")
async def cmd_premium(message: Message, state: FSMContext):
    await start_premium_flow(message, state, message.from_user.id)


@dp.callback_query(F.data == "prem:dept:nco")
async def premium_choose_nco(callback: CallbackQuery, state: FSMContext):
    await state.update_data(dept="nco")
    await state.set_state(PremiumState.entering_aht)
    await safe_edit(
        callback.message,
        "🏢 <b>НЦО — Расчёт премии по KPI</b>\n\n"
        "<b>Шаг 1 из 5.</b> Введите ваш <b>AHT</b> (среднее время обработки):\n"
        "Формат: <code>ММ:СС</code>, <code>Ч:ММ:СС</code> или секунды.\n"
        "Например: <code>04:50</code>",
        reply_markup=kb.cancel_kb(),
    )
    await callback.answer()


@dp.callback_query(F.data == "prem:dept:line")
async def premium_choose_line(callback: CallbackQuery, state: FSMContext):
    await state.update_data(dept="line")
    await safe_edit(
        callback.message,
        "📞 <b>Линия (ОООК, ООВК)</b>\n\n"
        "Выберите вашу должность:",
        reply_markup=kb.premium_line_role_kb(),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("prem:lrole:"))
async def premium_choose_line_role(callback: CallbackQuery, state: FSMContext):
    line_role = callback.data.split(":", 2)[2]
    title = kpi_calc.LINE_THRESHOLDS[line_role]["title"]
    await state.update_data(dept="line", line_role=line_role)
    await state.set_state(PremiumState.entering_line_prod)
    await safe_edit(
        callback.message,
        f"📞 <b>{esc(title)}</b>\n\n"
        "<b>Шаг 1 из 3.</b> Введите вашу <b>Продуктивность</b> (например: <code>20.4</code>):",
        reply_markup=kb.cancel_kb(),
    )
    await callback.answer()


@dp.message(PremiumState.entering_line_prod, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_line_prod(message: Message, state: FSMContext):
    try:
        prod = kpi_calc.parse_float_input(message.text)
        if prod < 0 or prod > 200:
            raise ValueError("Продуктивность должна быть от 0 до 200 (например: 20.4).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(line_prod=prod)
    await state.set_state(PremiumState.entering_line_grad)
    await message.answer(
        f"✅ Продуктивность: <b>{fmt_num(prod)}</b>\n\n"
        "<b>Шаг 2 из 3.</b> Введите вашу <b>ГРО (Градацию)</b> (например: <code>145</code>):",
        reply_markup=kb.cancel_kb(),
        parse_mode="HTML",
    )


@dp.message(PremiumState.entering_line_grad, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_line_grad(message: Message, state: FSMContext):
    try:
        grad = kpi_calc.parse_float_input(message.text)
        if grad < 0 or grad > 300:
            raise ValueError("ГРО (Градация) должен быть от 0 до 300 (например: 145).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(grad=grad)
    await state.set_state(PremiumState.choosing_mode)
    await message.answer(
        f"✅ ГРО (Градация): <b>{fmt_num(grad)}</b>\n\n"
        "<b>Шаг 3 из 3.</b> Сколько работали в периоде — <b>Фулл?</b>",
        reply_markup=kb.premium_hours_mode_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "prem:back:dept")
async def premium_back_dept(callback: CallbackQuery, state: FSMContext):
    await state.set_state(None)
    await safe_edit(
        callback.message,
        "🏆 <b>Расчёт премии по KPI</b>\n\nВыберите ваш отдел:",
        reply_markup=kb.premium_dept_kb(),
    )
    await callback.answer()


@dp.callback_query(F.data == "prem:back:mode")
async def premium_back_mode(callback: CallbackQuery, state: FSMContext):
    await state.set_state(PremiumState.choosing_mode)
    await safe_edit(
        callback.message,
        "Сколько работали в периоде — <b>Фулл?</b>",
        reply_markup=kb.premium_hours_mode_kb(),
    )
    await callback.answer()


@dp.callback_query(F.data == "prem:restart")
async def cb_premium_restart(callback: CallbackQuery, state: FSMContext):
    await start_premium_flow(callback.message, state, callback.from_user.id)
    await callback.answer()


@dp.message(PremiumState.entering_aht, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_aht(message: Message, state: FSMContext):
    try:
        aht_sec = kpi_calc.parse_aht_to_sec(message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    aht_fmt = kpi_calc.format_sec_to_aht(aht_sec)
    await state.update_data(aht_input=aht_fmt, aht_sec=aht_sec)
    await state.set_state(PremiumState.entering_csi)
    await message.answer(
        f"✅ AHT: <b>{aht_fmt}</b> ({aht_sec} сек)\n\n"
        "<b>Шаг 2 из 5.</b> Введите ваш <b>CSI</b> (например: <code>4.15</code>):",
        reply_markup=kb.cancel_kb(),
        parse_mode="HTML",
    )


@dp.message(PremiumState.entering_csi, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_csi(message: Message, state: FSMContext):
    try:
        csi = kpi_calc.parse_float_input(message.text)
        if csi < 0 or csi > 5.0:
            raise ValueError("CSI должен быть от 0 до 5.0 (например: 4.15).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(csi=csi)
    await state.set_state(PremiumState.entering_grad)
    await message.answer(
        f"✅ CSI: <b>{fmt_num(csi)}</b>\n\n"
        "<b>Шаг 3 из 5.</b> Введите ваш <b>ГРО (Оценка)</b> (например: <code>148.5</code>):",
        reply_markup=kb.cancel_kb(),
        parse_mode="HTML",
    )


@dp.message(PremiumState.entering_grad, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_grad(message: Message, state: FSMContext):
    try:
        grad = kpi_calc.parse_float_input(message.text)
        if grad < 0 or grad > 300:
            raise ValueError("ГРО (Оценка) должен быть от 0 до 300 (например: 148.5).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(grad=grad)
    await state.set_state(PremiumState.choosing_mode)
    await message.answer(
        f"✅ ГРО (Оценка): <b>{fmt_num(grad)}</b>\n\n"
        "<b>Шаг 4 из 5.</b> Сколько работали в периоде — <b>Фулл?</b>",
        reply_markup=kb.premium_hours_mode_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "prem:mode:full")
async def premium_mode_full(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "grad" not in data:
        await callback.answer("Сначала запустите /premium", show_alert=True)
        return
    month = data.get("period_month") or db.get_active_month(callback.from_user.id)
    last_day = month_last_day(month)
    p1_days = period_days_count(month, 1)
    p2_days = period_days_count(month, 2)
    await state.update_data(is_full=True, period_month=month)
    await state.set_state(PremiumState.choosing_period)
    await safe_edit(
        callback.message,
        f"📅 Выберите период за <b>{month}</b>, чтобы точно посчитать рабочие дни и часы:",
        reply_markup=kb.premium_period_kb(p1_days, p2_days, last_day),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("prem:half:"))
async def premium_pick_period(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "grad" not in data:
        await callback.answer("Сначала запустите /premium", show_alert=True)
        return
    half = int(callback.data.split(":")[2])
    month = data.get("period_month") or db.get_active_month(callback.from_user.id)
    p_days = period_days_count(month, half)
    rng = period_range_label(month, half)
    await state.update_data(period_half=half, period_days=p_days, is_full=True)
    await state.set_state(PremiumState.entering_rest_days)
    await safe_edit(
        callback.message,
        f"📅 Период: <b>{month} | {rng}</b> (всего <b>{p_days} дн.</b>)\n\n"
        f"Сколько дней вы отдохнули (выходных) в этом периоде?\n"
        f"Введите число от <code>0</code> до <code>{p_days - 1}</code>:",
        reply_markup=kb.cancel_kb(),
    )
    await callback.answer()


@dp.message(PremiumState.entering_rest_days, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_rest_days(message: Message, state: FSMContext):
    data = await state.get_data()
    p_days = int(data["period_days"])
    raw = (message.text or "").strip()
    if not re.fullmatch(r"\d+", raw):
        await message.answer(
            f"⚠️ Введите целое число дней отдыха (от <code>0</code> до <code>{p_days - 1}</code>):",
            parse_mode="HTML",
            reply_markup=kb.cancel_kb(),
        )
        return
    rest_days = int(raw)
    if rest_days < 0 or rest_days >= p_days:
        await message.answer(
            f"⚠️ Дней отдыха должно быть от <code>0</code> до <code>{p_days - 1}</code> (в периоде всего {p_days} дн.):",
            parse_mode="HTML",
            reply_markup=kb.cancel_kb(),
        )
        return
    await state.update_data(rest_days=rest_days)
    await ask_adherence_step(message, state)


@dp.callback_query(F.data == "prem:mode:custom")
async def premium_mode_custom(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "grad" not in data:
        await callback.answer("Сначала запустите /premium", show_alert=True)
        return
    await state.update_data(is_full=False, period_days=None, rest_days=None)
    await state.set_state(PremiumState.entering_hours)
    await safe_edit(
        callback.message,
        "⌨️ Введите, сколько <b>часов</b> вы работали в периоде (например: <code>80</code> или <code>72.5</code>), "
        "и я рассчитаю вам премию по базе данных:",
        reply_markup=kb.cancel_kb(),
    )
    await callback.answer()


@dp.message(PremiumState.entering_hours, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_hours(message: Message, state: FSMContext):
    try:
        hours = kpi_calc.parse_float_input(message.text)
        if hours <= 0 or hours > 300:
            raise ValueError("Количество часов должно быть больше 0 и не выше 300 (например: 80).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(hours=hours)
    await ask_adherence_step(message, state)




async def ask_adherence_step(message: Message, state: FSMContext):
    await state.set_state(PremiumState.entering_adherence)
    await message.answer(
        "<b>Шаг 5 из 5.</b> Введите ваше <b>Соответствие (Adherence)</b> в %:\n"
        "Например: <code>96.5</code> или <code>92</code>\n\n"
        "<i>Шкала коэффициента:</i>\n"
        "• ≥ 95% → <b>×1,1</b> (премия +10%)\n"
        "• 90–94,9% → <b>×1,0</b> (без изменений)\n"
        "• 85–89,9% → <b>×0,9</b> (премия −10%)\n"
        "• &lt; 85% → <b>×0,8</b> (премия −20%)",
        reply_markup=kb.cancel_kb(),
        parse_mode="HTML",
    )


@dp.message(PremiumState.entering_adherence, ~F.text.in_(MENU_BUTTONS), ~F.text.startswith("/"))
async def premium_step_adherence(message: Message, state: FSMContext):
    try:
        adh = kpi_calc.parse_float_input(message.text)
        if adh < 0 or adh > 100:
            raise ValueError("Соответствие (Adherence) должно быть от 0 до 100% (например: 96.5).")
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(exc)}", parse_mode="HTML", reply_markup=kb.cancel_kb())
        return
    await state.update_data(adherence=adh, has_compliance_bonus=True)
    await finalize_premium_calculation(
        message, message.from_user.id, message.from_user.username, state, edit_mode=False
    )

@dp.callback_query(F.data == "prem:tog:role")
async def premium_toggle_role(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "hours" not in data or ("aht_input" not in data and "line_prod" not in data):
        await callback.answer("Данные расчёта устарели. Запустите /premium заново.", show_alert=True)
        return
    new_role = "senior" if data.get("kpi_role", "specialist") == "specialist" else "specialist"
    await state.update_data(kpi_role=new_role, saved_to_income=False)
    await finalize_premium_calculation(
        callback.message, callback.from_user.id, callback.from_user.username, state, edit_mode=True
    )
    await callback.answer(f"Шкала: {new_role}")


@dp.callback_query(F.data == "prem:tog:comp")
async def premium_toggle_compliance(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "hours" not in data or ("aht_input" not in data and "line_prod" not in data):
        await callback.answer("Данные расчёта устарели. Запустите /premium заново.", show_alert=True)
        return
    new_val = not bool(data.get("has_compliance_bonus", True))
    await state.update_data(has_compliance_bonus=new_val, saved_to_income=False)
    await finalize_premium_calculation(
        callback.message, callback.from_user.id, callback.from_user.username, state, edit_mode=True
    )
    await callback.answer("Соответствие (Adherence): " + ("ВКЛ" if new_val else "ВЫКЛ"))


@dp.callback_query(F.data == "prem:save:income")
async def premium_save_to_income(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "last_bonus_net" not in data:
        await callback.answer("Данные расчёта устарели. Запустите /premium заново.", show_alert=True)
        return
    if data.get("saved_to_income"):
        await callback.answer("Этот расчёт уже записан в Доход.", show_alert=True)
        return

    amount = int(data["last_bonus_net"])
    if amount <= 0:
        await callback.answer("Премия 0 сум — нечего записывать в доход.", show_alert=True)
        return

    month = data["period_month"]
    half = int(data["period_half"])
    adh_val = data.get("adherence")
    adh_part = f", Adherence {fmt_num(adh_val)}%" if adh_val is not None else ""
    comment = (
        f"AHT {data.get('last_aht_formatted', '')}, CSI {fmt_num(data['csi'])}, "
        f"ГРО {fmt_num(data['grad'])}, {fmt_num(data['hours'])} ч{adh_part}"
    )
    db.add_transaction(
        user_id=callback.from_user.id,
        tx_type="income",
        category="Премия (KPI)",
        amount=amount,
        period_month=month,
        period_half=half,
        comment=comment,
    )
    await state.update_data(saved_to_income=True)
    db.log_message(
        user_id=callback.from_user.id,
        username=callback.from_user.username,
        message_kind="system_message",
        event="income_added",
        content=(
            f"Доход (из /premium) +{fmt_sum(amount)} сум — Премия (KPI) "
            f"({comment}) [{month}, {period_range_label(month, half)}]"
        ),
    )

    try:
        await callback.message.edit_reply_markup(
            reply_markup=kb.premium_result_kb(
                data.get("kpi_role", "specialist"),
                bool(data.get("has_compliance_bonus", True)),
                amount,
                saved=True,
                adherence_coeff=kpi_calc.get_adherence_coeff(float(adh_val))[0] if (adh_val is not None and data.get("has_compliance_bonus", True)) else 1.0,
            )
        )
    except TelegramBadRequest:
        pass
    await callback.answer(f"✅ Записано +{fmt_sum(amount)} сум в Премия (KPI)", show_alert=True)


@dp.callback_query(F.data == "prem:saved")
async def premium_already_saved(callback: CallbackQuery):
    await callback.answer("Этот расчёт уже записан в Доход.")


@dp.callback_query(F.data == "prem:history")
async def premium_history(callback: CallbackQuery):
    rows = db.get_recent_kpi_calculations(callback.from_user.id, limit=5)
    if not rows:
        await callback.answer("История расчётов KPI пока пуста.", show_alert=True)
        return
    lines = ["📜 <b>Последние расчёты премии KPI:</b>\n"]
    for r in rows:
        rng = period_range_label(r["period_month"], r["period_half"])
        adh_part = ""
        if r.get("adherence") is not None:
            adh_c = f"{float(r.get('adherence_coeff', 1.0)):.1f}".replace(".", ",")
            adh_part = f"Adherence <code>{fmt_num(r['adherence'])}%</code> (×{adh_c}) | "
        lines.append(
            f"• <b>{r['period_month']} ({rng})</b> | {esc(r['kpi_role'])}\n"
            f"  AHT <code>{esc(r['aht_input'])}</code> | CSI <code>{fmt_num(r['csi'])}</code> | "
            f"ГРО <code>{fmt_num(r['grad'])}</code> | {fmt_num(r['hours'])} ч\n"
            f"  {adh_part}Net: <b>{fmt_sum(r['bonus_net'])} сум</b> | 🕒 {fmt_dt_uz(r.get('created_at'))}"
        )
    await callback.message.answer("\n".join(lines), parse_mode="HTML")
    await callback.answer()


# --- Отчёты ---
@dp.message(Command("period"))
@dp.message(F.text == "📊 Текущий период")
async def show_period(message: Message, state: FSMContext):
    await state.clear()
    month, half = db.get_current_period(message.from_user.id)
    half_label = period_title(month, half)
    summary = db.get_period_summary(message.from_user.id, month, half)

    days_left = days_left_in_period(half)
    daily_budget = summary["balance"] // days_left if summary["balance"] > 0 else 0

    cats_text = "\n".join(
        [f"• {esc(c)}: {fmt_sum(s)} сум" for c, s in summary["expense_by_cat"]]
    ) or "Нет расходов"

    inc_text = "\n".join(
        [f"• {esc(c)}: {fmt_sum(s)} сум" for c, s in summary["income_by_cat"]]
    ) or "Нет доходов"

    other_half = 1 if half == 2 else 2
    other_summary = db.get_period_summary(message.from_user.id, month, other_half)
    other_note = ""
    if other_summary["income"] > 0 or other_summary["expense"] > 0:
        other_label = period_range_label(month, other_half)
        other_note = (
            f"\n\nℹ️ <i>В периоде {other_label} есть записи "
            f"(+{fmt_sum(other_summary['income'])} / -{fmt_sum(other_summary['expense'])} сум). "
            f"Весь месяц — «📅 Итог за месяц».</i>"
        )

    await message.answer(
        f"📊 <b>Период: {month} | {half_label}</b>\n\n"
        f"➕ Доходы: <b>{fmt_sum(summary['income'])} сум</b>\n"
        f"➖ Расходы: <b>{fmt_sum(summary['expense'])} сум</b>\n"
        f"💰 Остаток: <b>{fmt_sum(summary['balance'])} сум</b>\n"
        f"🗓 До конца периода: {days_left} дн. (можно тратить ≈ <b>{fmt_sum(daily_budget)} сум/день</b>)\n\n"
        f"<b>Доходы по категориям:</b>\n{inc_text}\n\n"
        f"<b>Расходы по категориям:</b>\n{cats_text}{other_note}",
        parse_mode="HTML",
    )


@dp.message(Command("month"))
@dp.message(F.text == "📅 Итог за месяц")
async def show_month(message: Message, state: FSMContext):
    await state.clear()
    month = db.get_active_month(message.from_user.id)
    m = db.get_month_summary(message.from_user.id, month)

    await message.answer(
        f"📅 <b>Сводка за {m['month']}</b>\n\n"
        f"<b>{period_title(m['month'], 1)}:</b>\n"
        f"  +{fmt_sum(m['p1']['income'])} / -{fmt_sum(m['p1']['expense'])} (ост. {fmt_sum(m['p1']['balance'])} сум)\n\n"
        f"<b>{period_title(m['month'], 2)}:</b>\n"
        f"  +{fmt_sum(m['p2']['income'])} / -{fmt_sum(m['p2']['expense'])} (ост. {fmt_sum(m['p2']['balance'])} сум)\n\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"➕ Всего доходов: <b>{fmt_sum(m['total_income'])} сум</b>\n"
        f"➖ Всего расходов: <b>{fmt_sum(m['total_expense'])} сум</b>\n"
        f"💰 <b>Чистый остаток: {fmt_sum(m['total_balance'])} сум</b>",
        parse_mode="HTML",
    )


# --- Последние операции и удаление ---
@dp.message(Command("recent"))
@dp.message(F.text == "🧾 Последние операции")
async def show_recent(message: Message, state: FSMContext):
    await state.clear()
    txs = db.get_recent_transactions(message.from_user.id, limit=5)
    if not txs:
        await message.answer("Пока нет ни одной записи.")
        return

    for t in txs:
        sign = "+" if t["type"] == "income" else "-"
        rng = period_range_label(t["period_month"], t["period_half"])
        comm = f" ({esc(t['comment'])})" if t.get("comment") else ""
        await message.answer(
            f"<b>#{t['id']}</b> | {t['period_month']} ({rng})\n"
            f"{sign}{fmt_sum(t['amount'])} сум — <b>{esc(t['category'])}</b>{comm}",
            reply_markup=kb.delete_tx_kb(t["id"]),
            parse_mode="HTML",
        )


@dp.callback_query(F.data.startswith("del:"))
async def remove_tx(callback: CallbackQuery):
    tx_id = int(callback.data.split(":")[1])
    deleted = db.delete_transaction(callback.from_user.id, tx_id)
    if deleted:
        sign = "+" if deleted["type"] == "income" else "-"
        rng = period_range_label(deleted["period_month"], deleted["period_half"])
        db.log_message(
            user_id=callback.from_user.id,
            username=callback.from_user.username,
            message_kind="system_message",
            event="tx_deleted",
            content=(
                f"Удалил операцию #{tx_id}: {sign}{fmt_sum(deleted['amount'])} сум — "
                f"{deleted['category']} [{deleted['period_month']}, {rng}]"
            ),
        )
        await safe_edit(callback.message, f"🗑 Операция #{tx_id} удалена из Supabase.")
    else:
        await safe_edit(callback.message, f"Операция #{tx_id} уже удалена или не найдена.")
    await callback.answer()


# --- Очистка по месяцам и периодам (/clear и /cleaer) ---
@dp.message(Command("clear", "cleaer"))
@dp.message(F.text == "🧹 Очистить")
async def cmd_clear(message: Message, state: FSMContext):
    await state.clear()
    breakdown = db.get_user_months_breakdown(message.from_user.id)
    if not breakdown:
        await message.answer("У вас пока нет записей для очистки.")
        return
    await show_panel(
        message.chat.id,
        message.from_user.id,
        "🧹 <b>Очистка данных</b>\n\n"
        "Выберите месяц, который хотите очистить (удаляются только ваши записи):",
        reply_markup=kb.clear_months_kb(breakdown),
    )


@dp.callback_query(F.data == "clear:months")
async def clear_back_months(callback: CallbackQuery):
    breakdown = db.get_user_months_breakdown(callback.from_user.id)
    if not breakdown:
        await safe_edit(callback.message, "У вас пока нет записей для очистки.")
        await callback.answer()
        return
    await safe_edit(
        callback.message,
        "🧹 <b>Очистка данных</b>\n\nВыберите месяц, который хотите очистить:",
        reply_markup=kb.clear_months_kb(breakdown),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("clear:month:"))
async def clear_pick_month(callback: CallbackQuery):
    month = callback.data.split(":", 2)[2]
    breakdown = db.get_user_months_breakdown(callback.from_user.id)
    b = breakdown.get(month)
    if not b:
        await safe_edit(callback.message, f"За месяц <b>{esc(month)}</b> записей уже нет.")
        await callback.answer()
        return
    last_day = month_last_day(month)
    await safe_edit(
        callback.message,
        f"🧹 <b>Очистка за {esc(month)}</b>\n\n"
        f"• {period_title(month, 1)}: {b['p1_cnt']} зап. (+{fmt_sum(b['p1_inc'])} / -{fmt_sum(b['p1_exp'])} сум)\n"
        f"• {period_title(month, 2)}: {b['p2_cnt']} зап. (+{fmt_sum(b['p2_inc'])} / -{fmt_sum(b['p2_exp'])} сум)\n\n"
        "Выберите период для очистки:",
        reply_markup=kb.clear_periods_kb(month, last_day, b),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("clear:ask:"))
async def clear_confirm_prompt(callback: CallbackQuery):
    _, _, month, target = callback.data.split(":", 3)
    breakdown = db.get_user_months_breakdown(callback.from_user.id)

    if month == "ALL":
        total_cnt = sum(x["total_cnt"] for x in breakdown.values())
        total_inc = sum(x["total_inc"] for x in breakdown.values())
        total_exp = sum(x["total_exp"] for x in breakdown.values())
        scope_label = "ВСЕ месяцы и периоды"
    else:
        b = breakdown.get(month)
        if not b:
            await safe_edit(callback.message, f"За месяц <b>{esc(month)}</b> записей уже нет.")
            await callback.answer()
            return
        if target == "1":
            total_cnt, total_inc, total_exp = b["p1_cnt"], b["p1_inc"], b["p1_exp"]
            scope_label = f"{month} | {period_title(month, 1)}"
        elif target == "2":
            total_cnt, total_inc, total_exp = b["p2_cnt"], b["p2_inc"], b["p2_exp"]
            scope_label = f"{month} | {period_title(month, 2)}"
        else:
            total_cnt, total_inc, total_exp = b["total_cnt"], b["total_inc"], b["total_exp"]
            scope_label = f"весь месяц {month}"

    if total_cnt == 0:
        await safe_edit(callback.message, "В выбранном диапазоне нет записей для удаления.")
        await callback.answer()
        return

    await safe_edit(
        callback.message,
        f"⚠️ <b>Подтвердите удаление</b>\n\n"
        f"Область: <b>{esc(scope_label)}</b>\n"
        f"Записей к удалению: <b>{total_cnt}</b>\n"
        f"Доходы: +{fmt_sum(total_inc)} сум | Расходы: -{fmt_sum(total_exp)} сум\n\n"
        "Это действие необратимо. Удалить?",
        reply_markup=kb.clear_confirm_kb(month, target),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("clear:do:"))
async def clear_execute(callback: CallbackQuery):
    _, _, month, target = callback.data.split(":", 3)
    deleted_cnt = db.clear_user_transactions(callback.from_user.id, month, target)

    if month == "ALL":
        scope_label = "все месяцы"
    elif target == "1":
        scope_label = f"{month} (1–15)"
    elif target == "2":
        scope_label = f"{month} ({period_range_label(month, 2)})"
    else:
        scope_label = f"весь месяц {month}"

    db.log_message(
        user_id=callback.from_user.id,
        username=callback.from_user.username,
        message_kind="system_message",
        event="clear_data",
        content=f"Очистил записи ({scope_label}): удалено {deleted_cnt} шт.",
    )
    await safe_edit(
        callback.message,
        f"✅ Готово! Очищено: <b>{esc(scope_label)}</b>\n"
        f"Удалено записей: <b>{deleted_cnt}</b>.",
    )
    await callback.answer("Очищено")


# --- Команда владельца: /setrole <user_id> <admin|user> ---
@dp.message(Command("setrole"))
async def cmd_setrole(message: Message, state: FSMContext):
    await state.clear()
    if not db.is_owner_role(message.from_user.id):
        db.log_message(
            user_id=message.from_user.id,
            username=message.from_user.username,
            message_kind="system_message",
            event="unauthorized_owner",
            content="Попытка использовать /setrole без прав owner",
        )
        await message.answer("⛔ Команда /setrole доступна только владельцу (owner).")
        return

    parts = (message.text or "").split()
    if len(parts) != 3 or not parts[1].isdigit() or parts[2].lower() not in {"admin", "user"}:
        await message.answer(
            "Использование:\n"
            "<code>/setrole 123456789 admin</code> — назначить админа\n"
            "<code>/setrole 123456789 user</code> — снять права админа\n\n"
            "<i>Роль owner меняется только напрямую в Supabase SQL для безопасности.</i>",
            parse_mode="HTML",
        )
        return

    target_id = int(parts[1])
    new_role = parts[2].lower()
    target = db.get_user_record(target_id)
    if not target:
        await message.answer(
            f"Пользователь <code>{target_id}</code> ещё не найден в таблице <code>users</code> (пусть сначала нажмёт /start).",
            parse_mode="HTML",
        )
        return

    old_role = target.get("role") or "user"
    if old_role == "owner":
        await message.answer(
            "⛔ Роль <b>owner</b> защищена от изменения через бот. Менять её можно только в Supabase SQL.",
            parse_mode="HTML",
        )
        return

    updated = db.set_user_role(target_id, new_role)
    if not updated:
        await message.answer("Не удалось обновить роль в Supabase.")
        return

    await sync_user_commands(target_id, new_role)
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="role_changed",
        content=f"Изменил роль {target_id}: {old_role} -> {new_role}",
    )
    await message.answer(
        f"✅ Готово!\n"
        f"Пользователь: {fmt_user_label(target_id, updated)}\n"
        f"Роль: {fmt_role_badge(old_role)} → <b>{fmt_role_badge(new_role)}</b>",
        parse_mode="HTML",
    )


# --- Админ-панель (/admin) ---
def render_admin_home(is_owner: bool = False) -> str:
    title = "👑 <b>Панель владельца</b>" if is_owner else "🛡 <b>Админ-панель</b>"
    roles_line = "\n• <b>👑 Управление ролями</b> — выдать или снять права <code>admin</code>" if is_owner else ""
    return (
        f"{title}\n\n"
        "• <b>📊 Статистика</b> — сколько пользователей, активных и операций\n"
        "• <b>👥 Пользователи</b> — кто запускал бот и их роли\n"
        "• <b>👁 Слежка</b> — кто, когда и что добавил или потратил\n"
        f"• <b>📜 Логи</b> — история <code>user_message</code> и <code>system_message</code>{roles_line}\n\n"
        "<i>Роли также можно менять напрямую в Supabase → Table Editor → users (user / admin / owner).</i>"
    )


def render_admin_stats() -> str:
    s = db.get_admin_stats()
    return (
        "📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: <b>{s['total_users']}</b>\n"
        f"👑 Владельцев (owner): <b>{s['total_owners']}</b>\n"
        f"🛡 Админов (admin): <b>{s['total_admins']}</b>\n"
        f"🟢 Активных сегодня: <b>{s['active_today']}</b>\n"
        f"📆 Активных за 7 дней: <b>{s['active_7d']}</b>\n\n"
        f"💰 Всего операций: <b>{s['total_txs']}</b>\n"
        f"  ➕ Доходов: <b>{s['income_txs']}</b> | ➖ Расходов: <b>{s['expense_txs']}</b>\n"
        f"🏆 Расчётов премии KPI: <b>{s['kpi_calcs']}</b>\n\n"
        f"📜 Логов всего: <b>{s['total_logs']}</b>\n"
        f"  💬 user_message: <b>{s['user_msgs']}</b>\n"
        f"  ⚙️ system_message: <b>{s['sys_msgs']}</b>"
    )


def render_admin_users(page: int, page_size: int = 8):
    users, total = db.get_admin_users_page(page=page, page_size=page_size)
    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [f"👥 <b>Пользователи ({total})</b> | стр. {page + 1}/{total_pages}\n"]
    if not users:
        lines.append("Пока никого нет.")
    for u in users:
        uid = int(u["user_id"])
        role_badge = fmt_role_badge(u.get("role") or "user")
        lines.append(
            f"• {fmt_user_label(uid, u)} — {role_badge}\n"
            f"  Операций: {u['tx_count']} | Вход: {fmt_dt_uz(u.get('started_at'))} | Был: {fmt_dt_uz(u.get('last_seen_at'))}"
        )
    has_prev = page > 0
    has_next = (page + 1) * page_size < total
    return "\n".join(lines), has_prev, has_next


def render_admin_roles(page: int, page_size: int = 8):
    users, total = db.get_admin_users_page(page=page, page_size=page_size)
    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [
        f"👑 <b>Управление ролями ({total})</b> | стр. {page + 1}/{total_pages}\n",
        "Нажми на пользователя, чтобы переключить <b>user ↔ admin</b>.",
        "<i>Владельцы (owner) защищены и меняются только через Supabase SQL.</i>\n",
    ]
    for u in users:
        uid = int(u["user_id"])
        lines.append(f"• {fmt_user_label(uid, u)} — {fmt_role_badge(u.get('role') or 'user')}")
    has_prev = page > 0
    has_next = (page + 1) * page_size < total
    return "\n".join(lines), users, has_prev, has_next


def render_admin_watch(page: int, page_size: int = 10):
    rows, users_map, total = db.get_admin_watch_page(page=page, page_size=page_size)
    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [f"👁 <b>Слежка: последние операции ({total})</b> | стр. {page + 1}/{total_pages}\n"]
    if not rows:
        lines.append("Пока нет ни одной операции.")
    for r in rows:
        uid = int(r["user_id"])
        uinfo = users_map.get(uid)
        sign = "+" if r["type"] == "income" else "-"
        icon = "➕" if r["type"] == "income" else "➖"
        rng = period_range_label(r["period_month"], r["period_half"])
        comm = f" ({esc(r['comment'])})" if r.get("comment") else ""
        lines.append(
            f"{icon} {fmt_user_label(uid, uinfo)}\n"
            f"  <b>{sign}{fmt_sum(r['amount'])} сум</b> — {esc(r['category'])}{comm}\n"
            f"  🕒 {fmt_dt_uz(r.get('created_at'))} | {r['period_month']} ({rng})"
        )
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3890] + "\n…"
    has_prev = page > 0
    has_next = (page + 1) * page_size < total
    return text, has_prev, has_next


def render_admin_logs(kind_filter: str, page: int, page_size: int = 10):
    rows, users_map, total = db.get_admin_logs_page(
        page=page, page_size=page_size, kind_filter=kind_filter
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    lines = [f"📜 <b>Логи ({kind_filter}, {total})</b> | стр. {page + 1}/{total_pages}\n"]
    if not rows:
        lines.append("Записей нет.")
    for r in rows:
        uid = int(r["user_id"])
        uinfo = users_map.get(uid)
        icon = "💬" if r.get("message_kind") == "user_message" else "⚙️"
        ev = f" [{esc(r['event'])}]" if r.get("event") else ""
        content = esc((r.get("content") or "")[:120])
        lines.append(
            f"{icon} {fmt_user_label(uid, uinfo)}{ev}\n"
            f"  {content}\n"
            f"  🕒 {fmt_dt_uz(r.get('created_at'))}"
        )
    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3890] + "\n…"
    has_prev = page > 0
    has_next = (page + 1) * page_size < total
    return text, has_prev, has_next


@dp.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    await state.clear()
    role = db.get_user_role(message.from_user.id)
    if role not in {"admin", "owner"}:
        db.log_message(
            user_id=message.from_user.id,
            username=message.from_user.username,
            message_kind="system_message",
            event="unauthorized_admin",
            content="Попытка открыть /admin без прав администратора",
        )
        await message.answer("⛔ У вас нет доступа к админ-панели.")
        return

    is_owner = role == "owner"
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="admin_open",
        content=f"Открыл /admin ({role})",
    )
    await show_panel(
        message.chat.id,
        message.from_user.id,
        render_admin_home(is_owner=is_owner),
        reply_markup=kb.admin_menu_kb(is_owner=is_owner),
    )


@dp.callback_query(F.data.startswith("admin:"))
async def handle_admin_callbacks(callback: CallbackQuery):
    role = db.get_user_role(callback.from_user.id)
    if role not in {"admin", "owner"}:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    is_owner = role == "owner"

    parts = callback.data.split(":")
    action = parts[1]

    if action == "close":
        await callback.message.delete()
        await callback.answer()
        return

    if action == "menu":
        await safe_edit(
            callback.message,
            render_admin_home(is_owner=is_owner),
            reply_markup=kb.admin_menu_kb(is_owner=is_owner),
        )
        await callback.answer()
        return

    if action == "stats":
        await safe_edit(callback.message, render_admin_stats(), reply_markup=kb.admin_back_kb())
        await callback.answer()
        return

    if action == "users":
        page = max(0, int(parts[2])) if len(parts) > 2 else 0
        text, has_prev, has_next = render_admin_users(page)
        await safe_edit(
            callback.message,
            text,
            reply_markup=kb.admin_users_kb(page, has_prev, has_next),
        )
        await callback.answer()
        return

    if action == "roles":
        if not is_owner:
            await callback.answer("⛔ Только для владельца (owner)", show_alert=True)
            return
        page = max(0, int(parts[2])) if len(parts) > 2 else 0
        text, users, has_prev, has_next = render_admin_roles(page)
        await safe_edit(
            callback.message,
            text,
            reply_markup=kb.admin_roles_kb(users, page, has_prev, has_next),
        )
        await callback.answer()
        return

    if action == "sr":
        if not is_owner:
            await callback.answer("⛔ Только для владельца (owner)", show_alert=True)
            return
        target_id = int(parts[2])
        new_role = "admin" if parts[3] == "a" else "user"
        page = max(0, int(parts[4])) if len(parts) > 4 else 0

        target = db.get_user_record(target_id)
        if not target:
            await callback.answer("Пользователь не найден", show_alert=True)
            return
        old_role = target.get("role") or "user"
        if old_role == "owner":
            await callback.answer("⛔ Роль owner меняется только через SQL", show_alert=True)
            return

        db.set_user_role(target_id, new_role)
        await sync_user_commands(target_id, new_role)
        db.log_message(
            user_id=callback.from_user.id,
            username=callback.from_user.username,
            message_kind="system_message",
            event="role_changed",
            content=f"Изменил роль {target_id}: {old_role} -> {new_role}",
        )
        text, users, has_prev, has_next = render_admin_roles(page)
        await safe_edit(
            callback.message,
            text,
            reply_markup=kb.admin_roles_kb(users, page, has_prev, has_next),
        )
        await callback.answer(f"Роль {target_id}: {new_role}")
        return

    if action == "watch":
        page = max(0, int(parts[2])) if len(parts) > 2 else 0
        text, has_prev, has_next = render_admin_watch(page)
        await safe_edit(
            callback.message,
            text,
            reply_markup=kb.admin_watch_kb(page, has_prev, has_next),
        )
        await callback.answer()
        return

    if action == "logs":
        kind_filter = parts[2] if len(parts) > 2 else "all"
        page = max(0, int(parts[3])) if len(parts) > 3 else 0
        text, has_prev, has_next = render_admin_logs(kind_filter, page)
        await safe_edit(
            callback.message,
            text,
            reply_markup=kb.admin_logs_kb(page, has_prev, has_next, kind_filter),
        )
        await callback.answer()
        return


# --- Быстрый ввод текстом: "+4500000 зарплата" / "+2500000 аванс" / "-45000 обед кафе" ---
@dp.message(F.text.regexp(r"^[+-]\s*\d+"))
async def quick_add(message: Message, state: FSMContext):
    await state.clear()
    match = re.match(r"^([+-])\s*(\d{1,3}(?:\s\d{3})+|\d+)(?:\s+(.*))?$", message.text.strip())
    if not match:
        return
    sign, amount_str, rest = match.groups()
    amount = int(amount_str.replace(" ", ""))
    if amount <= 0:
        return
    tx_type = "income" if sign == "+" else "expense"

    month, half = db.get_current_period(message.from_user.id)
    rest = (rest or "").strip()
    if rest:
        parts = rest.split(" ", 1)
        category = parts[0].capitalize()
        comment = parts[1].strip() if len(parts) > 1 else ""
    else:
        category = default_income_category(half) if tx_type == "income" else "Расход"
        comment = ""

    db.add_transaction(
        user_id=message.from_user.id,
        tx_type=tx_type,
        category=category,
        amount=amount,
        period_month=month,
        period_half=half,
        comment=comment,
    )
    emoji = "✅" if tx_type == "income" else "💸"
    rng = period_range_label(month, half)
    comm_text = f"\nКомментарий: {esc(comment)}" if comment else ""
    db.log_message(
        user_id=message.from_user.id,
        username=message.from_user.username,
        message_kind="system_message",
        event="income_added" if tx_type == "income" else "expense_added",
        content=(
            f"{'Доход' if tx_type == 'income' else 'Расход'} {sign}{fmt_sum(amount)} сум — "
            f"{category}" + (f" ({comment})" if comment else "") + f" [{month}, {rng}]"
        ),
    )
    await message.answer(
        f"{emoji} Записано в <b>{month} ({rng})</b>:\n"
        f"{sign}{fmt_sum(amount)} сум — <b>{esc(category)}</b>{comm_text}",
        parse_mode="HTML",
    )


async def main():
    await setup_bot_commands()
    print("Бот запущен...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
