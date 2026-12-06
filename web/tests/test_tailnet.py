"""Devices over the owner's Tailscale network (tailnet.py): one key of the owner sets it up, one command per device,
found by a name the hub chose, and everything that goes leaves the network too. The broker is a stand-in."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import pyrage

from app import broker, db, devices, hostjobs, i18n, projects, systempage, tailnet, users
from app.routes import devices as routes, system


class FakeBroker:
    def __init__(self):
        self.calls, self.joined, self.keys, self.rules, self.clients = [], {}, 0, "", 0

    def __call__(self, op, device=None, origin="human", **args):
        self.calls.append((op, args))
        if op == "ts_setup":
            if self.rules:
                return {"ok": True, "rules": self.rules}
            self.clients += 1
            made = {"ok": True, "server_key": "tskey-auth-server0123456789"}
            if not args.get("server"):
                made.update(client_id=f"client{self.clients}", client_secret=f"age:sealed-{self.clients}")
            return made
        if op == "ts_key":
            self.keys += 1
            return {"ok": True, "key": f"tskey-auth-{self.keys}", "id": f"k{self.keys}"}
        if op == "ts_find":
            if args["name"] not in self.joined:
                raise broker.BrokerError("missing")
            node, address = self.joined[args["name"]]
            return {"ok": True, "node": node, "ip": address, "name": args["name"]}
        return {"ok": True}


class TailnetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        env = {"HUB_VAULT_PUBLIC": str(pyrage.x25519.Identity.generate().to_public()),
               "HUB_BROKER_URL": "broker:7000", "HUB_BROKER_TOKEN": "t"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fake = FakeBroker()
        patched = mock.patch.object(broker, "call", self.fake)
        patched.start()
        self.addCleanup(patched.stop)
        tailnet._last_key.clear()
        tailnet._flushed["at"] = 0.0
        self.owner = users.create_user("o@example.com", "Oooo!pass12", role="owner")
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.b = users.create_user("b@example.com", "Bbbb!pass12")
        tailnet.setup("tskey-api-of-the-owner")
        self.project = projects.create_project(self.a.id, "Of A")
        self.device = devices.create(self.a.id, self.project.id, "Home server", "server.local")

    def tearDown(self):
        self.tmp.cleanup()

    def connect(self, address="100.64.0.7", node="n1"):
        command = tailnet.start(self.a.id, self.device.id)
        name = command.split("--hostname=")[1]
        self.fake.joined[name] = (node, address)
        return command, name, tailnet.check(self.a.id, self.device.id)

    def wipes(self):
        with db.connect() as conn:
            return [tuple(r) for r in conn.execute("SELECT node, name, key_id FROM ts_wipes ORDER BY id")]

    def test_the_vpn_switch_is_set_by_owner_and_superadmin_and_stops_new_keys(self):
        boss = users.create_user("s@example.com", "Ssss!pass12", role="superadmin")
        other = users.create_user("s2@example.com", "Ssss!pass13", role="superadmin")
        self.assertTrue(self.a.vpn or users.get_by_id(self.a.id).vpn)
        with self.assertRaises(PermissionError):
            users.set_vpn(self.b, self.a.id, False)
        with self.assertRaises(PermissionError):
            users.set_vpn(boss, self.owner.id, False)
        with self.assertRaises(PermissionError):
            users.set_vpn(boss, other.id, False)
        users.set_vpn(boss, self.a.id, False)
        self.assertFalse(users.get_by_id(self.a.id).vpn)
        with self.assertRaises(tailnet.TailnetError) as caught:
            tailnet.start(self.a.id, self.device.id)
        self.assertEqual(caught.exception.code, "not_allowed")
        users.set_vpn(self.owner, self.a.id, True)
        self.assertIn("--hostname=", tailnet.start(self.a.id, self.device.id))
        users.set_vpn(self.owner, boss.id, False)
        self.assertFalse(users.get_by_id(boss.id).vpn)

    def test_the_secret_is_sealed_and_the_key_is_not_kept(self):
        command, name, _ = self.connect()
        self.assertTrue(command.startswith(tailnet.INSTALL + "; sudo tailscale up --auth-key=tskey-auth-1 --hostname=hub-"))
        with db.connect() as conn:
            dump = "\n".join(conn.iterdump())
        self.assertNotIn("tskey-api-of-the-owner", dump)
        self.assertNotIn("tskey-auth-1", dump)

    def test_the_join_command_has_no_flag_for_routes_exit_nodes_or_tailscale_ssh(self):
        command, _, _ = self.connect()
        for flag in ("--advertise", "--accept-routes", "--exit-node", "--ssh", "--shields-up=false"):
            self.assertNotIn(flag, command)

    def test_the_address_comes_from_the_hub_and_the_host_key_is_asked_anew(self):
        devices.trust_host(self.a.id, self.device.id, "ssh-ed25519 AAAA", "SHA256:x", "192.168.1.5")
        _, _, address = self.connect()
        self.assertEqual(address, "100.64.0.7")
        payload = devices.payload(self.a.id, self.device.id)
        self.assertEqual((payload["ts_ip"], payload["host_key"], payload["pinned_ip"], payload["lan_ok"]),
                         ("100.64.0.7", "", "", False))
        devices.update(self.a.id, self.device.id, "Home server", "other.local", ip="100.64.0.99")
        self.assertEqual(devices.payload(self.a.id, self.device.id)["ts_ip"], "100.64.0.7")   # not the user's to set

    def test_nothing_before_the_device_has_joined_and_one_node_for_one_device(self):
        tailnet.start(self.a.id, self.device.id)
        with self.assertRaises(tailnet.TailnetError) as not_there:
            tailnet.check(self.a.id, self.device.id)
        self.assertEqual(not_there.exception.code, "missing")
        tailnet._last_key.clear()
        self.connect()
        second = devices.create(self.a.id, self.project.id, "Second", "second.local")
        name = tailnet.start(self.a.id, second.id).split("--hostname=")[1]
        self.fake.joined[name] = ("n1", "100.64.0.7")
        with self.assertRaises(tailnet.TailnetError) as taken:
            tailnet.check(self.a.id, second.id)
        self.assertEqual(taken.exception.code, "exists")

    def test_somebody_else_gets_nothing(self):
        self.connect()
        for action in (lambda: routes.tailnet_start(self.device.id, user=self.b),
                       lambda: routes.tailnet_check(self.device.id, user=self.b),
                       lambda: routes.tailnet_remove(self.device.id, user=self.b)):
            self.assertEqual(action().status_code, 404)
        self.assertEqual(devices.payload(self.a.id, self.device.id)["ts_ip"], "100.64.0.7")
        self.assertEqual(self.wipes(), [])

    def test_every_way_a_device_goes_takes_it_out_of_the_network(self):
        _, name, _ = self.connect()
        devices.delete(self.a.id, self.device.id)
        self.assertEqual(self.wipes(), [("n1", name, "k1")])
        for gone in ("project", "account"):
            tailnet._last_key.clear()
            project = projects.create_project(self.a.id, gone)
            self.device = devices.create(self.a.id, project.id, gone, "x.local")
            _, name, _ = self.connect(node="n-" + gone)
            if gone == "project":
                projects.delete_project(self.a.id, project.id)
            else:
                users.delete_user(self.owner, self.a.id, now=0)
                users.purge_deleted()
            self.assertIn(("n-" + gone, name), [w[:2] for w in self.wipes()], gone)

    def test_flush_removes_and_keeps_what_failed(self):
        self.connect()
        devices.ts_unlink(self.a.id, self.device.id)
        with mock.patch.object(broker, "call", side_effect=broker.BrokerError("failed")):
            self.assertEqual(tailnet.flush(now=1000), 0)
        self.assertEqual(len(self.wipes()), 1)
        self.assertEqual(tailnet.flush(now=2000), 1)
        self.assertEqual(self.wipes(), [])
        self.assertEqual(self.fake.calls[-1][0], "ts_remove")

    def test_limits(self):
        tailnet.start(self.a.id, self.device.id, now=100)
        with self.assertRaises(tailnet.TailnetError) as soon:
            tailnet.start(self.a.id, self.device.id, now=101)
        self.assertEqual(soon.exception.code, "wait")
        with mock.patch.object(tailnet, "MAX_PER_USER", 1):
            other = devices.create(self.a.id, self.project.id, "Other", "o.local")
            with self.assertRaises(tailnet.TailnetError) as full:
                tailnet.start(self.a.id, other.id)
            self.assertEqual(full.exception.code, "limit")

    def test_the_owners_key_sets_up_the_rest_and_the_server_joins(self):
        setup = [c for c in self.fake.calls if c[0] == "ts_setup"][0][1]
        self.assertTrue(setup["client_secret"].startswith("age:"))             # sealed before it leaves the web service
        self.assertEqual((setup["server"], setup["old_client"]), ("", ""))
        self.assertEqual(tailnet.client(), {"client_id": "client1", "client_secret": "age:sealed-1"})
        job = hostjobs.claim_next()
        self.assertEqual((job["action"], job["payload"]["key"], job["payload"]["server"]),
                         ("tailnet", "tskey-auth-server0123456789", ""))
        self.assertEqual(tailnet.server_state()["state"], "running")
        with db.connect() as conn:                                              # the server's key is gone once taken
            self.assertNotIn("tskey-auth-server", "\n".join(conn.iterdump()))
        hostjobs.results_dir().mkdir(parents=True, exist_ok=True)
        (hostjobs.results_dir() / f"{job['id']}.json").write_text('{"ok": true, "address": "100.64.0.1"}')
        self.assertEqual(tailnet.server_state(), {"state": "ok", "address": "100.64.0.1", "reason": ""})
        self.assertIn(i18n.t("de", "tn_server_ok", address="100.64.0.1"), systempage._tailnet(self.owner)[1])
        tailnet.setup("tskey-api-second")                                       # again: the old client is ended
        self.assertEqual([c for c in self.fake.calls if c[0] == "ts_setup"][-1][1]["old_client"], "client1")
        self.assertEqual(tailnet.client()["client_id"], "client2")

    def test_own_rules_change_nothing_and_give_the_lines(self):
        before = tailnet.client()
        self.fake.rules = '{"tagOwners": {}}'
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        with self.assertRaises(tailnet.TailnetError) as caught:
            tailnet.setup("tskey-api-second")
        self.assertEqual((caught.exception.code, caught.exception.rules), ("rules", '{"tagOwners": {}}'))
        self.assertEqual(tailnet.client(), before)
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
        answer = system.tailnet_save(request, "tskey-api-x", "Oooo!pass12", "", user=self.owner)
        self.assertEqual(answer.status_code, 400)
        self.assertIn(b'"rules":"{\\"tagOwners\\": {}}"', answer.body)

    def test_no_setup_while_another_server_job_runs(self):
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        hostjobs.request("backup")
        with self.assertRaises(tailnet.TailnetError) as caught:
            tailnet.setup("tskey-api-second")
        self.assertEqual(caught.exception.code, "busy")

    def test_only_the_owner_sets_it_up_and_with_his_password(self):
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        self.assertEqual(system.tailnet_save(request, "s", "Aaaa!pass12", "", user=self.a).status_code, 403)
        self.assertEqual(system.tailnet_save(request, "s", "wrong", "", user=self.owner).status_code, 403)
        self.assertTrue(system.tailnet_save(request, "tskey-api-2", "Oooo!pass12", "", user=self.owner)["ok"])
        self.assertEqual(tailnet.client()["client_id"], "client2")

    def test_headscale_gives_the_same_jobs_with_its_server(self):
        tailnet.forget()
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={})
        for bad in ("http://hs.example.org", "https://hs.example.org/path", "https://u@hs.example.org", "https://a b.org"):
            answer = system.tailnet_save(request, "api-key", "Oooo!pass12", server=bad, user=self.owner)
            self.assertEqual(answer.status_code, 400, bad)
        self.assertIsNone(tailnet.client())
        self.assertTrue(system.tailnet_save(request, "api-key", "Oooo!pass12", server="https://hs.example.org/",
                                            user=self.owner)["ok"])
        self.assertEqual(tailnet.kind(), "headscale")
        who = tailnet.client()
        self.assertEqual((who["server"], "client_id" in who), ("https://hs.example.org", False))
        self.assertEqual(hostjobs.claim_next()["payload"]["server"], "https://hs.example.org")
        with db.connect() as conn:
            self.assertNotIn("api-key", "\n".join(conn.iterdump()))
        command, name, address = self.connect()
        self.assertIn("; sudo tailscale up --login-server=https://hs.example.org --auth-key=tskey-auth-1 --hostname=hub-",
                      command)
        self.assertEqual(address, "100.64.0.7")
        self.assertEqual(self.fake.calls[-1][1]["server"], "https://hs.example.org")   # the broker is told which network

    def test_mac_and_windows_get_only_the_join(self):
        devices.set_system(self.a.id, self.device.id, "macos", "macOS", None)
        self.assertTrue(tailnet.start(self.a.id, self.device.id).startswith("sudo tailscale up --auth-key="))

    def test_no_switch_of_network_while_devices_are_in_the_old_one(self):
        self.connect()
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        with self.assertRaises(tailnet.TailnetError) as caught:
            tailnet.setup("api-key", "https://hs.example.org")
        self.assertEqual(caught.exception.code, "in_use")
        self.assertEqual(tailnet.kind(), "tailscale")
        tailnet.setup("tskey-api-other")                                 # a new client of the same network is fine
        devices.delete(self.a.id, self.device.id)
        with db.connect() as conn:
            conn.execute("DELETE FROM host_jobs")
        with self.assertRaises(tailnet.TailnetError):
            tailnet.setup("api-key", "https://hs.example.org")   # its removal is still queued
        with db.connect() as conn:
            conn.execute("DELETE FROM ts_wipes")
        tailnet.setup("api-key", "https://hs.example.org")
        self.assertEqual(tailnet.kind(), "headscale")
        tailnet.forget()
        self.assertEqual(tailnet.kind(), "")


if __name__ == "__main__":
    unittest.main()
