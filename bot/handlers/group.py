"""Групповой режим: бот в чате группы, дедлайн один на всех и счётчик «сдали N из M»."""
from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import ChatMemberUpdatedFilter, Command, CommandObject, JOIN_TRANSITION
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from .. import config
from ..db import DB
from ..nlp import parse
from ..planner import fmt_deadline, fmt_deadline_left, initial_stage, GROUP_STAGES
from ..services import group_card, group_kb

router = Router(name="group")
GROUPS = {ChatType.GROUP, ChatType.SUPERGROUP}

GROUP_HELP = ("👋 Привет, группа! Я <b>Срокоход</b>.\n\n"
              "Добавляйте общие дедлайны командой:\n"
              "<code>/add кр по математике через 7 дней в 10</code>\n\n"
              "Я напомню всем за сутки и за 2 часа, а под сообщением будет кнопка «✅ Я сдал» "
              "и счётчик, по которому видно, сколько уже сдали.\n"
              "Кнопка «➕ Себе в план» добавит дедлайн в ваш личный план (нужно хоть раз написать мне в личку).\n\n"
              "/deadlines - все дедлайны группы")


@router.my_chat_member(ChatMemberUpdatedFilter(JOIN_TRANSITION))
async def on_join(e: ChatMemberUpdated):
    if e.chat.type in GROUPS:
        await e.bot.send_message(e.chat.id, GROUP_HELP)


async def member_count(bot: Bot, chat_id: int) -> int | None:
    try:
        return max(1, await bot.get_chat_member_count(chat_id) - 1)  # минус сам бот
    except Exception:
        return None


@router.message(Command("start", "help"), F.chat.type.in_(GROUPS))
async def g_help(m: Message):
    await m.answer(GROUP_HELP)


@router.message(Command("add"), F.chat.type.in_(GROUPS))
async def g_add(m: Message, command: CommandObject, db: DB, bot: Bot):
    now = config.now()
    if not command.args:
        return await m.reply("Напиши задачу после команды, например:\n<code>/add кр по математике через 7 дней в 10</code>")
    p = parse(command.args, now)
    if p.deadline is None or p.deadline <= now:
        return await m.reply("Не понял дату 🤔 Пример: <code>/add реферат по истории 15.12 в 23:59</code>")
    members = await member_count(bot, m.chat.id)
    tid = db.add_task(m.from_user.id, m.chat.id, p.title, p.emoji, p.deadline, p.effort_hours, is_group=True,
                      last_stage=initial_stage(p.deadline, now, p.time_set), members=members,
                      time_set=p.time_set)
    await m.answer(group_card(db, db.task(tid), now, header="👥 Новый дедлайн группы"), reply_markup=group_kb(tid))


@router.message(Command("deadlines", "list"), F.chat.type.in_(GROUPS))
async def g_list(m: Message, db: DB):
    now = config.now()
    tasks = db.group_tasks(m.chat.id)
    if not tasks:
        return await m.answer("У группы нет активных дедлайнов 🎉\nДобавить: <code>/add кр по математике через 7 дней в 10</code>")
    lines = ["👥 <b>Дедлайны группы</b>", ""]
    for t in tasks:
        n = len(db.group_done(t["id"]))
        lines.append(f"{t['emoji']} <b>{escape(t['title'])}</b> - {fmt_deadline(t)} "
                     f"({fmt_deadline_left(t, now)}) · сдали {n} из {t['members'] or '?'}")
    await m.answer("\n".join(lines))


@router.callback_query(F.data.startswith("g:done:"))
async def g_done(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[2])
    t = db.task(tid)
    if not t:
        return await c.answer("Задача удалена")
    added = db.mark_group_done(tid, c.from_user.id, c.from_user.first_name or "кто-то")
    if not added:
        return await c.answer("Ты уже отметился ✅")
    await c.answer("Засчитал! 🎉")
    header = c.message.html_text.split("\n")[0]
    try:
        await c.message.edit_text(group_card(db, t, config.now(), header=header), reply_markup=group_kb(tid))
    except Exception:
        pass


@router.callback_query(F.data.startswith("g:mine:"))
async def g_mine(c: CallbackQuery, db: DB, bot: Bot):
    tid = int(c.data.split(":")[2])
    t = db.task(tid)
    if not t:
        return await c.answer("Задача удалена")
    if not db.has_user(c.from_user.id):
        me = await bot.get_me()
        return await c.answer(f"Сначала открой меня в личке (@{me.username}) и нажми Start 🙂", show_alert=True)
    now = config.now()
    mine = [x for x in db.active_tasks(c.from_user.id) if x["title"] == t["title"] and x["deadline"] == t["deadline"]]
    if mine:
        return await c.answer("Уже есть в твоём плане 👍")
    new_id = db.add_task(c.from_user.id, c.from_user.id, t["title"], t["emoji"], t["deadline"], t["est_hours"],
                         last_stage=initial_stage(t["deadline"], now, bool(t["time_set"])),
                         time_set=bool(t["time_set"]))
    await c.answer("Добавил в твой личный план 📅")
    try:
        from ..services import EST_KB, task_card, user_plan
        plan, coef, _ = user_plan(db, c.from_user.id, now)
        text = task_card(db.task(new_id), plan, coef, now, header="➕ Из группы")
        if not t["est_hours"]:
            text += "\n\n⏱ <b>Сколько часов займёт, как думаешь?</b>"
        await bot.send_message(c.from_user.id, text, reply_markup=None if t["est_hours"] else EST_KB(new_id))
    except Exception:
        pass


__all__ = ["router", "GROUP_STAGES"]
