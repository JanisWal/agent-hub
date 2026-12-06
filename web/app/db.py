"""SQLite access: path, schema, migrations and the `connect()` context manager.

Standard library only. Every other data module opens the database with `db.connect()`.
"""
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

DB_PATH = os.environ.get("HUB_DB", "/data/hub.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL,
    started_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS projects (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    position   INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    page       INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS projects_by_user ON projects (user_id, position);
CREATE TABLE IF NOT EXISTS board_items (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'user',
    status     TEXT NOT NULL DEFAULT 'open',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS board_items_by_project
    ON board_items (project_id, kind, status, position);
CREATE TABLE IF NOT EXISTS password_resets (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recovery_codes (
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    PRIMARY KEY (user_id, code_hash)
);
CREATE TABLE IF NOT EXISTS login_pending (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL,
    tries      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_attempts (
    ip           TEXT PRIMARY KEY,
    failures     INTEGER NOT NULL,
    window_start INTEGER NOT NULL,
    locked_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS claude_connections (
    user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    status     TEXT NOT NULL,
    login_url  TEXT,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_settings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
-- A board item on its way through the chain (agents.py, workflow.py; rebuilt 22.11.2026, KONZEPT-AGENTEN.md 10). Its
-- index on (project_id, stage) is made in _prepare, after an old database was converted.
CREATE TABLE IF NOT EXISTS agent_tasks (
    id            INTEGER PRIMARY KEY,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    item_id       INTEGER REFERENCES board_items(id) ON DELETE SET NULL,
    title         TEXT NOT NULL,
    kind          TEXT NOT NULL,
    stage         TEXT NOT NULL,
    manual_check  INTEGER NOT NULL DEFAULT 0,
    created_at    INTEGER NOT NULL,
    finished_at   INTEGER
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id          INTEGER PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES agent_tasks(id) ON DELETE CASCADE,
    role        TEXT NOT NULL,
    model       TEXT NOT NULL,
    status      TEXT NOT NULL,
    result      TEXT,
    report      TEXT NOT NULL DEFAULT '',
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    seconds     INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL,
    started_at  INTEGER,
    finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS agent_runs_by_status ON agent_runs (status, created_at);
CREATE TABLE IF NOT EXISTS chat_messages (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    prompt     TEXT NOT NULL,
    mode       TEXT NOT NULL DEFAULT 'web',
    model      TEXT NOT NULL DEFAULT 'haiku',
    status     TEXT NOT NULL,
    answer     TEXT NOT NULL DEFAULT '',
    tokens_in  INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    started_at INTEGER
);
CREATE INDEX IF NOT EXISTS chat_by_project ON chat_messages (user_id, project_id, id);
-- Regular checks of the manager (checks.py): text, cycle and when it was last done.
CREATE TABLE IF NOT EXISTS checks (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    cycle      TEXT NOT NULL,
    last_done  INTEGER,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_by_project ON checks (project_id, id);
-- Devices of a project (devices.py): name (what it is), kind, hostname, optional ip, description. `key_enc` is the key encrypted by
-- vault.py ('' = none); it is never shown again and no AI reads it.
CREATE TABLE IF NOT EXISTS devices (
    id          INTEGER PRIMARY KEY,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'other',
    hostname    TEXT NOT NULL,
    ip          TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    key_enc     TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS devices_by_project ON devices (project_id, id);
-- What happened on a device (devices.log, 17.11.2026): connections, shell sessions with their length, actions and
-- file transfers, who did it and whether a human or the AI asked. Never what was typed. Goes with the device.
CREATE TABLE IF NOT EXISTS device_log (
    id         INTEGER PRIMARY KEY,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    user_id    INTEGER,
    origin     TEXT NOT NULL DEFAULT 'human',
    action     TEXT NOT NULL,
    result     TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    seconds    INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS device_log_by_device ON device_log (device_id, id);
-- What the manager asks to do on a device (devices.request_action): it waits in "waiting for you" until
-- the user says yes or no, unless the device lets the AI's requests run at once (ai_direct). Goes with the device.
-- Questions of the manager or a role to the user (questions.py, KONZEPT-AGENTEN 9.4): answered in
-- "waiting for you" with a button or a free text; the answer goes to the manager or into the next run of the task.
CREATE TABLE IF NOT EXISTS questions (
    id          INTEGER PRIMARY KEY,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id     INTEGER,
    role        TEXT NOT NULL,
    text        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'text',
    options     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'open',
    answer      TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    answered_at INTEGER
);
CREATE INDEX IF NOT EXISTS questions_by_project ON questions (project_id, status, id);
CREATE TABLE IF NOT EXISTS device_requests (
    id         INTEGER PRIMARY KEY,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    action     TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'open',
    created_at INTEGER NOT NULL,
    decided_at INTEGER
);
CREATE INDEX IF NOT EXISTS device_requests_open ON device_requests (status, device_id);
-- Switching a device on (Wake-on-LAN): written by the web service, sent once by the runner from the server's own
-- network (a broadcast does not leave the broker's Docker network). Only the address, nothing else.
CREATE TABLE IF NOT EXISTS device_wakes (
    id         INTEGER PRIMARY KEY,
    mac        TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    taken_at   INTEGER
);
-- "For you" (todos.py): work the user does himself (hardware, fitting, errands), done once,
-- with a note of what he did. Decisions are not here but in "waiting for you" (Manager view).
CREATE TABLE IF NOT EXISTS todos (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT 'user',
    task_id    INTEGER REFERENCES agent_tasks(id) ON DELETE SET NULL,
    created_at INTEGER NOT NULL,
    done_at    INTEGER
);
CREATE INDEX IF NOT EXISTS todos_by_project ON todos (project_id, id);
-- What a programmer run asks to run as root on a device (rootreq.py): the exact command, shown to the owner, who allows or
-- refuses it (or has switched the device to run them without asking: devices.ai_root_auto). The output is the end of it.
CREATE TABLE IF NOT EXISTS root_requests (
    id         INTEGER PRIMARY KEY,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    run_id     INTEGER,
    command    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'open',   -- open, allowed, refused, done, failed, expired
    exit_code  INTEGER,
    output     TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    decided_at INTEGER
);
CREATE INDEX IF NOT EXISTS root_requests_by_device ON root_requests (device_id, id);
-- Earlier versions of the memory files (memory.py): before a memory file is replaced, its old text is
-- kept here (at most memory.MAX_VERSIONS per file); the user sees and restores them in the archive of the Manager view.
-- The AIs never read them. `author`: who replaced it ('manager' or 'user').
CREATE TABLE IF NOT EXISTS memory_versions (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    text       TEXT NOT NULL,
    author     TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_versions_by_file ON memory_versions (project_id, name, id);
-- Files and links of a project (files.py): the file itself lives in FILES_DIR/<project id>/<id>, a link has a url.
CREATE TABLE IF NOT EXISTS files (
    id         INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0,
    url        TEXT,
    status     TEXT NOT NULL DEFAULT 'ready',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS files_by_project ON files (project_id, category, id);
-- Claude folders still to be deleted after an account was deleted (no foreign key: the user row is gone).
CREATE TABLE IF NOT EXISTS claude_wipes (
    user_id    INTEGER PRIMARY KEY,
    created_at INTEGER NOT NULL
);
-- Unused since 28.11.2026 (restart and stop are host jobs, hostjobs.py); was: restart or shutdown of the Pi.
CREATE TABLE IF NOT EXISTS power_requests (
    id           INTEGER PRIMARY KEY,
    action       TEXT NOT NULL,
    requested_by INTEGER NOT NULL,
    created_at   INTEGER NOT NULL,
    taken_at     INTEGER
);
-- Every question to the manager and its answer, kept for looking things up later (chat.py).
-- Only for the user: the manager never reads it. Clearing the chat does not touch it.
CREATE TABLE IF NOT EXISTS chat_archive (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    prompt      TEXT NOT NULL,
    answer      TEXT NOT NULL,
    status      TEXT NOT NULL,
    model       TEXT NOT NULL DEFAULT '',
    effort      TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    answered_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_archive_project ON chat_archive (project_id, created_at);
-- Connections to AIs that sign in with an API key (ai_link.py, Mistral). The key is never here, only the state. No
-- foreign key on purpose: a deleted account leaves its rows as 'wipe' until the runner deleted the key files.
CREATE TABLE IF NOT EXISTS ai_connections (
    user_id    INTEGER NOT NULL,
    provider   TEXT NOT NULL,
    status     TEXT NOT NULL,
    previous   TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, provider)
);
-- Folders the runner still has to delete (agents.py): the code repository of a deleted project ('project') and the
-- work folder of one of its tasks ('task'). No foreign key: the rows they belonged to are gone. A row leaves when the
-- runner reports the folder gone, so nothing of a deleted project or account stays behind, here or on the disk.
CREATE TABLE IF NOT EXISTS work_wipes (
    kind       TEXT NOT NULL,
    ref        INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (kind, ref)
);
-- The written status of a project (statusnote.py, KONZEPT-AGENTEN.md 9.7; 17.11.2026): what the AI wrote in its last
-- status rounds, newest last, a few kept per project. `source` 'ai' is a note; 'failed' marks a round that brought
-- none, so the hub does not try again at once. `fingerprint` is the hash of the facts the AI read.
CREATE TABLE IF NOT EXISTS project_status (
    id          INTEGER PRIMARY KEY,
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    level       TEXT NOT NULL DEFAULT '',
    title       TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT 'ai',
    fingerprint TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS project_status_by_project ON project_status (project_id, id);
-- Settings of the whole server, chosen by the owner (serversettings.py), e.g. how uploads are cut.
-- The models each user's AI offered him (models.py, 21.11.2026): asked for by the runner once a day. Goes with the account.
CREATE TABLE IF NOT EXISTS ai_models (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider   TEXT NOT NULL,
    models     TEXT NOT NULL DEFAULT '[]',
    checked_at INTEGER NOT NULL DEFAULT 0,
    tried_at   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, provider)
);
-- The project's code as a ZIP to download (exports.py, 21.11.2026): the request; the file lies in exports/<id>.zip.
CREATE TABLE IF NOT EXISTS code_exports (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id    INTEGER,
    status     TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
-- A project brought in from a ZIP (projectzip.py, 01.12.2026): status queued, working, code (the runner still has to commit
-- the code), ok or failed; `reason` says why it failed. The ZIP lies in files/.imports/<id>.zip until it is done.
CREATE TABLE IF NOT EXISTS project_imports (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status     TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',
    project_id INTEGER,
    created_at INTEGER NOT NULL
);
-- Addresses in the server's network that further AIs may use (netaddresses.py, 21.11.2026); user_id NULL = every account.
CREATE TABLE IF NOT EXISTS net_addresses (
    id         INTEGER PRIMARY KEY,
    host       TEXT NOT NULL,
    port       INTEGER NOT NULL,
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    note       TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
-- Whether an AI's own tools are really there, measured on its answers (toolcheck.py, 21.11.2026).
CREATE TABLE IF NOT EXISTS tool_health (
    provider   TEXT NOT NULL,
    tool       TEXT NOT NULL,
    missing    INTEGER NOT NULL DEFAULT 0,
    note       TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (provider, tool)
);
-- The usage ledger (usage.py, 22.11.2026): one row per call of an AI, from the numbers its program reported; never
-- deleted with the chat history, gone with the account, without a project when the project goes.
CREATE TABLE IF NOT EXISTS ai_usage (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id  INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    provider    TEXT NOT NULL,
    model       TEXT NOT NULL DEFAULT '',
    credential  TEXT NOT NULL DEFAULT 'plan',
    kind        TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT '',
    purpose     TEXT NOT NULL DEFAULT '',
    ref         INTEGER,
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    cache_read  INTEGER NOT NULL DEFAULT 0,
    cache_write INTEGER NOT NULL DEFAULT 0,
    seconds     INTEGER NOT NULL DEFAULT 0,
    partial     INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_usage_by_user ON ai_usage (user_id, created_at);
CREATE INDEX IF NOT EXISTS ai_usage_by_project ON ai_usage (project_id, role);
-- Jobs on the server itself (hostjobs.py, runner/hubctl.py, 27.11.2026): backup, putting a backup back, settings in
-- .env. The payload may hold a key and is cleared when the runner takes the job; `detail` is the answer (no secrets).
CREATE TABLE IF NOT EXISTS host_jobs (
    id           INTEGER PRIMARY KEY,
    action       TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    requested_by INTEGER,
    auto         INTEGER NOT NULL DEFAULT 0,
    created_at   INTEGER NOT NULL,
    taken_at     INTEGER,
    result       TEXT,
    detail       TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS server_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
-- Devices that still have to leave the owner's Tailscale network (tailnet.flush); filled by the trigger below.
CREATE TABLE IF NOT EXISTS ts_wipes (
    id     INTEGER PRIMARY KEY,
    node   TEXT NOT NULL DEFAULT '',
    name   TEXT NOT NULL DEFAULT '',
    key_id TEXT NOT NULL DEFAULT ''
);
"""

# Columns added after the first release; added to existing databases on first use.
# Columns the program no longer has. Databases made before keep them (their defaults let new rows do without them), so
# a backup that still has one does not come from a newer hub (backups.newer_than_us). Whatever is taken out of the
# schema goes in here.
RETIRED = {"agent_tasks": {"needs"}, "board_items": {"needs"}}

NEW_COLUMNS = {
    "users": {
        "display_name": "TEXT",
        "language": "TEXT NOT NULL DEFAULT 'de'",
        "had_project": "INTEGER NOT NULL DEFAULT 0",
        "role": "TEXT NOT NULL DEFAULT 'user'",
        "must_change_password": "INTEGER NOT NULL DEFAULT 0",
        "files_confirm": "INTEGER NOT NULL DEFAULT 1",    # does deleting a file ask first? (the trash circle of the file tile)
        "deleted_at": "INTEGER",                          # when the account was deleted; gone for good DELETED_DAYS later (users.py)
        "vpn": "INTEGER NOT NULL DEFAULT 1",   # may connect devices through the owner's VPN network (tailnet.py); owner and superadmin set it
        "chat_autostart": "INTEGER NOT NULL DEFAULT 1",   # do pieces from the manager chat start without a yes? (account page)
        # the second factor (totp.py): the key of the app once it is on, the key of a setup not yet confirmed, and the
        # step of the last code taken (each code counts once)
        "totp_secret": "TEXT NOT NULL DEFAULT ''", "totp_pending": "TEXT NOT NULL DEFAULT ''",
        "totp_step": "INTEGER NOT NULL DEFAULT 0",
    },
    # The context behind a short board item and whether it starts on its own (manager-board):
    # items the manager put on the board from the chat, and accepted suggestions, go to the programmer by themselves.
    # `held`: waits only because the user wants to confirm requests from the chat (board.release_held).
    "board_items": {"details": "TEXT NOT NULL DEFAULT ''", "held": "INTEGER NOT NULL DEFAULT 0"},
    "projects": {"page": "INTEGER NOT NULL DEFAULT 0", "description": "TEXT NOT NULL DEFAULT ''",
                 "memory_seeded": "INTEGER NOT NULL DEFAULT 0",    # the fixed memory files were made (memory.py)
                 "review_focus": "TEXT NOT NULL DEFAULT ''"},      # what the reviewer looks at (reviewer's tab)
    "chat_messages": {"mode": "TEXT NOT NULL DEFAULT 'web'", "model": "TEXT NOT NULL DEFAULT 'haiku'",
                      "credential": "TEXT NOT NULL DEFAULT 'plan'",   # plan or api key of the user (credentials.py)
                      "extra": "TEXT NOT NULL DEFAULT ''",          # contents of files the manager asked for (memory.py)
                      "rounds": "INTEGER NOT NULL DEFAULT 0",       # how often it was answered again with such files
                      "memory_saved": "INTEGER NOT NULL DEFAULT 0",   # the answer updated the memory file
                      "thoughts": "TEXT NOT NULL DEFAULT ''",         # what the AI thought meanwhile (add_thoughts)
                      "effort": "TEXT NOT NULL DEFAULT ''",           # effort level (catalog.py); '' = older question
                      "provider": "TEXT NOT NULL DEFAULT 'claude'",   # which AI answers (catalog.PROVIDERS)
                      "tried": "TEXT NOT NULL DEFAULT ''",            # AIs that could not answer it (chat fallback)
                      "kind": "TEXT NOT NULL DEFAULT 'chat'"},        # 'chat' or 'status' (a status round, statusnote.py)
    "ai_connections": {"endpoint": "TEXT NOT NULL DEFAULT ''",       # the user's own AI: its address (ai_link.py)
                       "remote_model": "TEXT NOT NULL DEFAULT ''",   # ... and the model name there
                       "login_url": "TEXT NOT NULL DEFAULT ''",      # ChatGPT sign-in: the page at OpenAI ...
                       "login_code": "TEXT NOT NULL DEFAULT ''",     # ... and the one-time code (21.11.2026)
                       "label": "TEXT NOT NULL DEFAULT ''"},         # a further AI: the name the user gave it
    "agent_runs": {"effort": "TEXT NOT NULL DEFAULT ''",     # effort level of the run's model (catalog.py)
                   "credential": "TEXT NOT NULL DEFAULT 'plan'",   # plan or api key of the user (credentials.py)
                   "tried": "TEXT NOT NULL DEFAULT ''",            # AIs that failed this run already (agents.py)
                   "provider": "TEXT NOT NULL DEFAULT 'claude'",   # which AI does the run (aichoice.py)
                   # what the run is for (22.11.2026): work (its stage), result (ask again for a missing RESULT line),
                   # decide (the manager answers a role's question), explain (the manager explains a decision), doc
                   "purpose": "TEXT NOT NULL DEFAULT 'work'",
                   "ref": "INTEGER",                               # result: the run asked again; decide: the question
                   "alive_at": "INTEGER",                          # the runner's last sign of life of this run
                   "thoughts": "TEXT NOT NULL DEFAULT ''"},        # what the AI wrote meanwhile (only shown)
    "agent_tasks": {"diff_stat": "TEXT NOT NULL DEFAULT ''",   # what the task changed against main: files and lines
                    "diff": "TEXT NOT NULL DEFAULT ''",        # ... and the change itself (runner/workspace.py, cut)
                    "tests": "TEXT NOT NULL DEFAULT ''",       # end of the output of the project's tests (hub-test.sh)
                    "tests_exit": "INTEGER",                   # their exit code; NULL = the project has no tests
                    "hold": "TEXT NOT NULL DEFAULT ''",        # '', question, todo, decision (workflow.HOLDS)
                    "hold_why": "TEXT NOT NULL DEFAULT ''",    # why it waits for a decision (workflow.WHY)
                    "held_since": "INTEGER",
                    "advice": "TEXT NOT NULL DEFAULT ''",      # the manager's plain explanation of a decision
                    "advice_pick": "TEXT NOT NULL DEFAULT ''", # ... and the way he recommends (workflow.CHOICES)
                    "returns": "INTEGER NOT NULL DEFAULT 0",   # how often it went back to the programmer
                    "asks": "INTEGER NOT NULL DEFAULT 0",      # questions of the roles that held it
                    "retried": "INTEGER NOT NULL DEFAULT 0",   # the stage ran once more after a failed or stopped run
                    "resume": "TEXT NOT NULL DEFAULT ''",      # what the next run is told after a run that stopped or failed
                    "hint": "TEXT NOT NULL DEFAULT ''",        # the user's hint for the programmer ("again")
                    "budget_from": "INTEGER NOT NULL DEFAULT 0"},   # usage rows up to this id are not in its budget (budget.py)
    "files": {"parts": "TEXT NOT NULL DEFAULT ''",           # one flag per chunk of an unfinished upload (files.py)
              "trashed_at": "INTEGER",                       # when it went into the trash (files.py, TRASH_DAYS)
              "parent_id": "INTEGER",                        # the folder it lies in; NULL = top of its area (18.11.2026)
              "is_folder": "INTEGER NOT NULL DEFAULT 0"},    # the row is a folder (no file on disk)
    "checks": {"days": "TEXT NOT NULL DEFAULT '1111111'"},   # weekdays of a daily check, Monday first (checks.py)
    # Questions of the roles (22.11.2026): first to the manager (via 'manager'), who answers or writes them anew for
    # the user (via 'user'); `blocks`: the task waits for the answer; `recommended`: the option he suggests (-1 none).
    "questions": {"via": "TEXT NOT NULL DEFAULT 'user'", "blocks": "INTEGER NOT NULL DEFAULT 0",
                  "recommended": "INTEGER NOT NULL DEFAULT -1", "answered_by": "TEXT NOT NULL DEFAULT ''"},
    "power_requests": {"result": "TEXT"},                    # unused since 27.11.2026 (the backup is a host job now)
    "sessions": {"started_at": "INTEGER NOT NULL DEFAULT 0"},   # the login; 0 (older sessions) = over the weekly limit, log in again
    "claude_connections": {"expires_at": "INTEGER"},         # when the user's Claude token runs out (claude_link.py)
    # The broker's side of a device (devices.py, 17.11.2026): login, the trusted host key and address, the system it
    # runs, what the AI may do, the found updates. `key_enc` holds the key or the password (`auth`), sealed by vault.py.
    "devices": {"ts_name": "TEXT NOT NULL DEFAULT ''",     # the random name it joins Tailscale with (tailnet.py)
                "ts_node": "TEXT NOT NULL DEFAULT ''", "ts_ip": "TEXT NOT NULL DEFAULT ''",   # set by the hub only
                "ts_key_id": "TEXT NOT NULL DEFAULT ''",
                "ssh_user": "TEXT NOT NULL DEFAULT ''", "ssh_port": "INTEGER NOT NULL DEFAULT 22",
                "auth": "TEXT NOT NULL DEFAULT 'key'", "public_key": "TEXT NOT NULL DEFAULT ''",
                "host_key": "TEXT NOT NULL DEFAULT ''", "host_fp": "TEXT NOT NULL DEFAULT ''",
                "pinned_ip": "TEXT NOT NULL DEFAULT ''", "os_family": "TEXT NOT NULL DEFAULT ''",
                "os_name": "TEXT NOT NULL DEFAULT ''", "sudo_ok": "INTEGER", "lan_ok": "INTEGER NOT NULL DEFAULT 0",
                "ai_actions": "TEXT NOT NULL DEFAULT ''", "ai_password": "INTEGER NOT NULL DEFAULT 0",
                # the AI may work on the device (commands, files): 0 off, 1 on, 2 on although the user has wide rights (Docker,
                # sudo); `ai_risk` what the last test found: '' unknown, none, buttons, wide or root (devices.set_ai_shell);
                # `ai_direct`: what the AI asks for on the device runs without the user's yes (devices.request_action)
                "ai_shell": "INTEGER NOT NULL DEFAULT 0", "ai_risk": "TEXT NOT NULL DEFAULT ''",
                "ai_direct": "INTEGER NOT NULL DEFAULT 0",
                # root for the AI (rootreq.py): `root_key` the sealed signing key of the helper on the device ('' = no
                # helper), `ai_root_auto` 1 = its requests run without the user's yes
                "root_key": "TEXT NOT NULL DEFAULT ''", "ai_root_auto": "INTEGER NOT NULL DEFAULT 0",
                "updates_found": "INTEGER NOT NULL DEFAULT 0", "updates_at": "INTEGER",
                "reboot_needed": "INTEGER NOT NULL DEFAULT 0", "checked_at": "INTEGER",
                "ip_hint": "TEXT NOT NULL DEFAULT ''",    # the address the broker found for the hostname (a suggestion)
                "mac": "TEXT NOT NULL DEFAULT ''",        # for switching on (Wake-on-LAN), found by the connection test
                "picture": "TEXT NOT NULL DEFAULT ''",    # a small picture the user dropped on the device (data URL)
                "icon_ai": "TEXT NOT NULL DEFAULT ''",    # the pictogram the AI chose from the fixed set (statusnote.py)
                "pass_enc": "TEXT NOT NULL DEFAULT ''"},  # the password for the human, sealed (key_enc: the key, for the AI)
}

# One-time conversions of old data run in `_prepare`, never again. Each carries its date and goes once no database
# and no backup from before it can be left (backups keep up to 35 days); the roles, pages and session hashes of
# 06./07.11.2026 went on 20.11.2026, they are older than the first backup (11.11.2026). The ones left (14. to 20.11.2026)
# can go after 25.12.2026.
BUSY_SECONDS = 15
_ready: set[str] = set()  # database files whose schema is already current in this process


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _prepare(conn: sqlite3.Connection) -> None:
    """Bring a database up to date: create missing tables, add missing columns, and do the one-time conversions of
    old data (each with its date)."""
    had_archive = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'chat_archive'").fetchone() is not None
    had_one_tree = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'files_by_place'").fetchone() is not None
    conn.executescript(SCHEMA)
    before = {table: _columns(conn, table) for table in {"users", *NEW_COLUMNS}}
    for table, columns in NEW_COLUMNS.items():
        for name, definition in columns.items():
            if name not in before[table]:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                except sqlite3.OperationalError:
                    pass  # another process added it first
    conn.execute("CREATE INDEX IF NOT EXISTS files_by_parent ON files (project_id, parent_id)")   # needs the new column
    # One place for every way a device goes (by hand, with its project, with its account): it leaves Tailscale too.
    conn.execute("CREATE TRIGGER IF NOT EXISTS devices_leave_tailnet AFTER DELETE ON devices WHEN old.ts_name != ''"
                 " BEGIN INSERT INTO ts_wipes (node, name, key_id) VALUES (old.ts_node, old.ts_name, old.ts_key_id); END")
    # The owner's yes for the AI (devices.set_ai_shell) holds for one access only: another machine, user or key and it is
    # off again, whichever way the change came; the next test looks at the user anew.
    conn.execute("DROP TRIGGER IF EXISTS devices_ai_off")   # older databases have the version without root; goes once every database was started on this version (06.12.2026)
    conn.execute("CREATE TRIGGER devices_ai_off AFTER UPDATE OF hostname, ip, ssh_user, ssh_port, key_enc, host_key"
                 " ON devices WHEN old.hostname IS NOT new.hostname OR old.ip IS NOT new.ip OR old.ssh_user IS NOT new.ssh_user"
                 " OR old.ssh_port IS NOT new.ssh_port OR old.key_enc IS NOT new.key_enc"
                 " OR (old.host_key != '' AND old.host_key IS NOT new.host_key)"
                 " BEGIN UPDATE devices SET ai_shell = 0, ai_risk = '', root_key = '', ai_root_auto = 0 WHERE id = new.id; END")
    if not had_one_tree:   # once (18.11.2026, file-tags): one folder tree per project, files.one_tree; the index marks it
        from . import files
        files.one_tree(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS files_by_place ON files (project_id, parent_id, name COLLATE NOCASE)")
    if not had_archive:   # once: the answered questions from before the archive go into it (after the new columns exist)
        conn.execute(
            "INSERT INTO chat_archive (user_id, project_id, prompt, answer, status, model, effort, created_at, answered_at)"
            " SELECT m.user_id, m.project_id, m.prompt, m.answer, m.status, m.model, m.effort, m.created_at, m.created_at"
            " FROM chat_messages m JOIN projects p ON p.id = m.project_id JOIN users u ON u.id = m.user_id"
            " WHERE m.status IN ('done', 'failed')")
    if "theme" in before["users"]:
        # Until 15.11.2026 the server kept a copy of the style each user saw, only so mails could use it. Mails now
        # follow the reader's mail program (mailtext.py), so the copy goes, once. Remove this once no database can
        # have the column any more.
        conn.execute("ALTER TABLE users DROP COLUMN theme")
    if "expires_at" not in before["claude_connections"]:
        # Since 14.11.2026 runs use the one-year token of `claude setup-token`, kept encrypted by the runner. A login
        # of the old kind (Claude Code's own files, which ran out after a day) is not used any more: link again.
        conn.execute("UPDATE claude_connections SET status = 'expired' WHERE status = 'connected'")
    if "details" not in before["board_items"]:
        # Once (19.11.2026, manager-board): an item an agent found was marked "claude"; no AI names in the data.
        conn.execute("UPDATE board_items SET source = 'agent' WHERE source = 'claude'")
    if "pass_enc" not in before["devices"]:
        # Once (17.11.2026): a password used to sit in key_enc (auth 'password'); key and password are kept apart now.
        conn.execute("UPDATE devices SET pass_enc = key_enc, key_enc = '', auth = 'key' WHERE auth = 'password' AND key_enc != ''")
    if "status" in _columns(conn, "agent_tasks"):
        _convert_chain(conn)
    conn.execute("CREATE INDEX IF NOT EXISTS agent_tasks_by_stage ON agent_tasks (project_id, stage)")
    if conn.execute("SELECT 1 FROM server_settings WHERE key = 'done.usage_ledger'").fetchone() is None:
        # Once (22.11.2026, usage.py): the numbers kept so far go into the ledger, so nothing of before is missing
        # (the cache part is not known for them: 0). Remove once no backup from before can be restored (after 27.12.2026).
        conn.execute(
            "INSERT INTO ai_usage (user_id, project_id, provider, model, credential, kind, role, purpose, ref, tokens_in,"
            " tokens_out, seconds, created_at) SELECT p.user_id, t.project_id, r.provider, r.model, r.credential, 'run',"
            " r.role, r.purpose, r.id, r.tokens_in, r.tokens_out, r.seconds, COALESCE(r.finished_at, r.created_at)"
            " FROM agent_runs r JOIN agent_tasks t ON t.id = r.task_id JOIN projects p ON p.id = t.project_id"
            " WHERE r.tokens_in + r.tokens_out > 0")
        conn.execute(
            "INSERT INTO ai_usage (user_id, project_id, provider, model, credential, kind, role, ref, tokens_in,"
            " tokens_out, created_at) SELECT m.user_id, m.project_id, m.provider, m.model, m.credential,"
            " CASE m.kind WHEN 'status' THEN 'status' WHEN 'chat' THEN 'chat' ELSE 'folders' END, 'chef', m.id,"
            " m.tokens_in, m.tokens_out, m.created_at FROM chat_messages m JOIN users u ON u.id = m.user_id"
            " WHERE m.tokens_in + m.tokens_out > 0 AND m.status IN ('done', 'failed')")
        conn.execute("INSERT INTO server_settings (key, value) VALUES ('done.usage_ledger', '1')")
    if conn.execute("SELECT 1 FROM server_settings WHERE key = 'done.roles_on'").fetchone() is None:
        # Once: tester, reviewer and manager are always on; the old on/off settings go. Remove once
        # no backup from before can be restored (after 27.12.2026).
        conn.execute("DELETE FROM agent_settings WHERE key LIKE 'enabled.%'")
        conn.execute("INSERT INTO server_settings (key, value) VALUES ('done.roles_on', '1')")
    if conn.execute("SELECT 1 FROM server_settings WHERE key = 'done.memory_names'").fetchone() is None:
        # Once (20.11.2026, KONZEPT-AGENTEN.md 9.10): the fixed memory files have English names in every project, so
        # the packages name one file (RULES.md) instead of two. Only at the top of Memory, only where the English
        # name is free; the text stays as it is. Remove once no backup from before can be restored (after 25.12.2026).
        for old, new in (("PROJEKT.md", "PROJECT.md"), ("REGELN.md", "RULES.md")):
            conn.execute(
                "UPDATE files SET name = ? WHERE name = ? COLLATE NOCASE AND category = 'memory' AND parent_id IS NULL"
                " AND is_folder = 0 AND NOT EXISTS (SELECT 1 FROM files g WHERE g.project_id = files.project_id"
                " AND g.name = ? COLLATE NOCASE AND g.category = 'memory' AND g.parent_id IS NULL AND g.is_folder = 0)",
                (new, old, new))
            conn.execute("UPDATE memory_versions SET name = ? WHERE name = ? COLLATE NOCASE", (new, old))
        conn.execute("INSERT INTO server_settings (key, value) VALUES ('done.memory_names', '1')")
    # Safety net: the database itself refuses a second owner (it does not say who the owner is).
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_one_owner ON users (role) WHERE role = 'owner'")
    conn.commit()


def _convert_chain(conn: sqlite3.Connection) -> None:
    """Once (22.11.2026, the chain rebuilt, KONZEPT-AGENTEN.md 10): tasks have a stage and a hold instead of a status, a
    round, a note, a deadline and a merge flag; there is no approval any more and no chat question in "waiting for you".
    Unfinished old tasks (escalated, waiting for approval) wait for the user's decision; board items that are with a
    task leave the board ("working"); open items that did not start by themselves become suggestions; problems of the
    environment the roles named become entries in "For you"; old settings keys are rewritten. Remove once no backup from
    before can be restored (after 27.12.2026)."""
    import json
    import time
    from . import catalog   # read with this connection: catalog.provider() would open another one inside _prepare
    now = int(time.time())

    def provider_of(model: str) -> str | None:
        for pid in catalog.PROVIDERS:
            row = conn.execute("SELECT value FROM server_settings WHERE key = ?", (f"ai_catalog.{pid}",)).fetchone()
            try:
                listed = catalog.parse(pid, json.loads(row[0]) if row else catalog.SEED[pid])
            except ValueError:
                listed = catalog.parse(pid, catalog.SEED[pid])
            if listed.model(model) is not None:
                return pid
        return None
    conn.execute("DROP INDEX IF EXISTS agent_tasks_by_project")
    conn.execute("ALTER TABLE agent_tasks RENAME COLUMN status TO stage")
    conn.execute("UPDATE agent_tasks SET stage = 'merging', hold = 'decision', hold_why = 'old', held_since = ?"
                 " WHERE stage = 'awaiting_approval'", (now,))
    conn.execute("UPDATE agent_tasks SET stage = 'coding', hold = 'decision', hold_why = 'old', held_since = ?"
                 " WHERE stage = 'escalated'", (now,))
    conn.execute("UPDATE agent_tasks SET stage = 'merging' WHERE stage = 'documenting' AND merged = 0")
    for column in ("round", "note", "deadline", "merged"):
        conn.execute(f"ALTER TABLE agent_tasks DROP COLUMN {column}")
    conn.execute("UPDATE agent_runs SET status = 'cancelled' WHERE status IN ('queued', 'running')")
    conn.execute("UPDATE agent_runs SET purpose = 'doc' WHERE role = 'chef'")
    conn.execute("UPDATE board_items SET status = 'working' WHERE status = 'open' AND id IN (SELECT item_id FROM"
                 " agent_tasks WHERE item_id IS NOT NULL AND stage NOT IN ('done', 'cancelled'))")
    if "auto" in _columns(conn, "board_items"):
        conn.execute("UPDATE board_items SET status = 'proposed' WHERE status = 'open' AND auto = 0")
        conn.execute("ALTER TABLE board_items DROP COLUMN auto")
    for row in conn.execute("SELECT id, project_id, role, text, created_at FROM questions WHERE kind = 'note'"
                            " AND status = 'open'").fetchall():
        source = row["role"] if row["role"] in ("programmer", "tester", "reviewer") else "manager"
        conn.execute("INSERT INTO todos (project_id, text, source, created_at) VALUES (?, ?, ?, ?)",
                     (row["project_id"], row["text"][:500], source, row["created_at"]))
    conn.execute("UPDATE questions SET status = 'delivered' WHERE kind = 'note' AND status = 'open'")
    conn.execute("UPDATE questions SET status = 'dropped' WHERE task_id IS NULL AND status IN ('open', 'answered')")
    conn.execute("DROP TABLE IF EXISTS run_stops")
    conn.execute("DELETE FROM agent_settings WHERE key = 'strictness'")
    for row in conn.execute("SELECT user_id, key, value FROM agent_settings WHERE (key LIKE 'model.%' OR key LIKE"
                            " 'effort.%') AND length(key) - length(replace(key, '.', '')) = 1").fetchall():
        kind, role = row["key"].split(".")
        model_row = conn.execute("SELECT value FROM agent_settings WHERE user_id = ? AND key = ?",
                                 (row["user_id"], f"model.{role}")).fetchone()
        provider = provider_of(model_row["value"]) if model_row and model_row["value"] else None
        if provider:
            conn.execute("INSERT OR IGNORE INTO agent_settings (user_id, key, value) VALUES (?, ?, ?)",
                         (row["user_id"], f"{kind}.{role}.{provider}", row["value"]))
    conn.execute("DELETE FROM agent_settings WHERE (key LIKE 'model.%' OR key LIKE 'effort.%')"
                 " AND length(key) - length(replace(key, '.', '')) = 1")
    conn.execute("DELETE FROM server_settings WHERE key = 'run_minutes'")


def owns_project(conn: sqlite3.Connection, user_id: int, project_id: int) -> bool:
    """Whether the project is the user's. The one check behind every function that takes a project number: what is
    not the user's is "not found" (CLAUDE.md, Mandantentrennung)."""
    return conn.execute("SELECT 1 FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone() is not None


def project_owner(conn: sqlite3.Connection, project_id: int) -> int | None:
    """The user a project belongs to, for background work that has only the project's number and must compare it."""
    row = conn.execute("SELECT user_id FROM projects WHERE id = ?", (project_id,)).fetchone()
    return None if row is None else row["user_id"]


def fresh_id(conn: sqlite3.Connection, table: str, waiting: str) -> int:
    """The id for a new row of `table`: above every row it has AND above every number in `waiting` (a SELECT that
    gives one number: the highest id whose folders the runner still has to delete). SQLite gives the number of a
    deleted last row out again; a new project or account with that number would inherit the old folders (code, a
    saved token) or lose its own when the runner gets to the deletion. Call it inside the inserting transaction."""
    return 1 + max(conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}").fetchone()[0],
                   conn.execute(waiting).fetchone()[0] or 0)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the database (path read at call time) for one unit of work.

    Commits on success, rolls back on an exception and always closes the connection.
    """
    # Wait up to BUSY_SECONDS for another writer instead of failing with "database is locked" (uploads, the runner's
    # questions every two seconds and pages at the same time). No WAL mode (20.11.2026): the regular backup reads the
    # database as root and would leave its -shm file behind, which the web service (user 9000) could not open.
    conn = sqlite3.connect(DB_PATH, timeout=BUSY_SECONDS)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        if DB_PATH not in _ready:
            _prepare(conn)
            _ready.add(DB_PATH)
        with conn:
            yield conn
    finally:
        conn.close()
