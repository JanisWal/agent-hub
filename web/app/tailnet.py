"""Devices that are reached over the owner's network: Tailscale, or Headscale (the open control server he runs himself,
same apps on the devices). Standard library only; the broker does the talking (broker/tailnet_api.py).

Only the owner has an account there. He gives one key once: an API access token of Tailscale, or the address of his
Headscale server with an API key. With it the hub sets up everything else (`setup`): the access rules, its own lasting
access (sealed at once), and the server itself joins with the tag "tag:hub" (a job on the server, hostjobs.py). A user
then connects a device with one line that installs Tailscale where it is missing and holds a key for exactly that
device: no account of his own, nothing to decide. The rules let such a device be reached by the server on SSH and open
no connection itself, so no user's device reaches another's or the owner's. Which user may address which device is the
hub's decision: the address is found by the random name the hub chose, stored with the user's device and never taken
from him.

A device that goes leaves the network too: the database queues it however it goes (db.py), `flush` takes it out.
"""
import secrets
import shlex
import threading
import time
import urllib.parse

from . import broker, db, devices, hostjobs, users, vault

MAX_PER_USER = 10          # devices one account may bring in (the free plan counts them for the whole network)
KEY_PAUSE = 30             # seconds between two keys for one device
FLUSH_EVERY = 60
# Tailscale's own installer, for every system but macOS and Windows (there it is the app); a device that has Tailscale
# already skips it.
INSTALL = "command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh"
APP_SYSTEMS = ("macos", "windows")

_last_key: dict[int, float] = {}
_flushing = threading.Lock()
_flushed = {"at": 0.0}


class TailnetError(Exception):
    """`code`: "off", "not_allowed", "limit", "wait", "missing", "exists", "gone", "in_use", "busy", "rules", "tailnet_auth", "failed"
    or one of the broker's. With "rules", `rules` holds the lines the owner adds to his own rules first."""

    def __init__(self, code: str, rules: str = ""):
        super().__init__(code)
        self.code, self.rules = code, rules


def _get(conn, key: str) -> str:
    row = conn.execute("SELECT value FROM server_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else ""


def client() -> dict | None:
    """The owner's access as the broker takes it (the secret sealed): {"server", ...} for Headscale, {"client_id", ...}
    for Tailscale; None when not set up."""
    with db.connect() as conn:
        client_id, secret = _get(conn, "tailnet.client"), _get(conn, "tailnet.secret")
        server = _get(conn, "tailnet.server")
    if not secret:
        return None
    if server:
        return {"server": server, "client_secret": secret}
    return {"client_id": client_id, "client_secret": secret} if client_id else None


def kind() -> str:
    """"headscale", "tailscale" or "" (not set up)."""
    who = client()
    return "" if who is None else "headscale" if "server" in who else "tailscale"


def server_ok(server: str) -> bool:
    """A plain https address of a host (the broker checks the same before it talks to it)."""
    parts = urllib.parse.urlsplit(server)
    return (len(server) <= 200 and server.isascii() and not any(c.isspace() for c in server) and parts.scheme == "https"
            and bool(parts.hostname) and not parts.username and not parts.password and parts.path in ("", "/")
            and not parts.query and not parts.fragment)


def configured() -> bool:
    return client() is not None and broker.available()


def _ask(op: str, who: dict | None, **args) -> dict:
    try:
        return broker.call(op, None, **(who or {}), **args)
    except broker.BrokerError as problem:
        raise TailnetError(problem.code) from None


def setup(secret: str, server: str = "", user_id: int | None = None) -> None:
    """Set the owner's network up with his one key: Tailscale's API access token, or with `server` his Headscale's API
    key. The broker writes the rules and makes the hub's access, then the server joins (a job on the server; its state
    is `server_state`). TailnetError if it does not work: nothing is saved then."""
    secret, server = secret.strip(), server.strip().rstrip("/")
    if server and not server_ok(server):
        raise TailnetError("tailnet_auth")
    if not secret or len(secret) > 300:
        raise TailnetError("tailnet_auth")
    if kind() not in ("", "headscale" if server else "tailscale") and _in_use():
        raise TailnetError("in_use")       # devices of the old network would be looked for (and removed) in the new one
    if hostjobs.busy():
        raise TailnetError("busy")
    try:
        sealed = vault.seal(secret)
    except vault.VaultError:
        raise TailnetError("off") from None
    old = client() or {}
    made = _ask("ts_setup", None, client_secret=sealed, server=server, old_client=old.get("client_id", ""))
    if made.get("rules"):
        raise TailnetError("rules", str(made["rules"]))
    if server:
        values = {"tailnet.client": "", "tailnet.secret": sealed, "tailnet.server": server}
    else:
        values = {"tailnet.client": str(made.get("client_id") or ""), "tailnet.secret": str(made.get("client_secret") or ""),
                  "tailnet.server": ""}
    if not values["tailnet.secret"] or not (server or values["tailnet.client"]):
        raise TailnetError("failed")
    with db.connect() as conn:
        for key, value in values.items():
            conn.execute("INSERT INTO server_settings (key, value) VALUES (?, ?)"
                         " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    hostjobs.request("tailnet", {"key": str(made.get("server_key") or ""), "server": server}, user_id=user_id)


def server_state() -> dict:
    """How the server's own joining went: {"state": none, waiting, running, ok, failed; "address"; "reason"}."""
    job = hostjobs.state(action="tailnet")
    return {"state": job["state"], "address": str(job["detail"].get("address") or ""),
            "reason": str(job["detail"].get("reason") or "")}


def _in_use() -> bool:
    with db.connect() as conn:
        found = conn.execute("SELECT 1 FROM devices WHERE ts_name != '' UNION ALL SELECT 1 FROM ts_wipes LIMIT 1")
        return found.fetchone() is not None


def forget() -> None:
    """Remove the owner's access. Devices already connected stay connected until their device is deleted."""
    with db.connect() as conn:
        conn.execute("DELETE FROM server_settings WHERE key IN ('tailnet.client', 'tailnet.secret', 'tailnet.server')")


def start(user_id: int, device_id: int, now: float | None = None) -> str:
    """The command that brings the user's device into the owner's network. It holds the key, which is not kept."""
    state, who = devices.ts_state(user_id, device_id), client()
    if state is None:
        raise TailnetError("gone")
    if who is None:
        raise TailnetError("off")
    member = users.get_by_id(user_id)
    if member is None or not (member.vpn or member.role == "owner"):
        raise TailnetError("not_allowed")
    if devices.ts_count(user_id, except_id=device_id) >= MAX_PER_USER:
        raise TailnetError("limit")
    now = time.time() if now is None else now
    if now - _last_key.get(device_id, 0) < KEY_PAUSE:
        raise TailnetError("wait")
    _last_key[device_id] = now
    made = _ask("ts_key", who)
    name = f"hub-{secrets.token_hex(8)}"
    if not devices.ts_begin(user_id, device_id, name, made["id"]):
        raise TailnetError("gone")
    server = f" --login-server={shlex.quote(who['server'])}" if "server" in who else ""
    join = f"sudo tailscale up{server} --auth-key={shlex.quote(made['key'])} --hostname={name}"
    return join if state["family"] in APP_SYSTEMS else f"{INSTALL}; {join}"


def check(user_id: int, device_id: int) -> str:
    """Look for the device that was given the command; its address once it is there."""
    state, who = devices.ts_state(user_id, device_id), client()
    if state is None:
        raise TailnetError("gone")
    if who is None:
        raise TailnetError("off")
    if state["ip"]:
        return state["ip"]
    if not state["name"]:
        raise TailnetError("missing")
    found = _ask("ts_find", who, name=state["name"])
    if not devices.ts_linked(user_id, device_id, state["name"], found["node"], found["ip"]):
        raise TailnetError("exists")
    return found["ip"]


def flush(now: float | None = None) -> int:
    """Take queued devices out of the owner's network, at most once a minute. What does not work stays queued."""
    now = time.time() if now is None else now
    who = client()
    if who is None or now - _flushed["at"] < FLUSH_EVERY or not _flushing.acquire(blocking=False):
        return 0
    try:
        _flushed["at"] = now
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM ts_wipes ORDER BY id LIMIT 5").fetchall()
        done = 0
        for row in rows:
            try:
                _ask("ts_remove", who, node=row["node"], name=row["name"], key_id=row["key_id"])
            except TailnetError:
                break
            with db.connect() as conn:
                conn.execute("DELETE FROM ts_wipes WHERE id = ?", (row["id"],))
            done += 1
        return done
    finally:
        _flushing.release()
