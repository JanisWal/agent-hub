"""Login, logout and the user's own settings."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse

from .. import i18n, throttle, totp, ui, users
from ..deps import COOKIE_NAME, cookie_secure, page_user, redirect

router = APIRouter()
PENDING_COOKIE = "hub_pending"   # between the password and the code (totp.py)


def _lang(request: Request) -> str:
    """Nobody is logged in yet: the page speaks the browser's language."""
    return i18n.from_header(request.headers.get("accept-language"))


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    if not users.owner_exists() and not request.headers.get("cf-connecting-ip"):
        return redirect("/setup")   # a new hub: nobody to log in yet (setup.py)
    return ui.login_page(lang=_lang(request))


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, email: str = Form(""), password: str = Form("")):
    ip = throttle.client_ip(request)
    wait = throttle.seconds_locked(ip)  # checked first: a locked IP gets no answer about the password
    if wait:
        return HTMLResponse(ui.login_page(locked_minutes=throttle.minutes(wait), lang=_lang(request)), status_code=429)
    user = users.check_login(email, password)
    if user is None:
        throttle.record_failure(ip)
        wait = throttle.seconds_locked(ip)
        if wait:
            return HTMLResponse(ui.login_page(locked_minutes=throttle.minutes(wait), lang=_lang(request)), status_code=429)
        return HTMLResponse(ui.login_page(failed=True, lang=_lang(request)), status_code=401)
    if user.totp_on:   # the password was right, the code of the app comes next (totp.py)
        response = HTMLResponse(ui.code_page(lang=user.language))
        response.set_cookie(PENDING_COOKIE, totp.start_pending(user.id), max_age=totp.PENDING_SECONDS, path="/login",
                            httponly=True, samesite="strict", secure=cookie_secure(request))
        return response
    return _logged_in(request, user.id)


def _logged_in(request: Request, user_id: int):
    response = redirect("/")
    response.set_cookie(
        COOKIE_NAME,
        users.create_session(user_id),
        max_age=users.SESSION_MAX,
        httponly=True,
        samesite="lax",
        secure=cookie_secure(request),
    )
    return response


@router.post("/login/code", response_class=HTMLResponse)
def login_code(request: Request, code: str = Form("")):
    """The second step of a login with the factor on: the code of the app or a recovery code. A wrong one counts for
    the IP and for the account, like a wrong password; after totp.PENDING_TRIES the password has to be entered again."""
    token = request.cookies.get(PENDING_COOKIE, "")
    user_id = totp.pending_user(token)
    if user_id is None:
        return redirect("/login")
    user = users.get_by_id(user_id)
    if user is None:
        return redirect("/login")
    ip, mine = throttle.client_ip(request), totp.throttle_key(user_id)
    wait = max(throttle.seconds_locked(ip), throttle.seconds_locked(mine))
    if wait:
        return HTMLResponse(ui.code_page(locked_minutes=throttle.minutes(wait), lang=user.language), status_code=429)
    if not totp.check(user_id, code):
        throttle.record_failure(ip)
        throttle.record_failure(mine)
        totp.miss(token)
        if totp.pending_user(token) is None:
            return redirect("/login")
        return HTMLResponse(ui.code_page(failed=True, lang=user.language), status_code=401)
    totp.end_pending(token)
    response = _logged_in(request, user_id)
    response.delete_cookie(PENDING_COOKIE, path="/login")
    return response


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        users.delete_session(token)
    response = redirect("/login")
    response.delete_cookie(COOKIE_NAME)
    return response


@router.post("/settings")
def save_settings(
    user: users.User = Depends(page_user),
    display_name: str = Form(""),
    language: str = Form("de"),
):
    if language not in i18n.LANGS:
        language = user.language
    try:
        users.set_profile(user.id, display_name, language)
    except ValueError:
        pass  # name too long: keep the old settings
    return redirect("/account")
