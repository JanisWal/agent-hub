"""The second factor at the login: a one-time code from an authenticator app (TOTP, RFC 6238). Standard library only.

It is the user's own choice on the account page. Once it is on, the right password is not enough: the login waits on a
second page (`pending`) for the code of the app or one of ten recovery codes, which are shown once and stored only as
hashes. Nothing goes around it: a reset link sets a new password and an invitation a first one, both still end at the
code. Who has lost the app and the codes gets the factor switched off by somebody who manages the account
(users.can_manage, with that person's password).

Guessing: a wrong code counts like a wrong password for the client's IP (throttle.py) and for the account (own key, so
many IPs together get no more than one), and one password entry allows PENDING_TRIES codes. A code is taken only once:
the step it belongs to is kept, and an earlier or the same step is refused afterwards.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse

from . import db, users

STEP = 30                  # seconds one code lasts
DIGITS = 6
DRIFT = 1                  # steps before and after now that still count (a clock off by up to half a minute)
PENDING_SECONDS = 5 * 60   # time from the password to the code
PENDING_TRIES = 5          # codes per password entry
RECOVERY_COUNT = 10
ISSUER = "Agent-Hub"
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # recovery codes: no letters that look alike


def throttle_key(user_id: int) -> str:
    """The account's own counter of wrong codes (throttle.py), beside the IP's."""
    return f"totp:{user_id}"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def uri(secret: str, email: str) -> str:
    """The otpauth link: a click opens the app that keeps codes (on a phone, and in Safari on a Mac)."""
    label = urllib.parse.quote(f"{ISSUER}:{email}")
    query = urllib.parse.urlencode({"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": STEP})
    return f"otpauth://totp/{label}?{query}"


def qr(link: str) -> str:
    """The link as a QR code (an SVG data URI) to scan with the phone; always dark on light, whatever the skin."""
    import segno
    return segno.make(link, error="m").svg_data_uri(scale=5, border=2)


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _clean(code: str) -> str:
    return "".join(c for c in (code or "").lower() if c.isalnum())[:32]


def enabled(user_id: int) -> bool:
    with db.connect() as conn:
        row = conn.execute("SELECT totp_secret FROM users WHERE id = ?", (user_id,)).fetchone()
    return bool(row and row["totp_secret"])


def begin(user_id: int) -> str:
    """A new key for the setup. It is not used for the login until `confirm` saw a right code with it."""
    secret = new_secret()
    with db.connect() as conn:
        conn.execute("UPDATE users SET totp_pending = ? WHERE id = ? AND totp_secret = ''", (secret, user_id))
    return secret


def _step_of(secret: str, code: str, after: int, now: float) -> int | None:
    """The step of `code` near now, if it is later than `after`."""
    current = int(now // STEP)
    for step in range(current - DRIFT, current + DRIFT + 1):
        if step > after and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def confirm(user_id: int, code: str, keep_token: str | None = None, now: float | None = None) -> list[str] | None:
    """Switch the factor on with the first right code of the new key. Returns the recovery codes (shown once), or None
    if the code is wrong or there is no setup. Every other session of the user ends: they were opened without it."""
    now = time.time() if now is None else now
    code = _clean(code)
    with db.connect() as conn:
        row = conn.execute("SELECT totp_pending, totp_secret FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not row["totp_pending"] or row["totp_secret"] or len(code) != DIGITS:
            return None
        step = _step_of(row["totp_pending"], code, 0, now)
        if step is None:
            return None
        codes = ["-".join("".join(secrets.choice(_ALPHABET) for _ in range(5)) for _ in range(2))
                 for _ in range(RECOVERY_COUNT)]
        conn.execute("UPDATE users SET totp_secret = totp_pending, totp_pending = '', totp_step = ? WHERE id = ?",
                     (step, user_id))
        conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        conn.executemany("INSERT INTO recovery_codes (user_id, code_hash) VALUES (?, ?)",
                         [(user_id, _hash(_clean(c))) for c in codes])
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                     (user_id, users.hash_token(keep_token) if keep_token else ""))
    return codes


def disable(user_id: int) -> None:
    """Switch the factor off (the user himself, or somebody who manages him; both checked by the route)."""
    with db.connect() as conn:
        conn.execute("UPDATE users SET totp_secret = '', totp_pending = '', totp_step = 0 WHERE id = ?", (user_id,))
        conn.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM login_pending WHERE user_id = ?", (user_id,))


def recovery_left(user_id: int) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM recovery_codes WHERE user_id = ?", (user_id,)).fetchone()[0]


def check(user_id: int, code: str, now: float | None = None) -> bool:
    """Is this the code of the app (each step once) or an unused recovery code (used up now)?"""
    now = time.time() if now is None else now
    code = _clean(code)
    if not code:
        return False
    with db.connect() as conn:
        row = conn.execute("SELECT totp_secret, totp_step FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not row["totp_secret"]:
            return False
        if len(code) == DIGITS and code.isdigit():
            step = _step_of(row["totp_secret"], code, row["totp_step"], now)
            if step is None:
                return False
            taken = conn.execute("UPDATE users SET totp_step = ? WHERE id = ? AND totp_step < ?",
                                 (step, user_id, step)).rowcount   # two logins with one code: only one wins
            return taken == 1
        return conn.execute("DELETE FROM recovery_codes WHERE user_id = ? AND code_hash = ?",
                            (user_id, _hash(code))).rowcount == 1


# --- between the password and the code --------------------------------------------------------------------------------

def start_pending(user_id: int, now: float | None = None) -> str:
    """The password was right: a token for the code page (a cookie), valid PENDING_SECONDS. Stored only as its hash."""
    now = int(time.time() if now is None else now)
    token = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute("DELETE FROM login_pending WHERE expires_at <= ? OR user_id = ?", (now, user_id))
        conn.execute("INSERT INTO login_pending (token_hash, user_id, expires_at, tries) VALUES (?, ?, ?, 0)",
                     (users.hash_token(token), user_id, now + PENDING_SECONDS))
    return token


def pending_user(token: str | None, now: float | None = None) -> int | None:
    if not token:
        return None
    now = int(time.time() if now is None else now)
    with db.connect() as conn:
        row = conn.execute("SELECT p.user_id FROM login_pending p JOIN users u ON u.id = p.user_id"
                           " WHERE p.token_hash = ? AND p.expires_at > ? AND p.tries < ? AND u.deleted_at IS NULL",
                           (users.hash_token(token), now, PENDING_TRIES)).fetchone()
    return row["user_id"] if row else None


def miss(token: str) -> None:
    """A wrong code on the code page: one try fewer (after PENDING_TRIES the password has to be entered again)."""
    with db.connect() as conn:
        conn.execute("UPDATE login_pending SET tries = tries + 1 WHERE token_hash = ?", (users.hash_token(token),))


def end_pending(token: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM login_pending WHERE token_hash = ?", (users.hash_token(token),))
