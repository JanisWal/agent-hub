"""The broker (Vermittler, PROJEKT.md 11a, Stufe 4; 17.11.2026): the only part of the hub that opens SSH connections to
devices and the only one that can decrypt their secrets.

Where it sits: its own container in its own Docker network `devices`, shared only with the web service. No published
port, no database, no Docker socket, not in the network of the AI runs (they can not reach it). It reaches the home
network because its network is a normal bridge with a way out.

How it is asked: the web service connects over TCP (port 7000), sends one JSON line {"token", "op", "device", "args"}
and reads JSON lines back. The token is HUB_BROKER_TOKEN (both containers have it from the .env). The web service
checked the user and the ownership; it sends exactly the one device with its sealed secret. The broker decrypts the
secret with its age identity (HUB_VAULT_IDENTITY, only here; the web service has only the public key) for this one
connection and forgets it after.

Rules it keeps itself (a second wall behind the web service):
- Targets: never loopback, link-local, multicast, the Docker networks it is in or their gateway (the server's own
  services); private addresses (home network) and Tailscale addresses only for the owner's devices (`lan_ok`): the
  server is part of the owner's Tailscale network, where nobody else may knock. The one exception is a device the hub
  itself brought into that network for this user: its own address (`ts_ip`, set by the hub only), no other. The address is resolved
  once and that address is connected to, so DNS can not switch it in between. A device with a pinned address whose
  name now resolves elsewhere is refused (`address_changed`).
- Host keys: no connection without the trusted host key of the device; `hostkey` only reads the key so the user can
  compare and confirm it. A changed key is refused (`host_key_changed`).
- Origin: "ai" may only run fixed actions (never shell, files, logs or key making), and with a password login only if
  the user allowed the password for the AI (`ai_password`). The web service checks the same.
- Commands only from device_profiles.py; no text of a user or an AI ever reaches a command line.

Ops: hostkey, test, online, start (an action as a job), job, logs, keygen, shell, ls, get, put, rename, delete,
mkdir, read, write. Errors are {"ok": false, "error": code}; codes are listed in ERRORS.
"""
import asyncio
import base64
import hmac
import ipaddress
import json
import os
import secrets
import shlex
import socket
import stat
import time

import asyncssh
import pyrage

from . import device_profiles as profiles
from . import sealbox, tailnet_api

PORT = int(os.environ.get("HUB_BROKER_PORT", "7000"))
MAX_LINE = 256 * 1024                # one JSON line (a file chunk is 128 KB before base64)
CHUNK = 96 * 1024
MAX_TEXT = 512 * 1024                # a text file opened in the editor
SUB_FOLDERS = (64, 1.5)              # a listing looks into at most this many folders, for at most this many seconds
MAX_LOG = 64 * 1024
CONNECT_TIMEOUT = 8
ACTION_TIMEOUT = {"reboot": 30, "poweroff": 30, "updates_check": 300, "updates_install": 3600}
JOB_KEEP = 3600                      # finished jobs are kept this long for the web to read
SHELL_IDLE = 2 * 3600                # a shell with neither input nor output is closed after this
SHELL_LOOK = 60                      # seconds between two looks at a quiet shell
MAX_INPUT = 64 * 1024                # bytes of one piece of console input (the page sends small pieces)
MAX_SHELLS = 4
ERRORS = ("token", "bad", "target", "address_changed", "unreachable", "refused", "timeout", "auth", "host_key_unknown",
          "host_key_changed", "secret", "unsupported", "sudo", "busy", "not_allowed", "failed", "missing", "exists",
          "too_many", "tailnet_auth", "key_rejected", "root_user", "root_like", "binary", "too_big", "not_found", "ambiguous", "sudo_password", "root_off")
# The hub must not become a tool against other people's servers (the connection leaves from the owner's address):
BAD_LOGINS = (5, 600)       # failed logins at one address and port in 10 minutes, then it waits, for everybody
PROBES = (30, 3600)         # new addresses a user may read a host key from in an hour
_TRIES: dict[str, list[float]] = {}
CGNAT = ipaddress.ip_network("100.64.0.0/10")   # Tailscale's addresses: closed like the home network
HUMAN_ONLY = ("shell", "ls", "get", "put", "rename", "delete", "mkdir", "read", "write", "logs", "keygen", "test",
              "browser_key", "reseal", "setup_key", "root_setup", "comfort", "ts_setup", "ts_key", "ts_find", "ts_remove")

JOBS: dict[str, dict] = {}
_shells = {"open": 0}
_ssh_slots = asyncio.Semaphore(4)


class BrokerError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code if code in ERRORS else "failed"


# --- secrets -----------------------------------------------------------------------------------------------------
def _identity():
    text = os.environ.get("HUB_VAULT_IDENTITY", "").strip()
    if not text:
        raise BrokerError("secret")
    try:
        return pyrage.x25519.Identity.from_str(text)
    except Exception:
        raise BrokerError("secret") from None


def unseal(sealed: str) -> str:
    """The clear text of a secret sealed by the web service (vault.py: "age:" + base64 of an age file)."""
    if not sealed or not sealed.startswith("age:"):
        raise BrokerError("secret")
    try:
        return pyrage.decrypt(base64.b64decode(sealed[4:]), [_identity()]).decode("utf-8")
    except BrokerError:
        raise
    except Exception:
        raise BrokerError("secret") from None


def seal(text: str) -> str:
    recipient = _identity().to_public()
    return "age:" + base64.b64encode(pyrage.encrypt(text.encode("utf-8"), [recipient])).decode("ascii")


# --- targets -----------------------------------------------------------------------------------------------------
def own_networks() -> list:
    """The networks this container is directly in (the Docker networks) and their gateways: the server's own
    services. Read from /proc/net/route (IPv4), standard library only."""
    nets = []
    try:
        with open("/proc/net/route") as routes:
            next(routes)
            for line in routes:
                fields = line.split()
                dest, gateway, mask = (socket.inet_ntoa(int(f, 16).to_bytes(4, "little")) for f in (fields[1], fields[2], fields[7]))
                if dest != "0.0.0.0":
                    nets.append(ipaddress.ip_network(f"{dest}/{mask}", strict=False))
                if gateway != "0.0.0.0":
                    nets.append(ipaddress.ip_network(f"{gateway}/32"))
    except (OSError, StopIteration, ValueError):
        pass
    return nets


def allowed(address: str, lan_ok: bool, networks: list | None = None, ts_ip: str = "") -> bool:
    """May the broker connect to this address? (rules in the module text)"""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    for net in networks if networks is not None else own_networks():
        if ip.version == net.version and ip in net:
            return False
    if ip.version == 4 and ip in CGNAT:
        return bool(lan_ok) or str(ip) == ts_ip
    if ip.is_private:
        return bool(lan_ok)
    return ip.is_global


async def target(device: dict) -> str:
    """The checked address to connect to (see the module text)."""
    fixed = (device.get("ts_ip") or device.get("ip") or "").strip()   # brought in over Tailscale: only that way
    if fixed:
        address = fixed
    else:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(device.get("host", ""), None, type=socket.SOCK_STREAM)
        except OSError:
            raise BrokerError("unreachable") from None
        found = list(dict.fromkeys(info[4][0] for info in infos))
        pinned = device.get("pinned_ip") or ""
        if pinned and pinned not in found:
            raise BrokerError("address_changed")
        address = pinned or found[0]
    if not allowed(address, bool(device.get("lan_ok")), ts_ip=device.get("ts_ip") or ""):
        raise BrokerError("target")
    return address


def _port(device: dict) -> int:
    port = int(device.get("port") or 22)
    if not 0 < port < 65536:
        raise BrokerError("bad")
    return port


# --- connections ---------------------------------------------------------------------------------------------------
def _tries(key: str, limit: tuple[int, int]) -> list[float]:
    """The times (newest window only) something was tried under `key`."""
    now = time.time()
    kept = [t for t in _TRIES.get(key, []) if now - t < limit[1]]
    _TRIES[key] = kept
    if len(_TRIES) > 5000:                      # never grows without end: the oldest keys go
        for old in sorted(_TRIES, key=lambda k: _TRIES[k][-1:] or [0])[:1000]:
            _TRIES.pop(old, None)
    return kept


def _allow(key: str, limit: tuple[int, int]) -> None:
    """BrokerError("too_many") when `key` was used `limit[0]` times in the last `limit[1]` seconds; else it counts."""
    kept = _tries(key, limit)
    if len(kept) >= limit[0]:
        raise BrokerError("too_many")
    kept.append(time.time())


def _check_origin(op: str, device: dict, origin: str) -> None:
    if origin not in ("human", "ai"):
        raise BrokerError("bad")
    if op.startswith("ai_") and origin != "ai":
        raise BrokerError("not_allowed")       # the AI's own operations are for the AI's route only
    if origin == "ai":
        if op in HUMAN_ONLY:
            raise BrokerError("not_allowed")
        if device.get("password") and not device.get("ai_password"):
            device["password"] = ""            # the password is the human's unless the user allowed it for the AI
        if not device.get("secret") and not device.get("password"):
            raise BrokerError("not_allowed")


async def connect(device: dict) -> tuple[asyncssh.SSHClientConnection, str]:
    """An SSH connection with the trusted host key and the device's own login: its key and, if stored (and allowed for
    this origin, see _check_origin), its password; SSH tries the key first. Returns (connection, password) where the
    password is for sudo -S ("" without one: then the sudoers rule must allow the command)."""
    if not device.get("host_key"):
        raise BrokerError("host_key_unknown")
    try:
        trusted = asyncssh.import_public_key(device["host_key"])
    except (ValueError, asyncssh.KeyImportError):
        raise BrokerError("host_key_unknown") from None
    address = await target(device)
    place = f"login:{address}:{_port(device)}"
    if len(_tries(place, BAD_LOGINS)) >= BAD_LOGINS[0]:
        raise BrokerError("too_many")           # others keep failing there: not a guessing tool
    key = unseal(device["secret"]) if device.get("secret") else ""
    password = unseal(device["password"]) if device.get("password") else ""
    options = {"username": device.get("user") or None, "known_hosts": ([trusted], [], []),
               "connect_timeout": CONNECT_TIMEOUT, "keepalive_interval": 30, "agent_path": None,
               "client_keys": [], "password": password or None, "kbdint_auth": False}
    if key:
        try:
            options["client_keys"] = [asyncssh.import_private_key(key)]
        except (ValueError, asyncssh.KeyImportError):
            raise BrokerError("secret") from None
    key = None
    try:
        conn = await asyncssh.connect(address, _port(device), **options)
    except asyncssh.HostKeyNotVerifiable:
        raise BrokerError("host_key_changed") from None
    except asyncssh.PermissionDenied:
        _tries(place, BAD_LOGINS).append(time.time())
        raise BrokerError("auth") from None
    except (asyncio.TimeoutError, TimeoutError):
        raise BrokerError("timeout") from None
    except ConnectionRefusedError:
        raise BrokerError("refused") from None
    except (OSError, asyncssh.Error):
        raise BrokerError("unreachable") from None
    return conn, password


def _with_sudo(cmd: str, secret: str) -> tuple[str, str | None]:
    """Put the sudo prefix into a profile command: with a password it is read from stdin (human only)."""
    if secret:
        return cmd.replace("{sudo}", "sudo -S -p '' "), secret + "\n"
    return cmd.replace("{sudo}", "sudo -n "), None


async def run(conn, cmd: str, secret: str, timeout: int) -> tuple[int, str]:
    cmd, stdin = _with_sudo(cmd, secret)
    try:
        done = await asyncio.wait_for(conn.run(cmd, input=stdin, check=False), timeout)
    except (asyncio.TimeoutError, TimeoutError):
        raise BrokerError("timeout") from None
    out = (done.stdout or "") + (done.stderr or "")
    if isinstance(out, bytes):
        out = out.decode("utf-8", "replace")
    return done.exit_status if done.exit_status is not None else 255, out


def _sudo_refused(out: str) -> bool:
    lowered = out.lower()
    return "a password is required" in lowered or "not allowed to execute" in lowered or "sudo: a terminal" in lowered


def _sudo_check(out: str, secret: str) -> None:
    """End a job that needs root: "sudo_password" when sudo did not take the given password, "sudo" when it wants one or
    the user may not use it."""
    lowered = out.lower()
    if secret and ("incorrect password" in lowered or "sorry, try again" in lowered):
        raise BrokerError("sudo_password")
    if _sudo_refused(out):
        raise BrokerError("sudo")


# --- ops -----------------------------------------------------------------------------------------------------------
def scope_of(address: str) -> str:
    """Where an address is: "home" (a private address), "tailnet" (Tailscale's range) or "internet". The setup assistant
    trusts the host key of the first two by itself and asks for the third."""
    ip = ipaddress.ip_address(address)
    if ip in CGNAT:
        return "tailnet"
    return "home" if ip.is_private or ip.is_link_local else "internet"


async def op_hostkey(device: dict, args: dict) -> dict:
    """Read the device's host key (no login), for the user to compare and trust. A user may do it 30 times an hour: else
    the hub would be a way to look at what answers on other people's addresses."""
    address = await target(device)
    _allow(f"probe:{int(device.get('user_id') or 0)}", PROBES)
    try:
        key = await asyncio.wait_for(asyncssh.get_server_host_key(address, _port(device)), CONNECT_TIMEOUT + 2)
    except (asyncio.TimeoutError, TimeoutError):
        raise BrokerError("timeout") from None
    except ConnectionRefusedError:
        raise BrokerError("refused") from None
    except (OSError, asyncssh.Error):
        raise BrokerError("unreachable") from None
    if key is None:
        raise BrokerError("unreachable")
    return {"key": key.export_public_key("openssh").decode().strip(), "fingerprint": key.get_fingerprint("sha256"),
            "address": address, "scope": scope_of(address)}


async def op_resolve(device: dict, args: dict) -> dict:
    """The address the hostname has now (a suggestion for the IP field), only if the broker could reach it at all
    (the same target rules: a home address only with the owner's approval). No connection is made."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(device.get("host", ""), None, type=socket.SOCK_STREAM)
    except OSError:
        raise BrokerError("unreachable") from None
    for address in dict.fromkeys(info[4][0] for info in infos):
        if allowed(address, bool(device.get("lan_ok")), ts_ip=device.get("ts_ip") or ""):
            return {"address": address}
    raise BrokerError("target")


async def op_online(device: dict, args: dict) -> dict:
    """Is the SSH port open? A TCP connection only, no login."""
    address = await target(device)
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(address, _port(device)), 3)
        writer.close()
        return {"online": True}
    except (OSError, asyncio.TimeoutError, TimeoutError):
        return {"online": False}


async def op_test(device: dict, args: dict) -> dict:
    """Log in, find out the operating system, its MAC address (for switching on) and whether sudo allows the
    buttons' commands."""
    conn, secret = await connect(device)
    async with conn:
        code, out = await run(conn, profiles.DETECT, "", 20)
        windows = ""
        if "Linux" not in out and "Darwin" not in out:
            _, windows = await run(conn, profiles.DETECT_WINDOWS, "", 20)
        family, name = profiles.detect(out, windows)
        mac = ""
        if profiles.mac_command(family):
            _, found = await run(conn, profiles.mac_command(family), "", 20)
            mac = profiles.find_mac(found)
        sudo = None
        risk = ""
        if family and family != "windows":
            if secret:
                code, out = await run(conn, "{sudo}true", secret, 20)
            else:
                code, out = await run(conn, profiles.SUDO_TEST, "", 20)
            sudo = code == 0
            risk = await _ai_risk(conn, family)
    return {"family": family, "name": name, "sudo": sudo, "mac": mac, "ai_risk": risk}


async def _action(device: dict, action: str) -> dict:
    command = profiles.command(device.get("family", ""), action)
    if not command:
        raise BrokerError("unsupported")
    conn, secret = await connect(device)
    async with conn:
        try:
            code, out = await run(conn, command, secret, ACTION_TIMEOUT[action])
        except (asyncssh.ConnectionLost, asyncssh.DisconnectError, BrokenPipeError):
            if action in ("reboot", "poweroff"):
                return {"done": True}        # the device went down while answering: that is the point
            raise BrokerError("unreachable") from None
    if action in ("reboot", "poweroff"):
        if code not in (0, 255, -1) and _sudo_refused(out):
            raise BrokerError("sudo")
        return {"done": True}
    if _sudo_refused(out):
        raise BrokerError("sudo")
    if action == "updates_check":
        found = profiles.count_updates(out)
        if found is None:
            raise BrokerError("failed")
        return {"count": found}
    return {"done": code == 0, "reboot": profiles.REBOOT_MARK in out, "tail": out[-2000:]}


async def _job(key: str, device: dict, action: str, work=None) -> None:
    """One job: a fixed action, or `work` (a coroutine giving the result)."""
    job = JOBS[key]
    try:
        async with _ssh_slots:
            job["result"] = await (work if work is not None else _action(device, action))
        job["state"] = "done"
    except BrokerError as exc:
        job["state"], job["error"] = "failed", exc.code
    except Exception:
        job["state"], job["error"] = "failed", "failed"
    job["finished"] = int(time.time())


def _start(key: str, action: str, work) -> dict:
    """Run `work` (a coroutine) as the job `key` in the background: everything that may take longer than a request
    stays open behind the tunnel (about 100 s) goes this way; the web reads it with `job`."""
    if not key or len(key) > 40:
        work.close()
        raise BrokerError("bad")
    now = int(time.time())
    for old in [k for k, j in JOBS.items() if j.get("finished") and now - j["finished"] > JOB_KEEP]:
        JOBS.pop(old, None)
    if JOBS.get(key, {}).get("state") == "running":
        work.close()
        raise BrokerError("busy")
    JOBS[key] = {"action": action, "state": "running", "started": now}
    asyncio.get_running_loop().create_task(work)
    return {"state": "running"}


async def op_start(device: dict, args: dict) -> dict:
    """Start an action as a job (it may take long: updates); the web reads it with `job`."""
    action, key = args.get("action"), str(args.get("key", ""))
    if action not in profiles.ACTIONS:
        raise BrokerError("bad")
    return _start(key, action, _job(key, device, action))


async def op_job(device: dict, args: dict) -> dict:
    job = JOBS.get(str(args.get("key", "")))
    if job is None:
        return {"state": "none"}
    return {k: v for k, v in job.items() if k in ("action", "state", "result", "error", "started", "finished")}


async def op_logs(device: dict, args: dict) -> dict:
    command = profiles.log_command(device.get("family", ""), args.get("source", ""))
    if not command:
        raise BrokerError("unsupported")
    conn, _ = await connect(device)
    async with conn:
        _, out = await run(conn, command, "", 30)
    return {"text": out[-MAX_LOG:]}


# --- end to end from the browser: a pasted key or password is encrypted in the browser with WebCrypto and only opened
# here (sealbox.py, shared with the runner), then sealed with age at once. Cloudflare and the web service see ciphertext
# only. The RSA key pair lives in memory, made at start: after a restart the page simply fetches the new public key.
_BOX = sealbox.Box()


def _browser_key():
    return _BOX._key()


async def op_browser_key(device: dict, args: dict) -> dict:
    return {"spki": _BOX.public_spki()}


def open_from_browser(wrapped: dict) -> str:
    try:
        return _BOX.open(wrapped)
    except sealbox.SealError:
        raise BrokerError("secret") from None


async def op_reseal(device: dict, args: dict) -> dict:
    """A secret from the browser: opened with the broker's key, checked, sealed with age. Nothing is kept."""
    wrapped, kind = args.get("wrapped"), args.get("kind")
    if not isinstance(wrapped, dict) or kind not in ("key", "password"):
        raise BrokerError("bad")
    text = open_from_browser(wrapped)
    if kind == "password":
        if not text or len(text) > 256 or any(c in text for c in "\x00\r\n"):
            raise BrokerError("bad")
    else:
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n ")
        if not text or len(text) > 8000 or "\x00" in text:
            raise BrokerError("bad")
        try:
            asyncssh.import_private_key(text)
        except (ValueError, asyncssh.KeyImportError):
            raise BrokerError("secret") from None   # a key with a passphrase or no key at all can not be used
        text += "\n"
    return {"sealed": seal(text)}


async def op_keygen(device: dict, args: dict) -> dict:
    """A new ed25519 key pair: the private part sealed at once, only the public line goes out."""
    key = asyncssh.generate_private_key("ssh-ed25519", comment="agent-hub")
    private = key.export_private_key("openssh").decode()
    public = key.export_public_key("openssh").decode().strip()
    return {"sealed": seal(private), "public": public}


COMFORT_TIMEOUT = 300       # a package install on a small device takes a while


async def _comfort(conn, secret: str) -> dict:
    """Make the console of a Debian-family device comfortable (device_profiles.COMFORT_*): packages with root (the user is
    root, sudo needs no password, or `secret` is the user's password, which is only used here), then the hub's own
    configuration folder over SFTP. A missing helper is skipped, a missing zsh or missing rights ends it."""
    code, out = await run(conn, profiles.DETECT, "", 20)
    family, _ = profiles.detect(out)
    if family not in profiles.COMFORT_FAMILIES:
        raise BrokerError("unsupported")
    _, who = await run(conn, "id -u", "", 20)
    root = who.strip() == "0"
    prefix = lambda command: command.replace("{sudo}", "") if root else command
    code, out = await run(conn, prefix(profiles.COMFORT_UPDATE), secret, COMFORT_TIMEOUT)
    _sudo_check(out, secret)
    installed = []
    for package, required in [(p, True) for p in profiles.COMFORT_REQUIRED] + [(p, False) for p in profiles.COMFORT_OPTIONAL]:
        code, out = await run(conn, prefix(profiles.COMFORT_APT) + package, secret, COMFORT_TIMEOUT)
        _sudo_check(out, secret)
        if code == 0:
            installed.append(package)
        elif required:
            raise BrokerError("failed")
    try:
        sftp = await conn.start_sftp_client()
    except asyncssh.Error:
        raise BrokerError("unsupported") from None
    async with sftp:
        await sftp.makedirs(profiles.COMFORT_DIR, attrs=asyncssh.SFTPAttrs(permissions=0o700), exist_ok=True)
        for name, text in profiles.COMFORT_FILES.items():
            async with sftp.open(f"{profiles.COMFORT_DIR}/{name}", "wb") as handle:
                await handle.write(text.encode("utf-8"))
    return {"packages": installed}


async def _comfort_on(device: dict, secret: str) -> dict:
    conn, _ = await connect(dict(device, password=""))
    async with conn:
        return await _comfort(conn, secret)


async def op_comfort(device: dict, args: dict) -> dict:
    """The comfortable console on its own (the wizard runs it after a connection that had no password to spare): with the
    password of the user (sealed in the browser, for this job only) if sudo needs one. A package install takes long:
    it runs as the job `key`."""
    secret = ""
    if args.get("wrapped") is not None:
        wrapped = args["wrapped"]
        if not isinstance(wrapped, dict):
            raise BrokerError("bad")
        secret = open_from_browser(wrapped)
        if not secret or len(secret) > 256 or any(c in secret for c in "\x00\r\n"):
            raise BrokerError("bad")
    key = str(args.get("key", ""))
    return _start(key, "comfort", _job(key, device, "comfort", _comfort_on(device, secret)))


AUTHORIZED_KEYS = ".ssh/authorized_keys"      # relative to the home directory the SFTP session starts in
MAX_AUTHORIZED = 256 * 1024


async def _add_key(sftp: asyncssh.SFTPClient, public: str) -> None:
    """Append the public line to ~/.ssh/authorized_keys over SFTP (no command line, no shell): the folder and a new
    file get the rights SSH insists on, an existing file keeps its own."""
    await sftp.makedirs(".ssh", attrs=asyncssh.SFTPAttrs(permissions=0o700), exist_ok=True)
    try:
        async with sftp.open(AUTHORIZED_KEYS, "rb") as handle:
            old = await handle.read(MAX_AUTHORIZED + 1)
        existing = True
    except (asyncssh.SFTPNoSuchFile, FileNotFoundError):
        old, existing = b"", False
    if len(old) > MAX_AUTHORIZED:
        raise BrokerError("failed")
    if public.encode() in old.splitlines():
        return
    if old and not old.endswith(b"\n"):
        old += b"\n"
    async with sftp.open(AUTHORIZED_KEYS, "wb") as handle:
        await handle.write(old + public.encode() + b"\n")
    if not existing:
        await sftp.chmod(AUTHORIZED_KEYS, 0o600)


async def _remove_key(sftp: asyncssh.SFTPClient, public: str) -> None:
    try:
        async with sftp.open(AUTHORIZED_KEYS, "rb") as handle:
            old = await handle.read(MAX_AUTHORIZED + 1)
        kept = [line for line in old.splitlines() if line != public.encode()]
        async with sftp.open(AUTHORIZED_KEYS, "wb") as handle:
            await handle.write(b"".join(line + b"\n" for line in kept))
    except (asyncssh.Error, OSError):
        pass


async def op_setup_key(device: dict, args: dict) -> dict:
    """Set the login up for the human: sign in once with the password the browser sealed for this call, put a new
    public key into the device's authorized_keys, check that the key logs in on its own, hand back the sealed private
    key. The password lives in this function only (never stored, never given on) and the host key must be trusted
    already: a password is never sent to a host that was not checked. Without SFTP on the device: "unsupported"."""
    wrapped = args.get("wrapped")
    if not isinstance(wrapped, dict):
        raise BrokerError("bad")
    password = open_from_browser(wrapped)
    if not password or len(password) > 256 or any(c in password for c in "\x00\r\n"):
        raise BrokerError("bad")
    spare = password if args.get("comfort") is True else ""   # kept only for the comfort run below, in this call
    key = asyncssh.generate_private_key("ssh-ed25519", comment="agent-hub")
    private = key.export_private_key("openssh").decode()
    public = key.export_public_key("openssh").decode().strip()
    conn, _ = await connect(dict(device, secret="", password=seal(password)))
    password = ""
    async with conn:
        try:
            sftp = await conn.start_sftp_client()
        except asyncssh.Error:
            raise BrokerError("unsupported") from None
        async with sftp:
            await _add_key(sftp, public)
            try:
                check, _ = await connect(dict(device, secret=seal(private), password=""))
            except BrokerError as exc:
                if exc.code != "auth":
                    raise
                await _remove_key(sftp, public)       # leave the device as it was
                raise BrokerError("key_rejected") from None
            check.close()
    comfort = None
    if args.get("comfort") is True:      # the password is still here: the console is made comfortable in the same go,
        key = str(args.get("key", ""))   # as a job with the new key (it may take longer than the request may stay open)
        login = dict(device, secret=seal(private), password="")
        try:
            comfort = _start(key, "comfort", _job(key, login, "comfort", _comfort_on(login, spare)))["state"]
        except BrokerError as exc:
            comfort = exc.code
    spare = ""
    return {"sealed": seal(private), "public": public, **({"comfort": comfort} if comfort is not None else {})}


# --- the AI at work on a device ---------------------------------------------------------------------------------------
# A programmer run may run commands and read, write and change files on a device of its project, through the hub's tool
# `hub-device` (web route /gateway/device). It is the one place where text of an AI reaches a command line of the broker,
# so an AI can work over SSH on the devices of its project. What keeps it safe: the device carries the owner's switch
# (`ai_shell`), the connection uses the key and never a password, and the user on the device must not be root (uid 0 is
# refused outright; a user with Docker or a sudo rule without a password only with the owner's explicit yes, `ai_shell_wide`), so
# the AI has no more rights than that user.
AI_EXEC_TIMEOUT = (300, 5, 900)     # default, least, most seconds of one command
AI_OUTPUT = 20000                   # characters of a command's output that come back (its end)
AI_KEEP = 256 * 1024                # bytes of a command's output kept while it runs: only its end, whatever it prints
# Every command runs in the session sshd opened for it, as its leader, and tells its number first (on stderr), so a
# command past its time is ended with everything it started (kill on the process group), not left running.
AI_WRAP = 'printf "HUBPID %s\\n" "$$" >&2; exec sh -c "$1"'

AI_READ = 180000                    # bytes of a file one read returns (base64, so the line stays below MAX_LINE)
AI_ONCE = 180000                    # bytes one write may bring
AI_WRITE = 2000000                  # bytes a file may have that is changed with edit
AI_LIST = 400
_ai_busy: set[int] = set()          # devices on which a command runs now: one at a time


def _ai_device(device: dict) -> dict:
    if device.get("ai_shell") is not True or device.get("family") == "windows" or not device.get("secret"):
        raise BrokerError("not_allowed")                 # no switch, no Windows, and no key: a password never counts for the AI
    return dict(device, password="")                  # never the human's password


async def _ai_risk(conn, family: str) -> str:
    """What the AI would get as this user: "root" (uid 0: refused), "wide" (Docker, a sudo without a password for
    everything, or any other rule without a password), "buttons" (only the rule the setup writes for the buttons: with it
    the AI could restart or switch off the device and install updates) or "none". `sudo -n -l` succeeds only when some
    rule needs no password."""
    _, uid = await run(conn, "id -u", "", 20)
    if uid.strip() == "0":
        return "root"
    _, groups = await run(conn, "id -nG", "", 20)
    if "docker" in groups.split():
        return "wide"
    code, listing = await run(conn, "LC_ALL=C sudo -n -l", "", 20)
    if code != 0:
        return "none"
    code, _ = await run(conn, "sudo -n /usr/bin/true", "", 20)
    return "wide" if code == 0 else profiles.sudo_rights(family, listing)


async def _ai_guard(conn, device: dict) -> None:
    """The AI works as the device's user and must not be root: uid 0 is refused, Docker or a sudo rule without a password
    only with the owner's yes; the buttons' rule also when the owner lets the AI use the buttons without asking."""
    risk = await _ai_risk(conn, device.get("family", ""))
    if risk == "root":
        raise BrokerError("root_user")
    if risk == "wide" and device.get("ai_shell_wide") is not True:
        raise BrokerError("root_like")
    if risk == "buttons" and device.get("ai_shell_wide") is not True and device.get("ai_direct") is not True:
        raise BrokerError("root_like")


def _ai_path(args: dict) -> str:
    path = args.get("path")
    if not isinstance(path, str) or not path or len(path) > 4096 or "\x00" in path:
        raise BrokerError("bad")
    return path[2:] if path.startswith("~/") else ("." if path == "~" else path)   # relative paths start in the home folder


async def op_ai_exec(device: dict, args: dict) -> dict:
    """One command of the AI: no terminal, nothing on its input, a time limit, the end of the output back."""
    device = _ai_device(device)
    command, cwd = args.get("command"), args.get("cwd")
    if not isinstance(command, str) or not command.strip() or len(command) > 20000 or "\x00" in command:
        raise BrokerError("bad")
    try:
        seconds = max(AI_EXEC_TIMEOUT[1], min(int(args.get("timeout") or AI_EXEC_TIMEOUT[0]), AI_EXEC_TIMEOUT[2]))
    except (TypeError, ValueError):
        raise BrokerError("bad") from None
    if cwd:
        if not isinstance(cwd, str) or len(cwd) > 4096 or "\x00" in cwd:
            raise BrokerError("bad")
        command = f"cd {shlex.quote(cwd)} && {command}"
    key = int(device.get("id") or 0)
    if key in _ai_busy:
        raise BrokerError("busy")
    _ai_busy.add(key)
    try:
        conn, _ = await connect(device)
        async with conn:
            await _ai_guard(conn, device)
            code, out, total = await _ai_run(conn, command, seconds)
    finally:
        _ai_busy.discard(key)
    text = out.decode("utf-8", "replace")
    return {"exit": code, "output": text[-AI_OUTPUT:], "truncated": total > len(text[-AI_OUTPUT:].encode("utf-8"))}


ROOT_WAIT = 120             # seconds a signed root request is valid (the helper refuses an older one)


async def op_root_setup(device: dict, args: dict) -> dict:
    """Put the root helper on the device (device_profiles.ROOT_*): the owner's sudo password, sealed in the browser for
    this call, lets sudo write the helper, a fresh signing key and the one sudoers rule that allows the helper. The key
    goes back sealed for the hub; the device keeps it readable for root only. Debian-family devices only."""
    secret = _root_secret(args)
    if not secret or device.get("family") not in profiles.ROOT_HELPER_FAMILIES:
        raise BrokerError("bad" if not secret else "unsupported")
    command = profiles.root_setup_command(str(device.get("user") or ""))
    if not command:
        raise BrokerError("bad")
    key = secrets.token_hex(32)
    conn, _ = await connect(dict(device))
    async with conn:
        stdin = secret + "\n" + key + "\n" + profiles.ROOT_HELPER_TEXT
        try:
            done = await asyncio.wait_for(conn.run("sudo -k -S -p '' " + command, input=stdin, check=False), 60)
        except (asyncio.TimeoutError, TimeoutError):
            raise BrokerError("timeout") from None
        out = (done.stdout or "") + (done.stderr or "")
        _sudo_check(out, secret)
        if done.exit_status == 42:
            raise BrokerError("unsupported")             # no python3 for the helper
        if done.exit_status != 0:
            raise BrokerError("failed")
        code, out = await run(conn, "sudo -n " + profiles.ROOT_HELPER + " </dev/null", "", 20)
        if "agenthub-root: bad request" not in out:
            raise BrokerError("failed")                  # the rule or the helper is not as written
    return {"key": seal(key)}


def _sign(device: dict, command: str) -> bytes:
    """The request line the device's helper verifies: one command, signed with the device's key for one use and a short
    time. BrokerError("root_off") while the helper is not set up."""
    if not device.get("root_key"):
        raise BrokerError("root_off")
    key = unseal(str(device["root_key"])).encode()
    number, until, ident = secrets.token_hex(8), int(time.time()) + ROOT_WAIT, int(device.get("id") or 0)
    mac = hmac.new(key, f"{ident}\n{number}\n{until}\n{command}".encode(), "sha256").hexdigest()
    return json.dumps({"d": ident, "n": number, "e": until, "c": command, "m": mac}).encode() + b"\n"


async def op_ai_root(device: dict, args: dict) -> dict:
    """One command of the AI as root: signed here with the device's key and handed to the helper on the device, which
    verifies it. The AI never sees the key or any password; without the helper (root_off) nothing runs."""
    device = _ai_device(device)
    command = args.get("command")
    if not isinstance(command, str) or not command.strip() or len(command) > 20000 or "\x00" in command:
        raise BrokerError("bad")
    try:
        seconds = max(AI_EXEC_TIMEOUT[1], min(int(args.get("timeout") or AI_EXEC_TIMEOUT[0]), AI_EXEC_TIMEOUT[2]))
    except (TypeError, ValueError):
        raise BrokerError("bad") from None
    request, ident = _sign(device, command), int(device.get("id") or 0)
    if ident in _ai_busy:
        raise BrokerError("busy")
    _ai_busy.add(ident)
    try:
        conn, _ = await connect(device)
        async with conn:
            await _ai_guard(conn, device)
            code, out, total = await _ai_run(conn, "sudo -n " + profiles.ROOT_HELPER, seconds, request)
    finally:
        _ai_busy.discard(ident)
    text = out.decode("utf-8", "replace")
    return {"exit": code, "output": text[-AI_OUTPUT:], "truncated": total > len(text[-AI_OUTPUT:].encode("utf-8"))}


async def _ai_run(conn, command: str, seconds: int, stdin: bytes | None = None) -> tuple[int, bytes, int]:
    """Run one command of the AI: (exit code, the end of its output, how many bytes it printed in all). Output is read
    as it comes and only its last AI_KEEP bytes are kept. Past `seconds` its process group is killed on the device and
    BrokerError("timeout") follows."""
    process = await conn.create_process("exec sh -c " + shlex.quote(AI_WRAP) + " hub " + shlex.quote(command),
                                        **({"input": stdin} if stdin is not None else {"stdin": asyncssh.DEVNULL}),
                                        encoding=None)
    kept, total, leader, first = bytearray(), [0], [0], bytearray()

    def keep(data: bytes) -> None:
        total[0] += len(data)
        kept.extend(data)
        if len(kept) > AI_KEEP:
            del kept[:len(kept) - AI_KEEP]

    async def pump(stream, errors: bool) -> None:
        while True:
            data = await stream.read(8192)
            if not data:
                return
            if errors and not leader[0]:          # the first line on stderr is the number, not output
                first.extend(data)
                if b"\n" not in first and len(first) < 64:
                    continue
                line, newline, rest = bytes(first).partition(b"\n")
                number = line.decode("ascii", "replace").removeprefix("HUBPID ").strip()
                leader[0] = int(number) if newline and number.isdigit() else -1
                data = rest if leader[0] > 0 else bytes(first)
                first.clear()
            keep(data)

    try:            # on timeout wait_for cancels the readers and waits for them
        await asyncio.wait_for(asyncio.gather(pump(process.stdout, False), pump(process.stderr, True)), seconds)
        await asyncio.wait_for(process.wait_closed(), 10)
    except (asyncio.TimeoutError, TimeoutError):
        if leader[0] > 1:
            try:
                await asyncio.wait_for(conn.run(f"kill -KILL -{leader[0]} 2>/dev/null || kill -KILL {leader[0]}",
                                                check=False, stdin=asyncssh.DEVNULL), 10)
            except (asyncio.TimeoutError, TimeoutError, asyncssh.Error, OSError):
                pass
        process.close()
        raise BrokerError("timeout") from None
    code = process.exit_status
    return (code if code is not None else 255), bytes(kept), total[0]


async def _ai_sftp(device: dict):
    """(connection, sftp client) of a guarded session."""
    conn, _ = await connect(device)
    try:
        await _ai_guard(conn, device)
        return conn, await conn.start_sftp_client()
    except asyncssh.Error:
        conn.close()
        raise BrokerError("unsupported") from None
    except BaseException:
        conn.close()
        raise


async def _ai_read_text(sftp, path: str, limit: int) -> tuple[str, int]:
    try:
        async with sftp.open(path, "rb") as handle:
            data = await handle.read(limit + 1)
            size = (await handle.stat()).size or len(data)
    except (asyncssh.Error, OSError) as exc:
        raise _sftp_error(exc) from None
    if b"\x00" in data[:8000]:
        raise BrokerError("binary")
    try:
        text = data[:limit].decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(data[:limit]) - 3:      # an invalid byte inside the text, not a character cut at the limit
            raise BrokerError("binary") from None
        text = data[:exc.start].decode("utf-8")
    return text, size


async def _ai_write_text(sftp, path: str, text: str) -> int:
    """Write a file whole and in one step (a new file next to it, then renamed over the old one, which keeps its rights).
    A link stays a link: its target is written. The new file never stays behind when a step fails."""
    data = text.encode("utf-8")
    if len(data) > AI_WRITE:
        raise BrokerError("too_big")
    try:
        if stat.S_ISLNK((await sftp.lstat(path)).permissions or 0):
            path = await sftp.realpath(path)
    except (asyncssh.SFTPNoSuchFile, FileNotFoundError):
        pass
    except (asyncssh.Error, OSError) as exc:
        raise _sftp_error(exc) from None
    mode = 0o644
    try:
        mode = ((await sftp.stat(path)).permissions or mode) & 0o7777
    except (asyncssh.SFTPNoSuchFile, FileNotFoundError):
        pass
    parent = path.rsplit("/", 1)[0] if "/" in path else ""
    fresh = f"{path}.hub-{secrets.token_hex(4)}"
    try:
        if await sftp.islink(path):
            path = await sftp.realpath(path)
        try:
            mode = ((await sftp.stat(path)).permissions or mode) & 0o7777
        except (asyncssh.SFTPNoSuchFile, FileNotFoundError):
            pass
        parent = path.rsplit("/", 1)[0] if "/" in path else ""
        if parent:
            await sftp.makedirs(parent, exist_ok=True)
        async with sftp.open(fresh, "wb") as handle:
            await handle.write(data)
        await sftp.chmod(fresh, mode)
        await sftp.posix_rename(fresh, path)
    except (asyncssh.Error, OSError) as exc:
        try:
            await sftp.remove(fresh)
        except (asyncssh.Error, OSError):
            pass
        raise _sftp_error(exc) from None
    return len(data)


async def op_ai_read(device: dict, args: dict) -> dict:
    device, path = _ai_device(device), _ai_path(args)
    conn, sftp = await _ai_sftp(device)
    async with conn:
        async with sftp:
            text, size = await _ai_read_text(sftp, path, AI_READ)
    data = text.encode("utf-8")
    return {"data": base64.b64encode(data).decode("ascii"), "size": size, "truncated": len(data) < size}


async def op_ai_write(device: dict, args: dict) -> dict:
    device, path = _ai_device(device), _ai_path(args)
    try:
        data = base64.b64decode(args.get("data"), validate=True)
        text = data.decode("utf-8")
    except (TypeError, ValueError):
        raise BrokerError("bad") from None
    if len(data) > AI_ONCE:
        raise BrokerError("too_big")
    conn, sftp = await _ai_sftp(device)
    async with conn:
        async with sftp:
            return {"size": await _ai_write_text(sftp, path, text)}


async def op_ai_edit(device: dict, args: dict) -> dict:
    """Replace a text in a file that must occur exactly once (or `all`): like the edit tool the AI knows."""
    device, path = _ai_device(device), _ai_path(args)
    old, new, every = args.get("old"), args.get("new"), args.get("all") is True
    if not isinstance(old, str) or not old or not isinstance(new, str) or old == new:
        raise BrokerError("bad")
    conn, sftp = await _ai_sftp(device)
    async with conn:
        async with sftp:
            text, size = await _ai_read_text(sftp, path, AI_WRITE)
            if len(text.encode("utf-8")) < size:
                raise BrokerError("too_big")
            found = text.count(old)
            if found == 0:
                raise BrokerError("not_found")
            if found > 1 and not every:
                raise BrokerError("ambiguous")
            await _ai_write_text(sftp, path, text.replace(old, new))
    return {"replaced": found if every else 1}


async def op_ai_ls(device: dict, args: dict) -> dict:
    device, path = _ai_device(device), _ai_path(args) if args.get("path") else "."
    conn, sftp = await _ai_sftp(device)
    async with conn:
        async with sftp:
            try:
                names = await sftp.readdir(path)
            except (asyncssh.Error, OSError) as exc:
                raise _sftp_error(exc) from None
    entries = [{"name": str(n.filename), "kind": _kind(n.attrs), "size": n.attrs.size or 0}
               for n in names if str(n.filename) not in (".", "..")]
    entries.sort(key=lambda e: (e["kind"] != "dir", e["name"].lower()))
    return {"entries": entries[:AI_LIST], "more": len(entries) > AI_LIST}


def _clean_path(path) -> str:
    if not isinstance(path, str) or not path or len(path) > 4096 or "\x00" in path:
        raise BrokerError("bad")
    return path


def _sftp_error(exc: Exception) -> BrokerError:
    if isinstance(exc, (asyncssh.SFTPNoSuchFile, FileNotFoundError)):
        return BrokerError("missing")
    if isinstance(exc, (asyncssh.SFTPPermissionDenied, PermissionError)):
        return BrokerError("not_allowed")
    if isinstance(exc, (asyncssh.SFTPFileAlreadyExists, FileExistsError)):
        return BrokerError("exists")
    return BrokerError("failed")


def _kind(attrs) -> str:
    mode = attrs.permissions or 0
    return "dir" if stat.S_ISDIR(mode) else "link" if stat.S_ISLNK(mode) else "file"


async def _mark_sub_folders(sftp, path: str, entries: list) -> None:
    """Whether a folder holds folders ("sub"), so the tree shows an arrow only where there is something to open. Only the
    first folders and within a short time (all looked at together); the others stay without the mark and keep their arrow."""
    count, seconds = SUB_FOLDERS

    async def look(entry: dict) -> None:
        try:
            inside = await sftp.readdir(path.rstrip("/") + "/" + entry["name"])
        except (asyncssh.SFTPError, OSError):
            return
        entry["sub"] = any(n.filename not in (".", "..") and _kind(n.attrs) == "dir" for n in inside)

    folders = [e for e in entries if e["kind"] == "dir"][:count]
    if folders:
        _, late = await asyncio.wait([asyncio.ensure_future(look(e)) for e in folders], timeout=seconds)
        for task in late:
            task.cancel()


ROOT_OPS = ("ls", "read", "get")      # reading as root: never writing, moving or deleting


def _root_secret(args: dict) -> str:
    """The sudo password the owner typed for the helper's setup, sealed in the browser for this broker ("" without one)."""
    wrapped = args.get("wrapped")
    if wrapped is None:
        return ""
    if not isinstance(wrapped, dict):
        raise BrokerError("bad")
    secret = open_from_browser(wrapped)
    if not secret or len(secret) > 256 or any(c in secret for c in "\x00\r\n"):
        raise BrokerError("bad")
    return secret


async def _root_sftp(conn, device: dict) -> asyncssh.SFTPClient:
    """A read-only SFTP session as root: the device's own SFTP server (-R), started by the root helper only because the hub
    signed exactly that command (one use). No password is involved. asyncssh starts its client on any channel; the
    arguments are the ones its own start_sftp_client passes (fixed version, Dockerfile)."""
    request = _sign(device, profiles.ROOT_SFTP)
    writer, reader, errors = await conn.open_session(command="sudo -n " + profiles.ROOT_HELPER, encoding=None)
    try:
        writer.write(request)
        return await asyncio.wait_for(asyncssh.sftp.start_sftp_client(
            conn, conn._loop, conn._utf8_decode_errors, reader, writer, "utf-8", "strict", 3), CONNECT_TIMEOUT)
    except (asyncssh.Error, OSError, asyncio.TimeoutError, TimeoutError):
        try:
            said = (await asyncio.wait_for(errors.read(), 2)).decode("utf-8", "replace")
        except (asyncssh.Error, OSError, asyncio.TimeoutError, TimeoutError):
            said = ""
        status = writer.channel.get_exit_status()
        writer.close()
        if status == 127:
            raise BrokerError("unsupported") from None   # no SFTP server where the profile looks
        if _sudo_refused(said) or "No such file" in said:
            raise BrokerError("root_off") from None      # the helper or its rule is gone
        raise BrokerError("failed") from None


async def op_files(op: str, device: dict, args: dict, reader, writer) -> dict | None:
    root = args.get("root") is True
    if root and op not in ROOT_OPS:
        raise BrokerError("not_allowed")
    conn, password = await connect(device)
    async with conn:
        try:
            sftp = await _root_sftp(conn, device) if root else await conn.start_sftp_client()
            async with sftp:
                if op == "ls":
                    path = await sftp.realpath(args.get("path") or ".")
                    entries = []
                    for name in await sftp.readdir(path):
                        if name.filename in (".", ".."):
                            continue
                        a = name.attrs
                        entries.append({"name": name.filename, "kind": _kind(a), "size": a.size or 0,
                                        "mtime": int(a.mtime or 0)})
                    entries.sort(key=lambda e: (e["kind"] != "dir", e["name"].lower()))
                    entries = entries[:2000]
                    await _mark_sub_folders(sftp, path, entries)
                    return {"path": path, "entries": entries}
                path = _clean_path(args.get("path"))
                if op == "read":
                    attrs = await sftp.stat(path)
                    if (attrs.size or 0) > MAX_TEXT:
                        raise BrokerError("bad")
                    async with sftp.open(path, "rb") as f:
                        data = await f.read()
                    return {"text": data.decode("utf-8", "replace")}
                if op == "write":
                    text = args.get("text", "")
                    if not isinstance(text, str) or len(text) > MAX_TEXT:
                        raise BrokerError("bad")
                    async with sftp.open(path, "wb") as f:
                        await f.write(text.encode("utf-8"))
                    return {}
                if op == "rename":
                    await sftp.rename(path, _clean_path(args.get("to")))
                    return {}
                if op == "delete":
                    if _kind(await sftp.lstat(path)) == "dir":
                        await sftp.rmdir(path)    # only empty folders: nothing is deleted by accident
                    else:
                        await sftp.remove(path)
                    return {}
                if op == "mkdir":
                    await sftp.mkdir(path)
                    return {}
                if op == "get":
                    attrs = await sftp.stat(path)
                    await _send(writer, {"ok": True, "size": attrs.size or 0})
                    async with sftp.open(path, "rb") as f:
                        while True:
                            data = await f.read(CHUNK)
                            if not data:
                                break
                            await _send(writer, {"data": base64.b64encode(data).decode("ascii")})
                    await _send(writer, {"end": True})
                    return None
                if op == "put":
                    size, written = int(args.get("size", 0)), 0
                    async with sftp.open(path, "wb") as f:
                        await _send(writer, {"ok": True, "ready": True})
                        while True:
                            message = await _read(reader)
                            if message is None or message.get("abort"):
                                raise BrokerError("failed")
                            if message.get("end"):
                                break
                            data = base64.b64decode(message.get("data", ""))
                            written += len(data)
                            if written > size:
                                raise BrokerError("bad")
                            await f.write(data)
                    return {"size": written}
        except (asyncssh.SFTPError, OSError) as exc:
            raise _sftp_error(exc) from None
    raise BrokerError("bad")


# The shell, end to end (04.12.2026): the browser seals a session key for the broker and from then on every frame between
# the browser and this process is AES-GCM with a counter, so the web service and everything in between carry only
# ciphertext and can neither read the terminal nor type into it. Frame = iv (4 bytes direction, 8 bytes counter) + data.
SHELL_AAD = b"hub-shell-v1"
TO_BROKER, FROM_BROKER = 1, 2


def _shell_iv(direction: int, counter: int) -> bytes:
    return direction.to_bytes(4, "big") + counter.to_bytes(8, "big")


def _shell_frame(aes, direction: int, counter: int, data: bytes) -> bytes:
    iv = _shell_iv(direction, counter)
    return iv + aes.encrypt(iv, data, SHELL_AAD)


def _shell_open(aes, direction: int, counter: int, frame: bytes) -> bytes:
    """The data of a frame, or an exception: wrong direction, a counter that is not the next one (a replay or a gap) or a
    frame that does not authenticate."""
    iv = _shell_iv(direction, counter)
    if frame[:12] != iv:
        raise ValueError("counter")
    return aes.decrypt(iv, frame[12:], SHELL_AAD)


def _shell_key(wrapped):
    """The session key of an end-to-end shell (None for the plain one a page without WebCrypto starts)."""
    if wrapped is None:
        return None
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(wrapped, dict):
        raise BrokerError("bad")
    try:
        key = base64.b64decode(open_from_browser(wrapped), validate=True)
    except ValueError:
        raise BrokerError("secret") from None
    if len(key) != 32:
        raise BrokerError("secret")
    return AESGCM(key)


async def op_shell(device: dict, args: dict, reader, writer) -> None:
    """A terminal on the device for the human: the PTY runs there, here only the bytes pass. With a `wrapped` session key
    the lines are {"e": base64 frame} both ways (see _shell_frame); without one (a page without WebCrypto, until the hub
    answers on HTTPS only) {"in": base64} and {"size": [cols, rows]} from the web and {"out": base64} to it. At the end
    {"exit": code}."""
    if _shells["open"] >= MAX_SHELLS:
        raise BrokerError("busy")
    aes = _shell_key(args.get("wrapped"))
    cols, rows = (int(x) for x in (args.get("size") or [80, 24])[:2])
    conn, _ = await connect(device)
    _shells["open"] += 1
    try:
        async with conn:
            process = await conn.create_process(profiles.console_command(device.get("family", "")) or None,
                                                term_type="xterm-256color", term_size=(max(10, min(cols, 500)),
                                                max(4, min(rows, 200))), encoding=None)
            await _send(writer, {"ok": True})

            last = [time.monotonic()]          # input or output: a long build one only watches is not idle

            async def device_to_web():
                sent = 0
                while True:
                    data = await process.stdout.read(8192)
                    if not data:
                        break
                    last[0] = time.monotonic()
                    if aes is None:
                        await _send(writer, {"out": base64.b64encode(data).decode("ascii")})
                    else:
                        frame = _shell_frame(aes, FROM_BROKER, sent, data)
                        sent += 1
                        await _send(writer, {"e": base64.b64encode(frame).decode("ascii")})

            async def web_to_device():
                received = 0
                while True:
                    try:
                        message = await asyncio.wait_for(_read(reader), SHELL_LOOK)
                    except (asyncio.TimeoutError, TimeoutError):
                        if time.monotonic() - last[0] > SHELL_IDLE:
                            break
                        continue
                    if message is None:
                        break
                    last[0] = time.monotonic()
                    if aes is not None:
                        # only frames that authenticate count: the web service can not type into an end-to-end shell
                        try:
                            message = json.loads(_shell_open(aes, TO_BROKER, received, base64.b64decode(message["e"], validate=True)))
                            received += 1
                            if not isinstance(message, dict):
                                raise ValueError("shape")
                        except Exception:
                            break                                   # a bad, replayed or missing frame ends the session
                        if isinstance(message.get("in"), str):
                            data = message["in"].encode("utf-8")
                            if len(data) > MAX_INPUT:
                                break                           # never cut input silently
                            process.stdin.write(data)
                            continue
                    if aes is None and "in" in message:
                        data = base64.b64decode(message["in"])
                        if len(data) > MAX_INPUT:
                            break
                        process.stdin.write(data)
                    elif "size" in message:
                        c, r = (int(x) for x in message["size"][:2])
                        process.change_terminal_size(max(10, min(c, 500)), max(4, min(r, 200)))

            tasks = [asyncio.ensure_future(device_to_web()), asyncio.ensure_future(web_to_device())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in tasks:
                task.cancel()
            process.close()
            await _send(writer, {"exit": process.exit_status if process.exit_status is not None else 0})
    finally:
        _shells["open"] -= 1


# --- the owner's network, Tailscale or Headscale (tailnet_api.py) -----------------------------------------------------
async def _tailnet(args: dict, job):
    """Open the sealed client secret for this one request and run `job(client)` outside the event loop."""
    secret = unseal(str(args.get("client_secret") or ""))
    try:
        return await asyncio.to_thread(lambda: job(tailnet_api.client(args, secret)))
    except tailnet_api.TailnetError as problem:
        raise BrokerError("tailnet_auth" if problem.code == "auth" else problem.code) from None


async def op_ts_setup(device: dict, args: dict) -> dict:
    """The owner's one key sets everything up (tailnet_api.setup_*). The hub's lasting secret goes back sealed, the
    server's short key in clear: the server's setup job takes it at once."""
    secret = unseal(str(args.get("client_secret") or ""))
    try:
        if args.get("server"):
            made = await asyncio.to_thread(tailnet_api.setup_headscale, str(args["server"]), secret)
        else:
            made = await asyncio.to_thread(tailnet_api.setup_tailscale, secret, str(args.get("old_client") or ""))
    except tailnet_api.TailnetError as problem:
        raise BrokerError("tailnet_auth" if problem.code in ("auth", "bad") else problem.code) from None
    if made.get("client_secret"):
        made["client_secret"] = seal(made["client_secret"])
    return made


async def op_ts_key(device: dict, args: dict) -> dict:
    return await _tailnet(args, lambda client: client.make_key())


async def op_ts_find(device: dict, args: dict) -> dict:
    return await _tailnet(args, lambda client: client.find(str(args.get("name") or "")))


async def op_ts_remove(device: dict, args: dict) -> dict:
    await _tailnet(args, lambda client: client.remove(*(str(args.get(k) or "") for k in ("node", "name", "key_id"))))
    return {}


AI_OPS = {"ai_root": op_ai_root, "ai_exec": op_ai_exec, "ai_read": op_ai_read, "ai_write": op_ai_write, "ai_edit": op_ai_edit, "ai_ls": op_ai_ls}
SIMPLE = {**AI_OPS, "ts_setup": op_ts_setup, "ts_key": op_ts_key, "ts_find": op_ts_find, "ts_remove": op_ts_remove,
          "browser_key": op_browser_key, "reseal": op_reseal, "setup_key": op_setup_key, "root_setup": op_root_setup, "comfort": op_comfort, "hostkey": op_hostkey, "resolve": op_resolve, "online": op_online, "test": op_test, "start": op_start, "job": op_job,
          "logs": op_logs, "keygen": op_keygen}
FILES = ("ls", "get", "put", "rename", "delete", "mkdir", "read", "write")


# --- the server ----------------------------------------------------------------------------------------------------
async def _read(reader) -> dict | None:
    line = await reader.readline()
    if not line:
        return None
    if len(line) > MAX_LINE:
        raise BrokerError("bad")
    try:
        message = json.loads(line)
    except ValueError:
        raise BrokerError("bad") from None
    if not isinstance(message, dict):
        raise BrokerError("bad")
    return message


async def _send(writer, message: dict) -> None:
    writer.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
    await writer.drain()


def _token_ok(given) -> bool:
    expected = os.environ.get("HUB_BROKER_TOKEN", "")
    return bool(expected) and isinstance(given, str) and hmac.compare_digest(given.encode(), expected.encode())


async def handle(reader, writer) -> None:
    try:
        request = await asyncio.wait_for(_read(reader), 10)
        if request is None:
            return
        if not _token_ok(request.get("token")):
            await _send(writer, {"ok": False, "error": "token"})
            return
        op, device, args = request.get("op"), request.get("device") or {}, request.get("args") or {}
        if not isinstance(device, dict) or not isinstance(args, dict):
            raise BrokerError("bad")
        _check_origin(op, device, request.get("origin", "human"))
        if op in SIMPLE:
            result = await (SIMPLE[op](device, args)
                            if op in ("start", "job", "keygen", "browser_key", "reseal") or op.startswith("ts_")
                            else _limited(SIMPLE[op], device, args))
            await _send(writer, {"ok": True, **result})
        elif op in FILES:
            result = await op_files(op, device, args, reader, writer)
            if result is not None:
                await _send(writer, {"ok": True, **result})
        elif op == "shell":
            await op_shell(device, args, reader, writer)
        else:
            raise BrokerError("bad")
    except BrokerError as exc:
        try:
            await _send(writer, {"ok": False, "error": exc.code})
        except OSError:
            pass
    except (asyncio.TimeoutError, TimeoutError, ConnectionError, ValueError, TypeError, KeyError):
        try:
            await _send(writer, {"ok": False, "error": "failed"})
        except OSError:
            pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


async def _limited(function, device, args):
    async with _ssh_slots:
        return await function(device, args)


async def main() -> None:
    if not os.environ.get("HUB_BROKER_TOKEN") or not os.environ.get("HUB_VAULT_IDENTITY"):
        print("broker: HUB_BROKER_TOKEN and HUB_VAULT_IDENTITY are needed", flush=True)
    _browser_key()   # made once at start (a few seconds on the Pi), not while a request waits
    server = await asyncio.start_server(handle, "0.0.0.0", PORT, limit=MAX_LINE + 1024)
    print(f"broker: listening on {PORT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
