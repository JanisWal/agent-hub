"""Once the hub's own HTTPS door works, nothing unencrypted comes in from the internet (deps.plain_from_outside)."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from app import db, deps, setup, throttle


def request(peer, https=False):
    return SimpleNamespace(client=SimpleNamespace(host="10.0.0.2"), headers={"peer": peer, "https": https})


class PlainDoorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        deps._https_door["worked"] = False
        self.addCleanup(deps._https_door.update, worked=False)
        for name, value in (("peer", lambda r: r.headers["peer"]), ("gate_https", lambda r: r.headers["https"])):
            patcher = mock.patch.object(throttle, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_nothing_is_refused_before_https_has_worked_or_during_the_set_up(self):
        self.assertFalse(deps.plain_from_outside(request("8.8.8.8")))
        setup.finish()
        self.assertFalse(deps.plain_from_outside(request("8.8.8.8")))          # no proof yet
        with mock.patch.object(setup, "is_done", return_value=False):
            deps.plain_from_outside(request("8.8.8.8", https=True))
            self.assertFalse(deps.plain_from_outside(request("8.8.8.8")))      # still setting up

    def test_afterwards_only_the_internet_without_encryption_is_refused(self):
        setup.finish()
        self.assertFalse(deps.plain_from_outside(request("8.8.8.8", https=True)))
        self.assertTrue(deps.plain_from_outside(request("8.8.8.8")))
        for peer in ("192.168.1.20", "10.1.2.3", "172.18.0.5", "127.0.0.1", "unknown"):
            self.assertFalse(deps.plain_from_outside(request(peer)), peer)


if __name__ == "__main__":
    unittest.main()
