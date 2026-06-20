"""数据库层 —— 存储原始事件、动作序列、学习到的习惯和每日摘要。"""

import sqlite3
import json
import os
from datetime import datetime, date
from typing import Optional


DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "storage", "data.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """初始化所有表结构（幂等）。"""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS action_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event_type TEXT NOT NULL,
                detail TEXT,
                window_title TEXT,
                sequence_id INTEGER
            );

            CREATE TABLE IF NOT EXISTS sequences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_time TEXT,
                end_time TEXT,
                app_name TEXT,
                window_title TEXT,
                action_count INTEGER DEFAULT 0,
                summary TEXT
            );

            CREATE TABLE IF NOT EXISTS habits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                pattern_type TEXT DEFAULT 'sequence',
                confidence REAL DEFAULT 0.0,
                frequency TEXT DEFAULT 'daily',
                typical_time TEXT,
                window_context TEXT,
                actions_json TEXT,
                trigger_conditions_json TEXT,
                is_active INTEGER DEFAULT 1,
                is_auto INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS habit_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                habit_id INTEGER,
                executed_at TEXT DEFAULT (datetime('now', 'localtime')),
                success INTEGER DEFAULT 0,
                duration_ms INTEGER DEFAULT 0,
                triggered_by TEXT DEFAULT 'manual',
                notes TEXT,
                FOREIGN KEY (habit_id) REFERENCES habits(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS daily_summary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT UNIQUE,
                total_clicks INTEGER DEFAULT 0,
                total_keys INTEGER DEFAULT 0,
                app_usage_json TEXT DEFAULT '{}',
                habits_detected INTEGER DEFAULT 0,
                habits_executed INTEGER DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_events_timestamp ON action_events(timestamp);
            CREATE INDEX IF NOT EXISTS idx_events_type ON action_events(event_type);
            CREATE INDEX IF NOT EXISTS idx_events_window ON action_events(window_title);
            CREATE INDEX IF NOT EXISTS idx_habits_active ON habits(is_active);
            CREATE INDEX IF NOT EXISTS idx_habits_time ON habits(typical_time);
        """)


# ──────────────────── 原始事件 ────────────────────

def insert_event(event_type: str, detail: dict, window_title: str = "",
                 sequence_id: Optional[int] = None) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO action_events (timestamp, event_type, detail, window_title, sequence_id) "
            "VALUES (datetime('now', 'localtime'), ?, ?, ?, ?)",
            (event_type, json.dumps(detail, ensure_ascii=False), window_title, sequence_id)
        )
        return cur.lastrowid


def get_events_since(since: str, limit: int = 500) -> list:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM action_events WHERE timestamp > ? ORDER BY timestamp LIMIT ?",
            (since, limit)
        ).fetchall()
        return [dict(r) for r in rows]


def get_events_in_range(start: str, end: str, event_type: str = None) -> list:
    query = "SELECT * FROM action_events WHERE timestamp >= ? AND timestamp <= ?"
    params = [start, end]
    if event_type:
        query += " AND event_type = ?"
        params.append(event_type)
    query += " ORDER BY timestamp"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


# ──────────────────── 序列 ────────────────────

def create_sequence(start_time: str, app_name: str = "", window_title: str = "") -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO sequences (start_time, app_name, window_title) VALUES (?, ?, ?)",
            (start_time, app_name, window_title)
        )
        return cur.lastrowid


def update_sequence(seq_id: int, end_time: str, action_count: int, summary: str):
    with get_connection() as conn:
        conn.execute(
            "UPDATE sequences SET end_time=?, action_count=?, summary=? WHERE id=?",
            (end_time, action_count, summary, seq_id)
        )


def get_recent_sequences(days: int = 7) -> list:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM sequences WHERE start_time > datetime('now', 'localtime', ?) "
            "ORDER BY start_time DESC", (f'-{days} days',)
        ).fetchall()
        return [dict(r) for r in rows]


# ──────────────────── 习惯 ────────────────────

def save_habit(name: str, description: str, pattern_type: str,
               confidence: float, frequency: str,
               typical_time: str, window_context: str,
               actions_json: str, trigger_conditions: dict = None,
               is_auto: bool = False) -> int:
    # 去重：相同时间 + 相同窗口 + 相似动作序列 → 更新而非插入
    existing = find_similar_habit(typical_time, window_context)
    if existing:
        update_habit(existing["id"], name=name, description=description,
                     confidence=confidence, frequency=frequency,
                     actions_json=actions_json, is_auto=is_auto)
        return existing["id"]

    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO habits (name, description, pattern_type, confidence, frequency,
               typical_time, window_context, actions_json, trigger_conditions_json, is_auto)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (name, description, pattern_type, confidence, frequency,
             typical_time, window_context, actions_json,
             json.dumps(trigger_conditions or {}, ensure_ascii=False),
             1 if is_auto else 0)
        )
        return cur.lastrowid


def find_similar_habit(typical_time: str, window_context: str) -> dict | None:
    """查找相同时段 + 窗口的已存在习惯（用于合并）。"""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM habits WHERE typical_time LIKE ? AND window_context = ? AND is_active=1 LIMIT 1",
            (f"{typical_time[:5]}%", window_context)
        ).fetchone()
        return dict(row) if row else None


def update_habit(habit_id: int, **kwargs):
    fields = {k: v for k, v in kwargs.items() if v is not None}
    if not fields:
        return
    fields["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k}=?" for k in fields)
    values = list(fields.values()) + [habit_id]
    with get_connection() as conn:
        conn.execute(f"UPDATE habits SET {set_clause} WHERE id=?", values)


def get_all_habits(active_only: bool = True) -> list:
    query = "SELECT * FROM habits"
    params = []
    if active_only:
        query += " WHERE is_active=1"
    query += " ORDER BY confidence DESC, typical_time"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_habit_by_id(habit_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM habits WHERE id=?", (habit_id,)).fetchone()
        return dict(row) if row else None


def delete_habit(habit_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM habits WHERE id=?", (habit_id,))


def toggle_habit(habit_id: int, active: bool):
    with get_connection() as conn:
        conn.execute("UPDATE habits SET is_active=?, updated_at=datetime('now','localtime') WHERE id=?",
                     (1 if active else 0, habit_id))


def get_habits_for_auto_execute(current_time: str, window_title: str) -> list:
    """获取当前时间和窗口下应自动触发的习惯。"""
    hour_min = current_time[:5]
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT * FROM habits
               WHERE is_active=1 AND is_auto=1
               AND typical_time LIKE ?
               AND (window_context = ? OR window_context = '' OR window_context IS NULL)
               ORDER BY confidence DESC""",
            (f"{hour_min}%", window_title)
        ).fetchall()
        return [dict(r) for r in rows]


# ──────────────────── 执行记录 ────────────────────

def log_execution(habit_id: int, success: bool, duration_ms: int,
                  triggered_by: str = "manual", notes: str = ""):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO habit_executions (habit_id, success, duration_ms, triggered_by, notes) "
            "VALUES (?, ?, ?, ?, ?)",
            (habit_id, 1 if success else 0, duration_ms, triggered_by, notes)
        )


def get_execution_stats(habit_id: int) -> dict:
    with get_connection() as conn:
        total = conn.execute("SELECT COUNT(*) as c FROM habit_executions WHERE habit_id=?",
                             (habit_id,)).fetchone()["c"]
        success = conn.execute("SELECT COUNT(*) as c FROM habit_executions WHERE habit_id=? AND success=1",
                               (habit_id,)).fetchone()["c"]
        return {"total": total, "success": success, "fail": total - success}


# ──────────────────── 每日摘要 ────────────────────

def upsert_daily_summary(today: str = None):
    """更新或创建当天的汇总数据。"""
    today = today or date.today().isoformat()
    with get_connection() as conn:
        clicks = conn.execute(
            "SELECT COUNT(*) as c FROM action_events WHERE date(timestamp)=? AND event_type='click'",
            (today,)).fetchone()["c"]
        keys = conn.execute(
            "SELECT COUNT(*) as c FROM action_events WHERE date(timestamp)=? AND event_type='keypress'",
            (today,)).fetchone()["c"]

        # 按窗口统计耗时
        app_rows = conn.execute(
            """SELECT window_title, COUNT(*) as c FROM action_events
               WHERE date(timestamp)=? AND event_type='window_focus'
               GROUP BY window_title ORDER BY c DESC""",
            (today,)).fetchall()
        app_usage = {r["window_title"]: r["c"] for r in app_rows if r["window_title"]}

        conn.execute(
            """INSERT INTO daily_summary (date, total_clicks, total_keys, app_usage_json)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(date) DO UPDATE SET
               total_clicks=excluded.total_clicks, total_keys=excluded.total_keys,
               app_usage_json=excluded.app_usage_json""",
            (today, clicks, keys, json.dumps(app_usage, ensure_ascii=False))
        )


def get_daily_summaries(days: int = 30) -> list:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM daily_summary ORDER BY date DESC LIMIT ?", (days,)
        ).fetchall()
        return [dict(r) for r in rows]
