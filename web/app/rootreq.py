"""Root for the AI, through requests: a programmer run asks `hub-device run DEVICE "COMMAND" --root` (devgate.py). The hub
writes the request down (`add`), and unless the owner switched the device to run them without asking (devices.ai_root_auto)
the call waits until the owner has allowed or refused it in "For you" (`decide`). Only then the broker signs the command
with the device's key and the helper on the device runs it (broker.op_ai_root). The AI never holds a key, a password or a
ticket of its own to the device; the owner's switch is the one place that decides whether it gets root.

Every request stays in the table with its command and the end of its output (the last KEEP per device), and each run is
also in the device's protocol. Nothing here talks to a device.
"""
import sqlite3
import time
from dataclasses import dataclass

from . import db

KEEP = 50                # requests kept per device
WAIT = 300               # seconds the AI's call waits for the owner's decision
OUTPUT = 4000            # characters of the end of the output that are kept
SHOWN_DONE = 5           # finished requests shown below the open ones
MAX_COMMAND = 20000


@dataclass
class Request:
    id: int
    device_id: int
    device: str
    command: str
    status: str          # open, allowed, refused, done, failed, expired
    exit_code: int | None
    output: str
    created_at: int


def _to_request(row: sqlite3.Row) -> Request:
    return Request(row["id"], row["device_id"], row["device"], row["command"], row["status"], row["exit_code"],
                   row["output"], row["created_at"])


def add(conn: sqlite3.Connection, device_id: int, run_id: int | None, command: str, auto: bool,
        now: int | None = None) -> int:
    """A request of a run for a device of its project (the caller checked both). `auto`: the owner's switch is on, the
    request is allowed from the start. The oldest beyond KEEP go."""
    now = int(now if now is not None else time.time())
    cur = conn.execute("INSERT INTO root_requests (device_id, run_id, command, status, created_at, decided_at)"
                       " VALUES (?, ?, ?, ?, ?, ?)",
                       (device_id, run_id, command[:MAX_COMMAND], "allowed" if auto else "open", now, now if auto else None))
    conn.execute("DELETE FROM root_requests WHERE device_id = ? AND id NOT IN"
                 " (SELECT id FROM root_requests WHERE device_id = ? ORDER BY id DESC LIMIT ?)", (device_id, device_id, KEEP))
    return cur.lastrowid


def status(request_id: int) -> str:
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM root_requests WHERE id = ?", (request_id,)).fetchone()
    return row["status"] if row else "expired"


def finish(request_id: int, state: str, exit_code: int | None = None, output: str = "") -> None:
    """The end of a request the call took: done (it ran, exit code and output end), failed (the broker refused or it
    could not run), expired (nobody decided in time or the run ended)."""
    with db.connect() as conn:
        conn.execute("UPDATE root_requests SET status = ?, exit_code = ?, output = ? WHERE id = ?"
                     " AND status IN ('open', 'allowed')", (state, exit_code, output[-OUTPUT:], request_id))


def decide(user_id: int, request_id: int, allow: bool, now: int | None = None) -> bool:
    """The owner's yes or no to an open request of a device of his project; False if it is not his or not open."""
    now = int(now if now is not None else time.time())
    with db.connect() as conn:
        done = conn.execute(
            "UPDATE root_requests SET status = ?, decided_at = ? WHERE id = ? AND status = 'open' AND device_id IN"
            " (SELECT d.id FROM devices d JOIN projects p ON p.id = d.project_id WHERE p.user_id = ?)",
            ("allowed" if allow else "refused", now, request_id, user_id))
    return done.rowcount == 1


def for_project(user_id: int, project_id: int) -> list[Request]:
    """Open requests (oldest first), then the last finished ones; empty for a project that is not the user's."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT r.*, d.name AS device FROM root_requests r JOIN devices d ON d.id = r.device_id"
            " JOIN projects p ON p.id = d.project_id WHERE p.id = ? AND p.user_id = ? ORDER BY r.id",
            (project_id, user_id)).fetchall()
    open_ = [_to_request(r) for r in rows if r["status"] == "open"]
    closed = [_to_request(r) for r in rows if r["status"] != "open"][-SHOWN_DONE:]
    return open_ + closed[::-1]


def open_count(user_id: int, project_id: int) -> int:
    with db.connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM root_requests r JOIN devices d ON d.id = r.device_id JOIN projects p ON p.id = d.project_id"
            " WHERE p.id = ? AND p.user_id = ? AND r.status = 'open'", (project_id, user_id)).fetchone()[0]
