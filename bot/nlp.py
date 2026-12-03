"""Разбор обычной фразы: «кр по математике через 7 дней в 10, 2ч» -> название, дедлайн, оценка часов."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

# Время не указали («отвечаю завтра», «дз в пятницу»): это может быть и утро, и вечер.
# Для плана берём утро, чтобы подготовка закончилась заранее, а человеку время не показываем.
NO_TIME = (9, 0)
LATE_TIME = (23, 59)  # «кр сегодня», а утро уже прошло

WEEKDAYS = {
    0: ("понедельник", "пн"),
    1: ("вторник", "вт"),
    2: ("среду", "среда", "ср"),
    3: ("четверг", "чт"),
    4: ("пятницу", "пятница", "пт"),
    5: ("субботу", "суббота", "сб"),
    6: ("воскресенье", "вс"),
}

MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}

CATEGORIES = [
    (("кр", "контрольн", "самостоятельн", "тест"), "📝"),
    (("дз", "домашк", "домашн"), "📚"),
    (("курсов", "диплом", "реферат", "доклад", "эссе", "проект", "презентац"), "🎓"),
    (("экзамен", "зачет", "зачёт", "сессия", "коллоквиум"), "🔥"),
    (("лаб",), "🧪"),
    (("отвеча", "ответ", "защит", "выступ", "собеседован"), "🎤"),
]


@dataclass
class Parsed:
    title: str
    deadline: datetime | None
    effort_hours: float | None
    emoji: str
    time_set: bool = True  # False: в тексте была только дата, без времени


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def category_emoji(text: str) -> str:
    low = text.lower()
    words = re.findall(r"[а-яёa-z]+", low)
    for keys, emoji in CATEGORIES:
        for w in words:
            if any(w == k or (len(k) > 2 and w.startswith(k)) for k in keys):
                return emoji
    return "📌"


def parse(text: str, now: datetime, emoji: str | None = None) -> Parsed:
    """emoji - категория задачи, если она известна заранее (когда дату пишут отдельным сообщением)."""
    emoji = emoji or category_emoji(text)
    src = " " + text.strip() + " "
    low = src.lower().replace("ё", "е")
    spans: list[tuple[int, int]] = []

    def take(m: re.Match, s: str) -> str:
        spans.append((m.start(), m.end()))
        return s[:m.start()] + " " * (m.end() - m.start()) + s[m.end():]

    date: datetime | None = None   # только дата (00:00)
    exact: datetime | None = None  # точный момент («через 3 часа»)
    hour_min: tuple[int, int] | None = None
    effort: float | None = None

    # 1) «через N часов/дней/недель»
    m = re.search(r"\bчерез\s+(\d+(?:[.,]\d+)?|полчаса|час|день|неделю|пару)\s*"
                  r"(минут[уы]?|час(?:а|ов)?|дн(?:я|ей)|день|недел[июь]|)?(?=[\s,.!]|$)", low)
    if m:
        raw, unit = m.group(1), (m.group(2) or "")
        if raw == "полчаса":
            exact = now + timedelta(minutes=30)
        elif raw in ("час", "день", "неделю"):
            unit, n = raw, 1
        else:
            n = 2 if raw == "пару" else _num(raw)
        if exact is None:
            if unit.startswith("минут"):
                exact = now + timedelta(minutes=n)
            elif unit.startswith("час"):
                exact = now + timedelta(hours=n)
            elif unit.startswith("недел"):
                date = (now + timedelta(weeks=n)).replace(hour=0, minute=0, second=0, microsecond=0)
            else:
                date = (now + timedelta(days=n)).replace(hour=0, minute=0, second=0, microsecond=0)
        low = take(m, low)

    # 2) оценка трудоёмкости: «2ч», «на 3 часа», «1.5 ч», «40 мин», «~4ч»
    m = re.search(r"(?:\bна\s+|~|≈)?\b(\d+(?:[.,]\d+)?)\s*(ч|час(?:а|ов)?|h)(?=[\s,.!]|$)", low)
    if m and not (m.start() > 0 and re.search(r"\b(в|к|до)\s*$", low[:m.start()])):
        effort = _num(m.group(1))
        low = take(m, low)
    else:
        m = re.search(r"(?:\bна\s+|~)?\b(\d+)\s*(мин|минут[уы]?)(?=[\s,.!]|$)", low)
        if m:
            effort = int(m.group(1)) / 60
            low = take(m, low)

    # 3) даты: «15 декабря», «15.12», «15.12.2026», «15/12»
    if date is None and exact is None:
        m = re.search(r"\b(?:до\s+|к\s+)?(\d{1,2})\s+(январ\w*|феврал\w*|март\w*|апрел\w*|ма[яй]\w*|июн\w*|июл\w*|"
                      r"август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)", low)
        if m:
            mon = next(v for k, v in MONTHS.items() if m.group(2).startswith(k))
            date = _future_date(now, int(m.group(1)), mon)
            low = take(m, low)
        else:
            m = re.search(r"\b(?:до\s+|к\s+)?(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", low)
            if m and 1 <= int(m.group(2)) <= 12:
                year = m.group(3)
                if year:
                    y = int(year) + (2000 if len(year) == 2 else 0)
                    date = datetime(y, int(m.group(2)), int(m.group(1)))
                else:
                    date = _future_date(now, int(m.group(1)), int(m.group(2)))
                low = take(m, low)

    # 4) сегодня / завтра / послезавтра
    if date is None and exact is None:
        m = re.search(r"\b(?:до\s+|к\s+)?(сегодня|послезавтра|завтра)\b", low)
        if m:
            add = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[m.group(1)]
            date = (now + timedelta(days=add)).replace(hour=0, minute=0, second=0, microsecond=0)
            low = take(m, low)

    # 5) день недели: «в четверг», «к пт», «в следующую среду»
    if date is None and exact is None:
        names = "|".join(sorted({n for v in WEEKDAYS.values() for n in v}, key=len, reverse=True))
        m = re.search(rf"\b(?:(?:в|во|к|до)\s+)?(следующ\w+\s+)?({names})\b", low)
        if m:
            wd = next(k for k, v in WEEKDAYS.items() if m.group(2) in v)
            delta = (wd - now.weekday()) % 7
            if delta == 0:
                delta = 7
            if m.group(1):  # «в следующую среду» = среда следующей календарной недели
                delta = 7 - now.weekday() + wd
            date = (now + timedelta(days=delta)).replace(hour=0, minute=0, second=0, microsecond=0)
            low = take(m, low)

    # 6) время: «в 10», «в 10:30», «к 18.00», «до 23:59», «в 7 вечера», «10:00»
    if exact is None:
        m = re.search(r"\b(?:в|к|до)\s+(\d{1,2})(?:[:.](\d{2}))?\s*(утра|вечера|дня|ночи)?(?=[\s,.!]|$)", low)
        if not m:
            m = re.search(r"\b()(\d{1,2}):(\d{2})\b()", low)
            if m:
                h, mi, part = int(m.group(2)), int(m.group(3)), None
        else:
            h, mi, part = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if m and h <= 23 and mi <= 59:
            if part in ("вечера", "дня") and h < 12:
                h += 12
            if part == "ночи" and h == 12:
                h = 0
            hour_min = (h, mi)
            low = take(m, low)

    # Собираем дедлайн
    deadline: datetime | None = exact
    if deadline is None and date is not None:
        default = NO_TIME
        if date.replace(hour=default[0], minute=default[1]) <= now:
            default = LATE_TIME
        h, mi = hour_min or default
        deadline = date.replace(hour=h, minute=mi)
    elif deadline is None and hour_min is not None:
        h, mi = hour_min
        deadline = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if deadline <= now:
            deadline += timedelta(days=1)
    if deadline is not None:
        deadline = deadline.replace(second=0, microsecond=0)

    # Название = то, что осталось
    chars = list(src)
    for a, b in spans:
        for i in range(a, b):
            chars[i] = " "
    title = "".join(chars)
    title = re.sub(r"\bдедлайн\w*\s*:?", " ", title, flags=re.I)
    title = re.sub(r"[,;]+", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" -\u2013\u2014:.")
    title = re.sub(r"(\s+(в|во|к|до|на|по))+$", "", title, flags=re.I).strip()
    if title:
        title = title[0].upper() + title[1:]
    return Parsed(title=title or "Задача", deadline=deadline, effort_hours=effort, emoji=emoji,
                  time_set=deadline is None or exact is not None or hour_min is not None)


def _future_date(now: datetime, day: int, month: int) -> datetime:
    y = now.year
    d = datetime(y, month, day)
    if d.date() < now.date():
        d = datetime(y + 1, month, day)
    return d


def parse_hours(text: str) -> float | None:
    """«2», «1.5», «2ч», «40 мин» -> часы."""
    low = text.lower().strip().replace(",", ".")
    m = re.fullmatch(r"~?(\d+(?:\.\d+)?)\s*(ч|час|часа|часов|h)?", low)
    if m:
        return float(m.group(1))
    m = re.fullmatch(r"(\d+)\s*(м|мин|минут|минуты)", low)
    if m:
        return int(m.group(1)) / 60
    return None
