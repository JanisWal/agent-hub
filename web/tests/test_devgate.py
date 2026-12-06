"""The AI's way to a device (devgate.py, routes/gateway.py): a ticket only for a programmer run whose project has a
device the owner switched on, only that project's devices, every command in the device's protocol. The broker is faked."""
import asyncio
import base64
import json
import os
import tempfile
import unittest

import pyrage

from app import agents, board, broker, claude_link, db, devgate, devices, projects, statusnote, users
from app.routes import gateway


class Request:
    def __init__(self, body, headers):
        self.headers, self._body = headers, body

    async def body(self):
        return self._body


class DevGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.saved_vault = os.environ.get("HUB_VAULT_PUBLIC")
        os.environ["HUB_VAULT_PUBLIC"] = str(pyrage.x25519.Identity.generate().to_public())
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.b = users.create_user("b@example.com", "Bbbb!pass12")
        self.pa = projects.create_project(self.a.id, "Rechner")
        self.other = projects.create_project(self.a.id, "Anderes")
        self.pb = projects.create_project(self.b.id, "Of B")
        statusnote._LAST_SCAN["at"] = 2 ** 40
        claude_link.begin(self.a.id)
        claude_link.complete(self.a.id, True)
        devgate._tickets.clear()
        self.calls, self.answer = [], {}
        self.saved_call = broker.call
        broker.call = self.fake_call

    def tearDown(self):
        broker.call = self.saved_call
        if self.saved_vault is None:
            os.environ.pop("HUB_VAULT_PUBLIC", None)
        else:
            os.environ["HUB_VAULT_PUBLIC"] = self.saved_vault
        self.tmp.cleanup()

    def fake_call(self, op, device=None, origin="human", **args):
        self.calls.append((op, device, origin, args))
        if isinstance(self.answer, Exception):
            raise self.answer
        return {"ok": True, **self.answer}

    def device(self, user, project, name, mode=1, key="the key"):
        d = devices.create(user.id, project.id, name, name.lower() + ".local", "d", key, ssh_user="pi")
        devices.set_system(user.id, d.id, "debian", "Debian 13", True, ai_risk="none")
        if mode:
            self.assertEqual(devices.set_ai_shell(user.id, d.id, mode), "")
        return d

    def run_job(self):
        board.create_item(self.a.id, self.pa.id, "minor", "Am Gerät arbeiten")
        return agents.claim_next()

    def test_a_programmer_run_gets_a_ticket_only_for_the_devices_that_are_switched_on(self):
        self.device(self.a, self.pa, "Server")
        self.device(self.a, self.pa, "Aus", mode=0)
        self.device(self.a, self.pa, "OhneSchluessel", mode=0, key="")
        self.device(self.a, self.other, "Fremdprojekt")
        job = self.run_job()
        self.assertEqual(job.role, "programmer")
        self.assertTrue(job.devices["ticket"].startswith("hubdev-"))
        self.assertEqual(job.devices["devices"], [{"name": "Server", "system": "Debian 13"}])
        self.assertIn("<devices>\nServer: Debian 13\n</devices>", job.prompt)
        self.assertIn("hub-device run", job.prompt)
        self.assertNotIn(job.devices["ticket"], job.prompt)                       # the AI never reads its ticket in the package
        agents.finish_run(job.run_id, "done", "x", change=("a", "b"), committed=True, tests=(0, "ok"))
        tester = agents.claim_next()
        self.assertEqual((tester.role, tester.devices), ("tester", {}))           # only the programmer
        self.assertNotIn("hub-device", tester.prompt)

    def test_without_a_device_there_is_no_ticket_and_no_word_of_it(self):
        self.device(self.a, self.pa, "Aus", mode=0)
        job = self.run_job()
        self.assertEqual(job.devices, {})
        self.assertNotIn("hub-device", job.prompt)

    def test_a_ticket_works_only_while_its_run_goes_and_only_for_its_project(self):
        mine = self.device(self.a, self.pa, "Server")
        self.device(self.a, self.other, "Fremdprojekt")
        self.device(self.b, self.pb, "VonB")
        job = self.run_job()
        ticket = job.devices["ticket"]
        self.assertEqual(devgate.call(ticket, "list", {}), (200, {"ok": True, "devices": [{"name": "Server", "system": "Debian 13"}]}))
        self.answer = {"exit": 0, "output": "hi\n", "truncated": False}
        status, answer = devgate.call(ticket, "exec", {"device": "server", "command": "echo hi", "cwd": "/srv", "evil": "x"})
        self.assertEqual((status, answer), (200, {"ok": True, "exit": 0, "output": "hi\n", "truncated": False}))
        op, payload, origin, args = self.calls[-1]
        self.assertEqual((op, origin, args, payload["id"], payload["ai_shell"], payload["password"]),
                         ("ai_exec", "ai", {"command": "echo hi", "cwd": "/srv"}, mine.id, True, ""))
        for name in ("Fremdprojekt", "VonB", "", "gibtsnicht"):                    # never another project's or user's
            self.assertEqual(devgate.call(ticket, "exec", {"device": name, "command": "id"})[0], 404, name)
        self.assertEqual(devgate.call(ticket, "shell", {"device": "Server"})[0], 400)   # only the fixed operations
        for bad in ("", "hubdev-" + "x" * 43, ticket + "x"):
            self.assertEqual(devgate.call(bad, "list", {})[0], 401)
        devices.set_ai_shell(self.a.id, mine.id, 0)                                # switched off while the run goes
        self.assertEqual(devgate.call(ticket, "exec", {"device": "Server", "command": "id"})[0], 404)
        devices.set_ai_shell(self.a.id, mine.id, 1)
        agents.finish_run(job.run_id, "done", "x", change=("a", "b"), committed=True, tests=(0, "ok"))
        self.assertEqual(devgate.call(ticket, "list", {})[0], 401)                 # the run is over

    def test_files_travel_as_base64_and_what_the_ai_does_is_in_the_device_s_protocol(self):
        d = self.device(self.a, self.pa, "Server")
        ticket = self.run_job().devices["ticket"]
        self.answer = {"data": base64.b64encode("grün\n".encode()).decode(), "size": 6, "truncated": False}
        self.assertEqual(devgate.call(ticket, "read", {"device": "Server", "path": "a.py"})[1]["text"], "grün\n")
        self.answer = {"size": 6}
        devgate.call(ticket, "write", {"device": "Server", "path": "a.py", "text": "grün\n"})
        self.assertEqual(self.calls[-1][3], {"path": "a.py", "data": base64.b64encode("grün\n".encode()).decode()})
        before = len(self.calls)
        self.assertEqual(devgate.call(ticket, "write", {"device": "Server", "path": "a", "text": "x" * (devgate.ONCE + 1)})[1]["code"], "too_big")
        self.assertEqual(len(self.calls), before)                                  # too big never reaches the broker
        self.answer = {"exit": 3, "output": "geheim", "truncated": False}
        devgate.call(ticket, "exec", {"device": "Server", "command": "make test"})
        self.answer = broker.BrokerError("root_like")
        refused = devgate.call(ticket, "exec", {"device": "Server", "command": "id"})[1]
        self.assertEqual((refused["ok"], refused["code"]), (False, "root_like"))
        log = [(e.action, e.result, e.detail, e.origin) for e in devices.history(self.a.id, d.id) if e.action.startswith("ai_")]
        self.assertEqual(log[:3], [("ai_exec", "root_like", "id", "ai"), ("ai_exec", "exit 3", "make test", "ai"),
                                   ("ai_file", "ok", "write a.py", "ai")])
        self.assertNotIn("grün", json.dumps(log, ensure_ascii=False))              # never the contents, never the output
        self.assertNotIn("geheim", json.dumps(log))

    def test_a_root_command_waits_for_the_owner_unless_his_switch_is_on(self):
        import threading
        from app import rootreq
        d = self.device(self.a, self.pa, "Server")
        ticket = self.run_job().devices["ticket"]
        body = {"device": "Server", "command": "apt-get install -y nginx", "cwd": "/x"}
        self.assertEqual(devgate.call(ticket, "root", body)[1]["code"], "root_off")        # no helper on the device
        self.assertEqual(self.calls, [])
        self.assertTrue(devices.set_root(self.a.id, d.id, "age:aGVsbG8="))
        self.assertFalse(devices.set_root(self.b.id, d.id, auto=True))                     # not his device
        self.answer = {"exit": 0, "output": "ok\n", "truncated": False}

        def ask():
            result.append(devgate.call(ticket, "root", body))

        def wait_for_request():
            for _ in range(200):
                found = rootreq.for_project(self.a.id, self.pa.id)
                if found and found[0].status == "open":
                    return found[0]
                threading.Event().wait(0.02)
            self.fail("no request")
        old = devgate.POLL
        devgate.POLL = 0.02
        try:
            for allow in (False, True):
                result, before = [], len(self.calls)
                worker = threading.Thread(target=ask)
                worker.start()
                request = wait_for_request()
                self.assertEqual((request.command, request.device), ("apt-get install -y nginx", "Server"))
                self.assertEqual(rootreq.open_count(self.a.id, self.pa.id), 1)
                self.assertEqual(len(self.calls), before)                                  # nothing runs before the yes
                self.assertFalse(rootreq.decide(self.b.id, request.id, True))               # nobody else decides
                self.assertTrue(rootreq.decide(self.a.id, request.id, allow))
                worker.join(5)
                self.assertEqual(len(result), 1)
                if allow:
                    self.assertEqual(result[0], (200, {"ok": True, "exit": 0, "output": "ok\n", "truncated": False}))
                    op, payload, origin, args = self.calls[-1]
                    self.assertEqual((op, origin, args, payload["root_key"]), ("ai_root", "ai", {"command": "apt-get install -y nginx"}, "age:aGVsbG8="))
                else:
                    self.assertEqual(result[0][1]["code"], "root_refused")
                    self.assertEqual(len(self.calls), before)
            # the owner's switch: it runs at once and the request is written down all the same
            self.assertTrue(devices.set_root(self.a.id, d.id, auto=True))
            before = len(self.calls)
            self.assertTrue(devgate.call(ticket, "root", body)[1]["ok"])
            self.assertEqual(len(self.calls), before + 1)
            shown = rootreq.for_project(self.a.id, self.pa.id)
            self.assertEqual([r.status for r in shown], ["done", "done", "refused"])
            # nobody answers: the call ends with "late" and nothing runs
            devices.set_root(self.a.id, d.id, auto=False)
            rootreq.WAIT, before, saved = 0.05, len(self.calls), rootreq.WAIT
            try:
                self.assertEqual(devgate.call(ticket, "root", body)[1]["code"], "root_late")
            finally:
                rootreq.WAIT = saved
            self.assertEqual(len(self.calls), before)
        finally:
            devgate.POLL = old
        log = [(e.action, e.result) for e in devices.history(self.a.id, d.id) if e.action == "ai_root"]
        self.assertIn(("ai_root", "refused"), log)
        self.assertIn(("ai_root", "exit 0"), log)
        self.assertNotIn("ok", json.dumps([r.output for r in shown if r.status == "refused"]))

    def test_taking_the_helper_away_or_changing_the_access_ends_root(self):
        d = self.device(self.a, self.pa, "Server")
        devices.set_root(self.a.id, d.id, "age:aGVsbG8=")
        devices.set_root(self.a.id, d.id, auto=True)
        self.assertTrue(devices.get(self.a.id, d.id).root_auto)
        devices.set_root(self.a.id, d.id, "")
        row = devices.get(self.a.id, d.id)
        self.assertEqual((row.root, row.root_auto), (False, False))                       # no helper, no automatic mode
        self.assertFalse(devices.set_root(self.a.id, d.id, auto=True))                    # not without a helper
        devices.set_root(self.a.id, d.id, "age:aGVsbG8=")
        devices.set_root(self.a.id, d.id, auto=True)
        with db.connect() as conn:
            conn.execute("UPDATE devices SET hostname = 'other.local' WHERE id = ?", (d.id,))
        row = devices.get(self.a.id, d.id)
        self.assertEqual((row.root, row.root_auto, row.ai_shell), (False, False, 0))      # another machine: off again
        self.assertFalse(devices.set_root(self.a.id, d.id, "plain text"))                  # only a sealed key

    def test_the_route_wants_the_ticket_and_refuses_whatever_came_through_the_gate(self):
        self.device(self.a, self.pa, "Server")
        ticket = self.run_job().devices["ticket"]

        def post(headers, body=b"{}"):
            return asyncio.run(gateway.device("list", Request(body, headers)))
        good = post({"authorization": "Bearer " + ticket})
        self.assertEqual((good.status_code, json.loads(good.body)["devices"][0]["name"]), (200, "Server"))
        self.assertEqual(post({"authorization": "Bearer " + ticket, "x-hub-peer": "203.0.113.7"}).status_code, 404)
        self.assertEqual(post({}).status_code, 401)
        self.assertEqual(post({"authorization": "Basic " + ticket}).status_code, 401)
        self.assertEqual(post({"authorization": "Bearer " + ticket}, b"not json").status_code, 400)
        self.assertEqual(post({"authorization": "Bearer " + ticket}, b" " * (gateway.MAX_BODY + 1)).status_code, 413)


if __name__ == "__main__":
    unittest.main()
