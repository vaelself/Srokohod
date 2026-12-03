"""Мозг бота: «честное время», автоплан по дням, красная зона и ступени напоминаний.

Ничего не знает про Telegram и базу - только чистые функции, поэтому легко тестируется.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

WORK_START = 9    # считаем, что учиться можно с 9:00
WORK_END = 23     # ...до 23:00
WINDOW = WORK_END - WORK_START

# Ступени напоминаний: за сколько до дедлайна. Чем ближе - тем чаще и тревожнее.
STAGES = [timedelta(days=3), timedelta(days=1), timedelta(hours=6),
          timedelta(hours=2), timedelta(minutes=30), timedelta(0)]
OVERDUE_STAGE = len(STAGES) - 1
GROUP_STAGES = {1, 3, OVERDUE_STAGE}  # в общий чат группы - только самые важные


# ---------- «Честное время» ----------

def honest_coef(pairs: list[tuple[float, float]]) -> float:
    """Во сколько раз человек обычно недооценивает задачи.

    pairs - (оценка, сколько ушло на самом деле). Берём медиану отношений и
    «подтягиваем» её к 1, пока данных мало, чтобы одна неудачная задача не
    сломала прогноз. Результат ограничен 0.5..3.
    """
    ratios = [a / e for e, a in pairs if e and e > 0 and a and a > 0]
    if not ratios:
        return 1.0
    n = len(ratios)
    weight = n / (n + 2)  # 1 задача -> 33% доверия, 4 -> 67%, 10 -> 83%
    coef = 1 + (median(ratios) - 1) * weight
    return round(min(3.0, max(0.5, coef)), 2)


def coef_phrase(coef: float) -> str:
    if coef >= 1.05:
        return f"ты обычно недооцениваешь задачи на {round((coef - 1) * 100)}%"
    if coef <= 0.95:
        return f"ты обычно справляешься на {round((1 - coef) * 100)}% быстрее, чем думаешь"
    return "ты оцениваешь время почти точно"


# ---------- Автоплан ----------

@dataclass
class PTask:
    id: int
    title: str
    deadline: datetime
    est_hours: float | None = None
    done_hours: float = 0.0
    emoji: str = "📌"
    worked_today: bool = False  # сегодняшнюю порцию уже сделал: остаток раскладываем с завтра


@dataclass
class TaskPlan:
    task: PTask
    need: float                  # сколько реально осталось работы (с коэффициентом)
    status: str                  # ok | critical | red | free
    slack: float = 0.0           # запас в часах
    shortfall: float = 0.0       # на сколько часов не успеваешь
    start_by: datetime | None = None


@dataclass
class Plan:
    days: dict[date, list[tuple[int, float]]] = field(default_factory=dict)
    tasks: dict[int, TaskPlan] = field(default_factory=dict)

    def today(self, now: datetime) -> list[tuple[int, float]]:
        return self.days.get(now.date(), [])


def need_hours(t: PTask, coef: float) -> float:
    if not t.est_hours:
        return 0.0
    return max(0.0, t.est_hours * coef - (t.done_hours or 0.0))


def available(day: date, start: datetime, end: datetime, capacity: float) -> float:
    """Сколько часов учёбы влезает в день `day` между start и end.

    Дневную норму (capacity) можно отработать в любое время окна 9:00-23:00,
    поэтому берём минимум из нормы и оставшегося времени окна.
    """
    w0 = datetime.combine(day, datetime.min.time()).replace(hour=WORK_START)
    w1 = w0.replace(hour=WORK_END)
    a, b = max(w0, start), min(w1, end)
    if b <= a:
        return 0.0
    return min(capacity, (b - a).total_seconds() / 3600)


def _days(now: datetime, until: datetime):
    d = now.date()
    while d <= until.date():
        yield d
        d += timedelta(days=1)


def start_by(need: float, deadline: datetime, now: datetime, capacity: float) -> datetime | None:
    """Самый поздний момент, когда ещё можно начать (если работать по максимуму)."""
    if need <= 0:
        return None
    left = need
    d = deadline.date()
    while d >= now.date():
        av = available(d, now, deadline, capacity)
        if av >= left - 1e-9:
            w_end = min(deadline, datetime.combine(d, datetime.min.time()).replace(hour=WORK_END))
            return max(now, w_end - timedelta(hours=left))
        left -= av
        d -= timedelta(days=1)
    return now  # уже поздно - начинать надо было вчера


def _allocate(tasks: list[PTask], needs: dict[int, float], now: datetime,
              capacity: float, even: bool, urgent: set[int]) -> tuple[dict, dict]:
    remaining = dict(needs)
    days: dict[date, list[tuple[int, float]]] = {}
    if not tasks:
        return days, remaining
    last = max(t.deadline for t in tasks)
    order = sorted(tasks, key=lambda t: t.deadline)
    for d in _days(now, last):
        cap_left = available(d, now, datetime.max, capacity)
        for t in order:
            r = remaining[t.id]
            if r <= 1e-9 or cap_left <= 1e-9:
                continue
            if t.worked_today and d == now.date() and t.deadline.date() > d:
                continue
            av = available(d, now, t.deadline, capacity)
            if av <= 0:
                continue
            if even and t.id not in urgent:
                days_left = sum(1 for dd in _days(now, t.deadline)
                                if dd >= d and available(dd, now, t.deadline, capacity) > 0)
                share = r / max(1, days_left)
            else:
                share = r
            x = min(share, av, cap_left, r)
            x = min(r, max(0.25, math.ceil(x * 4) / 4))  # шаг 15 минут
            x = min(x, cap_left) if cap_left >= 0.25 else 0
            if x <= 0:
                continue
            days.setdefault(d, []).append((t.id, round(x, 2)))
            remaining[t.id] = r - x
            cap_left -= x
    return days, remaining


def build_plan(tasks: list[PTask], coef: float, capacity: float, now: datetime) -> Plan:
    plan = Plan()
    active = [t for t in tasks if t.deadline > now]
    needs = {t.id: need_hours(t, coef) for t in active}

    # 1) Красная зона по правилу «раньше дедлайн - раньше делаем» (EDF):
    #    успеваю задачу k, если всё, что сдаётся до неё (вместе с ней), влезает в свободные часы.
    cum = 0.0
    for t in sorted(active, key=lambda t: t.deadline):
        cum += needs[t.id]
        cap_until = sum(available(d, now, t.deadline, capacity) for d in _days(now, t.deadline))
        slack = cap_until - cum
        if needs[t.id] <= 0:
            status = "free" if not t.est_hours else "ok"
            if t.deadline - now < timedelta(hours=24):
                status = "critical" if t.est_hours is None else status
        elif slack < -1e-9:
            status = "red"
        elif slack < capacity:  # запас меньше одного учебного дня
            status = "critical"
        else:
            status = "ok"
        plan.tasks[t.id] = TaskPlan(
            task=t, need=round(needs[t.id], 2), status=status, slack=round(slack, 2),
            shortfall=round(max(0.0, -slack), 2),
            start_by=start_by(needs[t.id], t.deadline, now, capacity),
        )

    # 2) Распределяем работу по дням: равномерно, а горящие - сразу.
    urgent = {i for i, p in plan.tasks.items() if p.status in ("red", "critical")}
    planned = [t for t in active if needs[t.id] > 0]
    days, rem = _allocate(planned, needs, now, capacity, even=True, urgent=urgent)
    if any(v > 0.01 for v in rem.values()):
        days, rem = _allocate(planned, needs, now, capacity, even=False, urgent=urgent)
    plan.days = days
    return plan


# ---------- Напоминания ----------

# Задача без времени: напоминаем по дням. За 3 дня и накануне утром, утром в день сдачи,
# а «успел сдать?» спрашиваем вечером, потому что сдача могла быть и в 18:00.
DAY_STAGES = (0, 1, 2, OVERDUE_STAGE)
GROUP_DAY_STAGES = {1, 2, OVERDUE_STAGE}


def stage_moments(deadline: datetime, time_set: bool = True) -> dict[int, datetime]:
    if time_set:
        return {i: deadline - off for i, off in enumerate(STAGES)}
    morning = deadline.replace(hour=9, minute=0)
    return {0: morning - timedelta(days=3), 1: morning - timedelta(days=1), 2: morning,
            OVERDUE_STAGE: max(deadline, deadline.replace(hour=21, minute=0))}


def due_stage(deadline: datetime, now: datetime, last_stage: int, allowed: set[int] | None = None,
              time_set: bool = True) -> int | None:
    """Какую ступень напоминания пора отправить (самую свежую из наступивших)."""
    best = None
    for i, at in sorted(stage_moments(deadline, time_set).items()):
        if allowed is not None and i not in allowed:
            continue
        if i > last_stage and at <= now:
            best = i
    return best


def initial_stage(deadline: datetime, now: datetime, time_set: bool = True) -> int:
    """При добавлении задачи помечаем уже прошедшие ступени как отправленные, кроме дедлайна."""
    passed = [i for i, at in stage_moments(deadline, time_set).items() if i != OVERDUE_STAGE and at <= now]
    return max(passed) if passed else -1


# ---------- Удобные подписи ----------

WD = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MON = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


def fmt_dt(dt: datetime) -> str:
    return f"{WD[dt.weekday()]} {dt.day} {MON[dt.month - 1]}, {dt:%H:%M}"


def work_days(plan: Plan, tid: int) -> int:
    """Сколько ещё дней по плану придётся садиться за задачу."""
    return sum(1 for items in plan.days.values() if any(i == tid for i, _ in items))


def days_word(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return "день"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "дня"
    return "дней"


def fmt_day(dt: datetime) -> str:
    return f"{WD[dt.weekday()]} {dt.day} {MON[dt.month - 1]}"


def fmt_day_left(dt: datetime, now: datetime) -> str:
    n = (dt.date() - now.date()).days
    if n < 0:
        return "просрочено"
    return {0: "сегодня", 1: "завтра", 2: "послезавтра"}.get(n, f"через {n} дн.")


def fmt_deadline(t: dict) -> str:
    """Дедлайн задачи: с временем, только если его указали."""
    return fmt_dt(t["deadline"]) if t.get("time_set", 1) else fmt_day(t["deadline"])


def fmt_deadline_left(t: dict, now: datetime) -> str:
    return fmt_left(t["deadline"], now) if t.get("time_set", 1) else fmt_day_left(t["deadline"], now)


def fmt_left(dt: datetime, now: datetime) -> str:
    sec = (dt - now).total_seconds()
    if sec <= 0:
        return "просрочено"
    mins = int(sec // 60)
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    if d >= 2:
        return f"через {d} дн."
    if d == 1:
        return f"через 1 дн. {h} ч"
    if h:
        return f"через {h} ч {m} мин" if m and h < 3 else f"через {h} ч"
    return f"через {m} мин"


def fmt_h(h: float) -> str:
    if h < 1:
        return f"{round(h * 60)} мин"
    v = round(h * 4) / 4
    return (f"{v:g}".replace(".", ",")) + " ч"


def fmt_remaining(dt: datetime, now: datetime) -> str:
    """«2 дн. 14 ч», «5 ч 20 мин», «25 мин»."""
    mins = max(0, int((dt - now).total_seconds() // 60))
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    if d:
        return f"{d} дн. {h} ч" if h else f"{d} дн."
    if h:
        return f"{h} ч {m} мин" if m else f"{h} ч"
    return f"{m} мин"


def fmt_coef(c: float) -> str:
    return f"×{c:g}".replace(".", ",")
