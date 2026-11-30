"""Nobody can make the hub read more than a request may bring (bodylimit.py): without a login no form is big, an
announced size over the limit is refused unread, and the routes that take big files still get them."""
import asyncio
import os
import tempfile
import unittest

from app import bodylimit, db, projects, users
from app.deps import COOKIE_NAME
from app.main import app
from app.routes import devices

MB = 1024 ** 2
HEAD = (b'--XX\r\nContent-Disposition: form-data; name="attachment"; filename="big.bin"\r\n'
        b'Content-Type: application/octet-stream\r\n\r\n')
TAIL = b"\r\n--XX--\r\n"


def send_to(path, total, kind="multipart/form-data; boundary=XX", announce=None, cookie=None, client="10.7.7.7"):
    """POST about `total` bytes in pieces of 1 MB: (status, MB the app read)."""
    sent, status = [0], []

    async def receive():
        if sent[0] >= total:
            return {"type": "http.disconnect"}
        piece = (HEAD if sent[0] == 0 and "multipart" in kind else b"") + b"a" * MB
        sent[0] += MB
        if sent[0] >= total and "multipart" in kind:
            piece += TAIL
        return {"type": "http.request", "body": piece, "more_body": sent[0] < total}

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
    headers = [(b"content-type", kind.encode()), (b"host", b"hub.test")]
    if announce is not None:
        headers.append((b"content-length", str(announce).encode()))
    if cookie:
        headers.append((b"cookie", f"{COOKIE_NAME}={cookie}".encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "headers": headers,
             "client": (client, 1234), "server": ("hub.test", 80)}
    asyncio.run(app(scope, receive, send))
    return status[0], sent[0] // MB


class BodyLimitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.user = users.create_user("a@example.com", "Aaaa!pass12", role="owner")
        self.project = projects.create_project(self.user.id, "P")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_big_attachment_without_a_login_is_cut_off(self):
        for path in ("/login", "/forgot", "/reset/abc", "/settings", f"/devices/1/upload"):
            status, read = send_to(path, 48 * MB)
            self.assertIn(status, (400, 413), path)
            self.assertLessEqual(read, bodylimit.FORM_MAX // MB + 2, path)

    def test_an_announced_size_over_the_limit_is_refused_unread(self):
        self.assertEqual(send_to("/login", 48 * MB, announce=48 * MB), (413, 0))
        self.assertEqual(send_to("/restore/upload", 48 * MB, "application/octet-stream", announce=48 * MB), (413, 0))

    def test_a_login_lets_a_file_for_a_device_be_big(self):
        token = users.create_session(self.user.id)
        status, read = send_to("/devices/999/upload", 12 * MB, cookie=token)
        self.assertEqual(read, 12)                                       # read whole, then the route answers
        self.assertNotEqual(status, 413)
        self.assertGreater(devices.MAX_UPLOAD, 12 * MB)

    def test_an_ordinary_form_still_works(self):
        status, _ = send_to("/login", MB, "application/x-www-form-urlencoded")
        self.assertIn(status, (400, 401))                                # the route's own answer to nonsense


if __name__ == "__main__":
    unittest.main()
