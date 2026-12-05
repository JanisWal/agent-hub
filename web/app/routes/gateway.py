"""The AI's way to a device: what the forwarder `devgate` (runner/devgate.py) passes on from a programmer run. The run has
nothing but its ticket; devgate.py of the hub decides everything. Only for the hub's own network: a request that came
through the gate (the one door from outside, it always names its peer) gets 404."""
import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from .. import devgate

router = APIRouter()
MAX_BODY = 600_000


@router.post("/gateway/device/{op}")
async def device(op: str, request: Request):
    if request.headers.get("x-hub-peer") is not None:
        return JSONResponse({"ok": False}, status_code=404)
    scheme, _, ticket = request.headers.get("authorization", "").partition(" ")
    raw = await request.body()
    if len(raw) > MAX_BODY:
        return JSONResponse({"ok": False, "error": devgate.MESSAGES["too_big"]}, status_code=413)
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return JSONResponse({"ok": False, "error": devgate.MESSAGES["bad"]}, status_code=400)
    status, answer = await run_in_threadpool(devgate.call, ticket if scheme.lower() == "bearer" else "", op, body)
    return JSONResponse(answer, status_code=status)
