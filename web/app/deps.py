"""Shared by all routes: who is logged in, and the kinds of answers we send.

Pages redirect to /login when nobody is logged in, fetch() endpoints answer 401. The exceptions
are turned into those answers in main.py, so a route just asks for its user. Somebody who still
has a start password (given by an admin) may only reach /password until he has chosen his own.
"""
import ipaddress
import os
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import i18n, setup, throttle, users

COOKIE_NAME = "session"
# HUB_SECURE_COOKIE: "1" = the site is only served over HTTPS (the live Pi, behind the tunnel); "auto" (new installs,
# 27.11.2026) = over HTTPS through the tunnel and over plain HTTP at the server's address in the home network: the
# cookie is "secure" exactly when the request came over HTTPS; anything else = never (tests, a local instance).
SECURE_MODE = os.environ.get("HUB_SECURE_COOKIE", "").strip()
COOKIE_SECURE = SECURE_MODE == "1"


def is_https(request) -> bool:
    """Did this request come over HTTPS? Cloudflare through the tunnel says so in X-Forwarded-Proto; the gate's HTTPS
    door (a server with its own public IP, 28.11.2026) in X-Hub-Https."""
    if COOKIE_SECURE:
        return True
    if SECURE_MODE != "auto":
        return False
    if throttle.gate_https(request):
        return True
    return throttle.via_proxy(request) and request.headers.get("x-forwarded-proto", "").lower() == "https"


def cookie_secure(request) -> bool:
    return is_https(request)


def cross_site(request) -> bool:
    """Is this a request that changes something and was started by a page of another site? Then the browser would send
    the visitor's login along without the visitor wanting anything. Browsers say where a request comes from:
    Sec-Fetch-Site (over HTTPS), else Origin (also over plain HTTP in the home network). A request with neither comes
    from no browser page (the runner, a script), so there is no foreign page that could misuse a login."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    site = request.headers.get("sec-fetch-site")
    if site:
        return site not in ("same-origin", "none")
    origin = request.headers.get("origin")
    if origin is None:
        return False
    asked = {request.headers.get("host", ""), urlsplit(os.environ.get("HUB_BASE_URL", "").strip()).netloc}
    return urlsplit(origin).netloc not in asked - {""}


_https_door = {"worked": False}   # since this service started


def plain_from_outside(request) -> bool:
    """Should this request be refused because it comes unencrypted from the internet although the hub has its own HTTPS
    door? Only a server with its own public IP has that door (gate/tls.conf). Refused only outside the first set-up and
    once a request has come through the door since the service started, which proves that the way over HTTPS works. If
    it ever stops working, a restart of the server opens the plain way again. The home network and the tunnel (a private
    peer) are never refused."""
    if throttle.gate_https(request):
        _https_door["worked"] = True
        return False
    if not _https_door["worked"] or setup.first_run():
        return False
    try:
        return ipaddress.ip_address(throttle.peer(request)).is_global
    except ValueError:
        return False


def arrived_plain(request) -> bool:
    """Did this request reach the proxy in front of the hub (Cloudflare, through the tunnel) as plain HTTP? The proxy
    says how the visitor came: X-Forwarded-Proto and CF-Visitor. Only believed from the proxy (`via_proxy`). Whatever
    the visitor typed then, nothing on this hub is to be served over HTTP: a password would cross the internet in the
    clear up to the proxy."""
    if not throttle.via_proxy(request):
        return False
    if request.headers.get("x-forwarded-proto", "").strip().lower() == "http":
        return True
    return '"scheme":"http"' in request.headers.get("cf-visitor", "").replace(" ", "").lower()


def https_address(request) -> str:
    """The same address over HTTPS: the hub's own name (HUB_BASE_URL) if set, never a Host header a visitor made up."""
    base = urlsplit(os.environ.get("HUB_BASE_URL", "").strip())
    netloc = base.netloc if base.scheme in ("http", "https") and base.netloc else request.headers.get("host", "")
    return f"https://{netloc}{request.url.path}" + (f"?{request.url.query}" if request.url.query else "")


class LoginRequired(Exception):
    """A page was asked for without a login: send the visitor to /login."""


class ApiLoginRequired(Exception):
    """A fetch() endpoint was called without a login: answer 401."""


class PasswordChangeRequired(Exception):
    """The user still has a start password: send him to /password first."""


def _user(request: Request) -> users.User | None:
    return users.get_user(request.cookies.get(COOKIE_NAME))


def session_user(request: Request) -> users.User:
    """Dependency: the logged-in user, even with a start password (used by /password only)."""
    user = _user(request)
    if user is None:
        raise LoginRequired
    return user


def page_user(request: Request) -> users.User:
    """Dependency for pages: the logged-in user, or a redirect to /login (or /password)."""
    user = session_user(request)
    if user.must_change:
        raise PasswordChangeRequired
    return user


def api_user(request: Request) -> users.User:
    """Dependency for fetch() endpoints: the logged-in user, or 401."""
    user = _user(request)
    if user is None or user.must_change:
        raise ApiLoginRequired
    return user


def redirect(url: str) -> RedirectResponse:
    """303 so that the browser follows a POST with a GET."""
    return RedirectResponse(url, status_code=303)


def ok(**extra) -> dict:
    return {"ok": True, **extra}


def error(lang: str, text_key: str, status: int) -> JSONResponse:
    """Failure with a message in the user's language (`text_key` is a key in i18n.py)."""
    return JSONResponse({"ok": False, "message": i18n.t(lang, text_key)}, status_code=status)


def locked(lang: str, seconds: int) -> JSONResponse:
    """429 for fetch() endpoints, with the message in the user's language."""
    message = i18n.t(lang, "login_locked", minutes=throttle.minutes(seconds))
    return JSONResponse({"ok": False, "message": message}, status_code=429)


def fail(status: int) -> JSONResponse:
    return JSONResponse({"ok": False}, status_code=status)


def reauth(request: Request, user: users.User, password: str) -> JSONResponse | None:
    """Ask a logged-in user for his password again before something serious (delete, reset).

    None if the password is right, else the answer to send: 403 wrong, 429 if the IP is locked.
    Counts wrong passwords like the login does.
    """
    ip = throttle.client_ip(request)
    wait = throttle.seconds_locked(ip)
    if wait:
        return locked(user.language, wait)
    if users.verify_password(user.id, password):
        return None
    throttle.record_failure(ip)
    wait = throttle.seconds_locked(ip)
    return locked(user.language, wait) if wait else error(user.language, "wrong_password", 403)
