"""The token budget of agent work: per task and per user and day. Standard library only.

Counted are output tokens from the usage ledger (usage.py) plus what a running run reported so far (its stream);
the AI's own words never count. A task over its budget stops and waits for the user's decision (agents.alive,
workflow.WHY "budget"); "go on" gives it a fresh budget. A user over the day's budget gets the emergency brake
("pause AIs", agents.set_paused), once a day. The sizes are the owner's choices (serversettings.CHOICES); the defaults
are a generous guess, not a measurement.
"""
import sqlite3
import time

from . import serversettings

DAY = 86400
# A task's budget grows with the effort level of the run: the owner's value is for "medium".
EFFORT_SCALE = {"minimal": 0.5, "low": 0.5, "medium": 1.0, "high": 2.5}
HIGHER = 5.0   # xhigh, max and any level above high
DAY_HIT = "budget.day_hit"   # agent_settings: the day (unix day number) the brake was pulled last


def task_limit(effort: str) -> int:
    """Output tokens a task may use at this effort level; 0 = no budget."""
    base = serversettings.get("budget_task_k") * 1000
    return int(base * EFFORT_SCALE.get(effort or "medium", HIGHER))


def task_spent(conn: sqlite3.Connection, task_id: int, live: int = 0) -> int:
    """Output tokens of the task's runs since its budget started (the user's last "go on" after a budget stop), plus
    `live`: what the running run used so far."""
    row = conn.execute(
        "SELECT COALESCE(SUM(u.tokens_out), 0) FROM ai_usage u JOIN agent_runs r ON r.id = u.ref AND u.kind = 'run'"
        " JOIN agent_tasks t ON t.id = r.task_id WHERE r.task_id = ? AND u.id > t.budget_from", (task_id,)).fetchone()
    return int(row[0]) + max(0, int(live))


def restart(conn: sqlite3.Connection, task_id: int) -> None:
    """The task's budget starts again from now (the user said go on)."""
    conn.execute("UPDATE agent_tasks SET budget_from = (SELECT COALESCE(MAX(id), 0) FROM ai_usage) WHERE id = ?",
                 (task_id,))


def over_day(conn: sqlite3.Connection, user_id: int, live: int = 0, now: int | None = None) -> bool:
    """True once a day when the user's output tokens of today (all AI work) reach the owner's day budget."""
    limit = serversettings.get("budget_day_k") * 1000
    if not limit:
        return False
    now = int(now if now is not None else time.time())
    day = now // DAY
    hit = conn.execute("SELECT value FROM agent_settings WHERE user_id = ? AND key = ?", (user_id, DAY_HIT)).fetchone()
    if hit is not None and hit["value"] == str(day):
        return False
    spent = conn.execute("SELECT COALESCE(SUM(tokens_out), 0) FROM ai_usage WHERE user_id = ? AND created_at >= ?",
                         (user_id, day * DAY)).fetchone()[0]
    if int(spent) + max(0, int(live)) < limit:
        return False
    conn.execute("INSERT INTO agent_settings (user_id, key, value) VALUES (?, ?, ?)"
                 " ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value", (user_id, DAY_HIT, str(day)))
    return True
