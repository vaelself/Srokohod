"""Общие тексты, клавиатуры и расчёт плана для пользователя."""
from __future__ import annotations

from datetime import datetime
from html import escape

from aiogram.types import (InlineKeyboardButton as IB, InlineKeyboardMarkup,
                           KeyboardButton, ReplyKeyboardMarkup)

from .db import DB
from .planner import (OVERDUE_STAGE, Plan, PTask, build_plan, coef_phrase, fmt_coef, fmt_day_left, fmt_deadline,
                      fmt_deadline_left, fmt_dt, fmt_h, fmt_left, fmt_remaining, honest_coef,
                      days_word, work_days)

STATUS_ICON = {"ok": "🟢", "critical": "🟡", "red": "🔴", "free": "⚪️"}
STATUS_TEXT = {"ok": "успеваешь спокойно", "critical": "впритык, запас меньше дня",
               "red": "красная зона", "free": "оценки времени нет"}

BTN_LIST, BTN_TODAY, BTN_WEEK, BTN_SETTINGS = "📋 Мои задачи", "📅 План на сегодня", "📊 Неделя", "⚙️ Настройки"
BTN_COMMANDS = "📖 Команды"


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_LIST), KeyboardButton(text=BTN_TODAY)],
                  [KeyboardButton(text=BTN_WEEK), KeyboardButton(text=BTN_SETTINGS)],
                  [KeyboardButton(text=BTN_COMMANDS)]],
        resize_keyboard=True, input_field_placeholder="кр по математике через 7 дней в 10, 2ч")


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[IB(text=t, callback_data=d) for t, d in r] for r in rows])


def short(title: str, n: int = 18) -> str:
    return title if len(title) <= n else title[: n - 1] + "…"


# ---------- план пользователя ----------

def to_ptask(t: dict, now: datetime | None = None) -> PTask:
    worked = bool(now and t.get("last_work") == now.date().isoformat())
    return PTask(t["id"], t["title"], t["deadline"], t["est_hours"], t["done_hours"] or 0, t["emoji"], worked)


def work_progress(t: dict, plan: Plan) -> tuple[int, int]:
    """(сколько дней отработал, сколько всего рабочих дней с учётом оставшихся по плану)."""
    done = t.get("days_done") or 0
    return done, done + work_days(plan, t["id"])


def progress_bar(done: int, total: int) -> str:
    cells = min(total, 10)
    filled = round(cells * done / total) if total else 0
    return "🟩" * filled + "⬜️" * (cells - filled)


def user_plan(db: DB, uid: int, now: datetime) -> tuple[Plan, float, dict]:
    u = db.user(uid)
    coef = honest_coef(db.estimate_pairs(uid))
    tasks = [to_ptask(t, now) for t in db.active_tasks(uid)]
    return build_plan(tasks, coef, u["capacity"], now), coef, u


# ---------- карточки ----------

def task_card(t: dict, plan: Plan, coef: float, now: datetime, header: str = "✅ Добавил") -> str:
    p = plan.tasks.get(t["id"])
    lines = [f"{header}: {t['emoji']} <b>{escape(t['title'])}</b>",
             f"🗓 Дедлайн: {fmt_deadline(t)} ({fmt_deadline_left(t, now)})"]
    if t["est_hours"]:
        real = t["est_hours"] * coef
        if abs(coef - 1) >= 0.05:
            lines.append(f"⏱ Ты думаешь {fmt_h(t['est_hours'])}, реально уйдёт ≈ <b>{fmt_h(real)}</b>"
                         f" ({fmt_coef(coef)}: {coef_phrase(coef)})")
        else:
            lines.append(f"⏱ Оценка: {fmt_h(t['est_hours'])}")
    if p:
        st = f"🚦 {STATUS_ICON[p.status]} {STATUS_TEXT[p.status]}"
        if p.status == "red":
            st += f": не хватает ≈ {fmt_h(p.shortfall)}"
        lines.append(st)
        if p.start_by and p.status != "red":
            lines.append(f"▶️ Начни не позже: <b>{fmt_dt(p.start_by)}</b>")
        done, total = work_progress(t, plan)
        left = total - done
        if total >= 2 and left:
            lines.append(f"📆 Осталось рабочих дней: <b>{left}</b>" +
                         (f" из {total}\n{progress_bar(done, total)}" if done else ""))
    return "\n".join(lines)


def task_kb(tid: int) -> InlineKeyboardMarkup:
    return kb([[("⏰ Через 1 ч", f"snooze:{tid}"), ("💪 Делаю", f"doing:{tid}"), ("✅ Сдал", f"done:{tid}")]])


TIME_BTN = "🕐 Уточнить время"


def EST_KB(tid: int, ask_time: bool = False) -> InlineKeyboardMarkup:
    rows = [[("30 мин", f"est:{tid}:0.5"), ("1 ч", f"est:{tid}:1"), ("2 ч", f"est:{tid}:2")],
            [("4 ч", f"est:{tid}:4"), ("8 ч", f"est:{tid}:8"), ("Не знаю", f"est:{tid}:0")]]
    return kb(rows + ([[(TIME_BTN, f"time:{tid}")]] if ask_time else []))


def card_kb(t: dict) -> InlineKeyboardMarkup:
    """Кнопки под карточкой новой задачи."""
    row = [("🗑 Удалить", f"del:{t['id']}")]
    if not t.get("time_set", 1):
        row.insert(0, (TIME_BTN, f"time:{t['id']}"))
    return kb([row])


TIME_KB = lambda tid: kb([[("9:00", f"tset:{tid}:9:00"), ("12:00", f"tset:{tid}:12:00"), ("15:00", f"tset:{tid}:15:00")],
                          [("18:00", f"tset:{tid}:18:00"), ("21:00", f"tset:{tid}:21:00"), ("Не важно", f"tset:{tid}:-")]])


def actual_kb(t: dict) -> InlineKeyboardMarkup:
    tid, e = t["id"], t["est_hours"]
    if e:
        return kb([[(f"Как думал ({fmt_h(e)})", f"act:{tid}:{e}"), (f"Меньше ({fmt_h(e * 0.7)})", f"act:{tid}:{e * 0.7:.2f}")],
                   [(f"В 1,5 раза больше ({fmt_h(e * 1.5)})", f"act:{tid}:{e * 1.5:.2f}")],
                   [(f"В 2 раза больше ({fmt_h(e * 2)})", f"act:{tid}:{e * 2:.2f}"), ("Не считал", f"act:{tid}:0")]])
    return kb([[("1 ч", f"act:{tid}:1"), ("2 ч", f"act:{tid}:2"), ("4 ч", f"act:{tid}:4")],
               [("8 ч", f"act:{tid}:8"), ("Не считал", f"act:{tid}:0")]])


# ---------- список и план на день ----------

def list_text(db: DB, uid: int, now: datetime) -> tuple[str, InlineKeyboardMarkup | None]:
    tasks = db.active_tasks(uid)
    if not tasks:
        return ("Задач нет 🎉\nНапиши, например: <i>кр по математике через 7 дней в 10, 2ч</i>", None)
    plan, coef, _ = user_plan(db, uid, now)
    out = ["📋 <b>Твои задачи</b>", ""]
    rows = []
    for i, t in enumerate(tasks, 1):
        p = plan.tasks.get(t["id"])
        icon = STATUS_ICON[p.status] if p else "⚪️"
        extra = f" · осталось ≈ {fmt_h(p.need)}" if p and p.need else ""
        left = work_days(plan, t["id"]) if p else 0
        if left >= 2:
            extra += f", {left} {days_word(left)} работы"
        out.append(f"{icon} {i}. {t['emoji']} <b>{escape(t['title'])}</b>\n"
                   f"      {fmt_deadline(t)} ({fmt_deadline_left(t, now)}){extra}")
        rows.append([(f"✅ {i}. {short(t['title'])}", f"done:{t['id']}"), ("🗑", f"del:{t['id']}")])
    out += ["", "🟢 успеваешь  🟡 впритык  🔴 не успеваешь  ⚪️ без оценки"]
    return "\n".join(out), kb(rows)


def today_text(db: DB, uid: int, now: datetime, greeting: bool = False) -> tuple[str, InlineKeyboardMarkup | None]:
    plan, coef, u = user_plan(db, uid, now)
    tasks = {t["id"]: t for t in db.active_tasks(uid)}
    head = "☀️ <b>Доброе утро! План на сегодня</b>" if greeting else "📅 <b>План на сегодня</b>"
    out = [head + f" ({fmt_dt(now).split(',')[0]})", ""]
    rows = []
    today = plan.today(now)
    if today:
        total = 0.0
        for tid, h in today:
            t = tasks[tid]
            p = plan.tasks[tid]
            total += h
            d_done, d_total = work_progress(t, plan)
            day_no = (f"\n      📆 день {d_done + 1} из {d_total} {progress_bar(d_done, d_total)}"
                      if d_total >= 2 else "")
            out.append(f"{STATUS_ICON[p.status]} {t['emoji']} {escape(t['title'])} - <b>{fmt_h(h)}</b>"
                       f"  <i>(сдать {fmt_deadline_left(t, now)})</i>{day_no}")
            rows.append([(f"✅ Сделал: {short(t['title'], 16)} ({fmt_h(h)})", f"part:{tid}:{h}")])
        out.append(f"\nИтого: {fmt_h(total)} из {fmt_h(u['capacity'])} в день")
    soon = [t for t in tasks.values() if not t["est_hours"] and (t["deadline"] - now).total_seconds() < 86400 * 2]
    if not today and not soon:
        worked = any(t.get("last_work") == now.date().isoformat() for t in tasks.values())
        out.append("✅ На сегодня всё сделано, дальше отдыхай 💪" if worked else "Сегодня по плану ничего, отдыхай 😎")
    if soon:
        out.append(("\n" if today else "") + "⏳ Скоро сдавать (без оценки времени): " +
                   ", ".join(f"{t['emoji']} {escape(t['title'])} ({fmt_deadline_left(t, now)})" for t in soon))
    red = [p for p in plan.tasks.values() if p.status == "red"]
    if red:
        out.append("\n🔴 <b>Красная зона</b>")
        for p in red:
            out.append(f"• {escape(p.task.title)}: не хватает ≈ {fmt_h(p.shortfall)}")
        out.append("Что делать: подними часы в день в ⚙️ Настройках, сократи задачу или договорись о переносе.")
    if abs(coef - 1) >= 0.05:
        out.append(f"\n🧠 План учитывает, что {coef_phrase(coef)} ({fmt_coef(coef)}).")
    return "\n".join(out), (kb(rows) if rows else None)


# ---------- напоминания ----------

# Тон напоминаний становится тревожнее с каждой ступенью
STAGE_TEXT = {
    0: "🙂 Не забудь про дедлайн",
    1: "😐 Меньше суток до дедлайна",
    2: "😬 Дедлайн уже сегодня",
    3: "🚨 Совсем скоро дедлайн!",
    4: "🔥 Последние минуты! Сдаёшь?",
    OVERDUE_STAGE: "⌛ Дедлайн наступил",
}


# Для задач без времени: напоминания по дням, без «осталось 2 ч»
STAGE_TEXT_DAY = {
    0: "🙂 Не забудь про дедлайн",
    1: "😐 Сдавать завтра",
    2: "😬 Сдавать сегодня",
    OVERDUE_STAGE: "⌛ День дедлайна закончился",
}


def reminder_text(t: dict, stage: int, plan: Plan | None, now: datetime) -> str:
    if t.get("time_set", 1):
        head = STAGE_TEXT[stage]
        if stage != OVERDUE_STAGE:
            head += f" - осталось {fmt_remaining(t['deadline'], now)}"
    else:
        head = STAGE_TEXT_DAY.get(stage, STAGE_TEXT_DAY[2])
        if stage == 0:
            head += f" - {fmt_day_left(t['deadline'], now)}"
    lines = [head, f"{t['emoji']} <b>{escape(t['title'])}</b> - {fmt_deadline(t)}"]
    p = plan.tasks.get(t["id"]) if plan else None
    if stage == OVERDUE_STAGE:
        lines.append("Успел сдать?")
    elif p and p.need:
        lines.append(f"Осталось работы ≈ {fmt_h(p.need)} · {STATUS_ICON[p.status]} {STATUS_TEXT[p.status]}")
    return "\n".join(lines)


def overdue_kb(tid: int) -> InlineKeyboardMarkup:
    return kb([[("✅ Сдал", f"done:{tid}"), ("❌ Не успел", f"fail:{tid}")]])


# ---------- группа ----------

def group_card(db: DB, t: dict, now: datetime, header: str = "👥 Дедлайн группы") -> str:
    done = db.group_done(t["id"])
    total = t["members"] or "?"
    bar = ""
    if isinstance(total, int) and total > 0:
        filled = round(10 * len(done) / total)
        bar = "\n" + "🟩" * filled + "⬜️" * (10 - filled)
    names = f"\n<i>Уже сдали: {escape(', '.join(done[:8]))}{' и др.' if len(done) > 8 else ''}</i>" if done else ""
    return (f"{header}\n{t['emoji']} <b>{escape(t['title'])}</b>\n"
            f"🗓 {fmt_deadline(t)} ({fmt_deadline_left(t, now)})\n"
            f"Сдали: <b>{len(done)} из {total}</b>{bar}{names}")


def group_kb(tid: int) -> InlineKeyboardMarkup:
    return kb([[("✅ Я сдал", f"g:done:{tid}"), ("➕ Себе в план", f"g:mine:{tid}")]])
