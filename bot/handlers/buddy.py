"""Напарник: друг, которому бот напишет, если ты не сдал задачу к дедлайну."""
from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from ..db import DB
from ..services import kb

router = Router(name="buddy")
router.message.filter(F.chat.type == ChatType.PRIVATE)


@router.message(Command("buddy"))
async def cmd_buddy(m: Message, db: DB, bot: Bot):
    u = db.user(m.from_user.id, m.from_user.first_name)
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=buddy_{db.buddy_code(u['id'])}"
    watching = db.watched_by(u["id"])
    lines = ["🤝 <b>Напарник</b>", "",
             "Напарник - друг, которому я напишу, если ты не отметишь «Сдал» к дедлайну. "
             "И похвастаюсь ему, когда сдашь вовремя 😉", ""]
    markup = None
    if u["buddy_id"]:
        b = db.user(u["buddy_id"])
        lines.append(f"Сейчас твой напарник: <b>{escape(b['name'] or 'друг')}</b>")
        markup = kb([[("Отвязать напарника", "buddy:unlink")]])
    else:
        lines.append("Перешли другу эту ссылку. Он нажмёт Start и станет твоим напарником:")
        lines.append(link)
    if watching:
        lines.append("\n👀 Ты следишь за: " + ", ".join(escape(w["name"] or "друг") for w in watching))
    await m.answer("\n".join(lines), reply_markup=markup, disable_web_page_preview=True)


async def accept(m: Message, db: DB, code: str):
    owner = db.user_by_code(code)
    friend = db.user(m.from_user.id, m.from_user.first_name)
    if not owner:
        await m.answer("Ссылка напарника устарела 🤷")
        return
    if owner["id"] == friend["id"]:
        await m.answer("Это твоя собственная ссылка 🙂 Отправь её другу.")
        return
    db.set_user(owner["id"], buddy_id=friend["id"])
    await m.answer(f"🤝 Теперь ты напарник <b>{escape(owner['name'] or 'друга')}</b>.\n"
                   "Если он прошляпит дедлайн, я тебе напишу, а ты его подбодришь (или пнёшь).\n\n"
                   "Кстати, я и тебе могу помогать с дедлайнами. Просто напиши задачу, например: "
                   "<i>кр по математике через 7 дней в 10</i>")
    try:
        await m.bot.send_message(owner["id"], f"🤝 <b>{escape(friend['name'] or 'Друг')}</b> теперь твой напарник!")
    except Exception:
        pass


@router.callback_query(F.data == "buddy:unlink")
async def cb_unlink(c: CallbackQuery, db: DB):
    db.set_user(c.from_user.id, buddy_id=None)
    await c.message.edit_text("Напарник отвязан. Новая ссылка есть в /buddy")
    await c.answer()


async def notify_overdue(bot: Bot, db: DB, t: dict):
    u = db.user(t["owner_id"])
    if not u["buddy_id"]:
        return
    try:
        await bot.send_message(
            u["buddy_id"],
            f"🚨 <b>{escape(u['name'] or 'Твой друг')}</b> не отметил «Сдал» по задаче "
            f"{t['emoji']} <b>{escape(t['title'])}</b>, а дедлайн уже наступил.\nНапиши ему, может, нужна помощь? 🙂")
    except Exception:
        pass


async def notify_done(bot: Bot, db: DB, t: dict, on_time: bool):
    u = db.user(t["owner_id"])
    if not u["buddy_id"] or not on_time:
        return
    try:
        await bot.send_message(u["buddy_id"], f"🎉 <b>{escape(u['name'] or 'Твой друг')}</b> сдал "
                                              f"{t['emoji']} {escape(t['title'])} вовремя!")
    except Exception:
        pass
