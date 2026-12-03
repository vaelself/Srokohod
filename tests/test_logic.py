from datetime import datetime, timedelta

from bot.nlp import parse, parse_hours
from bot.planner import (PTask, build_plan, due_stage, honest_coef, initial_stage,
                         start_by, OVERDUE_STAGE)

NOW = datetime(2026, 12, 3, 17, 40)  # четверг


# ---------- разбор фраз ----------

def test_weekday_and_time():
    p = parse("кр по математике в четверг в 10", NOW)
    assert p.title == "Кр по математике" and p.emoji == "📝"
    assert p.deadline == datetime(2026, 12, 10, 10, 0)


def test_tomorrow_default_time_and_effort():
    p = parse("курсовая 15 декабря 8ч", NOW)
    assert (p.title, p.deadline, p.effort_hours, p.time_set) == ("Курсовая", datetime(2026, 12, 15, 9, 0), 8.0, False)
    p = parse("домашка по англу завтра", NOW)
    assert p.deadline == datetime(2026, 12, 4, 9, 0) and not p.time_set


def test_relative_and_numeric_dates():
    assert parse("реферат через 3 дня на 4 часа", NOW).deadline == datetime(2026, 12, 6, 9, 0)
    assert parse("позвонить через 2 часа", NOW).deadline == datetime(2026, 12, 3, 19, 40)
    assert parse("лаба к 18.12 в 9 утра", NOW).deadline == datetime(2026, 12, 18, 9, 0)
    assert parse("зачёт 10.01.2027 в 7 вечера", NOW).deadline == datetime(2027, 1, 10, 19, 0)


def test_next_week_and_minutes():
    assert parse("проект в следующую среду", NOW).deadline == datetime(2026, 12, 9, 9, 0)
    assert abs(parse("дз в 14:30 40 мин", NOW).effort_hours - 2 / 3) < 1e-6


def test_exam_without_time_is_morning_not_end_of_day():
    p = parse("экзамен через 11 дней", NOW)
    assert p.title == "Экзамен" and p.deadline == datetime(2026, 12, 14, 9, 0)
    assert parse("кр по математике в пятницу", NOW).deadline == datetime(2026, 12, 4, 9, 0)
    assert parse("зачёт 20.12 в 14:00", NOW).deadline == datetime(2026, 12, 20, 14, 0)  # время указано - его и берём
    assert parse("кр сегодня", NOW).deadline == datetime(2026, 12, 3, 23, 59)  # утро уже прошло
    assert parse("через 11 дней", NOW, emoji="🔥").deadline == datetime(2026, 12, 14, 9, 0)  # дата отдельным сообщением


def test_no_deadline():
    p = parse("просто задача", NOW)
    assert p.deadline is None and p.title == "Просто задача"


def test_parse_hours():
    assert parse_hours("2") == 2 and parse_hours("1,5 ч") == 1.5 and parse_hours("30 мин") == 0.5
    assert parse_hours("много") is None


# ---------- честное время ----------

def test_honest_coef():
    assert honest_coef([]) == 1.0
    one = honest_coef([(2, 4)])               # одна задача - сильно не верим
    many = honest_coef([(2, 4)] * 10)          # десять - почти верим
    assert 1 < one < many < 2
    assert honest_coef([(1, 100)] * 50) == 3.0  # ограничение сверху


# ---------- автоплан ----------

def test_plan_spreads_work_and_fits_capacity():
    tasks = [PTask(1, "Курсовая", datetime(2026, 12, 10, 23, 59), est_hours=10)]
    plan = build_plan(tasks, coef=1.0, capacity=3, now=datetime(2026, 12, 4, 9, 0))
    total = sum(h for day in plan.days.values() for _, h in day)
    assert abs(total - 10) < 0.3
    assert all(sum(h for _, h in d) <= 3 + 1e-9 for d in plan.days.values())
    assert plan.tasks[1].status == "ok"
    # равномерно, а не всё в первый день
    assert plan.days[datetime(2026, 12, 4).date()][0][1] < 3


def test_red_zone_when_not_fitting():
    tasks = [PTask(1, "Курсовая", datetime(2026, 12, 5, 23, 59), est_hours=10),
             PTask(2, "Кр", datetime(2026, 12, 4, 12, 0), est_hours=1)]
    plan = build_plan(tasks, coef=1.5, capacity=3, now=datetime(2026, 12, 4, 9, 0))
    assert plan.tasks[1].status == "red" and plan.tasks[1].shortfall > 0
    assert plan.tasks[2].status in ("critical", "red")


def test_coef_changes_need():
    t = [PTask(1, "Эссе", datetime(2026, 12, 20, 23, 59), est_hours=4, done_hours=1)]
    assert build_plan(t, 2.0, 3, NOW).tasks[1].need == 7.0


def test_start_by():
    dl = datetime(2026, 12, 10, 22, 0)
    s = start_by(6, dl, NOW, capacity=3)
    assert s == datetime(2026, 12, 9, 20, 0)  # 3 ч в среду вечером + 3 ч в четверг


# ---------- ступени напоминаний ----------

def test_due_stage():
    dl = datetime(2026, 12, 5, 12, 0)
    assert due_stage(dl, datetime(2026, 12, 1, 12, 0), -1) is None
    assert due_stage(dl, datetime(2026, 12, 4, 13, 0), -1) == 1      # за сутки (3 дня пропущены)
    assert due_stage(dl, datetime(2026, 12, 4, 13, 0), 1) is None
    assert due_stage(dl, dl, 4) == OVERDUE_STAGE
    assert due_stage(dl, datetime(2026, 12, 5, 11, 0), -1, allowed={1, 3}) == 3


def test_initial_stage_skips_past_reminders():
    dl = NOW + timedelta(hours=1)
    assert initial_stage(dl, NOW) == 3   # 3 дня, сутки, 6 ч, 2 ч уже прошли
    assert due_stage(dl, NOW, initial_stage(dl, NOW)) is None


def test_example_in_seven_days():
    p = parse("кр по математике через 7 дней в 10, 2ч", NOW)
    assert p.title == "Кр по математике"
    assert p.deadline == (NOW + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
    assert p.effort_hours == 2


def test_no_time_means_date_only():
    # «отвечаю завтра»: время не указано, поэтому бот не выдумывает 23:59 и не показывает время
    from bot.planner import fmt_deadline, fmt_deadline_left
    p = parse("отвечаю завтра по машинке", NOW)
    assert p.title == "Отвечаю по машинке" and p.emoji == "🎤" and not p.time_set
    t = {"deadline": p.deadline, "time_set": 0}
    assert fmt_deadline(t) == "пт 4 дек" and fmt_deadline_left(t, NOW) == "завтра"
    assert parse("отвечаю завтра в 14", NOW).time_set
    assert parse("позвонить через 2 часа", NOW).time_set


def test_day_reminders_without_time():
    from bot.planner import OVERDUE_STAGE, due_stage, initial_stage
    dl = datetime(2026, 12, 4, 9, 0)  # «завтра», без времени
    first = initial_stage(dl, NOW, time_set=False)
    assert first == 1  # «накануне утром» уже прошло, «2 ч до» для таких задач нет
    assert due_stage(dl, datetime(2026, 12, 4, 8, 0), first, time_set=False) is None
    assert due_stage(dl, datetime(2026, 12, 4, 9, 0), first, time_set=False) == 2   # утром: «сдавать сегодня»
    assert due_stage(dl, datetime(2026, 12, 4, 18, 0), 2, time_set=False) is None   # вечером ещё не просрочено
    assert due_stage(dl, datetime(2026, 12, 4, 21, 0), 2, time_set=False) == OVERDUE_STAGE
