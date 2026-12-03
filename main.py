"""Запуск бота «Срокоход»: python main.py"""
import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from bot import config, scheduler
from bot.db import DB
from bot.handlers import buddy, group, personal

COMMANDS = [
    BotCommand(command="list", description="📋 Мои задачи"),
    BotCommand(command="today", description="📅 План на сегодня"),
    BotCommand(command="week", description="📊 Картинка недели"),
    BotCommand(command="stats", description="📈 Статистика и честное время"),
    BotCommand(command="buddy", description="🤝 Напарник"),
    BotCommand(command="settings", description="⚙️ Настройки"),
    BotCommand(command="commands", description="📖 Все команды"),
    BotCommand(command="help", description="❓ Что я умею"),
]


def build_dispatcher(db: DB) -> Dispatcher:
    dp = Dispatcher()
    dp["db"] = db  # попадёт в хендлеры как аргумент db
    dp.include_routers(group.router, buddy.router, personal.router)
    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN:
        sys.exit("Нет BOT_TOKEN. Создай файл .env рядом с main.py и впиши туда BOT_TOKEN=токен_от_BotFather")
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    db = DB(config.DB_PATH)
    dp = build_dispatcher(db)
    await bot.set_my_commands(COMMANDS)
    me = await bot.get_me()
    logging.info("Бот @%s запущен. Остановить: Ctrl+C", me.username)
    task = asyncio.create_task(scheduler.run(bot, db))
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
