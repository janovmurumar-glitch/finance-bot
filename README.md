# Финансовый Telegram-бот (Python + aiogram 3 + Supabase)

Бот для учёта финансов с делением месяца на два периода:
- **1–15 число** (Аванс + бонусы)
- **16–конец месяца** (Зарплата + премия)

## Быстрый запуск

1. **Создай таблицу в Supabase:**
   - Открой проект в Supabase → **SQL Editor** → **New query**
   - Вставь содержимое `schema.sql` и нажми **Run**.

2. **Настрой `.env`:**
   - Скопируй `.env.example` и переименуй копию в `.env`
   - Вставь `BOT_TOKEN`, свой `ALLOWED_USER_ID`, `SUPABASE_URL` и `SUPABASE_KEY` (service_role).

3. **Установи зависимости и запусти:**
   ```bash
   pip install -r requirements.txt
   python bot.py
   ```
