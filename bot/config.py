import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    """Читаем .env без лишних библиотек: строки вида KEY=value."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
TZ = ZoneInfo(os.getenv("TZ_NAME", "Europe/Moscow"))
DB_PATH = os.getenv("DB_PATH", str(ROOT / "srokohod.db"))
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "30"))


def now() -> datetime:
    """Текущее время по Москве без tzinfo - так проще сравнивать с данными из базы."""
    return datetime.now(TZ).replace(tzinfo=None, second=0, microsecond=0)
