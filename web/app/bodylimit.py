"""How much a request may bring, decided in this one place. A form is read (and what is attached to it written to the
disk) before a route sees it, also without a login, so everything is limited to FORM_MAX; only the few routes that
take something big are named here with their own limit. Over the limit the hub stops reading and answers 413."""
import re

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import files, users
from .deps import COOKIE_NAME
from .routes import backup, devices, exports

FORM_MAX = 4 * 1024 ** 2          # no form needs more (the text editor sends at most files.TEXT_MAX)
# Routes that read their raw body themselves, after they checked who asks:
_RAW = (
    (re.compile(r"/files/\d+/chunk"), files.MAX_REQUEST),       # the owner's own, smaller limit: files.Run
    (re.compile(r"/files/\d+/preview"), files.PREVIEW_MAX),
    (re.compile(r"/restore/upload"), backup.PIECE_MAX),
    (re.compile(r"/import/upload"), exports.PIECE_MAX),
)
# A file in a form is read before the route runs, so the login is checked here before it may be big.
_DEVICE_UPLOAD = re.compile(r"/devices/\d+/upload")
_RUNNER_EXPORT = re.compile(r"/runner/exports/\d+")             # the runner's token first; its own limit (exports)


def limit_for(request: Request) -> int | None:
    """The most this request may bring in bytes; None: the route alone decides."""
    path = request.url.path
    if _RUNNER_EXPORT.fullmatch(path):
        return None
    for pattern, most in _RAW:
        if pattern.fullmatch(path):
            return most + 1                                      # one more, so the route still says "too big" itself
    if _DEVICE_UPLOAD.fullmatch(path) and users.get_user(request.cookies.get(COOKIE_NAME)) is not None:
        return devices.MAX_UPLOAD + FORM_MAX
    return FORM_MAX


class BodyLimit:
    """ASGI middleware: refuses an announced body that is too big at once, and counts one that comes without a size."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        request = Request(scope)
        limit = limit_for(request)
        if limit is None:
            return await self.app(scope, receive, send)
        announced = request.headers.get("content-length", "")
        if announced.isdigit() and int(announced) > limit:
            return await JSONResponse({"ok": False}, status_code=413)(scope, receive, send)
        read = 0

        async def counted():
            nonlocal read
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body", b""))
                if read > limit:
                    raise HTTPException(413)
            return message

        await self.app(scope, counted, send)
