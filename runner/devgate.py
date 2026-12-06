"""The AI's way from a run to the hub's devices: a small forwarder of its own. Standard library only.

A run has no way to the hub. A programmer run whose project has a device the owner opened for the AI gets this
forwarder on its network too (runner/jobnet.py, as "devgate"), next to the egress proxy. It knows nothing and decides
nothing: it takes one request per connection, only the fixed paths, only with a ticket of the right shape, rebuilds the
request and passes it to the web service (`/gateway/device/...`), which checks the ticket and everything else
(web/app/devgate.py). Its own network "devgate" reaches the web service and nothing else, no way out.
"""
import asyncio
import json
import os
import re
import sys

PORT = 3134
HUB_HOST = os.environ.get("HUB_DEVGATE_HOST", "web")
HUB_PORT = int(os.environ.get("HUB_DEVGATE_PORT", "8000"))
PATHS = ("/device/list", "/device/root", "/device/exec", "/device/read", "/device/write", "/device/edit", "/device/ls")
HEAD_LIMIT = 8192
BODY_LIMIT = 600_000
ANSWER_LIMIT = 2_000_000
IDLE = 30                    # seconds to send the request
ANSWER_TIME = 1300           # a command of the AI may take 900 seconds, a root command may wait for the owner first (300)
MAX_CLIENTS = 8
TICKET = re.compile(rb"Bearer (hubdev-[A-Za-z0-9_-]{43})")


class Refused(Exception):
    def __init__(self, status: str, text: str):
        super().__init__(text)
        self.status, self.text = status, text


def parse_head(head: bytes) -> tuple[bytes, str, int]:
    """(ticket, path, body length) of a request head (without the final empty line). Anything unexpected is refused:
    a bare CR, LF or NUL, another method or path, a second Authorization or Content-Length, a transfer encoding."""
    lines = head.split(b"\r\n")
    if any(b"\r" in line or b"\n" in line or b"\x00" in line for line in lines):
        raise Refused("400 Bad Request", "bad request")
    first = lines[0].split(b" ")
    if len(first) != 3 or first[0] != b"POST" or first[2] not in (b"HTTP/1.1", b"HTTP/1.0"):
        raise Refused("400 Bad Request", "only POST")
    path = first[1].decode("ascii", "replace")
    if path not in PATHS:
        raise Refused("404 Not Found", "unknown path")
    auth, length = [], []
    for line in lines[1:]:
        name, sep, value = line.partition(b":")
        if not sep or not name or name != name.strip():
            raise Refused("400 Bad Request", "bad header")
        name, value = name.lower(), value.strip()
        if name == b"authorization":
            auth.append(value)
        elif name == b"content-length":
            length.append(value)
        elif name == b"transfer-encoding":
            raise Refused("400 Bad Request", "no transfer encoding")
    found = TICKET.fullmatch(auth[0]) if len(auth) == 1 else None
    if found is None:
        raise Refused("401 Unauthorized", "no ticket")
    if len(length) != 1 or not re.fullmatch(rb"[0-9]{1,7}", length[0]) or int(length[0]) > BODY_LIMIT:
        raise Refused("413 Payload Too Large", "bad length")
    return found.group(1), path, int(length[0])


def rebuilt(ticket: bytes, path: str, body: bytes) -> bytes:
    """The request to the hub, written anew from the checked parts only."""
    head = (f"POST /gateway{path} HTTP/1.1\r\nHost: {HUB_HOST}\r\nAuthorization: Bearer {ticket.decode('ascii')}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n")
    return head.encode("ascii") + body


def reply(status: str, text: str) -> bytes:
    body = json.dumps({"ok": False, "error": text}).encode()
    return (f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n").encode("ascii") + body


async def forward(ticket: bytes, path: str, body: bytes, connect=None) -> bytes:
    open_hub = connect or (lambda: asyncio.open_connection(HUB_HOST, HUB_PORT))
    reader, writer = await asyncio.wait_for(open_hub(), 10)
    try:
        writer.write(rebuilt(ticket, path, body))
        await writer.drain()
        answer = b""
        while len(answer) <= ANSWER_LIMIT:
            chunk = await asyncio.wait_for(reader.read(65536), ANSWER_TIME)
            if not chunk:
                return answer
            answer += chunk
        raise Refused("502 Bad Gateway", "the answer is too big")
    finally:
        writer.close()


class Forwarder:
    def __init__(self, connect=None):
        self.connect, self.busy = connect, 0

    async def handle(self, reader, writer) -> None:
        self.busy += 1
        try:
            if self.busy > MAX_CLIENTS:
                raise Refused("503 Service Unavailable", "busy")
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE)
            ticket, path, length = parse_head(head[:-4])
            body = await asyncio.wait_for(reader.readexactly(length), IDLE)
            writer.write(await forward(ticket, path, body, self.connect))
        except Refused as problem:
            writer.write(reply(problem.status, problem.text))
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            writer.write(reply("400 Bad Request", "bad request"))
        except (OSError, asyncio.TimeoutError, TimeoutError) as error:
            print(f"devgate: {type(error).__name__}", file=sys.stderr, flush=True)
            writer.write(reply("502 Bad Gateway", "the hub did not answer"))
        finally:
            self.busy -= 1
            try:
                await writer.drain()
                writer.close()
            except OSError:
                pass


async def serve() -> None:
    forwarder = Forwarder()
    server = await asyncio.start_server(forwarder.handle, "0.0.0.0", PORT, limit=HEAD_LIMIT)
    print(f"devgate: listening on {PORT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(serve())
