"""Хранилище на SQLite. Время хранится как строка ISO по Москве."""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY,         -- telegram user id
    name         TEXT,
    capacity     REAL    DEFAULT 3,           -- сколько часов в день готов учиться
    digest_hour  INTEGER DEFAULT 9,           -- во сколько присылать план на день
    last_digest  TEXT,                        -- дата последнего плана
    buddy_id     INTEGER,                     -- кто следит за мной
    buddy_code   TEXT,
    created      TEXT
);
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id     INTEGER,                     -- кто создал
    chat_id      INTEGER,                     -- куда слать (личка или группа)
    is_group     INTEGER DEFAULT 0,
    title        TEXT,
    emoji        TEXT,
    deadline     TEXT,
    est_hours    REAL,                        -- оценка студента
    done_hours   REAL    DEFAULT 0,           -- уже сделано по плану
    actual_hours REAL,                        -- сколько ушло на самом деле
    status       TEXT    DEFAULT 'active',    -- active | done | overdue
    last_stage   INTEGER DEFAULT -1,
    snooze_until TEXT,
    start_sent   INTEGER DEFAULT 0,
    red_sent     INTEGER DEFAULT 0,
    members      INTEGER,                     -- для группы: сколько людей в чате
    time_set     INTEGER DEFAULT 1,           -- 0: время не указали, показываем только дату
    days_done    INTEGER DEFAULT 0,           -- сколько дней уже отработал по плану
    last_work    TEXT,                        -- дата последней отметки «Сделал»
    created      TEXT,
    done_at      TEXT
);
CREATE TABLE IF NOT EXISTS group_done (
    task_id INTEGER,
    user_id INTEGER,
    name    TEXT,
    PRIMARY KEY (task_id, user_id)
);
"""


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="minutes") if dt else None


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(tasks)")}
        if "time_set" not in cols:  # база от старой версии
            self.conn.execute("ALTER TABLE tasks ADD COLUMN time_set INTEGER DEFAULT 1")
            # раньше 23:59 подставлялось само, когда время не указали
            self.conn.execute("UPDATE tasks SET time_set=0 WHERE deadline LIKE '%T23:59'")
        for col, decl in (("days_done", "INTEGER DEFAULT 0"), ("last_work", "TEXT")):
            if col not in cols:
                self.conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {decl}")
        self.conn.commit()

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur.fetchall()

    # ---------- пользователи ----------
    def user(self, uid: int, name: str | None = None) -> dict[str, Any]:
        rows = self._q("SELECT * FROM users WHERE id=?", (uid,))
        if not rows:
            self._q("INSERT INTO users (id, name, created) VALUES (?, ?, ?)",
                    (uid, name, _iso(datetime.now())))
            rows = self._q("SELECT * FROM users WHERE id=?", (uid,))
        elif name and rows[0]["name"] != name:
            self._q("UPDATE users SET name=? WHERE id=?", (name, uid))
            rows = self._q("SELECT * FROM users WHERE id=?", (uid,))
        return dict(rows[0])

    def has_user(self, uid: int) -> bool:
        return bool(self._q("SELECT 1 FROM users WHERE id=?", (uid,)))

    def set_user(self, uid: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self._q(f"UPDATE users SET {cols} WHERE id=?", (*fields.values(), uid))

    def all_users(self) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM users")]

    def buddy_code(self, uid: int) -> str:
        u = self.user(uid)
        if u["buddy_code"]:
            return u["buddy_code"]
        code = secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")
        self.set_user(uid, buddy_code=code)
        return code

    def user_by_code(self, code: str) -> dict | None:
        rows = self._q("SELECT * FROM users WHERE buddy_code=?", (code,))
        return dict(rows[0]) if rows else None

    def watched_by(self, buddy_id: int) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM users WHERE buddy_id=?", (buddy_id,))]

    # ---------- задачи ----------
    def add_task(self, owner_id: int, chat_id: int, title: str, emoji: str, deadline: datetime,
                 est_hours: float | None = None, is_group: bool = False, last_stage: int = -1,
                 members: int | None = None, time_set: bool = True) -> int:
        cur = self.conn.execute(
            "INSERT INTO tasks (owner_id, chat_id, is_group, title, emoji, deadline, est_hours,"
            " last_stage, members, time_set, created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (owner_id, chat_id, int(is_group), title, emoji, _iso(deadline), est_hours,
             last_stage, members, int(time_set), _iso(datetime.now())))
        self.conn.commit()
        return cur.lastrowid

    def task(self, tid: int) -> dict | None:
        rows = self._q("SELECT * FROM tasks WHERE id=?", (tid,))
        return self._row(rows[0]) if rows else None

    def update_task(self, tid: int, **fields) -> None:
        fields = {k: (_iso(v) if isinstance(v, datetime) else v) for k, v in fields.items()}
        cols = ", ".join(f"{k}=?" for k in fields)
        self._q(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), tid))

    def delete_task(self, tid: int) -> None:
        self._q("DELETE FROM tasks WHERE id=?", (tid,))
        self._q("DELETE FROM group_done WHERE task_id=?", (tid,))

    def active_tasks(self, owner_id: int | None = None) -> list[dict]:
        if owner_id is None:
            rows = self._q("SELECT * FROM tasks WHERE status='active' ORDER BY deadline")
        else:
            rows = self._q("SELECT * FROM tasks WHERE status='active' AND is_group=0 AND owner_id=?"
                           " ORDER BY deadline", (owner_id,))
        return [self._row(r) for r in rows]

    def group_tasks(self, chat_id: int) -> list[dict]:
        rows = self._q("SELECT * FROM tasks WHERE status='active' AND is_group=1 AND chat_id=?"
                       " ORDER BY deadline", (chat_id,))
        return [self._row(r) for r in rows]

    def finished(self, owner_id: int) -> list[dict]:
        rows = self._q("SELECT * FROM tasks WHERE is_group=0 AND owner_id=? AND status IN ('done','overdue')"
                       " ORDER BY done_at", (owner_id,))
        return [self._row(r) for r in rows]

    def estimate_pairs(self, owner_id: int, limit: int = 15) -> list[tuple[float, float]]:
        rows = self._q("SELECT est_hours, actual_hours FROM tasks WHERE owner_id=? AND is_group=0"
                       " AND est_hours>0 AND actual_hours>0 ORDER BY done_at DESC LIMIT ?", (owner_id, limit))
        return [(r[0], r[1]) for r in rows]

    # ---------- групповые отметки ----------
    def mark_group_done(self, tid: int, uid: int, name: str) -> bool:
        try:
            self._q("INSERT INTO group_done (task_id, user_id, name) VALUES (?,?,?)", (tid, uid, name))
            return True
        except sqlite3.IntegrityError:
            return False

    def group_done(self, tid: int) -> list[str]:
        return [r[0] for r in self._q("SELECT name FROM group_done WHERE task_id=?", (tid,))]

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        d = dict(r)
        for k in ("deadline", "snooze_until", "created", "done_at"):
            d[k] = _dt(d[k])
        return d
