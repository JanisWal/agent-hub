"""A visitor who typed http:// reaches the hub through Cloudflare as plain HTTP: the hub sends him on to HTTPS and
serves nothing, not even a password form, over it (deps.arrived_plain)."""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

from app import db, users
from app.main import app


def call(method, path, headers=(), query=b"", body=b""):
    """(status, headers) of what the app answers; `headers` as the proxy would add them."""
    status, sent = [], {}

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
            sent.update({k.decode().lower(): v.decode() for k, v in message["headers"]})
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": query, "root_path": "",
             "headers": [(b"host", b"hub.test"), *[(k.encode(), v.encode()) for k, v in headers]],
             "client": ("10.5.5.5", 1234), "server": ("hub.test", 80)}
    asyncio.run(app(scope, receive, send))
    return status[0], sent


VIA_CLOUDFLARE = (("cf-connecting-ip", "203.0.113.9"),)


class PlainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        users.create_user("a@example.com", "Aaaa!pass12", role="owner")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_page_asked_for_over_plain_http_goes_on_to_https(self):
        for plain in ((("x-forwarded-proto", "http"),), (("cf-visitor", '{"scheme":"http"}'),)):
            status, headers = call("GET", "/login", VIA_CLOUDFLARE + plain, query=b"next=%2F")
            self.assertEqual((status, headers["location"]), (301, "https://hub.test/login?next=%2F"))

    def test_a_password_form_sent_over_plain_http_is_not_taken(self):
        status, _ = call("POST", "/login", VIA_CLOUDFLARE + (("x-forwarded-proto", "http"),),
                         body=b"email=a%40example.com&password=Aaaa%21pass12")
        self.assertEqual(status, 403)

    def test_the_address_comes_from_the_hubs_own_name_not_from_the_visitor(self):
        with mock.patch.dict(os.environ, {"HUB_BASE_URL": "https://hub.example.org"}):
            status, headers = call("GET", "/login", VIA_CLOUDFLARE + (("x-forwarded-proto", "http"),))
        self.assertEqual(headers["location"], "https://hub.example.org/login")

    def test_https_and_the_home_network_work_as_before(self):
        self.assertEqual(call("GET", "/login", VIA_CLOUDFLARE + (("x-forwarded-proto", "https"),))[0], 200)
        self.assertEqual(call("GET", "/login", VIA_CLOUDFLARE)[0], 200)               # no scheme named: nothing to refuse
        self.assertEqual(call("GET", "/login", (("x-forwarded-proto", "http"),))[0], 200)   # not from the proxy: not believed
        self.assertEqual(call("GET", "/health")[0], 200)


if __name__ == "__main__":
    unittest.main()
