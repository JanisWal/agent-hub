"""Devices of the Manager view and the device window (17.11.2026). Sent with fetch (static/devices.js, devwin.js); the
secret is only ever received, never sent back. Errors answer 400 with a code in `error`, a foreign device is 404.

Who may what (CLAUDE.md "Geräte und Geheimnisse"): every route checks the user and the device's owner (devices.py).
- Without a password: the list, the state (online, job), reading the host key, trusting it, the connection test,
  making a key, searching updates, the settings of the device.
- Restart, shut down and updates need no password; forgetting the host key does (deps.reauth).
- Shell, files and the device's logs: after the password once, on this device and this login (`grant`), until it was
  not used for GRANT_SECONDS; every use (an open shell with its heartbeat, a listing, a download) keeps it alive, so a
  session never asks again. The shell is a WebSocket that checks
  the session, the origin (HUB_BASE_URL) and the grant.
Nothing here is reachable with the runner's token or a run's ticket: these are browser routes (cookies) only.
"""
import asyncio
import base64
import hashlib
import json
import os
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse

from .. import broker, devices, device_profiles, i18n, tailnet, users
from ..deps import COOKIE_NAME, api_user, fail, ok, reauth

router = APIRouter()
GRANT_SECONDS = 60 * 60     # without any use of shell, files or logs
MAX_FRAME = 100000            # characters of one sealed console frame (the page sends input in small pieces)
MAX_INPUT = 64 * 1024         # bytes of one piece of console input (broker.py takes no more)
ONLINE_CACHE = 45
PENDING_KEYS = 600          # a read host key may be trusted within this time
MAX_UPLOAD = 200 * 1024 * 1024
_grants: dict[tuple[str, int], float] = {}
_roots: dict[tuple[str, int], dict | None] = {}   # reading as root is on for (login, device): the sealed sudo password or None
_online: dict[int, tuple[float, bool]] = {}
_pending: dict[int, tuple[float, str, str, str]] = {}   # device -> (time, key, fingerprint, address)
_seen_jobs: set[tuple[int, int]] = set()
BUTTONS = {"power": "poweroff", "reboot": "reboot"}
WITH_PASSWORD = ()   # restart, shut down and updates need no password (only shell, files, logs)


def _bad(code: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": code}, status_code=status)


def _given(value, default=None):
    """A form value as sent; the default when the route is called without it (FastAPI fills it in for a request)."""
    return value if isinstance(value, str) else default


def _session_key(token: str | None) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def _granted(request_cookies, device_id: int) -> bool:
    """Has this login the grant for the device? A use of it keeps it alive for another GRANT_SECONDS."""
    key = (_session_key(request_cookies.get(COOKIE_NAME)), device_id)
    now = time.time()
    if _grants.get(key, 0) < now:
        _grants.pop(key, None)
        _roots.pop(key, None)              # reading as root ends with the grant
        return False
    _grants[key] = now + GRANT_SECONDS
    return True


def _device(user: users.User, device_id: int):
    device = devices.get(user.id, device_id)
    return device, devices.payload(user.id, device_id) if device else None


def suggest_ip(user_id: int, device_id: int) -> None:
    """Find the address of the hostname (by the broker, after the answer was sent) as a suggestion for the IP field.
    Quietly nothing if the broker is off or the name does not resolve to an address it may reach."""
    payload = devices.payload(user_id, device_id)
    if payload is None or not broker.available():
        return
    try:
        devices.set_ip_hint(user_id, device_id, broker.call("resolve", payload).get("address", ""))
    except broker.BrokerError:
        devices.set_ip_hint(user_id, device_id, "")


# --- the list and the settings ------------------------------------------------------------------------------------
@router.post("/projects/{project_id}/devices")
def create_device(project_id: int, name: str = Form(""), hostname: str = Form(""),
                  description: str = Form(""), key: str = Form(""), kind: str = Form("other"), ip: str = Form(""),
                  ssh_user: str = Form(""), ssh_port: str = Form("22"), auth: str = Form("key"),
                  user: users.User = Depends(api_user), background: BackgroundTasks = None):
    try:
        device = devices.create(user.id, project_id, name, hostname, description, key, kind, ip,
                                ssh_user=_given(ssh_user, ""), ssh_port=_given(ssh_port) or 22,
                                auth=_given(auth, "key"))
    except ValueError as exc:
        return _bad(str(exc))
    if device is None:
        return fail(404)
    if background is not None:
        background.add_task(suggest_ip, user.id, device.id)
    return ok(id=device.id)


@router.post("/devices/{device_id}")
def change_device(device_id: int, name: str = Form(""), hostname: str = Form(""), description: str = Form(""),
                  key: str = Form(""), remove_key: str = Form(""), kind: str = Form("other"), ip: str = Form(""),
                  ssh_user: str | None = Form(None), ssh_port: str | None = Form(None), auth: str | None = Form(None),
                  user: users.User = Depends(api_user), background: BackgroundTasks = None):
    try:
        project_id = devices.update(user.id, device_id, name, hostname, description, key, remove_key == "1", kind, ip,
                                    ssh_user=_given(ssh_user), ssh_port=_given(ssh_port), auth=_given(auth))
    except ValueError as exc:
        return _bad(str(exc))
    if project_id is None:
        return fail(404)
    _online.pop(device_id, None)
    if background is not None:
        background.add_task(suggest_ip, user.id, device_id)
    return ok()


@router.post("/devices/{device_id}/delete")
def delete_device(device_id: int, user: users.User = Depends(api_user)):
    return ok() if devices.delete(user.id, device_id) else fail(404)


@router.post("/devices/{device_id}/ai")
def device_ai(device_id: int, actions: list[str] = Form([]), ai_password: str = Form(""), direct: str = Form(""),
              user: users.User = Depends(api_user)):
    """What the AI may trigger on the device (default nothing), whether it may use a stored password, and whether its
    requests run without asking."""
    return ok() if devices.set_ai(user.id, device_id, actions, ai_password == "1", direct == "1") else fail(404)


@router.post("/devices/{device_id}/ai-shell")
def device_ai_shell(request: Request, device_id: int, mode: str = Form("0"), password: str = Form(""),
                    user: users.User = Depends(api_user)):
    """Whether the AI may work on the device in a programmer run: commands and files, as its user and never as root. Off
    needs nothing, on needs the password (the AI then acts with the rights of that user). 400 with why not: unknown (test the
    connection first), root, wide (the user has Docker or sudo rights: mode 2 says yes to that) or plain."""
    if devices.get(user.id, device_id) is None:
        return fail(404)
    mode = _given(mode, "0")
    if mode not in ("0", "1", "2"):
        return _bad("bad")
    if mode != "0":
        refused = reauth(request, user, _given(password, ""))
        if refused is not None:
            return refused
    problem = devices.set_ai_shell(user.id, device_id, int(mode))
    if problem:
        return fail(404) if problem == "none" else _bad(problem)
    devices.log(device_id, user.id, "ai_shell", {"0": "off", "1": "on", "2": "wide"}[mode])
    return ok()


def _info(device: devices.Device, lang: str) -> dict:
    now = int(time.time())
    return {"id": device.id, "name": device.name, "kind": device.kind, "hostname": device.hostname, "ip": device.ip,
            "description": device.description, "ip_hint": device.ip_hint, "mac": device.mac,
            "picture": device.picture, "icon": device.icon, "trusted": device.trusted, "ssh_user": device.ssh_user, "ssh_port": device.ssh_port,
            "has_key": device.has_key, "has_password": device.has_password, "public_key": device.public_key,
            "host_fp": device.host_fp, "pinned_ip": device.pinned_ip, "os_family": device.os_family,
            "os_name": device.os_name, "sudo_ok": device.sudo_ok, "lan_ok": device.lan_ok,
            "ai_actions": list(device.ai_actions), "ai_password": device.ai_password,
            "ai_shell": device.ai_shell, "ai_risk": device.risk, "ai_direct": device.ai_direct,
            "actions": list(device.actions), "updates": devices.updates_pending(device, now),
            "reboot_needed": device.reboot_needed, "checked_at": device.checked_at,
            "sudoers": device_profiles.sudoers(device.os_family, device.ssh_user) if device.os_family else "",
            "broker": broker.available(), "tailnet": tailnet.configured(), "ts_ip": device.ts_ip,
            "ts_waiting": device.ts_waiting}


@router.get("/devices/{device_id}/info")
def device_info(request: Request, device_id: int, user: users.User = Depends(api_user)):
    device = devices.get(user.id, device_id)
    if device is None:
        return fail(404)
    key = (_session_key(request.cookies.get(COOKIE_NAME)), device_id)
    on = _grants.get(key, 0) > time.time() and key in _roots   # reading as root stays on with the grant, window open or not
    return ok(device=dict(_info(device, user.language), root_read=_may_root(user, device), root_on=on and _may_root(user, device)))


@router.get("/devices/{device_id}/setup")
def device_setup(device_id: int, family: str = "", user: users.User = Depends(api_user)):
    """The steps of "set up on the device" for its system (or the one chosen in the dialog), with its values put in."""
    device = devices.get(user.id, device_id)
    if device is None:
        return fail(404)
    family = family if family in device_profiles.FAMILIES else (device.os_family or "debian")
    lang = user.language
    steps = []
    for step, command in device_profiles.guide(family, device.ssh_user, device.public_key, device.hostname):
        text = i18n.STRINGS.get(lang, i18n.STRINGS["de"]).get(f"setup_{step}_{family}") or i18n.t(lang, f"setup_{step}")
        steps.append({"step": step, "title": i18n.t(lang, f"setup_title_{step}"), "text": text, "command": command})
    return ok(family=family, steps=steps, families=[{"id": f, "name": device_profiles.PROFILES[f]["name"]}
                                                   for f in device_profiles.FAMILIES])


# --- the broker: host key, test, key, state, actions ----------------------------------------------------------------
def _broker(op: str, payload: dict | None, **args) -> dict | JSONResponse:
    try:
        return broker.call(op, payload, **args)
    except broker.BrokerError as exc:
        return _bad(exc.code, 502 if exc.code == "off" else 400)


@router.post("/devices/{device_id}/hostkey")
def device_hostkey(device_id: int, user: users.User = Depends(api_user)):
    """Read the host key the device shows now (no login), for the user to compare with the device and trust."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    answer = _broker("hostkey", payload)
    if isinstance(answer, JSONResponse):
        return answer
    _pending[device_id] = (time.time(), answer["key"], answer["fingerprint"], answer["address"])
    devices.set_ip_hint(user.id, device_id, answer["address"])
    return ok(fingerprint=answer["fingerprint"], address=answer["address"], known=device.host_fp,
              same=answer["fingerprint"] == device.host_fp, scope=answer.get("scope", "internet"))


@router.post("/devices/{device_id}/trust")
def device_trust(device_id: int, fingerprint: str = Form(""), user: users.User = Depends(api_user)):
    """Trust exactly the key read just before (by its fingerprint), never one the browser sends."""
    pending = _pending.get(device_id)
    if devices.get(user.id, device_id) is None:
        return fail(404)
    if pending is None or time.time() - pending[0] > PENDING_KEYS or pending[2] != fingerprint:
        return _bad("host_key_unknown")
    _pending.pop(device_id, None)
    devices.trust_host(user.id, device_id, pending[1], pending[2], pending[3])
    devices.log(device_id, user.id, "trust", "ok", pending[2])
    return ok()


@router.post("/devices/{device_id}/forget-host")
def device_forget(request: Request, device_id: int, password: str = Form(""), user: users.User = Depends(api_user)):
    if devices.get(user.id, device_id) is None:
        return fail(404)
    refused = reauth(request, user, password)
    if refused is not None:
        return refused
    devices.forget_host(user.id, device_id)
    devices.log(device_id, user.id, "forget_host", "ok")
    return ok()


@router.post("/devices/{device_id}/test")
def device_test(device_id: int, user: users.User = Depends(api_user)):
    """Log in, find the system, check sudo; the result is kept on the device (buttons follow from it)."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    answer = _broker("test", payload)
    if isinstance(answer, JSONResponse):
        devices.log(device_id, user.id, "test", json.loads(answer.body).get("error", "failed"))
        return answer
    devices.set_system(user.id, device_id, answer.get("family", ""), answer.get("name", ""), answer.get("sudo"),
                       mac=answer.get("mac", ""), ai_risk=answer.get("ai_risk", ""))
    devices.log(device_id, user.id, "test", "ok", answer.get("name", ""))
    _online[device_id] = (time.time(), True)
    return ok(family=answer.get("family", ""), name=answer.get("name", ""), sudo=answer.get("sudo"))


@router.post("/devices/{device_id}/login")
def device_login(device_id: int, ssh_user: str = Form(""), ssh_port: str = Form("22"), mac: str | None = Form(None),
                 user: users.User = Depends(api_user)):
    """SSH user, port and (optionally) MAC on their own (the setup assistant and the window)."""
    try:
        done = devices.set_login(user.id, device_id, _given(ssh_user, ""), _given(ssh_port, "22"), _given(mac))
    except ValueError as exc:
        return _bad(str(exc))
    return fail(404) if done is None else ok()


def _box(wrapped) -> dict | None:
    """A secret the browser sealed for the broker ({k, iv, c}), checked for its shape only; None if it is not one."""
    try:
        box = json.loads(_given(wrapped, "") or "{}")
    except ValueError:
        return None
    if not isinstance(box, dict) or not all(isinstance(box.get(k), str) and len(box[k]) < 20000 for k in ("k", "iv", "c")):
        return None
    return {k: box[k] for k in ("k", "iv", "c")}


@router.get("/devices/sealkey")
def device_sealkey(user: users.User = Depends(api_user)):
    """The broker's public key for the browser's end-to-end encryption of a pasted key or password (17.11.2026)."""
    answer = _broker("browser_key", None)
    return answer if isinstance(answer, JSONResponse) else ok(spki=answer["spki"])


@router.post("/devices/{device_id}/secret")
def device_secret(device_id: int, kind: str = Form("key"), wrapped: str = Form(""), remove: str = Form(""),
                  user: users.User = Depends(api_user)):
    """Store a key or a password the browser encrypted for the broker (`wrapped`, JSON {k, iv, c}): the broker opens
    and seals it, this service never sees it in the clear. Or remove the stored one."""
    kind, removing = _given(kind, "key"), _given(remove, "") == "1"
    if devices.get(user.id, device_id) is None:
        return fail(404)
    sealed = None
    if not removing:
        box = _box(wrapped)
        if box is None:
            return _bad("bad")
        answer = _broker("reseal", None, wrapped=box, kind=kind)
        if isinstance(answer, JSONResponse):
            return answer
        sealed = answer.get("sealed", "")
    try:
        done = devices.set_secret(user.id, device_id, kind, remove=removing, sealed=sealed)
    except ValueError as exc:
        return _bad(str(exc))
    devices.log(device_id, user.id, "secret", "removed" if removing else kind)
    return ok() if done else fail(404)


@router.post("/devices/{device_id}/setup-key")
def device_setup_key(device_id: int, wrapped: str = Form(""), comfort: str = Form(""), user: users.User = Depends(api_user)):
    """Set the login up with a password that is used once: the browser sealed it for the broker, which signs in, puts a
    new key on the device and checks it. Only the sealed private key and the public line come back; the password is
    neither stored nor logged. The host key must be trusted first."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    box = _box(wrapped)
    if box is None:
        return _bad("bad")
    wants_comfort = _given(comfort, "") == "1"      # the console made comfortable in the same go, while the password is there
    answer = _broker("setup_key", payload, wrapped=box,
                     **({"comfort": True, "key": devices.job_key(device_id)} if wants_comfort else {}))
    if isinstance(answer, JSONResponse):
        devices.log(device_id, user.id, "setup_key", json.loads(answer.body).get("error", "failed"))
        return answer
    if not devices.set_generated_key(user.id, device_id, answer.get("sealed", ""), answer.get("public", "")):
        return _bad("failed")
    devices.log(device_id, user.id, "setup_key", "ok")
    result = answer.get("comfort")   # "running": the device's job (state), else why it could not start
    return ok(public=answer["public"], **({"comfort": str(result)} if result is not None else {}))


@router.post("/devices/{device_id}/comfort")
def device_comfort(device_id: int, wrapped: str = Form(""), user: users.User = Depends(api_user)):
    """Make the console of the device comfortable (zsh with suggestions, colours, a menu for Tab; device_profiles.COMFORT_*).
    Rights come from root, a sudo rule without a password or `wrapped`: the user's password sealed in the browser for this
    one job (the broker uses it and keeps nothing). It runs as the device's job: the page follows it in `state`, where
    "sudo" as its error means the page should ask for the password."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    given = _given(wrapped, "")
    box = _box(given) if given else None
    if given and box is None:
        return _bad("bad")
    answer = _broker("comfort", payload, key=devices.job_key(device_id), **({"wrapped": box} if box else {}))
    if isinstance(answer, JSONResponse):
        devices.log(device_id, user.id, "comfort", json.loads(answer.body).get("error", "failed"))
        return answer
    return ok(state="running")


@router.post("/devices/{device_id}/picture")
def device_picture(device_id: int, picture: str = Form(""), user: users.User = Depends(api_user)):
    """A picture dropped on the device (the browser makes it small first), or empty for the pictogram again."""
    if devices.get(user.id, device_id) is None:
        return fail(404)
    return ok() if devices.set_picture(user.id, device_id, _given(picture, "")) else _bad("picture")


@router.post("/devices/{device_id}/keygen")
def device_keygen(device_id: int, user: users.User = Depends(api_user)):
    """A new key pair made by the broker: the private part is sealed there, only the public line comes here."""
    if devices.get(user.id, device_id) is None:
        return fail(404)
    answer = _broker("keygen", None)
    if isinstance(answer, JSONResponse):
        return answer
    if not devices.set_generated_key(user.id, device_id, answer.get("sealed", ""), answer.get("public", "")):
        return _bad("failed")
    devices.log(device_id, user.id, "keygen", "ok")
    return ok(public=answer["public"])


def _read_job(user: users.User, device: devices.Device) -> dict:
    """The broker's job of this device; a finished one is taken over once (updates, log)."""
    try:
        job = broker.call("job", None, key=devices.job_key(device.id))
    except broker.BrokerError:
        return {"state": "none"}
    started = int(job.get("started") or 0)
    if job.get("state") in ("done", "failed") and (device.id, started) not in _seen_jobs:
        _seen_jobs.add((device.id, started))
        action, result = job.get("action", ""), job.get("result") or {}
        if job["state"] == "done" and action == "updates_check":
            devices.set_updates(user.id, device.id, found=result.get("count", 0))
        elif job["state"] == "done" and action == "updates_install":
            devices.set_updates(user.id, device.id, found=0, reboot=bool(result.get("reboot")))
        elif job["state"] == "done" and action == "reboot":
            devices.set_updates(user.id, device.id, reboot=False)
        devices.log(device.id, user.id, action, job["state"] if job["state"] == "done" else job.get("error", "failed"),
                    seconds=int(job.get("finished") or started) - started)
        if action in ("reboot", "poweroff"):
            _online.pop(device.id, None)
    return {"state": job.get("state", "none"), "action": job.get("action", ""), "error": job.get("error", ""),
            "result": job.get("result") or {}, "finished": job.get("finished") or 0}


@router.get("/devices/{device_id}/state")
def device_state(device_id: int, user: users.User = Depends(api_user)):
    """LED and buttons: online (TCP to the SSH port, by the broker, cached), the running job, found updates."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    online = None
    if broker.available() and device.trusted:
        cached = _online.get(device_id)
        if cached and time.time() - cached[0] < ONLINE_CACHE:
            online = cached[1]
        else:
            try:
                online = bool(broker.call("online", payload).get("online"))
            except broker.BrokerError:
                online = None
            if online is not None:
                _online[device_id] = (time.time(), online)
    job = _read_job(user, device) if broker.available() else {"state": "none"}
    device = devices.get(user.id, device_id)
    return ok(online=online, job=job, updates=devices.updates_pending(device), reboot_needed=device.reboot_needed,
              actions=list(device.actions), wake=device.can_wake)


@router.post("/devices/{device_id}/action")
def device_action(request: Request, device_id: int, button: str = Form(""), password: str = Form(""),
                  user: users.User = Depends(api_user)):
    """A button: power (shut down), reboot, update (searches; when updates were found, installs them)."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    if button == "wake":   # switching on: the runner sends the packet from the server's own network
        if not devices.request_wake(user.id, device_id):
            return _bad("unsupported")
        devices.log(device_id, user.id, "wake", "started")
        _online.pop(device_id, None)
        return ok(action="wake")
    if button == "update":
        action = "updates_install" if devices.updates_pending(device) else "updates_check"
    else:
        action = BUTTONS.get(button, "")
    if action not in device.actions:
        return _bad("unsupported")
    if action in WITH_PASSWORD:
        refused = reauth(request, user, password)
        if refused is not None:
            return refused
    answer = _broker("start", payload, action=action, key=devices.job_key(device_id))
    if isinstance(answer, JSONResponse):
        return answer
    devices.log(device_id, user.id, action, "started")
    return ok(action=action)


# --- shell, files and logs: for the human, after the password ------------------------------------------------------
@router.get("/devices/{device_id}/grant")
def device_granted(request: Request, device_id: int, user: users.User = Depends(api_user)):
    """Whether the password was given for this device in this login (the shell opens without asking again)."""
    if devices.get(user.id, device_id) is None:
        return fail(404)
    return ok(granted=_granted(request.cookies, device_id))


@router.post("/devices/{device_id}/grant")
def device_grant(request: Request, device_id: int, password: str = Form(""), user: users.User = Depends(api_user)):
    """The password once for shell, files and logs of this device, for this login while it is in use (`_granted`)."""
    if devices.get(user.id, device_id) is None:
        return fail(404)
    refused = reauth(request, user, password)
    if refused is not None:
        return refused
    _roots.pop((_session_key(request.cookies.get(COOKIE_NAME)), device_id), None)   # a new grant starts without root
    _grants[(_session_key(request.cookies.get(COOKIE_NAME)), device_id)] = time.time() + GRANT_SECONDS
    return ok(seconds=GRANT_SECONDS)


def _guarded(request: Request, user: users.User, device_id: int):
    """(device, payload) if the user owns the device and has the grant, else the answer to send."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    if not _granted(request.cookies, device_id):
        return _bad("grant", 403)
    return device, payload


# --- reading as root in the explorer (owner only) ------------------------------------------------------------------
# One switch: on, the explorer lists, opens and downloads with root's rights (the device's sftp-server through sudo,
# broker.ROOT_OPS); writing, moving and deleting stay with the device's user. Only the owner, only with the grant, every
# use in the device's history. The AI never gets it (the broker's file operations are for humans only).
def _may_root(user: users.User, device: devices.Device) -> bool:
    return user.role == "owner" and device.os_family in device_profiles.ROOT_FAMILIES


def _root_args(request: Request, user: users.User, device, root) -> dict | JSONResponse:
    """The broker's arguments for reading as root, {} when it is off, or the answer when it may not be used."""
    if _given(root, "") != "1":
        return {}
    key = (_session_key(request.cookies.get(COOKIE_NAME)), device.id)
    if not _may_root(user, device) or key not in _roots:
        return _bad("not_allowed", 403)
    box = _roots[key]
    return {"root": True, **({"wrapped": box} if box else {})}


@router.post("/devices/{device_id}/root")
def device_root(request: Request, device_id: int, on: str = Form(""), password: str = Form(""), wrapped: str = Form(""),
                user: users.User = Depends(api_user)):
    """Switch reading as root on (with the user's own password; tried at once on "/", with the sudo password sealed in the
    browser if sudo wants one: the answer "sudo" asks for it) or off."""
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    device, payload = guarded
    if not _may_root(user, device):
        return _bad("not_allowed", 403)
    key = (_session_key(request.cookies.get(COOKIE_NAME)), device_id)
    if _given(on, "") != "1":
        if _roots.pop(key, False) is not False:
            devices.log(device_id, user.id, "file_root", "off")
        return ok()
    refused = reauth(request, user, _given(password, ""))
    if refused:
        return refused
    given = _given(wrapped, "")
    box = _box(given) if given else None
    if given and box is None:
        return _bad("bad")
    answer = _broker("ls", payload, path="/", root=True, **({"wrapped": box} if box else {}))
    if isinstance(answer, JSONResponse):
        return answer
    _roots[key] = box
    devices.log(device_id, user.id, "file_root", "on")
    return ok()


@router.post("/devices/{device_id}/ai-root")
def device_ai_root(request: Request, device_id: int, mode: str = Form(""), password: str = Form(""), wrapped: str = Form(""),
                   user: users.User = Depends(api_user)):
    """Root for the AI on this device (rootreq.py), the owner's choice: "setup" puts the helper on the device (the hub
    password, and the sudo password sealed in the browser: the broker uses it once), "auto" lets the AI's requests run
    without his yes (the hub password: it is a serious switch), "ask" is back to his yes for each, "remove" takes the
    helper's key from the hub (the helper on the device is then useless)."""
    device, payload = _device(user, device_id)
    if device is None:
        return fail(404)
    if not _may_root(user, device):
        return _bad("not_allowed", 403)
    mode = _given(mode, "")
    if mode in ("setup", "auto"):
        refused = reauth(request, user, _given(password, ""))
        if refused:
            return refused
    if mode == "setup":
        box = _box(_given(wrapped, ""))
        if box is None:
            return _bad("bad")
        answer = _broker("root_setup", payload, wrapped=box)
        if isinstance(answer, JSONResponse):
            devices.log(device_id, user.id, "root_setup", json.loads(answer.body).get("error", "failed"))
            return answer
        if not devices.set_root(user.id, device_id, answer.get("key", "")):
            return _bad("failed")
        devices.log(device_id, user.id, "root_setup", "ok")
    elif mode in ("auto", "ask"):
        if not devices.set_root(user.id, device_id, auto=mode == "auto"):
            return _bad("bad")
        devices.log(device_id, user.id, "root_auto", "on" if mode == "auto" else "off")
    elif mode == "remove":
        devices.set_root(user.id, device_id, "")
        devices.log(device_id, user.id, "root_remove", "ok")
    else:
        return _bad("bad")
    return ok()


@router.get("/devices/{device_id}/logs")
def device_logs(request: Request, device_id: int, source: str = "journal", user: users.User = Depends(api_user)):
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    answer = _broker("logs", guarded[1], source=source if source in device_profiles.LOG_SOURCES else "journal")
    return answer if isinstance(answer, JSONResponse) else ok(text=answer.get("text", ""))


@router.get("/devices/{device_id}/history")
def device_history(device_id: int, user: users.User = Depends(api_user)):
    entries = devices.history(user.id, device_id)
    if entries is None:
        return fail(404)
    return ok(entries=[e.__dict__ for e in entries])


@router.get("/devices/{device_id}/files")
def device_files(request: Request, device_id: int, path: str = "", root: str = "", user: users.User = Depends(api_user)):
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    as_root = _root_args(request, user, guarded[0], root)
    if isinstance(as_root, JSONResponse):
        return as_root
    answer = _broker("ls", guarded[1], path=path or ".", **as_root)
    if as_root and not isinstance(answer, JSONResponse):
        devices.log(device_id, user.id, "file_root", "ls", answer["path"][-200:])
    return answer if isinstance(answer, JSONResponse) else ok(path=answer["path"], entries=answer["entries"])


@router.post("/devices/{device_id}/files/{op}")
def device_file_op(request: Request, device_id: int, op: str, path: str = Form(""), to: str = Form(""),
                   text: str = Form(""), root: str = Form(""), user: users.User = Depends(api_user)):
    """rename, delete (a file or an empty folder), mkdir, read (a text file), write (a text file). With `root` only read."""
    if op not in ("rename", "delete", "mkdir", "read", "write"):
        return fail(404)
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    as_root = _root_args(request, user, guarded[0], root if op == "read" else "")
    if isinstance(as_root, JSONResponse):
        return as_root
    if as_root:
        answer = _broker("read", guarded[1], path=path, **as_root)
        if isinstance(answer, JSONResponse):
            return answer
        devices.log(device_id, user.id, "file_root", "read", path[-200:])
        return ok(text=answer.get("text", ""))
    args = {"path": path}
    if op == "rename":
        args["to"] = to
    if op == "write":
        args["text"] = text
    answer = _broker(op, guarded[1], **args)
    if isinstance(answer, JSONResponse):
        return answer
    if op != "read":
        devices.log(device_id, user.id, f"file_{op}", "ok", path[-200:])
    return ok(text=answer.get("text", "")) if op == "read" else ok()


@router.get("/devices/{device_id}/files/get")
def device_file_get(request: Request, device_id: int, path: str = "", root: str = "",
                    user: users.User = Depends(api_user)):
    """Download a file of the device: it passes through the hub and is not stored here."""
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    as_root = _root_args(request, user, guarded[0], root)
    if isinstance(as_root, JSONResponse):
        return as_root
    try:
        first, lines = broker.stream("get", guarded[1], path=path, **as_root)
    except broker.BrokerError as exc:
        return _bad(exc.code)
    devices.log(device_id, user.id, "file_root" if as_root else "file_get", "get" if as_root else "ok",
                f"{path[-200:]} ({first.get('size', 0)} B)")

    def body():
        for message in lines:
            if "data" in message:
                yield base64.b64decode(message["data"])
    name = path.rstrip("/").rsplit("/", 1)[-1] or "file"
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)[:120] or "file"
    return StreamingResponse(body(), media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{safe}"', "Content-Length": str(first.get("size", 0)),
        "X-Content-Type-Options": "nosniff"})


@router.post("/devices/{device_id}/upload")
def device_file_put(request: Request, device_id: int, path: str = Form(""), file: UploadFile = File(...),
                    user: users.User = Depends(api_user)):
    guarded = _guarded(request, user, device_id)
    if isinstance(guarded, JSONResponse):
        return guarded
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if size > MAX_UPLOAD:
        return _bad("too_big")
    target = path.rstrip("/") + "/" + (file.filename or "upload").replace("/", "_")

    def chunks():
        while True:
            data = file.file.read(96 * 1024)
            if not data:
                return
            yield data
    try:
        broker.upload(guarded[1], target, size, chunks())
    except broker.BrokerError as exc:
        return _bad(exc.code)
    devices.log(device_id, user.id, "file_put", "ok", f"{target[-200:]} ({size} B)")
    return ok()


def _origin_ok(origin: str | None, host: str | None) -> bool:
    """The WebSocket comes from our own page (no other site can open it with the user's cookie): its origin is the
    hub's address (HUB_BASE_URL), or, without one set (tests, local), the host it was asked on."""
    if not origin:
        return False
    got = urlsplit(origin)
    base = os.environ.get("HUB_BASE_URL", "").strip()
    if base:
        want = urlsplit(base)
        return (got.scheme, got.netloc) == (want.scheme, want.netloc)
    return bool(host) and got.netloc == host


@router.websocket("/devices/{device_id}/shell")
async def device_shell(websocket: WebSocket, device_id: int):
    """The shell: browser <-> this WebSocket <-> broker <-> SSH on the device. Text frames from the browser are JSON:
    {"in": text} or {"size": [cols, rows]}; to the browser binary frames (terminal output) and a last {"exit": n}."""
    user = users.get_user(websocket.cookies.get(COOKIE_NAME))
    if user is None or user.must_change or not _origin_ok(websocket.headers.get("origin"), websocket.headers.get("host")):
        await websocket.close(code=4401)
        return
    device = devices.get(user.id, device_id)
    if device is None or not _granted(websocket.cookies, device_id):
        await websocket.close(code=4403)
        return
    payload = devices.payload(user.id, device_id)
    grant_key = (_session_key(websocket.cookies.get(COOKIE_NAME)), device_id)
    await websocket.accept()
    started = time.time()
    try:
        # The first frame says how the page talks: {"seal": box} with the session key it sealed for the broker (end to end:
        # from then on this service only passes opaque frames on) or {"plain": true} from a page without WebCrypto
        # (transitional, 2026-12-04, until the hub answers on HTTPS only).
        first = json.loads(await asyncio.wait_for(websocket.receive_text(), 10))
        box = _box(json.dumps(first.get("seal"))) if isinstance(first, dict) and "seal" in first else None
        if not isinstance(first, dict) or ("seal" in first and box is None) or ("seal" not in first and first.get("plain") is not True):
            raise ValueError("first")
        cols = int(websocket.query_params.get("cols", "80"))
        rows = int(websocket.query_params.get("rows", "24"))
        reader, writer = await broker.open_shell(payload, cols, rows, box)
    except (broker.BrokerError, ValueError, asyncio.TimeoutError, WebSocketDisconnect) as exc:
        try:
            await websocket.send_text(json.dumps({"error": getattr(exc, "code", "bad")}))
            await websocket.close()
        except RuntimeError:
            pass
        return
    devices.log(device_id, user.id, "shell", "open")

    async def device_to_browser():
        while True:
            line = await reader.readline()
            if not line:
                break
            message = json.loads(line)
            if "out" in message:
                await websocket.send_bytes(base64.b64decode(message["out"]))
            elif "e" in message:                       # end to end: a frame only the browser can open
                await websocket.send_bytes(base64.b64decode(message["e"]))
            elif "exit" in message or message.get("ok") is False:
                await websocket.send_text(json.dumps({"exit": message.get("exit", 1), "error": message.get("error", "")}))
                break

    async def browser_to_device():
        while True:
            text = await websocket.receive_text()
            message = json.loads(text)
            _grants[grant_key] = time.time() + GRANT_SECONDS   # typing and the heartbeat keep the session's grant alive
            if isinstance(message, dict) and "ping" in message:
                continue                               # the page's heartbeat: a line in use is not cut as idle
            if box is not None:                        # end to end: pass the frame on as it is, never look inside
                frame = message.get("e") if isinstance(message, dict) else None
                if not isinstance(frame, str) or len(frame) >= MAX_FRAME:
                    await websocket.send_text(json.dumps({"error": "input_too_big"}))
                    raise ValueError("frame")          # the page sends small pieces; dropping one would break the counter
                writer.write(json.dumps({"e": frame}).encode() + b"\n")
            elif "in" in message and isinstance(message["in"], str):
                data = message["in"].encode("utf-8")
                if len(data) > MAX_INPUT:
                    await websocket.send_text(json.dumps({"error": "input_too_big"}))
                    raise ValueError("input")          # never cut it silently: the session ends with a note
                writer.write(json.dumps({"in": base64.b64encode(data).decode("ascii")}).encode() + b"\n")
            elif "size" in message:
                writer.write(json.dumps({"size": [int(x) for x in message["size"][:2]]}).encode() + b"\n")
            await writer.drain()

    tasks = [asyncio.ensure_future(device_to_browser()), asyncio.ensure_future(browser_to_device())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, ValueError, OSError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        writer.close()
        devices.log(device_id, user.id, "shell", "closed", seconds=int(time.time() - started))
        try:
            await websocket.close()
        except RuntimeError:
            pass


# --- reaching a device over the owner's Tailscale network (tailnet.py) -----------------------------------------------
def _tailnet(action):
    """The answer of a Tailscale step, or what went wrong: 404 for a foreign device, else 400 with a code."""
    try:
        return action()
    except tailnet.TailnetError as problem:
        return fail(404) if problem.code == "gone" else _bad(problem.code)


@router.post("/devices/{device_id}/tailnet/start")
def tailnet_start(device_id: int, user: users.User = Depends(api_user)):
    """The command with a key for this one device. Shown once; the hub does not keep the key."""
    return _tailnet(lambda: ok(command=tailnet.start(user.id, device_id)))


@router.post("/devices/{device_id}/tailnet/check")
def tailnet_check(device_id: int, user: users.User = Depends(api_user)):
    answer = _tailnet(lambda: ok(ip=tailnet.check(user.id, device_id)))
    if not isinstance(answer, JSONResponse):
        _online.pop(device_id, None)
    return answer


@router.post("/devices/{device_id}/tailnet/remove")
def tailnet_remove(device_id: int, user: users.User = Depends(api_user)):
    if not devices.ts_unlink(user.id, device_id):
        return fail(404)
    _online.pop(device_id, None)
    return ok()


# --- what the manager asks for: only after the user's yes in "waiting for you" ---------------------
@router.post("/devices/requests/{request_id}")
def device_request(request_id: int, answer: str = Form(""), user: users.User = Depends(api_user)):
    """Yes starts the action as the AI's (broker origin "ai": only what the user allowed it), no drops it."""
    yes = _given(answer, "") == "yes"
    request = devices.decide(user.id, request_id, yes)
    if request is None:
        return fail(404)
    if not yes:
        devices.log(request.device_id, user.id, request.action, "refused", request.reason, origin="ai")
        return ok(started=False)
    problem = devices.start_request(user.id, request)
    return _bad(problem) if problem else ok(started=True)
