"""Connections of the logged-in user to AIs with an API key (ai_link.py, Mistral), as the settings drawer uses them.

Every route works on the logged-in user's own connection: the user comes from the session, there is no user id in
any request. The key is handed to the runner once and never stored here (ai_link.submit_key).
"""
from fastapi import APIRouter, Depends, Form
from fastapi.responses import JSONResponse

from .. import agents, ai_link, aichoice, credentials, db, users
from ..deps import api_user, fail, ok

router = APIRouter(prefix="/ai")


@router.post("/default")
def make_default(provider: str = Form(""), user: users.User = Depends(api_user)):
    """Make one of the user's own connected AIs his standard (aichoice.py); 400 for anything else."""
    return ok(standard=aichoice.default(user.id)) if aichoice.set_default(user.id, provider) else fail(400)


@router.get("/{provider}/api")
def api_settings(provider: str, user: users.User = Depends(api_user)):
    """The user's API key next to the plan of Claude or ChatGPT: its state and settings (credentials.py)."""
    if provider not in credentials.API_FOR:
        return fail(404)
    with db.connect() as conn:
        return ok(**credentials.settings_in(conn, user.id, provider))


@router.get("/sealkey")
def sealkey(user: users.User = Depends(api_user)):
    """The public key to seal an AI key with in the browser (sealbox.py); 503 until the runner has told it."""
    spki = ai_link.sealkey()
    return ok(spki=spki) if spki else fail(503)


@router.post("/{provider}/api")
def api_save(provider: str, key: str = Form(""), mode: str = Form("fallback"), scope: str = Form("all"),
             daily: str = Form("0"), wrapped: str = Form(""), user: users.User = Depends(api_user)):
    """Save the settings and, if one is given, a new key (the runner checks it). 400 with the field that does not fit."""
    if provider not in credentials.API_FOR:
        return fail(404)
    try:
        limit = int(daily.strip() or "0")
        with db.connect() as conn:
            credentials.configure_in(conn, user.id, provider, mode, scope, limit)
    except ValueError:
        return JSONResponse({"ok": False, "field": "settings"}, status_code=400)
    if key.strip() or wrapped:
        try:
            if not ai_link.submit_key(user.id, credentials.API_FOR[provider], key, wrapped=wrapped):
                return fail(409)
        except ValueError:
            return JSONResponse({"ok": False, "field": "key"}, status_code=400)
    with db.connect() as conn:
        return ok(**credentials.settings_in(conn, user.id, provider))


@router.post("/{provider}/api/remove")
def api_remove(provider: str, user: users.User = Depends(api_user)):
    """Remove the key (the runner deletes it); the settings stay for a later key."""
    if provider not in credentials.API_FOR:
        return fail(404)
    ai_link.disconnect(user.id, credentials.API_FOR[provider])
    return ok()


@router.post("/pause")
def pause(on: str = Form("1"), user: users.User = Depends(api_user)):
    """The emergency switch of the drawer: pause the user's agent runs ("1") or let them go on ("0")."""
    if on not in ("0", "1"):
        return fail(400)
    return ok(paused=agents.set_paused(user.id, on == "1"))


def _provider(provider: str) -> str | None:
    """A connection the user may ask for: an AI of ai_link.PROVIDERS, one of his further AIs ("custom-3"), or "custom"
    to add one more (connect only)."""
    return provider if provider in ai_link.PROVIDERS or provider in ai_link.SLOTS or provider == "custom" else None


@router.get("/{provider}/status")
def status(provider: str, user: users.User = Depends(api_user)):
    """The state of the user's own connection; during a ChatGPT sign-in also the link and the one-time code."""
    if not _provider(provider) or provider == "custom":
        return fail(404)
    if provider not in ai_link.DEVICE_LOGIN:
        return ok(status=ai_link.status(user.id, provider))
    link, code = ai_link.device_prompt(user.id, provider)
    return ok(status=ai_link.status(user.id, provider), url=link, code=code)


@router.post("/{provider}/connect")
def connect(provider: str, key: str = Form(""), endpoint: str = Form(""), model: str = Form(""),
            label: str = Form(""), wrapped: str = Form(""), user: users.User = Depends(api_user)):
    """The key the user pasted (for a further AI also its address, model and name): 400 with the field that does not
    fit (`field`), 409 while an earlier one is being checked. "custom" takes the next free place and names it in the
    answer (`provider`), so the page asks that one how the check went."""
    if not _provider(provider):
        return fail(404)
    if provider == "custom":
        with db.connect() as conn:
            provider = ai_link.free_slot(conn, user.id)
        if provider is None:
            return JSONResponse({"ok": False, "field": "full"}, status_code=400)
    if provider in ai_link.DEVICE_LOGIN:   # no key: the runner starts the sign-in at OpenAI
        return ok(status="connecting") if ai_link.begin_login(user.id, provider) else fail(409)
    try:
        accepted = ai_link.submit_key(user.id, provider, key, endpoint=endpoint, model=model, label=label, wrapped=wrapped)
    except ValueError as problem:
        return JSONResponse({"ok": False, "field": str(problem)}, status_code=400)
    return ok(status=ai_link.status(user.id, provider), provider=provider) if accepted else fail(409)


@router.post("/{provider}/disconnect")
def disconnect(provider: str, user: users.User = Depends(api_user)):
    """Remove the connection (the runner deletes the saved key)."""
    if not _provider(provider) or provider == "custom":
        return fail(404)
    ai_link.disconnect(user.id, provider)
    return ok()
