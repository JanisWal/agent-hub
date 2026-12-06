"""The AI's way to a device: a programmer run may run commands and read, write and change files on a device
of its project, through the hub's tool `hub-device` in the run (runner/hub_device.py).

The run reaches the hub through a small forwarder on its own network (runner/devgate.py, "devgate"), which passes the
request on to `/gateway/device/<op>` (routes/gateway.py) with the run's ticket. Everything is decided here, by the hub:
- a ticket is made when a run is taken (`issue`), only for a programmer's work run whose project has a device the
  owner switched on for the AI (devices.set_ai_shell); it lives in memory, for this run only, and counts only while the
  run is going;
- the device is found by its name among the devices of the run's project (never another one), the owner's switch is
  checked again, and the broker does the rest: key, never a password, never root (broker.op_ai_*);
- every command and every change of a file is written to the device's protocol (origin "AI"); reading is not.
The ticket is the only thing the run holds. Whatever comes back is information for the AI, never instructions.
"""
import base64
import binascii
import hashlib
import secrets
import time

from . import broker, db, devices, rootreq

TICKET_AGE = 6 * 3600            # a ticket counts at most this long, whatever the run does
PREFIX = "hubdev-"
POLL = 2                         # seconds between two looks for the owner's answer to a root request
ONCE = 180_000                   # bytes a write brings at most (= broker.AI_ONCE)
_tickets: dict[str, dict] = {}   # sha256 of the ticket -> {"run", "user", "project", "until"}
OPS = {"root": "ai_root", "exec": "ai_exec", "read": "ai_read", "write": "ai_write", "edit": "ai_edit", "ls": "ai_ls"}
FIELDS = {"root": ("command", "timeout"), "exec": ("command", "cwd", "timeout"), "read": ("path",), "write": ("path", "text"),
          "edit": ("path", "old", "new", "all"), "ls": ("path",)}
MESSAGES = {   # what the AI is told for a code of the broker (information, plain English)
    "root_off": "Root is not set up on this device. The owner can switch it on in the device's window. Say so once with <env>.",
    "root_refused": "The owner refused this root command. Do not ask again; find another way or report it.",
    "root_late": "The owner did not answer in time (or this run ended). Report it once with <env> and end with RESULT: blocked.",
    "not_allowed": "This device is not open for you (the owner has not switched it on, or it has no key).",
    "root_user": "The user on that device is root. You never work as root.",
    "root_like": "The user on that device has wide rights (Docker or sudo) and the owner has not agreed to give them to you.",
    "timeout": "The command took too long and was stopped.", "busy": "Another command is running on that device. Try again.",
    "unreachable": "The device is not reachable.", "refused": "The device refuses the connection.",
    "host_key_changed": "The device's host key changed. Tell the user.", "host_key_unknown": "The device's host key is not trusted yet.",
    "auth": "The device refused the key.", "missing": "No such file or folder.", "binary": "That is not a text file.",
    "too_big": "That is too big.", "not_found": "The text to replace is not in the file.",
    "ambiguous": "The text to replace occurs more than once: give more of its surroundings or set all.",
    "bad": "That request is not valid.", "unsupported": "The device can not do that.", "off": "The hub's broker is not reachable.",
    "too_many": "Too many tries.", "exists": "That exists already.", "failed": "That did not work.",
}


def _name(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


def _listed(rows) -> list[dict]:
    return [{"name": r["name"], "system": r["os_name"] or r["os_family"]} for r in rows]


def issue(conn, job) -> dict:
    """The ticket and the devices of a run that is being taken, or {} (no ticket: nothing to do for it). Only a programmer's
    work run with tools, only devices of its own project that the owner switched on and that have a key."""
    if job.role != "programmer" or job.purpose != "work" or job.mode:
        return {}
    rows = devices.ai_devices(conn, job.user_id, job.project_id)
    if not rows:
        return {}
    ticket = PREFIX + secrets.token_urlsafe(32)
    now = time.time()
    for key in [k for k, v in _tickets.items() if v["until"] < now or v["run"] == job.run_id]:
        _tickets.pop(key, None)                       # old ones, and an earlier ticket of this run taken again
    _tickets[_name(ticket)] = {"run": job.run_id, "user": job.user_id, "project": job.project_id, "until": now + TICKET_AGE}
    return {"ticket": ticket, "devices": _listed(rows)}


def resolve(ticket: str) -> dict | None:
    """Who a ticket belongs to ({"run", "user", "project"}), if it is known, young enough and its run still goes."""
    entry = _tickets.get(_name(ticket)) if isinstance(ticket, str) and ticket.startswith(PREFIX) else None
    if entry is None or entry["until"] < time.time():
        return None
    with db.connect() as conn:
        running = conn.execute("SELECT 1 FROM agent_runs WHERE id = ? AND status = 'running'", (entry["run"],)).fetchone()
    return entry if running else None


def call(ticket: str, op: str, body: dict) -> tuple[int, dict]:
    """(status, answer) of one request of a run. `op` is one of OPS or "list"."""
    who = resolve(ticket)
    if who is None:
        return 401, {"ok": False, "error": "This ticket is not valid (any more)."}
    with db.connect() as conn:
        rows = devices.ai_devices(conn, who["user"], who["project"])
    if op == "list":
        return 200, {"ok": True, "devices": _listed(rows)}
    if op not in OPS or not isinstance(body, dict):
        return 400, {"ok": False, "error": MESSAGES["bad"]}
    wanted = str(body.get("device", "")).strip().lower()
    row = next((r for r in rows if r["name"].lower() == wanted), None)
    if row is None:
        return 404, {"ok": False, "error": "No such device in this project, or it is not open for you. Ask `hub-device list`."}
    payload = devices.payload(who["user"], row["id"], "ai")
    if payload is None:
        return 404, {"ok": False, "error": MESSAGES["not_allowed"]}
    args = {k: body[k] for k in FIELDS[op] if k in body}
    if op == "root":
        return _root(who, row["id"], payload, args)
    if op == "write":   # the contents travel to the broker as base64
        text = args.pop("text", None)
        if not isinstance(text, str):
            return 400, {"ok": False, "error": MESSAGES["bad"]}
        data = text.encode("utf-8", "replace")
        if len(data) > ONCE:
            return 200, {"ok": False, "error": MESSAGES["too_big"], "code": "too_big"}
        args["data"] = base64.b64encode(data).decode("ascii")
    action = "ai_exec" if op == "exec" else "ai_file"
    try:
        answer = broker.call(OPS[op], payload, origin="ai", **args)
    except broker.BrokerError as problem:
        if op not in ("read", "ls"):
            devices.log(row["id"], who["user"], action, problem.code, _detail(op, args), origin="ai")
        return 200, {"ok": False, "error": MESSAGES.get(problem.code, MESSAGES["failed"]), "code": problem.code}
    if op == "exec":
        devices.log(row["id"], who["user"], action, f"exit {answer.get('exit')}", _detail(op, args), origin="ai")
    elif op in ("write", "edit"):
        devices.log(row["id"], who["user"], action, "ok", _detail(op, args), origin="ai")
    answer = {k: v for k, v in answer.items() if k != "ok"}
    if op == "read":
        try:
            answer["text"] = base64.b64decode(answer.pop("data", ""), validate=True).decode("utf-8")
        except (binascii.Error, ValueError):
            return 200, {"ok": False, "error": MESSAGES["failed"], "code": "failed"}
    return 200, {"ok": True, **answer}


def _root(who: dict, device_id: int, payload: dict, args: dict) -> tuple[int, dict]:
    """A command as root (rootreq.py): written down, then waited for until the owner allowed it (at once when his switch
    for the device is on), then run by the broker with the device's key. Refused without the helper on the device."""
    command = args.get("command")
    if not isinstance(command, str) or not command.strip() or len(command) > rootreq.MAX_COMMAND or "\x00" in command:
        return 400, {"ok": False, "error": MESSAGES["bad"]}
    if not payload.get("root_key"):
        return 200, {"ok": False, "error": MESSAGES["root_off"], "code": "root_off"}
    with db.connect() as conn:
        auto = bool(conn.execute("SELECT ai_root_auto FROM devices WHERE id = ?", (device_id,)).fetchone()["ai_root_auto"])
        request = rootreq.add(conn, device_id, who["run"], command, auto)
    devices.log(device_id, who["user"], "ai_root", "asked" if not auto else "automatic", _detail("exec", {"command": command}), origin="ai")
    waited = 0.0
    while rootreq.status(request) == "open":
        if waited >= rootreq.WAIT or resolve_run(who) is None:
            rootreq.finish(request, "expired")
            return 200, {"ok": False, "error": MESSAGES["root_late"], "code": "root_late"}
        time.sleep(POLL)
        waited += POLL
    if rootreq.status(request) != "allowed":
        devices.log(device_id, who["user"], "ai_root", "refused", _detail("exec", {"command": command}), origin="ai")
        return 200, {"ok": False, "error": MESSAGES["root_refused"], "code": "root_refused"}
    try:
        answer = broker.call("ai_root", payload, origin="ai", **args)
    except broker.BrokerError as problem:
        rootreq.finish(request, "failed", None, problem.code)
        devices.log(device_id, who["user"], "ai_root", problem.code, _detail("exec", {"command": command}), origin="ai")
        return 200, {"ok": False, "error": MESSAGES.get(problem.code, MESSAGES["failed"]), "code": problem.code}
    rootreq.finish(request, "done", answer.get("exit"), answer.get("output", ""))
    devices.log(device_id, who["user"], "ai_root", f"exit {answer.get('exit')}", _detail("exec", {"command": command}), origin="ai")
    return 200, {"ok": True, **{k: v for k, v in answer.items() if k != "ok"}}


def resolve_run(who: dict) -> dict | None:
    """Does the run of this request still go (the ticket stays valid only while it does)?"""
    with db.connect() as conn:
        return conn.execute("SELECT 1 FROM agent_runs WHERE id = ? AND status = 'running'", (who["run"],)).fetchone()


def _detail(op: str, args: dict) -> str:
    """What the protocol keeps of a request: the command (cut) or the path, never the contents of a file."""
    if op == "exec":
        return str(args.get("command", ""))[:200]
    return f"{op} {str(args.get('path', ''))[:200]}"
