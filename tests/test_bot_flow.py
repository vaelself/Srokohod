"""Прогон бота целиком без интернета: подставляем «фальшивый Telegram» и смотрим, что бот отвечает."""
import asyncio
import itertools
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.methods import (AnswerCallbackQuery, EditMessageReplyMarkup, EditMessageText, GetChatMemberCount,
                             GetMe, SendMessage, SendPhoto, SetMyCommands)
from aiogram.types import CallbackQuery, Chat, Message, Update, User

import main
from bot import config, scheduler
from bot.db import DB

ids = itertools.count(100)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def close(self):
        pass

    async def stream_content(self, *a, **k):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="Срокоход", username="srokohod_bot")
        if isinstance(method, GetChatMemberCount):
            return 26
        if isinstance(method, (SendMessage, SendPhoto, EditMessageText)):
            chat_id = getattr(method, "chat_id", 0) or 0
            return Message(message_id=next(ids), date=datetime.now(),
                           chat=Chat(id=chat_id, type="private" if chat_id > 0 else "supergroup"),
                           text=getattr(method, "text", None), caption=getattr(method, "caption", None))
        return True


class Sim:
    def __init__(self):
        self.session = FakeSession()
        self.bot = Bot("42:TEST", session=self.session, default=DefaultBotProperties(parse_mode="HTML"))
        self.db = DB(":memory:")
        self.dp = main.build_dispatcher(self.db)
        self.time = datetime(2026, 12, 3, 17, 40)  # четверг
        config.now = lambda: self.time
        self.last_msg = {}

    def out(self):
        res = [c for c in self.session.calls if not isinstance(c, (GetMe, GetChatMemberCount, SetMyCommands))]
        self.session.calls.clear()
        return res

    async def say(self, uid, text, chat_id=None, name="Слава"):
        chat_id = chat_id or uid
        ctype = "private" if chat_id > 0 else "supergroup"
        msg = Message(message_id=next(ids), date=datetime.now(), chat=Chat(id=chat_id, type=ctype, title="Группа"),
                      from_user=User(id=uid, is_bot=False, first_name=name), text=text)
        if text.startswith("/"):
            from aiogram.types import MessageEntity
            msg = msg.model_copy(update={"entities": [MessageEntity(type="bot_command", offset=0,
                                                                    length=len(text.split()[0]))]})
        await self.dp.feed_update(self.bot, Update(update_id=next(ids), message=msg))
        return self.out()

    async def press(self, uid, data, chat_id=None, name="Слава", text="📋 x"):
        chat_id = chat_id or uid
        ctype = "private" if chat_id > 0 else "supergroup"
        msg = Message(message_id=next(ids), date=datetime.now(), chat=Chat(id=chat_id, type=ctype), text=text)
        cq = CallbackQuery(id=str(next(ids)), from_user=User(id=uid, is_bot=False, first_name=name),
                           chat_instance="x", data=data, message=msg)
        await self.dp.feed_update(self.bot, Update(update_id=next(ids), callback_query=cq))
        return self.out()

    async def tick(self):
        await scheduler.tick(self.bot, self.db, self.time)
        return self.out()


def texts(calls):
    return [getattr(c, "text", None) or getattr(c, "caption", None) or "" for c in calls]


def show(title, calls):
    print(f"\n===== {title} =====")
    for c in calls:
        name = type(c).__name__
        body = getattr(c, "text", None) or getattr(c, "caption", None) or ""
        kb = getattr(c, "reply_markup", None)
        btns = ""
        if kb is not None and hasattr(kb, "inline_keyboard"):
            btns = "  [" + " | ".join(b.text for r in kb.inline_keyboard for b in r) + "]"
        print(f"-> {name} to {getattr(c, 'chat_id', '')}: {body}{btns}")


def test_full_flow():
    asyncio.run(_flow())


async def _flow():
    s = Sim()
    U, F, G = 111, 222, -1001

    r = await s.say(U, "/start"); show("/start", r)
    assert "Срокоход" in texts(r)[0]

    r = await s.say(U, "кр по математике завтра в 10"); show("добавить без оценки", r)
    assert "Сколько часов" in texts(r)[0]
    tid1 = s.db.active_tasks(U)[0]["id"]
    r = await s.press(U, f"est:{tid1}:2"); show("оценка 2 ч", r)
    assert "Начни не позже" in texts(r)[0]

    r = await s.say(U, "курсовая через 3 дня, 12ч"); show("курсовая", r)
    r = await s.say(U, "реферат по истории"); show("без даты", r)
    assert "когда дедлайн" in texts(r)[0]
    r = await s.say(U, "в следующий понедельник в 18"); show("дата для реферата", r)
    assert "Реферат" in texts(r)[0]

    r = await s.say(U, "/list"); show("/list", r)
    r = await s.say(U, "/today"); show("/today", r)
    r = await s.say(U, "/week"); show("/week", r)
    assert isinstance(r[0], SendPhoto)
    with open("tests/week_demo.png", "wb") as f:
        f.write(r[0].photo.data)

    # честное время: сдал кр, ушло в 2 раза больше
    r = await s.press(U, f"done:{tid1}"); show("сдал", r)
    r = await s.press(U, f"act:{tid1}:4"); show("реально 4 ч", r)
    assert "×" in texts(r)[0]
    r = await s.say(U, "/stats"); show("/stats", r)

    # напарник
    r = await s.say(U, "/buddy"); show("/buddy", r)
    code = s.db.user(U)["buddy_code"]
    r = await s.say(F, f"/start buddy_{code}", name="Дима"); show("друг принял", r)
    assert s.db.user(U)["buddy_id"] == F

    # настройки
    r = await s.press(U, "set:cap:2", text="⚙️"); show("часы в день = 2", r)

    # группа
    r = await s.say(U, "/add кр по физике послезавтра в 12", chat_id=G); show("группа /add", r)
    gid = s.db.group_tasks(G)[0]["id"]
    r = await s.press(U, f"g:done:{gid}", chat_id=G, text="👥 Новый дедлайн группы"); show("Слава сдал", r)
    r = await s.press(F, f"g:done:{gid}", chat_id=G, name="Дима", text="👥 Новый дедлайн группы"); show("Дима сдал", r)
    assert "Сдали: <b>2 из 25</b>" in texts(r)[1]
    r = await s.press(333, f"g:mine:{gid}", chat_id=G, name="Новичок"); show("не стартовал бота", r)
    r = await s.press(F, f"g:mine:{gid}", chat_id=G, name="Дима"); show("Дима себе в план", r)

    # время идёт: планировщик
    s.time = datetime(2026, 12, 4, 9, 0)
    r = await s.tick(); show("пт 9:00 - утренний план и напоминания", r)
    s.time = datetime(2026, 12, 4, 9, 1)
    r = await s.tick(); show("через минуту - ничего лишнего", r)
    assert all("Доброе утро" not in t for t in texts(r))

    s.time = datetime(2026, 12, 6, 9, 0)
    r = await s.tick(); show("вс 9:00 - курсовая без времени: «сдавать сегодня»", r)
    assert any("Сдавать сегодня" in t and "Курсовая" in t for t in texts(r))
    s.time = datetime(2026, 12, 6, 22, 0)
    r = await s.tick(); show("вс 22:00 - день дедлайна курсовой закончился - напарнику", r)
    assert any(c.chat_id == F and "не отметил" in c.text for c in r if isinstance(c, SendMessage))
    assert not any("осталось" in t and "Курсовая" in t for t in texts(r))

    # демо-режим для защиты
    s.time = datetime(2026, 12, 8, 11, 0)
    D = 444
    await s.say(D, "/start", name="Лектор")
    r = await s.say(D, "/demo"); show("/demo", r)
    assert len(s.db.active_tasks(D)) == 4
    r = await s.say(D, "/today"); show("демо /today", r)
    r = await s.say(D, "/week")
    with open("tests/week_demo.png", "wb") as f:
        f.write(r[0].photo.data)
    r = await s.say(D, "/stats"); show("демо /stats", r)
    r = await s.say(D, "/reset"); show("/reset", r)
    assert s.db.active_tasks(D)  # без подтверждения ничего не удаляется
    r = await s.press(D, "reset:no")
    assert s.db.active_tasks(D) and "ничего не удаляю" in texts(r)[0]
    await s.say(D, "/reset")
    r = await s.press(D, "reset:yes")
    assert not s.db.active_tasks(D) and not s.db.finished(D) and "удалены" in texts(r)[0]
    r = await s.say(D, "/reset")
    assert "нет задач" in texts(r)[0]

    # кнопка «Команды» и /commands
    C = 333
    r = await s.say(C, "/start")
    assert any(b.text == "📖 Команды" for row in r[0].reply_markup.keyboard for b in row)
    for msg in ("📖 Команды", "/commands"):
        r = await s.say(C, msg); show(msg, r)
        assert len(r) == 1 and "Команды бота" in texts(r)[0] and "/today" in texts(r)[0]
    assert s.db.active_tasks(C) == []  # кнопка не превратилась в задачу

    # «отвечаю завтра»: без выдуманных 23:59, время можно уточнить кнопкой
    s.time = datetime(2026, 12, 3, 19, 15)
    V = 555
    await s.say(V, "/start")
    r = await s.say(V, "отвечаю завтра по машинке"); show("без времени", r)
    card = texts(r)[0]
    assert "Дедлайн: пт 4 дек (завтра)" in card and "23:59" not in card and "09:00" not in card
    tid = s.db.active_tasks(V)[0]["id"]
    assert any(b.callback_data == f"time:{tid}" for row in r[0].reply_markup.inline_keyboard for b in row)
    await s.press(V, f"est:{tid}:1")
    r = await s.press(V, f"time:{tid}"); show("уточнить время", r)
    assert "Во сколько" in texts(r)[0]
    r = await s.say(V, "14:30"); show("ввели 14:30", r)
    assert "пт 4 дек, 14:30" in texts(r)[0]
    t = s.db.task(tid)
    assert t["time_set"] == 1 and t["deadline"] == datetime(2026, 12, 4, 14, 30)
    await s.say(V, "дз по англу в пятницу")
    tid2 = next(t["id"] for t in s.db.active_tasks(V) if t["title"] == "Дз по англу")
    await s.press(V, f"time:{tid2}")
    r = await s.press(V, f"tset:{tid2}:-"); show("время не важно", r)
    assert s.db.task(tid2)["time_set"] == 0 and "пт 4 дек (завтра)" in texts(r)[0]

    # счётчик рабочих дней: длинная задача, каждый день «Сделал»
    s.time = datetime(2026, 12, 10, 10, 0)
    K = 666
    await s.say(K, "/start")
    r = await s.say(K, "курсовая по праву через 6 дней, 6ч"); show("длинная задача", r)
    assert "Осталось рабочих дней: <b>6</b>" in texts(r)[0]
    kid = s.db.active_tasks(K)[0]["id"]
    r = await s.say(K, "/today"); show("план, день 1", r)
    assert "день 1 из 6" in texts(r)[0]
    assert "Итого: 1 ч из 3 ч" in texts(r)[0]
    part = next(b.callback_data for row in r[0].reply_markup.inline_keyboard for b in row)
    r = await s.press(K, part); show("сделал день 1", r)
    toast = next(c.text for c in r if isinstance(c, AnswerCallbackQuery))
    assert "Осталось 5 дней работы" in toast, toast
    assert "Курсовая" not in texts([c for c in r if isinstance(c, EditMessageText)])[0]  # на сегодня закрыто
    r = await s.press(K, part); toast = next(c.text for c in r if isinstance(c, AnswerCallbackQuery))
    assert s.db.task(kid)["days_done"] == 1  # второе нажатие в тот же день не считается новым днём
    s.time = datetime(2026, 12, 11, 10, 0)
    r = await s.say(K, "/today"); show("план, день 2", r)
    assert "день 2 из 6" in texts(r)[0]
    r = await s.say(K, "📋 Мои задачи"); show("список", r)
    assert "5 дней работы" in texts(r)[0]


if __name__ == "__main__":
    asyncio.run(_flow())

