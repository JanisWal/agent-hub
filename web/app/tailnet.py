"""Devices that are reached over the owner's Tailscale network. Standard library only; the broker does the talking
(broker/tailnet_api.py).

Only the owner has a Tailscale account. He sets it up once: his access rules (RULES), the server in his network with
the tag "tag:hub", and an OAuth client for the hub, whose secret is sealed at once. A user then connects a device with
one command that holds a key for exactly that device: no account of his own, nothing to decide. The rules let such a
device be reached by the server on SSH and open no connection itself, so no user's device reaches another's or the
owner's. Which user may address which device is the hub's decision: the address is found by the random name the hub
chose, stored with the user's device and never taken from him.

A device that goes leaves the network too: the database queues it however it goes (db.py), `flush` takes it out.
"""
import secrets
import threading
import time

from . import broker, db, devices, vault

MAX_PER_USER = 10          # devices one account may bring in (the free plan counts them for the whole network)
KEY_PAUSE = 30             # seconds between two keys for one device
FLUSH_EVERY = 60

# The rules the owner pastes into Tailscale's access controls. "acls": [] matters: without it a network allows all.
RULES = """{
  "tagOwners": {
    "tag:hub": ["autogroup:admin"],
    "tag:hub-device": ["autogroup:admin"]
  },
  "acls": [],
  "grants": [
    {"src": ["tag:hub"], "dst": ["tag:hub-device"], "ip": ["tcp:22"]},
    {"src": ["autogroup:member"], "dst": ["autogroup:self"], "ip": ["*"]},
    {"src": ["autogroup:admin"], "dst": ["tag:hub"], "ip": ["*"]}
  ]
}"""
SERVER_COMMAND = "sudo tailscale up --advertise-tags=tag:hub"

_last_key: dict[int, float] = {}
_flushing = threading.Lock()
_flushed = {"at": 0.0}


class TailnetError(Exception):
    """`code`: "off", "limit", "wait", "missing", "exists", "gone", "tailnet_auth", "failed" or one of the broker's."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _get(conn, key: str) -> str:
    row = conn.execute("SELECT value FROM server_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else ""


def client() -> dict | None:
    """The owner's client as the broker takes it (the secret sealed), or None when not set up."""
    with db.connect() as conn:
        client_id, secret = _get(conn, "tailnet.client"), _get(conn, "tailnet.secret")
    return {"client_id": client_id, "client_secret": secret} if client_id and secret else None


def configured() -> bool:
    return client() is not None and broker.available()


def _ask(op: str, who: dict, **args) -> dict:
    try:
        return broker.call(op, None, **who, **args)
    except broker.BrokerError as problem:
        raise TailnetError(problem.code) from None


def save(client_id: str, secret: str) -> int:
    """Check the owner's client against Tailscale and keep it, the secret sealed. Returns how many of the hub's devices
    are in his network. TailnetError if it does not work (nothing is saved then)."""
    client_id, secret = client_id.strip(), secret.strip()
    if not client_id or not secret or len(client_id) > 80 or len(secret) > 300:
        raise TailnetError("tailnet_auth")
    try:
        who = {"client_id": client_id, "client_secret": vault.seal(secret)}
    except vault.VaultError:
        raise TailnetError("off") from None
    found = _ask("ts_check", who).get("devices", 0)
    with db.connect() as conn:
        for key, value in (("tailnet.client", client_id), ("tailnet.secret", who["client_secret"])):
            conn.execute("INSERT INTO server_settings (key, value) VALUES (?, ?)"
                         " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
    return found


def forget() -> None:
    """Remove the owner's client. Devices already connected stay connected until their device is deleted."""
    with db.connect() as conn:
        conn.execute("DELETE FROM server_settings WHERE key IN ('tailnet.client', 'tailnet.secret')")


def start(user_id: int, device_id: int, now: float | None = None) -> str:
    """The command that brings the user's device into the owner's network. It holds the key, which is not kept."""
    state, who = devices.ts_state(user_id, device_id), client()
    if state is None:
        raise TailnetError("gone")
    if who is None:
        raise TailnetError("off")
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
    return f"sudo tailscale up --auth-key={made['key']} --hostname={name}"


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
