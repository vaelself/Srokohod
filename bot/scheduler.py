"""Фоновый цикл: раз в TICK_SECONDS проверяет, кому что пора прислать."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from html import escape

from aiogram import Bot

from . import config
from .db import DB
from .handlers import buddy
from .planner import GROUP_DAY_STAGES, GROUP_STAGES, OVERDUE_STAGE, due_stage, fmt_deadline, fmt_h
from .services import (group_card, group_kb, overdue_kb, reminder_text, task_kb, today_text,
                       user_plan)

log = logging.getLogger("scheduler")


async def _send(bot: Bot, chat_id: int, text: str, markup=None) -> None:
    try:
        await bot.send_message(chat_id, text, reply_markup=markup)
    except Exception as e:  # пользователь заблокировал бота и т.п.
        log.warning("send to %s failed: %s", chat_id, e)


async def tick(bot: Bot, db: DB, now: datetime) -> None:
    plans: dict[int, tuple] = {}

    def plan_for(uid: int):
        if uid not in plans:
            plans[uid] = user_plan(db, uid, now)
        return plans[uid]

    # 1) Утренний план на день
    for u in db.all_users():
        today = now.date().isoformat()
        if u["last_digest"] != today and u["digest_hour"] <= now.hour < 22 and db.active_tasks(u["id"]):
            db.set_user(u["id"], last_digest=today)
            text, markup = today_text(db, u["id"], now, greeting=now.hour < 12)
            await _send(bot, u["id"], text, markup)

    # 2) Напоминания по задачам
    for t in db.active_tasks():
        if t["is_group"]:
            ts = bool(t["time_set"])
            stage = due_stage(t["deadline"], now, t["last_stage"], allowed=GROUP_STAGES if ts else GROUP_DAY_STAGES,
                              time_set=ts)
            if stage is None:
                continue
            db.update_task(t["id"], last_stage=stage, **({"status": "done"} if stage == OVERDUE_STAGE else {}))
            header = {1: "⏰ Завтра дедлайн группы", 2: "📅 Сегодня дедлайн группы", 3: "🚨 2 часа до дедлайна группы",
                      OVERDUE_STAGE: "⌛ Дедлайн группы наступил"}[stage]
            await _send(bot, t["chat_id"], group_card(db, t, now, header=header),
                        None if stage == OVERDUE_STAGE else group_kb(t["id"]))
            continue

        uid = t["owner_id"]
        snoozed = t["snooze_until"] and t["snooze_until"] > now

        # отложенное «напомни через час»
        if t["snooze_until"] and not snoozed:
            db.update_task(t["id"], snooze_until=None)
            plan = plan_for(uid)[0]
            await _send(bot, uid, "⏰ Напоминаю, как просил\n" + reminder_text(t, 1, plan, now).split("\n", 1)[1],
                        task_kb(t["id"]))
            continue

        stage = due_stage(t["deadline"], now, t["last_stage"], time_set=bool(t["time_set"]))
        if stage is not None and (not snoozed or stage == OVERDUE_STAGE):
            plan = plan_for(uid)[0]
            if stage == OVERDUE_STAGE:
                db.update_task(t["id"], last_stage=stage, status="overdue")
                await _send(bot, uid, reminder_text(t, stage, plan, now), overdue_kb(t["id"]))
                await buddy.notify_overdue(bot, db, t)
            else:
                db.update_task(t["id"], last_stage=stage)
                await _send(bot, uid, reminder_text(t, stage, plan, now), task_kb(t["id"]))
            continue

        if snoozed:
            continue

        # «пора начинать» и «красная зона» из автоплана
        plan = plan_for(uid)[0]
        p = plan.tasks.get(t["id"])
        if not p:
            continue
        if p.status == "red" and not t["red_sent"]:
            db.update_task(t["id"], red_sent=1, start_sent=1)
            await _send(bot, uid,
                        f"🔴 <b>Красная зона</b>: {t['emoji']} {escape(t['title'])}\n"
                        f"Даже если работать по {fmt_h(db.user(uid)['capacity'])} в день, не хватает ≈ "
                        f"<b>{fmt_h(p.shortfall)}</b>.\nНачни сегодня, подними часы в /settings "
                        f"или договорись о переносе.", task_kb(t["id"]))
        elif p.start_by and now >= p.start_by and not t["start_sent"] and not t["done_hours"]:
            db.update_task(t["id"], start_sent=1)
            await _send(bot, uid,
                        f"▶️ <b>Пора начинать</b>: {t['emoji']} {escape(t['title'])}\n"
                        f"Работы ≈ {fmt_h(p.need)}, дедлайн {fmt_deadline(t)}. Если отложить ещё, "
                        f"придётся сидеть ночью 🌚", task_kb(t["id"]))


async def run(bot: Bot, db: DB) -> None:
    while True:
        try:
            await tick(bot, db, config.now())
        except Exception:
            log.exception("tick failed")
        await asyncio.sleep(config.TICK_SECONDS)
