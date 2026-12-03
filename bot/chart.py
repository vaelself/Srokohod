"""Картинка «Твоя неделя»: диаграмма Ганта по задачам, критичные красным."""
from __future__ import annotations

import io
from datetime import datetime, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch  # noqa: E402

from .planner import MON, WD, Plan  # noqa: E402

COLORS = {"ok": "#3B82F6", "critical": "#F59E0B", "red": "#EF4444", "free": "#9CA3AF"}
LIGHT = {"ok": "#E0ECFF", "critical": "#FDEFD3", "red": "#FDE2E2", "free": "#EEF0F3"}
INK, MUTED, FAINT, LINE = "#0F172A", "#64748B", "#94A3B8", "#E8ECF1"
ACCENT, TODAY_BG, WEEKEND_BG, TRACK = "#3B82F6", "#F1F6FF", "#FAFBFC", "#F5F7FA"
FONTS = ["Avenir Next", "Helvetica Neue", "Arial", "DejaVu Sans"]  # первый найденный с кириллицей

# размеры в дюймах
W, LEFT, RIGHT, TOP, BOTTOM, ROW = 11.0, 2.55, 0.35, 1.75, 0.75, 0.66


def _hours(h: float) -> str:
    if h < 1:
        return f"{round(h * 60)} мин"
    return f"{round(h * 4) / 4:g} ч".replace(".", ",")


def _until(dl: datetime, time_set: bool = True) -> str:
    s = f"до {WD[dl.weekday()]}, {dl.day} {MON[dl.month - 1]}"
    return s + f", {dl:%H:%M}" if time_set and (dl.hour, dl.minute) != (23, 59) else s


def _pill(ax, x0, x1, y, h, **kw):
    ax.add_patch(FancyBboxPatch((x0, y - h / 2), max(x1 - x0, 0.001), h,
                                boxstyle=f"round,pad=0,rounding_size={min(h / 2, (x1 - x0) / 2, 0.14)}", **kw))


def render_week(tasks: list[dict], plan: Plan, now: datetime, days: int = 7) -> bytes:
    with plt.rc_context({"font.family": FONTS}):
        return _render(tasks, plan, now, days)


def _render(tasks: list[dict], plan: Plan, now: datetime, days: int) -> bytes:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=days)
    rows = [t for t in tasks if t["deadline"] < end + timedelta(days=30)][:9]
    n = max(1, len(rows))
    H = TOP + BOTTOM + ROW * n
    fig = plt.figure(figsize=(W, H), dpi=150, facecolor="white")
    ax = fig.add_axes([LEFT / W, BOTTOM / H, (W - LEFT - RIGHT) / W, ROW * n / H])
    ax.set_xlim(0, days)
    ax.set_ylim(n - 0.5, -0.5)
    ax.axis("off")

    def x_of(dt: datetime) -> float:
        return (dt - start).total_seconds() / 86400

    xn = x_of(now)

    # колонки дней и шапка
    for d in range(days):
        day = start + timedelta(days=d)
        if d == 0:
            ax.axvspan(0, 1, color=TODAY_BG, zorder=0)
        elif day.weekday() >= 5:
            ax.axvspan(d, d + 1, color=WEEKEND_BG, zorder=0)
        if d:
            ax.plot([d, d], [-0.5, n - 0.5], color=LINE, lw=1, zorder=1)
        cx = d + 0.5
        if d == 0:
            ax.add_patch(FancyBboxPatch((d + 0.14, -1.72), 0.72, 1.06, boxstyle="round,pad=0,rounding_size=0.12",
                                        fc=ACCENT, ec="none", clip_on=False, zorder=1))
        top_c, num_c = ("white", "white") if d == 0 else (FAINT if day.weekday() >= 5 else MUTED, INK)
        ax.text(cx, -1.42, ("сегодня" if d == 0 else WD[day.weekday()]).upper(), ha="center", va="center",
                fontsize=8, color=top_c, fontweight="bold", clip_on=False)
        ax.text(cx, -0.98, f"{day.day} {MON[day.month - 1]}", ha="center", va="center", fontsize=11.5,
                color=num_c, fontweight="bold", clip_on=False)

    # строки задач
    for i, t in enumerate(rows):
        p = plan.tasks.get(t["id"])
        st = p.status if p else "free"
        _pill(ax, 0.04, days - 0.04, i, 0.62, fc=TRACK, ec="none", zorder=1.5)
        xd = x_of(t["deadline"])
        x0, x1 = max(0.0, xn), min(days - 0.04, xd)
        if x1 > x0:
            _pill(ax, x0, x1, i, 0.5, fc=LIGHT[st], ec="none", zorder=2)
        for day, items in plan.days.items():
            dx = (datetime.combine(day, datetime.min.time()) - start).days
            if not 0 <= dx < days:
                continue
            for tid, h in items:
                if tid != t["id"]:
                    continue
                left, right = dx + 0.1, min(dx + 0.9, xd - 0.1)
                if dx == 0:  # сегодня: блок после линии «сейчас», но не уже 0,45 дня
                    left = min(max(left, xn + 0.05), right - 0.45)
                if right - left < 0.45:  # не влезает до дедлайна: ставим блок вплотную к нему
                    right = max(right, dx + 0.47)
                    left = right - 0.45
                _pill(ax, left, right, i, 0.36, fc=COLORS[st], ec="none", zorder=3)
                ax.text((left + right) / 2, i + 0.01, _hours(h), ha="center", va="center", color="white",
                        fontsize=9.5 if right - left > 0.6 else 7.5, fontweight="bold", zorder=4)
        if 0 <= xd <= days:
            ax.plot([xd], [i], marker="o", ms=11, color="white", zorder=5)
            ax.plot([xd], [i], marker="o", ms=7, color=COLORS[st], zorder=6)
        name = t["title"] if len(t["title"]) <= 24 else t["title"][:23] + "…"
        ax.text(-0.12, i - 0.12, name, ha="right", va="center", fontsize=11.5, color=INK, fontweight="bold",
                clip_on=False)
        sub = _until(t["deadline"], bool(t.get("time_set", 1))) + (" · не успеваешь" if st == "red" else " · впритык" if st == "critical" else "")
        ax.text(-0.12, i + 0.2, sub, ha="right", va="center", fontsize=8.5,
                color=COLORS[st] if st in ("red", "critical") else MUTED, clip_on=False)

    if not rows:
        ax.text(days / 2, -0.1, "Задач нет, неделя свободна", ha="center", va="center", fontsize=14,
                color=INK, fontweight="bold")
        ax.text(days / 2, 0.25, "Напиши задачу боту, и она появится здесь", ha="center", va="center",
                fontsize=10, color=MUTED)

    # линия «сейчас»
    ax.plot([xn, xn], [-0.5, n - 0.5], color=INK, lw=1.4, zorder=2.5, solid_capstyle="round")  # под блоками часов
    ax.add_patch(Circle((xn, -0.5), 0.035, transform=ax.transData, color=INK, zorder=8, clip_on=False))

    # заголовок и сводка
    planned = sum(h for day, items in plan.days.items() if start.date() <= day < end.date() for _, h in items)
    red = sum(1 for t in rows if (p := plan.tasks.get(t["id"])) and p.status == "red")
    last = end - timedelta(days=1)
    period = (f"{start.day}-{last.day} {MON[last.month - 1]}" if start.month == last.month
              else f"{start.day} {MON[start.month - 1]} - {last.day} {MON[last.month - 1]}")
    bits = [period, f"задач: {len(rows)}"] + ([f"по плану {_hours(planned)}"] if planned else [])
    if red:
        bits.append(f"в красной зоне: {red}")
    fig.text(0.35 / W, 1 - 0.42 / H, "Твоя неделя", fontsize=20, fontweight="bold", color=INK, va="center")
    fig.text(0.35 / W, 1 - 0.78 / H, "  ·  ".join(bits), fontsize=10.5, color=COLORS["red"] if red else MUTED,
             va="center")

    # легенда
    items = [(COLORS["ok"], "успеваешь"), (COLORS["critical"], "впритык"), (COLORS["red"], "не успеваешь")]
    x = LEFT
    for color, txt in items:
        fig.patches.append(FancyBboxPatch((x / W, 0.3 / H), 0.16 / W, 0.16 / H, boxstyle="round,pad=0,rounding_size=0.002",
                                          transform=fig.transFigure, fc=color, ec="none"))
        fig.text((x + 0.24) / W, 0.38 / H, txt, fontsize=9.5, color=MUTED, va="center")
        x += 1.55
    fig.text((x + 0.1) / W, 0.38 / H, "●  дедлайн      |  сейчас", fontsize=9.5, color=MUTED, va="center")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()
