import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "").strip()

# Начальные роли (используются ТОЛЬКО при первом создании записи, если её ещё нет в таблице users).
# Дальше все роли управляются через Supabase -> Table Editor -> users (role: user / admin / owner)
# или из Telegram командой /setrole (доступно только owner).
INITIAL_OWNER_IDS = {8476738296}
INITIAL_ADMIN_IDS = {8775076007}

if not BOT_TOKEN or not SUPABASE_URL or not SUPABASE_KEY:
    raise ValueError(
        "Не заполнены переменные окружения! Проверь файл .env "
        "(BOT_TOKEN, SUPABASE_URL, SUPABASE_KEY)."
    )
