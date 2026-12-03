"""Личный чат: добавление задач, список, план, неделя, настройки, статистика."""
from __future__ import annotations

import re

from datetime import timedelta
from html import escape

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from .. import config
from ..chart import render_week
from ..db import DB
from ..nlp import parse, parse_hours
from ..planner import coef_phrase, days_word, fmt_coef, fmt_h, honest_coef, initial_stage, work_days
from ..services import (BTN_COMMANDS, BTN_LIST, BTN_SETTINGS, BTN_TODAY, BTN_WEEK, EST_KB, TIME_KB, actual_kb, card_kb, kb,
                        list_text, main_menu, task_card, task_kb, today_text, user_plan)
from . import buddy

router = Router(name="personal")
router.message.filter(F.chat.type == ChatType.PRIVATE)

# Чего бот ждёт от человека текстом: {"kind": "deadline"|"est"|"actual", ...}
pending: dict[int, dict] = {}

HELP = (
    "Я <b>Срокоход</b>. Слежу за дедлайнами и подсказываю, когда пора садиться за работу, чтобы ты <b>успел</b>.\n\n"
    "✍️ <b>Просто напиши задачу</b>, как другу:\n"
    "• <i>кр по математике через 7 дней в 10</i>\n"
    "• <i>курсовая 15 декабря, 8ч</i>\n"
    "• <i>дз по англу завтра до 18:00 на 40 мин</i>\n\n"
    "Что я умею:\n"
    "⏰ Напоминаю всё чаще ближе к дедлайну - за 3 дня, сутки, 6 ч, 2 ч, 30 мин\n"
    "🧠 <b>Честное время</b> - узнаю, во сколько раз ты недооцениваешь задачи, и учитываю это\n"
    "📅 <b>Автоплан</b> - каждое утро присылаю, что и сколько сделать сегодня. Если не успеваешь, "
    "предупреждаю о красной зоне\n"
    "📊 <b>/week</b> - картинка недели (диаграмма Ганта), критичное красным\n"
    "👥 <b>Группа</b> - добавь меня в чат группы, и староста ставит дедлайн для всех\n"
    "🤝 <b>/buddy</b> - напарник, которому я пожалуюсь, если ты прошляпишь дедлайн\n\n"
    "Все команды - кнопка «📖 Команды» или /commands"
)

COMMANDS_TEXT = (
    "📖 <b>Команды бота</b>\n\n"
    "/list - 📋 мои задачи\n"
    "/today - 📅 план на сегодня\n"
    "/week - 📊 картинка недели\n"
    "/stats - 📈 статистика и честное время\n"
    "/buddy - 🤝 позвать напарника\n"
    "/settings - ⚙️ настройки\n"
    "/demo - 🎬 заполнить бота примерами\n"
    "/reset - 🧹 удалить все свои задачи (с подтверждением)\n"
    "/help - ❓ что я умею\n"
    "/commands - 📖 этот список\n\n"
    "✍️ Чтобы добавить задачу, команда не нужна. Просто напиши, например:\n"
    "<i>кр по математике через 7 дней в 10, 2ч</i>\n\n"
    "👥 <b>В чате группы:</b>\n"
    "/add - добавить дедлайн для всех\n"
    "/deadlines - дедлайны группы"
)


# ---------- /start, /help ----------

@router.message(CommandStart())
async def start(m: Message, command: CommandObject, db: DB):
    db.user(m.from_user.id, m.from_user.first_name)
    if command.args and command.args.startswith("buddy_"):
        await buddy.accept(m, db, command.args[6:])
        return
    await m.answer(f"Привет, {escape(m.from_user.first_name or '')}! 👋\n\n" + HELP, reply_markup=main_menu())


@router.message(Command("help"))
async def help_(m: Message):
    await m.answer(HELP, reply_markup=main_menu())


@router.message(Command("commands"))
@router.message(F.text == BTN_COMMANDS)
async def cmd_commands(m: Message):
    await m.answer(COMMANDS_TEXT, reply_markup=main_menu())


# ---------- список / сегодня / неделя ----------

@router.message(Command("list"))
@router.message(F.text == BTN_LIST)
async def cmd_list(m: Message, db: DB):
    text, markup = list_text(db, m.from_user.id, config.now())
    await m.answer(text, reply_markup=markup or main_menu())


@router.message(Command("today"))
@router.message(F.text == BTN_TODAY)
async def cmd_today(m: Message, db: DB):
    text, markup = today_text(db, m.from_user.id, config.now())
    await m.answer(text, reply_markup=markup or main_menu())


@router.message(Command("week"))
@router.message(F.text == BTN_WEEK)
async def cmd_week(m: Message, db: DB):
    now = config.now()
    plan, coef, _ = user_plan(db, m.from_user.id, now)
    png = render_week(db.active_tasks(m.from_user.id), plan, now)
    red = [p.task.title for p in plan.tasks.values() if p.status == "red"]
    cap = "Синие - успеваешь, жёлтые - впритык, красные - не успеваешь: любая задержка сдвинет сдачу."
    if red:
        cap = "🔴 Не успеваешь: " + ", ".join(red) + "\n" + cap
    await m.answer_photo(BufferedInputFile(png, "week.png"), caption=cap)


# ---------- статистика и настройки ----------

@router.message(Command("stats"))
async def cmd_stats(m: Message, db: DB):
    uid = m.from_user.id
    pairs = db.estimate_pairs(uid)
    coef = honest_coef(pairs)
    fin = db.finished(uid)
    done = [t for t in fin if t["status"] == "done"]
    on_time = [t for t in done if t["done_at"] and t["done_at"] <= t["deadline"]]
    lines = ["📈 <b>Твоя статистика</b>", "",
             f"🧠 Коэффициент честного времени: <b>{fmt_coef(coef)}</b>",
             f"    {coef_phrase(coef).capitalize()}" + (f" (задач с замером: {len(pairs)})" if pairs else
                                                         " (пока мало данных: отмечай «Сдал» и сколько ушло)"),
             f"✅ Сдано: {len(done)}, из них вовремя: {len(on_time)}",
             f"❌ Просрочено: {len(fin) - len(done)}"]
    if pairs:
        lines.append("\nПоследние задачи (думал / вышло):")
        for t in [t for t in reversed(fin) if t["est_hours"] and t["actual_hours"]][:5]:
            lines.append(f"• {escape(t['title'])}: {fmt_h(t['est_hours'])} / {fmt_h(t['actual_hours'])}")
    await m.answer("\n".join(lines))


def settings_view(db: DB, uid: int):
    u = db.user(uid)
    cap, hr = u["capacity"], u["digest_hour"]
    text = ("⚙️ <b>Настройки</b>\n\n"
            f"⏳ Сколько часов в день готов учиться: <b>{fmt_h(cap)}</b>\n"
            f"☀️ Во сколько присылать план на день: <b>{hr}:00</b>\n\n"
            "Чем больше часов в день, тем свободнее план и меньше красных зон.")
    markup = kb([[(("✓ " if cap == c else "") + f"{c} ч", f"set:cap:{c}") for c in (1, 2, 3, 4, 5, 6)],
                 [(("✓ " if hr == h else "") + f"{h}:00", f"set:dig:{h}") for h in (7, 8, 9, 10, 11)]])
    return text, markup


@router.message(Command("settings"))
@router.message(F.text == BTN_SETTINGS)
async def cmd_settings(m: Message, db: DB):
    text, markup = settings_view(db, m.from_user.id)
    await m.answer(text, reply_markup=markup or main_menu())


@router.callback_query(F.data.startswith("set:"))
async def cb_settings(c: CallbackQuery, db: DB):
    _, what, val = c.data.split(":")
    if what == "cap":
        db.set_user(c.from_user.id, capacity=float(val))
    else:
        db.set_user(c.from_user.id, digest_hour=int(val), last_digest=None)
    text, markup = settings_view(db, c.from_user.id)
    await c.message.edit_text(text, reply_markup=markup)
    await c.answer("Сохранил")


# ---------- демо для защиты и видео ----------

@router.message(Command("demo"))
async def cmd_demo(m: Message, db: DB):
    """Заполняет бота примерами: история задач (для «честного времени») и 4 активных дедлайна."""
    uid, now = m.from_user.id, config.now()
    for t in db.active_tasks(uid) + db.finished(uid):
        db.delete_task(t["id"])
    day = now.replace(hour=0, minute=0)
    for i, (title, emoji, est, act) in enumerate([("Эссе по философии", "🎓", 2, 3.5),
                                                  ("Дз по статистике", "📚", 1, 1.5),
                                                  ("Доклад по маркетингу", "🎓", 4, 6)]):
        tid = db.add_task(uid, uid, title, emoji, day - timedelta(days=10 - i * 3), est)
        db.update_task(tid, status="done", actual_hours=act, done_at=day - timedelta(days=10 - i * 3, hours=2))
    for title, emoji, dl, est in [
        ("Кр по математике", "📝", (day + timedelta(days=1)).replace(hour=10), 2),
        ("Дз по английскому", "📚", (day + timedelta(days=2)).replace(hour=18), 1),
        ("Курсовая по экономике", "🎓", (day + timedelta(days=4)).replace(hour=23, minute=59), 10),
        ("Зачёт по праву", "🔥", (day + timedelta(days=6)).replace(hour=12), 3),
    ]:
        db.add_task(uid, uid, title, emoji, dl, est, last_stage=initial_stage(dl, now))
    await m.answer("🎬 Демо-режим: добавил 4 дедлайна и историю из 3 сданных задач "
                   "(по ней посчитан коэффициент честного времени).\n"
                   "Попробуй: 📅 План на сегодня, 📊 Неделя, /stats.\nОчистить всё: /reset")
    text, markup = list_text(db, uid, now)
    await m.answer(text, reply_markup=markup or main_menu())


@router.message(Command("reset"))
async def cmd_reset(m: Message, db: DB):
    uid = m.from_user.id
    n = len(db.active_tasks(uid) + db.finished(uid))
    if not n:
        return await m.answer("У тебя и так нет задач 🙂", reply_markup=main_menu())
    await m.answer(f"⚠️ Удалить <b>все</b> твои задачи ({n} шт.), включая историю сданных? "
                   "Это не отменить, пропадёт и «честное время».",
                   reply_markup=kb([[("🗑 Да, удалить всё", "reset:yes"), ("Отмена", "reset:no")]]))


@router.callback_query(F.data.startswith("reset:"))
async def cb_reset(c: CallbackQuery, db: DB):
    if c.data == "reset:yes":
        uid = c.from_user.id
        for t in db.active_tasks(uid) + db.finished(uid):
            db.delete_task(t["id"])
        await c.message.edit_text("🧹 Все твои задачи удалены.")
    else:
        await c.message.edit_text("Ок, ничего не удаляю 👌")
    await c.answer()


# ---------- добавление задачи ----------

async def create_task(m: Message, db: DB, title: str, emoji: str, deadline, est, time_set: bool = True):
    now = config.now()
    uid = m.chat.id
    tid = db.add_task(uid, uid, title, emoji, deadline, est, last_stage=initial_stage(deadline, now, time_set),
                      time_set=time_set)
    t = db.task(tid)
    if est is None:
        pending[uid] = {"kind": "est", "tid": tid}
        await m.answer(task_card(t, *user_plan(db, uid, now)[:2], now) +
                       "\n\n⏱ <b>Сколько часов займёт, как думаешь?</b>\n<i>Можно кнопкой или написать число.</i>",
                       reply_markup=EST_KB(tid, ask_time=not time_set))
    else:
        plan, coef, _ = user_plan(db, uid, now)
        await m.answer(task_card(t, plan, coef, now), reply_markup=card_kb(t))


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(m: Message, db: DB):
    uid = m.from_user.id
    db.user(uid, m.from_user.first_name)
    now = config.now()
    wait = pending.pop(uid, None)

    if wait and wait["kind"] == "time":
        hm = parse_time(m.text)
        if hm is not None:
            await apply_time(m, db, wait["tid"], hm, edit=False)
            return
        # не время - значит, это новая задача

    if wait and wait["kind"] in ("est", "actual"):
        h = parse_hours(m.text)
        if h is not None:
            if wait["kind"] == "est":
                await apply_estimate(m, db, wait["tid"], h, edit=False)
            else:
                await apply_actual(m, db, wait["tid"], h, edit=False)
            return
        # не число - значит, это новая задача

    if wait and wait["kind"] == "deadline":
        p = parse(m.text, now, emoji=wait["emoji"])
        if p.deadline is None:
            pending[uid] = wait
            await m.answer("Не понял дату 🤔 Напиши, например: <i>завтра в 18</i>, <i>в пятницу</i>, <i>15.12 в 10:00</i>")
            return
        await create_task(m, db, wait["title"], wait["emoji"], p.deadline, wait["est"] or p.effort_hours, p.time_set)
        return

    p = parse(m.text, now)
    if p.deadline is None:
        pending[uid] = {"kind": "deadline", "title": p.title, "emoji": p.emoji, "est": p.effort_hours}
        await m.answer(f"{p.emoji} <b>{escape(p.title)}</b> - когда дедлайн?\n"
                       "<i>Например: завтра в 18, в пятницу, 15.12 в 10:00, через 3 дня</i>")
        return
    if p.deadline <= now:
        await m.answer("Эта дата уже прошла 🙃 Напиши дедлайн в будущем.")
        return
    await create_task(m, db, p.title, p.emoji, p.deadline, p.effort_hours, p.time_set)


async def apply_estimate(m: Message, db: DB, tid: int, hours: float, edit: bool):
    now = config.now()
    db.update_task(tid, est_hours=hours or None)
    t = db.task(tid)
    plan, coef, _ = user_plan(db, t["owner_id"], now)
    text = task_card(t, plan, coef, now)
    markup = card_kb(t)
    if edit:
        await m.edit_text(text, reply_markup=markup)
    else:
        await m.answer(text, reply_markup=markup or main_menu())


@router.callback_query(F.data.startswith("est:"))
async def cb_est(c: CallbackQuery, db: DB):
    _, tid, h = c.data.split(":")
    pending.pop(c.from_user.id, None)
    if not db.task(int(tid)):
        return await c.answer("Задача уже удалена")
    await apply_estimate(c.message, db, int(tid), float(h), edit=True)
    await c.answer()


# ---------- уточнить время ----------

def parse_time(text: str) -> tuple[int, int] | None:
    """«14», «в 14», «14:30», «18.00», «7 вечера» -> (ч, мин)."""
    m = re.fullmatch(r"(?:в|к|до)?\s*(\d{1,2})(?:[:.](\d{2}))?\s*(утра|вечера|дня|ночи)?",
                     text.lower().strip().rstrip("."))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) in ("вечера", "дня") and h < 12:
        h += 12
    return (h, mi) if h <= 23 and mi <= 59 else None


async def apply_time(m: Message, db: DB, tid: int, hm: tuple[int, int] | None, edit: bool):
    """hm=None: время не важно, оставляем только дату."""
    now = config.now()
    t = db.task(tid)
    if hm is not None:
        dl = t["deadline"].replace(hour=hm[0], minute=hm[1])
        if dl <= now:
            pending[t["owner_id"]] = {"kind": "time", "tid": tid}
            return await m.answer("Это время уже прошло 🙃 Напиши другое, например <i>21:00</i>.")
        db.update_task(tid, deadline=dl, time_set=1, last_stage=initial_stage(dl, now), start_sent=0, red_sent=0)
    elif t["time_set"]:  # было время, а теперь «не важно»: план считаем до утра этого дня
        dl = t["deadline"].replace(hour=9, minute=0)
        if dl <= now:
            dl = t["deadline"].replace(hour=23, minute=59)
        db.update_task(tid, deadline=dl, time_set=0, last_stage=initial_stage(dl, now, False), start_sent=0,
                       red_sent=0)
    t = db.task(tid)
    plan, coef, _ = user_plan(db, t["owner_id"], now)
    text = task_card(t, plan, coef, now, header="🕐 Обновил" if hm else "👌 Без времени")
    markup = kb([[("🗑 Удалить", f"del:{tid}")]]) if hm else card_kb(t)
    if edit:
        await m.edit_text(text, reply_markup=markup)
    else:
        await m.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("time:"))
async def cb_time(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    if not db.task(tid):
        return await c.answer("Задача уже удалена")
    pending[c.from_user.id] = {"kind": "time", "tid": tid}
    await c.message.answer("🕐 <b>Во сколько дедлайн?</b>\n<i>Выбери кнопкой или напиши, например: 14:30</i>",
                           reply_markup=TIME_KB(tid))
    await c.answer()


@router.callback_query(F.data.startswith("tset:"))
async def cb_tset(c: CallbackQuery, db: DB):
    _, tid, *rest = c.data.split(":")
    pending.pop(c.from_user.id, None)
    if not db.task(int(tid)):
        return await c.answer("Задача уже удалена")
    hm = None if rest == ["-"] else (int(rest[0]), int(rest[1]))
    await apply_time(c.message, db, int(tid), hm, edit=True)
    await c.answer()


# ---------- кнопки под задачами ----------

@router.callback_query(F.data.startswith("del:"))
async def cb_del(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    t = db.task(tid)
    if not t or t["owner_id"] != c.from_user.id:
        return await c.answer("Задача не найдена")
    db.delete_task(tid)
    await c.answer("Удалил")
    if c.message.text and c.message.text.startswith("📋"):
        text, markup = list_text(db, c.from_user.id, config.now())
        await c.message.edit_text(text, reply_markup=markup)
    else:
        await c.message.edit_text(f"🗑 Удалено: {escape(t['title'])}")


@router.callback_query(F.data.startswith("snooze:"))
async def cb_snooze(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    db.update_task(tid, snooze_until=config.now() + timedelta(hours=1))
    await c.answer("Ок, напомню через час ⏰")
    await c.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("doing:"))
async def cb_doing(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    db.update_task(tid, start_sent=1, snooze_until=config.now() + timedelta(hours=1))
    await c.answer("Красавчик 💪 Час не отвлекаю")
    await c.message.edit_reply_markup(reply_markup=kb([[("✅ Сдал", f"done:{tid}")]]))


@router.callback_query(F.data.startswith("part:"))
async def cb_part(c: CallbackQuery, db: DB):
    _, tid, h = c.data.split(":")
    t = db.task(int(tid))
    if not t or t["status"] != "active":
        return await c.answer("Задача уже закрыта")
    now = config.now()
    today = now.date().isoformat()
    first_today = t["last_work"] != today
    db.update_task(t["id"], done_hours=(t["done_hours"] or 0) + float(h), start_sent=1, last_work=today,
                   days_done=(t["days_done"] or 0) + (1 if first_today else 0))
    plan = user_plan(db, c.from_user.id, now)[0]
    left = work_days(plan, t["id"])
    if left:
        await c.answer(f"Засчитал {fmt_h(float(h))} 👍 Осталось {left} {days_word(left)} работы")
    else:
        await c.answer(f"Засчитал {fmt_h(float(h))} 👍 По плану всё, осталось сдать 🎉")
    text, markup = today_text(db, c.from_user.id, now)
    await c.message.edit_text(text, reply_markup=markup)


@router.callback_query(F.data.startswith("done:"))
async def cb_done(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    t = db.task(tid)
    if not t:
        return await c.answer("Задача не найдена")
    now = config.now()
    db.update_task(tid, status="done", done_at=now)
    pending[c.from_user.id] = {"kind": "actual", "tid": tid}
    await c.answer("🎉")
    on_time = now <= t["deadline"]
    await c.message.answer(
        f"🎉 <b>{escape(t['title'])}</b> - сдано{' вовремя' if on_time else ''}!\n\n"
        "🧠 Сколько времени <b>реально</b> ушло? Это нужно для честного времени - "
        "так следующие планы будут точнее.", reply_markup=actual_kb(t))
    await buddy.notify_done(c.bot, db, t, on_time)


@router.callback_query(F.data.startswith("fail:"))
async def cb_fail(c: CallbackQuery, db: DB):
    tid = int(c.data.split(":")[1])
    db.update_task(tid, status="overdue", done_at=config.now())
    await c.message.edit_text(c.message.html_text + "\n\n❌ Отмечено как просроченное. Бывает. В следующий раз "
                              "начнём раньше 💪")
    await c.answer()


async def apply_actual(m: Message, db: DB, tid: int, hours: float, edit: bool):
    t = db.task(tid)
    if hours > 0:
        db.update_task(tid, actual_hours=hours)
    coef = honest_coef(db.estimate_pairs(t["owner_id"]))
    if hours > 0 and t["est_hours"]:
        text = (f"Записал: думал {fmt_h(t['est_hours'])}, вышло {fmt_h(hours)}.\n"
                f"🧠 Твой коэффициент честного времени теперь <b>{fmt_coef(coef)}</b> - {coef_phrase(coef)}.")
    elif hours > 0:
        text = f"Записал: {fmt_h(hours)}. В следующий раз укажи оценку заранее, и я начну считать твой коэффициент."
    else:
        text = "Ок, без замера 👌"
    if edit:
        await m.edit_text(text)
    else:
        await m.answer(text)


@router.callback_query(F.data.startswith("act:"))
async def cb_actual(c: CallbackQuery, db: DB):
    _, tid, h = c.data.split(":")
    pending.pop(c.from_user.id, None)
    await apply_actual(c.message, db, int(tid), float(h), edit=True)
    await c.answer()
