"""The forwarder for the AI's work on devices (runner/devgate.py), the tool in the run (runner/hub_device.py) and how a run
gets both (jobnet.py, launcher.with_env): only fixed paths with a ticket, requests written anew, nothing smuggled."""
import asyncio
import io
import json
import unittest
import urllib.error

from runner import devgate, hub_device, jobnet, launcher
from runner.test_jobnet import FakeDocker, command

TICKET = "hubdev-" + "t" * 43


def head(path="/device/exec", method="POST", auth="Bearer " + TICKET, length="2", extra=()):
    lines = [f"{method} {path} HTTP/1.1", "Host: devgate"]
    if auth is not None:
        lines.append("Authorization: " + auth)
    if length is not None:
        lines.append("Content-Length: " + length)
    return "\r\n".join([*lines, *extra]).encode()


class ParseTest(unittest.TestCase):
    def test_a_good_request(self):
        self.assertEqual(devgate.parse_head(head()), (TICKET.encode(), "/device/exec", 2))

    def test_whatever_is_odd_is_refused(self):
        bad = [head(method="GET"), head(path="/device/shell"), head(path="/gateway/device/exec"), head(path="/device/exec?x=1"),
               head(path="http://web:8000/runner/claim"), head(auth=None), head(auth="Bearer short"), head(auth="Basic " + TICKET),
               head(auth="Bearer " + TICKET + "x"), head(length=None), head(length="-1"), head(length="600001"), head(length="2, 2"),
               head(extra=["Transfer-Encoding: chunked"]), head(extra=["Content-Length: 5"]), head(extra=["Authorization: Bearer " + TICKET]),
               head(extra=["X: a\nHost: other"]), head(extra=["X: a\rY: b"]), head(extra=["X: a\x00b"]), head(extra=["Content-Length : 2"]),
               head(extra=["no colon here"]), head(extra=["  folded: line"])]
        for request in bad:
            with self.assertRaises(devgate.Refused, msg=request):
                devgate.parse_head(request)

    def test_the_request_to_the_hub_is_written_anew(self):
        sent = devgate.rebuilt(TICKET.encode(), "/device/list", b"{}")
        self.assertTrue(sent.startswith(b"POST /gateway/device/list HTTP/1.1\r\n"))
        self.assertEqual(sent.count(b"Authorization:"), 1)
        self.assertNotIn(b"X-Hub-Peer", sent)
        self.assertTrue(sent.endswith(b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"))


class ForwardTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seen = []

        async def hub(reader, writer):
            head_ = await reader.readuntil(b"\r\n\r\n")
            length = int(head_.split(b"Content-Length: ")[1].split(b"\r\n")[0])
            self.seen.append(head_ + await reader.readexactly(length))
            writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n{"ok":true}')
            await writer.drain()
            writer.close()
        self.hub = await asyncio.start_server(hub, "127.0.0.1", 0)
        port = self.hub.sockets[0].getsockname()[1]
        forwarder = devgate.Forwarder(connect=lambda: asyncio.open_connection("127.0.0.1", port))
        self.server = await asyncio.start_server(forwarder.handle, "127.0.0.1", 0, limit=devgate.HEAD_LIMIT)

    async def asyncTearDown(self):
        self.server.close()
        self.hub.close()

    async def send(self, data: bytes) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.server.sockets[0].getsockname()[1])
        writer.write(data)
        await writer.drain()
        answer = await asyncio.wait_for(reader.read(), 10)
        writer.close()
        return answer

    async def test_one_request_goes_through_and_a_second_one_behind_it_does_not(self):
        smuggled = b"POST /runner/claim HTTP/1.1\r\nHost: web\r\n\r\n"
        answer = await self.send(head(path="/device/list") + b"\r\n\r\n{}" + smuggled)
        self.assertTrue(answer.endswith(b'{"ok":true}'))
        self.assertEqual(len(self.seen), 1)
        self.assertNotIn(b"/runner/claim", self.seen[0])

    async def test_a_refused_request_never_reaches_the_hub(self):
        answer = await self.send(head(auth="Bearer nothing") + b"\r\n\r\n{}")
        self.assertIn(b"401", answer.split(b"\r\n")[0])
        self.assertIn(b"431" if False else b"400", (await self.send(b"x" * (devgate.HEAD_LIMIT + 100))).split(b"\r\n")[0])
        self.assertEqual(self.seen, [])


class FakeAnswer:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps(self.data).encode()


class FakeOpener:
    def __init__(self, data):
        self.data, self.asked = data, []

    def open(self, request, timeout=0):
        self.asked.append((request.full_url, json.loads(request.data), request.headers.get("Authorization"), timeout))
        if isinstance(self.data, Exception):
            raise self.data
        return FakeAnswer(self.data)


class ToolTest(unittest.TestCase):
    def setUp(self):
        import os
        from unittest import mock
        patch = mock.patch.dict(os.environ, {"HUB_DEVICE_URL": "http://devgate:3134", "HUB_DEVICE_TICKET": TICKET})
        patch.start()
        self.addCleanup(patch.stop)

    def go(self, argv, answer, stdin=""):
        opener, out, err = FakeOpener(answer), io.StringIO(), io.StringIO()
        code = hub_device.main(argv, opener=opener, stdin=io.StringIO(stdin), out=out, err=err)
        return code, out.getvalue(), err.getvalue(), opener.asked

    def test_run_prints_the_output_and_ends_with_the_command_s_code(self):
        code, out, _, asked = self.go(["run", "Server", "make test", "--cwd", "/srv/x"], {"ok": True, "exit": 3, "output": "rot\n"})
        self.assertEqual((code, out), (3, "rot\n"))
        self.assertEqual(asked[0][:3], ("http://devgate:3134/device/exec",
                                        {"device": "Server", "command": "make test", "timeout": 300, "cwd": "/srv/x"}, "Bearer " + TICKET))
        self.assertEqual(asked[0][3], 360)

    def test_files(self):
        self.assertEqual(self.go(["read", "S", "a.py"], {"ok": True, "text": "x = 1\n"})[:2], (0, "x = 1\n"))
        code, out, _, asked = self.go(["write", "S", "a.py"], {"ok": True, "size": 6}, stdin="x = 2\n")
        self.assertEqual((code, asked[0][1]), (0, {"device": "S", "path": "a.py", "text": "x = 2\n"}))
        asked = self.go(["edit", "S", "a.py", "--old", "1", "--new", "2", "--all"], {"ok": True, "replaced": 2})[3]
        self.assertEqual(asked[0][1], {"device": "S", "path": "a.py", "old": "1", "new": "2", "all": True})
        out = self.go(["ls", "S"], {"ok": True, "entries": [{"name": "src", "kind": "dir", "size": 0}, {"name": "a", "kind": "file", "size": 3}]})[1]
        self.assertEqual(out, "src/\na  3\n")

    def test_a_refusal_is_told_and_without_a_ticket_nothing_is_asked(self):
        code, out, err, _ = self.go(["run", "S", "id"], {"ok": False, "error": "The user on that device is root."})
        self.assertEqual((code, out), (2, ""))
        self.assertIn("root", err)
        import os
        os.environ["HUB_DEVICE_TICKET"] = ""
        code, _, err, asked = self.go(["list"], {"ok": True, "devices": []})
        self.assertEqual((code, asked), (2, []))

    def test_an_unreachable_hub_is_a_message_not_a_crash(self):
        self.assertEqual(self.go(["list"], urllib.error.URLError("no"))[0], 2)


class WiringTest(unittest.TestCase):
    def test_only_a_job_with_a_device_ticket_gets_the_forwarder_on_its_network(self):
        docker = FakeDocker()
        plain, _ = jobnet.JobNetworks("hub", docker).attach(command("agent-hub-job-run-1"))
        self.assertFalse(any("devgate" in part for call in docker.calls for part in call))
        docker = FakeDocker()
        with_devices = launcher.with_env(command("agent-hub-job-run-2"), {"HUB_DEVICE_TICKET": TICKET, "HUB_DEVICE_URL": "http://devgate:3134"})
        self.assertEqual(with_devices[:6], ["docker", "run", "-e", "HUB_DEVICE_TICKET=" + TICKET, "-e", "HUB_DEVICE_URL=http://devgate:3134"])
        attached, release = jobnet.JobNetworks("hub", docker).attach(with_devices)
        self.assertIn(["network", "connect", "--alias", "devgate", "agent-hub-job-run-2", "abc123"], docker.calls)
        release()
        self.assertEqual([c[:2] for c in docker.calls[-4:]], [["rm", "-f"], ["network", "disconnect"], ["network", "disconnect"], ["network", "rm"]])


if __name__ == "__main__":
    unittest.main()
