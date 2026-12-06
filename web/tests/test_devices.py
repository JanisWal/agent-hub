"""Devices of a project (devices.py, vault.py, device_profiles.py, routes/devices.py): data rules, the sealed secret,
the broker's side with a fake broker, the password and the grant, the AI's limits, the owner's approval, the manager's
inventory. Needs the package `pyrage` (web image)."""
import asyncio
import base64
import json
import os
import time
import re
import tempfile
import unittest
from types import SimpleNamespace

import pyrage
from starlette.websockets import WebSocketDisconnect

from app import broker, chat, db, device_profiles, devicepage, devices, i18n, projects, prompts, users, vault
from app.deps import COOKIE_NAME
from app.routes import devices as R


class FakeRequest:
    def __init__(self, token="cookie-a"):
        self.cookies = {"session": token}
        self.headers = {}
        self.client = SimpleNamespace(host="10.0.0.9")


class DevicesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.identity = pyrage.x25519.Identity.generate()
        self.saved = os.environ.get("HUB_VAULT_PUBLIC")
        os.environ["HUB_VAULT_PUBLIC"] = str(self.identity.to_public())
        self.user = users.create_user("a@example.com", "Aaaa!pass12")
        self.project = projects.create_project(self.user.id, "Project")
        self.calls = []
        self.answers = {}
        self._call = broker.call
        broker.call = self.fake_call
        os.environ["HUB_BROKER_URL"], os.environ["HUB_BROKER_TOKEN"] = "broker:7000", "t"
        R._grants.clear(); R._pending.clear(); R._online.clear(); R._seen_jobs.clear()

    def tearDown(self):
        broker.call = self._call
        for name in ("HUB_BROKER_URL", "HUB_BROKER_TOKEN"):
            os.environ.pop(name, None)
        if self.saved is None:
            os.environ.pop("HUB_VAULT_PUBLIC", None)
        else:
            os.environ["HUB_VAULT_PUBLIC"] = self.saved
        self.tmp.cleanup()

    def fake_call(self, op, device=None, origin="human", **args):
        self.calls.append((op, device, args))
        answer = self.answers.get(op, {})
        if isinstance(answer, Exception):
            raise answer
        return {"ok": True, **answer}

    def make(self, name="Roadster", host="Roadster.local", description="Car", key="", **kw):
        return devices.create(self.user.id, self.project.id, name, host, description, key, **kw)

    def stored(self, device_id, column="key_enc"):
        with db.connect() as conn:
            return conn.execute(f"SELECT {column} FROM devices WHERE id = ?", (device_id,)).fetchone()[0]

    def opened(self, sealed):
        self.assertTrue(sealed.startswith("age:"))
        return pyrage.decrypt(base64.b64decode(sealed[4:]), [self.identity]).decode()

    # --- data ---------------------------------------------------------------------------------------------------------
    def test_a_device_has_name_hostname_description_login(self):
        d = self.make(ssh_user="pi", ssh_port="2222")
        self.assertEqual((d.name, d.hostname, d.description, d.has_key, d.has_password, d.ssh_user, d.ssh_port),
                         ("Roadster", "roadster.local", "Car", False, False, "pi", 2222))
        self.assertEqual([x.id for x in devices.list_devices(self.user.id, self.project.id)], [d.id])
        for bad, code in (({"ssh_user": "a b"}, "user"), ({"ssh_port": "70000"}, "port"), ({"ssh_port": "x"}, "port"),
                          ({"auth": "token"}, "auth"), ({"kind": "toaster"}, "kind"), ({"ip": "999.1.1.1"}, "ip")):
            with self.assertRaises(ValueError) as ctx:
                devices.create(self.user.id, self.project.id, "X", "x.local", **bad)
            self.assertEqual(str(ctx.exception), code)

    def test_pictures_by_kind_and_by_what_it_is_for(self):
        self.assertEqual(devices.icon_for("raspberry_pi"), "dev_pi")
        self.assertEqual(devices.icon_for("microcontroller"), "dev_chip")
        self.assertEqual(devices.icon_for("linux_server"), "dev_server_linux")
        self.assertEqual(devices.icon_for("windows_server"), "dev_server_windows")
        self.assertEqual(devices.icon_for("windows_pc"), "dev_pc_windows")
        self.assertEqual(devices.icon_for("linux_pc"), "dev_linux")
        self.assertEqual(devices.icon_for("raspberry_pi", "Küche", "wird mein Display"), "dev_display")   # its use wins
        self.assertEqual(devices.icon_for("other", "Backup server"), "dev_server_linux")
        self.assertEqual(devices.icon_for("other", "Thing"), "dev_box")
        from app import icons
        for kind in devices.KINDS:
            self.assertIn(devices.KIND_ICON[kind], icons.ICONS)
        for _, picture in devices.CONTEXT_ICON:
            self.assertIn(picture, icons.ICONS)

    def test_the_secret_is_sealed_with_the_public_key_only(self):
        secret = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc123SECRET\n-----END OPENSSH PRIVATE KEY-----"
        d = self.make(key=secret)
        raw = self.stored(d.id)
        self.assertNotIn("SECRET", raw)
        self.assertEqual(self.opened(raw), secret + "\n")       # only the broker's private key opens it
        self.assertFalse(hasattr(vault, "unseal"))                # the web service can not open anything
        with db.connect() as conn:
            dump = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM devices"))
        self.assertNotIn("SECRET", dump)
        self.assertNotIn("SECRET", repr(devices.list_devices(self.user.id, self.project.id)))
        p = devices.create(self.user.id, self.project.id, "Box", "box.local", key="pass word!", auth="password")
        self.assertEqual((self.stored(p.id), self.opened(self.stored(p.id, "pass_enc"))), ("", "pass word!"))   # apart from the key
        with self.assertRaises(ValueError):
            devices.create(self.user.id, self.project.id, "Box2", "box.local", key="two\nlines", auth="password")

    def test_without_a_public_key_nothing_secret_is_stored(self):
        os.environ["HUB_VAULT_PUBLIC"] = ""
        self.assertFalse(vault.available())
        with self.assertRaises(ValueError) as ctx:
            self.make(key="secret")
        self.assertEqual(str(ctx.exception), "vault")
        self.assertFalse(self.make().has_key)

    def test_update_keeps_replaces_removes_and_forgets_the_host_key_on_a_new_address(self):
        d = self.make(key="first")
        before = self.stored(d.id)
        devices.update(self.user.id, d.id, "Roadster", "roadster.local", "New", key="")
        self.assertEqual(self.stored(d.id), before)
        devices.trust_host(self.user.id, d.id, "ssh-ed25519 AAAA", "SHA256:abc", "192.168.1.5")
        devices.update(self.user.id, d.id, "Roadster", "roadster.local", "x", key="second")
        self.assertEqual(self.opened(self.stored(d.id)), "second\n")
        self.assertTrue(devices.get(self.user.id, d.id).trusted)                 # same address: still trusted
        devices.update(self.user.id, d.id, "Roadster", "other.local", "x")
        self.assertFalse(devices.get(self.user.id, d.id).trusted)                # new address: confirm again
        devices.update(self.user.id, d.id, "Roadster", "other.local", "x", key="pw", auth="password")
        self.assertEqual(self.opened(self.stored(d.id)), "second\n")             # the key stays: they live apart
        self.assertEqual(self.opened(self.stored(d.id, "pass_enc")), "pw")
        devices.update(self.user.id, d.id, "Roadster", "other.local", "x", remove_key=True)
        self.assertEqual(self.stored(d.id), "")

    def test_names_unique_list_limited_delete_and_project_deletion(self):
        self.make("Roadster")
        with self.assertRaises(ValueError) as ctx:
            self.make("roadster", "other.local")
        self.assertEqual(str(ctx.exception), "duplicate")
        d = self.make("Heater", key="secret")
        devices.log(d.id, self.user.id, "test", "ok")
        projects.delete_project(self.user.id, self.project.id)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM device_log").fetchone()[0], 0)

    # --- the AI and the owner -------------------------------------------------------------------------------------------
    def test_the_ai_only_what_was_ticked_and_a_password_only_when_allowed(self):
        d = self.make(ssh_user="pi", key="the key")
        devices.trust_host(self.user.id, d.id, "ssh-ed25519 AAAA", "SHA256:abc", "192.168.1.5")
        devices.set_system(self.user.id, d.id, "debian", "Debian 13", True)
        self.assertFalse(devices.ai_may(self.user.id, d.id, "reboot"))          # nothing ticked
        devices.set_ai(self.user.id, d.id, ["reboot", "shell", "updates_check"], False)
        self.assertEqual(devices.get(self.user.id, d.id).ai_actions, ("reboot", "updates_check"))   # no "shell"
        self.assertTrue(devices.ai_may(self.user.id, d.id, "reboot"))
        self.assertFalse(devices.ai_may(self.user.id, d.id, "poweroff"))
        devices.set_secret(self.user.id, d.id, "password", "pw")
        self.assertEqual(devices.payload(self.user.id, d.id, "ai")["password"], "")       # the key for the AI, never the password
        self.assertTrue(devices.payload(self.user.id, d.id, "human")["password"])         # ... the password is yours
        devices.set_secret(self.user.id, d.id, "key", remove=True)
        self.assertFalse(devices.ai_may(self.user.id, d.id, "reboot"))          # only a password: not for the AI
        self.assertIsNone(devices.payload(self.user.id, d.id, "ai"))
        devices.set_ai(self.user.id, d.id, ["reboot"], True)
        self.assertTrue(devices.ai_may(self.user.id, d.id, "reboot"))           # ... unless the user allowed it
        self.assertTrue(devices.payload(self.user.id, d.id, "ai")["password"])

    def test_home_network_only_for_the_owners_devices(self):
        owner = users.create_user("o@example.com", "Oooo!pass12", role="owner")
        mine = devices.create(owner.id, projects.create_project(owner.id, "O").id, "Pi", "pi.local")
        self.assertTrue(mine.lan_ok)                                           # the owner's own devices
        self.assertFalse(self.make().lan_ok)                                   # nobody else's
        with db.connect() as conn:                                             # the ownership is handed over
            conn.execute("UPDATE users SET role = 'admin' WHERE id = ?", (owner.id,))
        self.assertFalse(devices.get(owner.id, mine.id).lan_ok)                # the former owner is out again
        self.assertFalse(devices.payload(owner.id, mine.id)["lan_ok"])

    def test_the_manager_knows_the_inventory_but_never_keys_or_logins(self):
        d = self.make("Roadster", "roadster.local", "Car computer", key="topsecret", kind="raspberry_pi", ssh_user="pi")
        devices.trust_host(self.user.id, d.id, "ssh-ed25519 HOSTKEYAAAA", "SHA256:fingerprint", "192.168.1.5")
        devices.set_ip_hint(self.user.id, d.id, "192.168.1.5")
        devices.set_system(self.user.id, d.id, "debian", "Raspberry Pi OS", True)
        with db.connect() as conn:
            conn.execute("INSERT INTO chat_messages (user_id, project_id, prompt, status, created_at) VALUES (?, ?, 'hi', 'queued', 1)",
                         (self.user.id, self.project.id))
            text = prompts.manager_chat(conn, conn.execute("SELECT * FROM chat_messages").fetchone())
        self.assertIn("- Roadster: raspberry pi, host roadster.local, IP 192.168.1.5 (found for the hostname), runs "
                      "Raspberry Pi OS; Car computer", text)
        for secret in ("topsecret", self.stored(d.id), "HOSTKEY", "fingerprint"):
            self.assertNotIn(secret, text)

    # --- profiles ---------------------------------------------------------------------------------------------------------
    def test_profiles_detect_sudoers_and_guide(self):
        self.assertEqual(device_profiles.detect('Linux\nID=raspbian\nID_LIKE=debian\nPRETTY_NAME="Raspbian 12"\n')[0], "debian")
        self.assertEqual(device_profiles.detect('Linux\nID=rocky\nPRETTY_NAME="Rocky 9"\n'), ("fedora", "Rocky 9"))
        self.assertEqual(device_profiles.detect("Darwin\nProductVersion:\t15.1\n"), ("macos", "macOS 15.1"))
        self.assertEqual(device_profiles.detect("x", "Microsoft Windows [Version 10.0.22631]")[0], "windows")
        self.assertEqual(device_profiles.detect("Linux\nID=gentoo\n")[0], "")         # unknown: no buttons
        rule = device_profiles.sudoers("debian", "pi")
        self.assertTrue(rule.startswith("pi ALL=(root) NOPASSWD: /usr/bin/systemctl reboot, "))
        self.assertIn(r"Dpkg\:\:Options\:\:\=--force-confdef", rule)               # sudoers specials escaped
        self.assertEqual(device_profiles.sudoers("debian", "bad user"), "")
        head = "Matching Defaults entries for pi on box:\n    env_reset\n\nUser pi may run the following commands on box:\n"
        listed = lambda *lines: device_profiles.sudo_rights("debian", head + "".join(f"    {line}\n" for line in lines))
        self.assertEqual(listed("(ALL : ALL) ALL", rule.split("ALL=", 1)[1]), "buttons")   # a password rule does not count
        self.assertEqual(listed("(root) NOPASSWD: /usr/bin/systemctl reboot"), "buttons")
        self.assertEqual(listed("(root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/tee"), "wide")
        self.assertEqual(listed("(ALL) NOPASSWD: ALL"), "wide")
        self.assertEqual(listed("(root) NOPASSWD: /usr/bin/systemctl reboot,", "/bin/sh"), "wide")     # an unknown line
        self.assertEqual(listed("(root) NOPASSWD: SETENV: /usr/bin/systemctl reboot"), "wide")
        self.assertEqual(device_profiles.sudo_rights("debian", "nothing listed"), "wide")
        self.assertEqual(device_profiles.sudo_rights("windows", head + "    (root) NOPASSWD: /usr/bin/systemctl reboot\n"), "wide")
        self.assertEqual(device_profiles.supported("windows"), device_profiles.ACTIONS)   # updates via PSWindowsUpdate
        self.assertIn("modules", dict(device_profiles.guide("windows", "admin", "", "x")))
        self.assertEqual(device_profiles.find_mac('"0A-1B-2C-3D-4E-5F","x"'), "0a:1b:2c:3d:4e:5f")
        self.assertEqual(device_profiles.count_updates("x\nAGENTHUB_UPDATES=7\n"), 7)
        steps = dict(device_profiles.guide("debian", "pi", "ssh-ed25519 AAAAC3Nz agent-hub", "pi.local"))
        self.assertIn("ssh-ed25519 AAAAC3Nz agent-hub", steps["key"])
        self.assertIn("visudo -c", steps["sudoers"])
        self.assertEqual(steps["user"], 'sudo adduser --disabled-password --gecos "" pi && sudo chmod 700 /home/pi')   # no question on the device
        self.assertEqual(dict(device_profiles.guide("fedora", "pi", "", "x"))["user"], "sudo useradd -m pi && sudo chmod 700 /home/pi")
        self.assertEqual(dict(device_profiles.guide("alpine", "pi", "", "x"))["user"], "sudo adduser -D pi && sudo chmod 700 /home/pi")
        self.assertEqual(dict(device_profiles.guide("macos", "pi", "", "x"))["user"], "")
        self.assertIn("DPkg::Lock::Timeout", device_profiles.COMFORT_APT)          # waits for a device updating itself
        self.assertEqual(dict(device_profiles.guide("debian", "pi", "ssh-ed25519 AA; rm -rf /", "x"))["key"], "")   # no odd keys
        for family in device_profiles.FAMILIES:   # the command that shows the fingerprint to compare, for every system
            shown = dict(device_profiles.guide(family, "pi", "", "x"))["fingerprint"]
            self.assertIn("ssh-keygen -lf", shown)
            self.assertIn("ProgramData" if family == "windows" else "/etc/ssh", shown)
        for family in device_profiles.FAMILIES:   # every command of a button is in the sudoers rule
            for action in ("reboot", "poweroff", "updates_install"):
                command = device_profiles.command(family, action)
                if command and "{sudo}" in command and device_profiles.PROFILES[family]["sudo"]:
                    first = re.split(r" 2>| \||&&|;", command.split("{sudo}")[1])[0].strip()
                    self.assertIn(first, device_profiles.PROFILES[family]["sudo"], (family, action))

    # --- routes with the fake broker ----------------------------------------------------------------------------------------
    def ready(self, **kw):
        d = self.make(ssh_user="pi", key="the key", **kw)
        devices.trust_host(self.user.id, d.id, "ssh-ed25519 AAAA", "SHA256:abc", "192.168.1.5")
        devices.set_system(self.user.id, d.id, "debian", "Debian", True)
        return d

    def test_routes_answer_with_codes_and_never_return_the_secret(self):
        created = R.create_device(self.project.id, "Heater", "heater.local", "Garage", "topsecret", "other", "", user=self.user)
        self.assertTrue(created["ok"])
        bad = R.create_device(self.project.id, "", "heater.local", "", "", "other", "", user=self.user)
        self.assertEqual((bad.status_code, bad.body), (400, b'{"ok":false,"error":"name"}'))
        info = R.device_info(FakeRequest(), created["id"], user=self.user)["device"]
        self.assertTrue(info["has_key"])
        self.assertNotIn("topsecret", str(info))
        self.assertNotIn(self.stored(created["id"]), str(info))
        self.assertEqual(R.delete_device(created["id"] + 99, self.user).status_code, 404)

    def test_host_key_is_read_then_trusted_only_as_read(self):
        d = self.make()
        self.answers["hostkey"] = {"key": "ssh-ed25519 KEY", "fingerprint": "SHA256:good", "address": "192.168.1.5", "scope": "home"}
        answer = R.device_hostkey(d.id, user=self.user)
        self.assertEqual((answer["fingerprint"], answer["same"], answer["scope"]), ("SHA256:good", False, "home"))
        self.answers["hostkey"] = {"key": "ssh-ed25519 KEY", "fingerprint": "SHA256:good", "address": "192.168.1.5"}
        self.assertEqual(R.device_hostkey(d.id, user=self.user)["scope"], "internet")   # unknown counts as the careful case
        self.assertEqual(R.device_trust(d.id, "SHA256:evil", user=self.user).status_code, 400)
        self.assertTrue(R.device_trust(d.id, "SHA256:good", user=self.user)["ok"])
        d = devices.get(self.user.id, d.id)
        self.assertEqual((d.host_fp, d.pinned_ip, d.ip_hint), ("SHA256:good", "192.168.1.5", "192.168.1.5"))
        self.assertEqual(R.device_trust(d.id, "SHA256:good", user=self.user).status_code, 400)   # used once

    def test_test_keeps_the_system_and_keygen_shows_only_the_public_part(self):
        d = self.ready()
        self.answers["test"] = {"family": "debian", "name": "Raspberry Pi OS", "sudo": False}
        self.assertTrue(R.device_test(d.id, user=self.user)["ok"])
        self.assertEqual(devices.get(self.user.id, d.id).sudo_ok, False)
        sealed = vault.seal("PRIVATE")
        self.answers["keygen"] = {"sealed": sealed, "public": "ssh-ed25519 AAAAPUB agent-hub"}
        self.assertEqual(R.device_keygen(d.id, user=self.user)["public"], "ssh-ed25519 AAAAPUB agent-hub")
        self.assertEqual(self.stored(d.id), sealed)
        self.answers["keygen"] = {"sealed": "PLAINTEXT", "public": "ssh-ed25519 AAAA"}
        self.assertEqual(R.device_keygen(d.id, user=self.user).status_code, 400)           # never stores clear text

    def test_setup_key_hands_the_broker_a_box_and_stores_only_the_sealed_key(self):
        d = self.ready()
        box = '{"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}'
        sealed = vault.seal("PRIVATE")
        self.answers["setup_key"] = {"sealed": sealed, "public": "ssh-ed25519 AAAAPUB agent-hub"}
        answer = R.device_setup_key(d.id, box, user=self.user)
        self.assertEqual(answer, {"ok": True, "public": "ssh-ed25519 AAAAPUB agent-hub"})
        op, device, args = self.calls[-1]
        self.assertEqual((op, args), ("setup_key", {"wrapped": {"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}}))
        self.assertEqual(device["id"], d.id)                                      # the device as the broker gets it
        self.assertEqual(self.stored(d.id), sealed)
        self.assertEqual([(e.action, e.result) for e in devices.history(self.user.id, d.id)][0], ("setup_key", "ok"))   # newest first
        for junk in ("", "not json", "[]", '{"k": "x"}', '{"k": "a", "iv": "b", "c": 5}'):
            self.assertEqual(R.device_setup_key(d.id, junk, user=self.user).status_code, 400, junk)
        self.answers["setup_key"] = {"sealed": "PLAINTEXT", "public": "ssh-ed25519 AAAA"}
        self.assertEqual(R.device_setup_key(d.id, box, user=self.user).status_code, 400)    # never stores clear text
        self.answers["setup_key"] = broker.BrokerError("auth")
        self.assertEqual(R.device_setup_key(d.id, box, user=self.user).status_code, 400)
        self.assertEqual(self.stored(d.id), sealed)                                # a refused password changes nothing

    def test_comfort_goes_to_the_broker_with_a_box_only_when_sudo_asked_for_the_password(self):
        d = self.ready()
        box = '{"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}'
        self.answers["comfort"] = {"state": "running"}
        self.assertEqual(R.device_comfort(d.id, "", user=self.user), {"ok": True, "state": "running"})   # the device's job
        self.assertEqual(self.calls[-1][:1] + (self.calls[-1][2],), ("comfort", {"key": f"d{d.id}"}))   # no password asked for
        R.device_comfort(d.id, box, user=self.user)
        self.assertEqual(self.calls[-1][2], {"key": f"d{d.id}", "wrapped": {"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}})
        for junk in ("not json", "[]", '{"k": "x"}'):
            self.assertEqual(R.device_comfort(d.id, junk, user=self.user).status_code, 400, junk)
        self.answers["comfort"] = broker.BrokerError("sudo")
        refused = R.device_comfort(d.id, "", user=self.user)
        self.assertEqual((refused.status_code, refused.body), (400, b'{"ok":false,"error":"sudo"}'))   # the page asks for the password
        self.assertEqual(devices.history(self.user.id, d.id)[0].action, "comfort")

    def test_setup_key_can_ask_for_the_comfort_in_the_same_go(self):
        d = self.ready()
        box = '{"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}'
        self.answers["setup_key"] = {"sealed": vault.seal("PRIVATE"), "public": "ssh-ed25519 AAAAPUB agent-hub",
                                     "comfort": "running"}
        answer = R.device_setup_key(d.id, box, "1", user=self.user)
        self.assertEqual((self.calls[-1][2]["comfort"], self.calls[-1][2]["key"]), (True, f"d{d.id}"))
        self.assertEqual(answer["comfort"], "running")                    # the key is stored now, the packages follow as a job
        R.device_setup_key(d.id, box, "", user=self.user)
        self.assertNotIn("comfort", self.calls[-1][2])                                        # only asked for when wanted

    def test_the_tips_of_the_console_are_complete_in_both_languages(self):
        for lang in ("de", "en"):
            html = devicepage.dialogs(lang)
            self.assertIn('id="device-tips"', html)
            self.assertEqual(html.count("data-console-tips"), 2)                         # in the window and in the assistant
            for title, rows in devicepage.TIPS:
                self.assertIn(i18n.t(lang, title), html)
                for kind, label, text in rows:
                    self.assertIn(i18n.t(lang, text).replace("&", "&amp;"), html.replace("&#x27;", "'"), text)
                    self.assertEqual(kind in ("keys", "cmd", "note"), True)
        self.assertIn("<kbd>Strg</kbd>+<kbd>R</kbd>", devicepage.tips_view("de"))   # one chord, never broken across lines
        self.assertIn("<kbd>Ctrl</kbd>+<kbd>R</kbd>", devicepage.tips_view("en"))
        self.assertIn("<code>df -h</code>", devicepage.tips_view("de"))

    def test_the_ai_switch_follows_what_the_user_on_the_device_can_do(self):
        d = self.ready()
        up = lambda mode: devices.set_ai_shell(self.user.id, d.id, mode)
        self.assertEqual(up(1), "unknown")                                          # the test has not looked at the user yet
        self.assertEqual(up(0), "")                                                 # off always works
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="none")
        self.assertEqual((up(2), up(1)), ("plain", ""))
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 1)
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="wide")
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 0)               # wide rights need a new, plainer yes
        self.assertEqual((up(1), up(2)), ("wide", ""))
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="none")
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 2)               # fewer rights: the yes stays
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="root")
        self.assertEqual((devices.get(self.user.id, d.id).ai_shell, up(1), up(2)), (0, "root", "root"))   # never as root
        self.assertEqual((devices.set_ai_shell(self.user.id, d.id, 7), devices.set_ai_shell(self.user.id, 999, 1)), ("bad", "none"))

    def test_the_buttons_rule_counts_as_wide_unless_the_ai_may_use_the_buttons_without_asking(self):
        d = self.ready()
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="buttons")
        self.assertEqual(devices.get(self.user.id, d.id).risk, "wide")
        self.assertEqual(devices.set_ai_shell(self.user.id, d.id, 1), "wide")
        devices.set_ai(self.user.id, d.id, ["reboot"], False, direct=True)
        self.assertEqual(devices.get(self.user.id, d.id).risk, "none")
        self.assertEqual(devices.set_ai_shell(self.user.id, d.id, 1), "")
        self.assertTrue(devices.payload(self.user.id, d.id, "ai")["ai_direct"])
        self.assertFalse(devices.payload(self.user.id, d.id, "human")["ai_direct"])
        devices.set_ai(self.user.id, d.id, ["reboot"], False, direct=False)
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 0)             # without it the plain yes no longer fits
        self.assertEqual(R._info(devices.get(self.user.id, d.id), "de")["ai_risk"], "wide")

    def test_the_yes_for_the_ai_holds_for_one_access_only(self):
        d = self.ready()

        def on():
            devices.trust_host(self.user.id, d.id, "ssh-ed25519 AAAA", "SHA256:abc", "192.168.1.5")
            devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="none")
            self.assertEqual(devices.set_ai_shell(self.user.id, d.id, 1), "")

        def off():
            now = devices.get(self.user.id, d.id)
            return (now.ai_shell, now.ai_risk) == (0, "")
        on()
        devices.update(self.user.id, d.id, "Anders benannt", d.hostname, "andere Beschreibung", kind=d.kind)   # the access is the same
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 1)
        devices.set_login(self.user.id, d.id, d.ssh_user, d.ssh_port)                                            # saved unchanged
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 1)
        for change in (lambda: devices.set_login(self.user.id, d.id, "admin", 22),
                       lambda: devices.set_login(self.user.id, d.id, "admin", 2222),
                       lambda: devices.set_generated_key(self.user.id, d.id, vault.seal("NEW"), "ssh-ed25519 AAAAPUB agent-hub"),
                       lambda: devices.update(self.user.id, d.id, "x", "other.local", "d", kind=d.kind),
                       lambda: devices.forget_host(self.user.id, d.id)):
            on()
            change()
            self.assertTrue(off())

    def test_the_broker_hears_of_the_ai_shell_only_for_the_ai_and_the_switch(self):
        d = self.ready()
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="wide")
        devices.set_ai_shell(self.user.id, d.id, 2)
        mine = devices.payload(self.user.id, d.id, "human")
        self.assertEqual((mine["ai_shell"], mine["ai_shell_wide"]), (False, False))   # a human never needs it
        ai = devices.payload(self.user.id, d.id, "ai")
        self.assertEqual((ai["ai_shell"], ai["ai_shell_wide"]), (True, True))
        devices.set_ai_shell(self.user.id, d.id, 0)
        self.assertFalse(devices.payload(self.user.id, d.id, "ai")["ai_shell"])

    def test_switching_the_ai_on_needs_the_password_off_does_not(self):
        d = self.ready()
        devices.set_system(self.user.id, d.id, "debian", "Debian", True, ai_risk="none")
        self.assertEqual(R.device_ai_shell(FakeRequest(), d.id, "1", "nope", user=self.user).status_code, 403)
        self.assertEqual(devices.get(self.user.id, d.id).ai_shell, 0)
        self.assertTrue(R.device_ai_shell(FakeRequest(), d.id, "1", "Aaaa!pass12", user=self.user)["ok"])
        self.assertEqual(R.device_info(FakeRequest(), d.id, user=self.user)["device"]["ai_shell"], 1)
        self.assertTrue(R.device_ai_shell(FakeRequest(), d.id, "0", "", user=self.user)["ok"])
        self.assertEqual(R.device_ai_shell(FakeRequest(), d.id, "2", "Aaaa!pass12", user=self.user).status_code, 400)   # plain user: no "wide" yes
        self.assertEqual(R.device_ai_shell(FakeRequest(), d.id, "9", "Aaaa!pass12", user=self.user).status_code, 400)
        self.assertEqual([e.result for e in devices.history(self.user.id, d.id) if e.action == "ai_shell"], ["off", "on"])

    def test_the_buttons_need_no_password(self):
        d = self.ready()
        self.assertTrue(R.device_action(FakeRequest(), d.id, "reboot", "", user=self.user)["ok"])
        self.assertTrue(R.device_action(FakeRequest(), d.id, "update", "", user=self.user)["ok"])
        self.assertEqual(self.calls[-1][2]["action"], "updates_check")
        devices.set_updates(self.user.id, d.id, found=3)
        self.assertEqual(R.device_action(FakeRequest(), d.id, "update", "", user=self.user)["action"], "updates_install")
        self.assertEqual(R.device_action(FakeRequest(), d.id, "toast", "", user=self.user).status_code, 400)

    def test_state_takes_a_finished_job_over_once(self):
        d = self.ready()
        self.answers["online"] = {"online": True}
        self.answers["job"] = {"state": "done", "action": "updates_check", "result": {"count": 4}, "started": 10, "finished": 20}
        state = R.device_state(d.id, user=self.user)
        self.assertEqual((state["online"], state["updates"]), (True, 4))
        R.device_state(d.id, user=self.user)
        self.assertEqual(len(devices.history(self.user.id, d.id)), 1)                    # logged once

    def test_shell_files_and_logs_need_the_grant(self):
        d = self.ready()
        self.answers["logs"] = {"text": "boot ok"}
        self.answers["ls"] = {"path": "/home/pi", "entries": []}
        denied = R.device_logs(FakeRequest(), d.id, "journal", user=self.user)
        self.assertEqual((denied.status_code, denied.body), (403, b'{"ok":false,"error":"grant"}'))
        self.assertEqual(R.device_granted(FakeRequest(), d.id, user=self.user), {"ok": True, "granted": False})   # the assistant asks first
        self.assertEqual(R.device_grant(FakeRequest(), d.id, "nope", user=self.user).status_code, 403)
        self.assertTrue(R.device_grant(FakeRequest(), d.id, "Aaaa!pass12", user=self.user)["ok"])
        self.assertTrue(R.device_granted(FakeRequest(), d.id, user=self.user)["granted"])
        self.assertFalse(R.device_granted(FakeRequest("cookie-other"), d.id, user=self.user)["granted"])        # another login has none
        self.assertEqual(R.device_logs(FakeRequest(), d.id, "journal", user=self.user)["text"], "boot ok")
        self.assertEqual(R.device_files(FakeRequest(), d.id, "", user=self.user)["path"], "/home/pi")
        self.assertEqual(R.device_logs(FakeRequest("other-login"), d.id, "journal", user=self.user).status_code, 403)
        self.assertEqual(R.device_file_op(FakeRequest(), d.id, "chmod", user=self.user).status_code, 404)

    def test_reading_as_root_is_the_owners_one_switch_and_leaves_a_trail(self):
        d = self.ready()
        devices.set_system(self.user.id, d.id, "debian", "Debian", True)
        self.answers["ls"] = {"path": "/", "entries": []}
        self.answers["read"] = {"text": "secret"}
        admin = users.create_user("admin@example.com", "Aaaa!pass12", "admin")
        R.device_grant(FakeRequest(), d.id, "Aaaa!pass12", user=self.user)
        self.assertFalse(R.device_info(FakeRequest(), d.id, user=self.user)["device"]["root_read"])      # not the owner: no switch
        self.assertEqual(R.device_root(FakeRequest(), d.id, "1", "Aaaa!pass12", "", user=self.user).status_code, 403)
        with db.connect() as conn:
            conn.execute("UPDATE users SET role = 'owner' WHERE id = ?", (self.user.id,))
        owner = users.get_by_id(self.user.id)
        self.assertTrue(R.device_info(FakeRequest(), d.id, user=owner)["device"]["root_read"])
        self.assertEqual(R.device_files(FakeRequest(), d.id, "/", "1", user=owner).status_code, 403)     # not switched on
        self.assertEqual(R.device_root(FakeRequest(), d.id, "1", "wrong", "", user=owner).status_code, 403)
        self.assertNotIn("root", self.calls[-1][2] if self.calls else {})                 # nothing was tried
        self.assertFalse(R.device_info(FakeRequest(), d.id, user=owner)["device"]["root_on"])
        self.assertTrue(R.device_root(FakeRequest(), d.id, "1", "Aaaa!pass12", "", user=owner)["ok"])
        self.assertTrue(R.device_info(FakeRequest(), d.id, user=owner)["device"]["root_on"])   # a reopened window finds it on
        self.assertFalse(R.device_info(FakeRequest("other"), d.id, user=owner)["device"]["root_on"])
        self.calls.clear()
        R.device_files(FakeRequest(), d.id, "/", "1", user=owner)
        R.device_file_op(FakeRequest(), d.id, "read", "/etc/shadow", "", "", "1", user=owner)
        self.assertEqual([(c[0], c[2].get("root")) for c in self.calls], [("ls", True), ("read", True)])
        R.device_files(FakeRequest(), d.id, "/", "", user=owner)                          # without the mark: as before
        R.device_file_op(FakeRequest(), d.id, "write", "/x", "", "t", "1", user=owner)    # writing never goes as root
        R.device_file_op(FakeRequest(), d.id, "delete", "/x", "", "", "1", user=owner)
        self.assertEqual([c[2].get("root") for c in self.calls[2:]], [None, None, None])
        trail = [(h.action, h.result) for h in devices.history(owner.id, d.id)]
        self.assertTrue({("file_root", "on"), ("file_root", "ls"), ("file_root", "read")} <= set(trail), trail)
        self.assertEqual(R.device_files(FakeRequest("other"), d.id, "/", "1", user=owner).status_code, 403)   # another login
        R.device_grant(FakeRequest(), d.id, "Aaaa!pass12", user=owner)                    # a new grant starts without root
        self.assertEqual(R.device_files(FakeRequest(), d.id, "/", "1", user=owner).status_code, 403)
        self.assertEqual(admin.role, "admin")

    def test_the_shell_socket_checks_the_origin(self):
        os.environ["HUB_BASE_URL"] = "https://hub.example.com"
        try:
            self.assertTrue(R._origin_ok("https://hub.example.com", "x"))
            self.assertFalse(R._origin_ok("https://evil.example.com", "hub.example.com"))
            self.assertFalse(R._origin_ok(None, "hub.example.com"))
        finally:
            os.environ.pop("HUB_BASE_URL")
        self.assertTrue(R._origin_ok("http://127.0.0.1:8000", "127.0.0.1:8000"))

    def test_the_tile_shows_led_buttons_picture_and_the_suggested_address(self):
        d = self.ready()
        devices.set_ip_hint(self.user.id, d.id, "192.168.1.5")
        html = devicepage.tile("de", devices.list_devices(self.user.id, self.project.id))
        self.assertIn('class="dev-led"', html)
        self.assertIn('data-btn="power"', html)
        self.assertNotIn('192.168.1.5', html)                                   # no IP in the row
        plain = self.make("Plain", "plain.local")
        self.assertIn("disabled", devicepage.row("de", devices.get(self.user.id, plain.id)))   # nothing before setup
        self.assertIn("Dieser Name ist schon vergeben, auch in anderer Schreibweise.", devicepage.dialogs("de"))
        self.assertIn('id="device-wizard"', devicepage.dialogs("en"))

    def test_login_secret_and_mac_on_their_own(self):
        d = self.make()
        self.assertTrue(R.device_login(d.id, "pi", "2222", "DC-A6-32-01-02-03", user=self.user)["ok"])
        d = devices.get(self.user.id, d.id)
        self.assertEqual((d.ssh_user, d.ssh_port, d.mac), ("pi", 2222, "dc:a6:32:01:02:03"))
        self.assertEqual(R.device_login(d.id, "a b", "22", None, user=self.user).status_code, 400)
        self.assertEqual(R.device_login(d.id, "pi", "22", "nope", user=self.user).status_code, 400)
        import json
        box = json.dumps({"k": "wrapped-key", "iv": "iv", "c": "ciphertext"})   # what the browser sends (end to end)
        self.answers["reseal"] = {"sealed": vault.seal("pw!")}                   # the broker opens and seals it
        self.assertTrue(R.device_secret(d.id, "password", box, "", user=self.user)["ok"])
        self.assertEqual(self.calls[-1][2], {"wrapped": json.loads(box), "kind": "password"})
        self.assertEqual(self.opened(self.stored(d.id, "pass_enc")), "pw!")
        self.assertTrue(devices.get(self.user.id, d.id).has_password)
        self.assertEqual(R.device_secret(d.id, "password", "plain text", "", user=self.user).status_code, 400)   # never clear
        self.answers["reseal"] = {"sealed": "not sealed"}
        self.assertEqual(R.device_secret(d.id, "key", box, "", user=self.user).status_code, 400)
        self.assertTrue(R.device_secret(d.id, "password", "", "1", user=self.user)["ok"])
        self.assertEqual(self.stored(d.id, "pass_enc"), "")
        self.assertNotIn("pw!", str(R.device_info(FakeRequest(), d.id, user=self.user)))

    def test_a_dropped_picture_must_really_be_one(self):
        import base64
        d = self.make()
        jpeg = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"x" * 40).decode()
        self.assertTrue(R.device_picture(d.id, jpeg, user=self.user)["ok"])
        self.assertIn('<img class="dev-picture"', devicepage.row("de", devices.get(self.user.id, d.id)))
        fake = "data:image/png;base64," + base64.b64encode(b"<script>alert(1)</script>").decode()
        for bad in (fake, "javascript:alert(1)", "data:image/svg+xml;base64,PHN2Zz4=", jpeg + "x" * devices.MAX_PICTURE):
            self.assertEqual(R.device_picture(d.id, bad, user=self.user).status_code, 400)
        self.assertTrue(R.device_picture(d.id, "", user=self.user)["ok"])
        self.assertEqual(devices.get(self.user.id, d.id).picture, "")

    def test_the_ai_picks_a_pictogram_only_from_the_set(self):
        d = self.make("Küche", kind="raspberry_pi")
        with db.connect() as conn:
            self.assertTrue(devices.set_icon_ai(conn, self.project.id, "küche", "dev_display"))
            self.assertFalse(devices.set_icon_ai(conn, self.project.id, "Küche", "evil\"><script>"))
        self.assertEqual(devices.get(self.user.id, d.id).icon, "dev_display")

    def test_the_manager_only_asks_and_the_user_decides(self):
        d = self.ready()
        with db.connect() as conn:   # not allowed yet: dropped
            self.assertFalse(devices.request_action(conn, self.user.id, self.project.id, "Roadster", "reboot", "x"))
        devices.set_ai(self.user.id, d.id, ["reboot"], False)
        with db.connect() as conn:
            self.assertTrue(devices.request_action(conn, self.user.id, self.project.id, "roadster", "reboot", "Kernel update"))
            self.assertFalse(devices.request_action(conn, self.user.id, self.project.id, "Roadster", "reboot", "again"))
            self.assertFalse(devices.request_action(conn, self.user.id, self.project.id, "Roadster", "poweroff", "x"))
        asks = devices.open_requests(self.user.id, self.project.id)
        self.assertEqual([(a.device, a.action, a.reason) for a in asks], [("Roadster", "reboot", "Kernel update")])
        self.assertTrue(R.device_request(asks[0].id, "yes", user=self.user)["started"])
        self.assertEqual(self.calls[-1][0], "start")
        self.assertEqual(devices.open_requests(self.user.id, self.project.id), [])
        self.assertEqual(R.device_request(asks[0].id, "yes", user=self.user).status_code, 404)   # once only

    def test_without_asking_the_request_starts_at_once(self):
        d = self.ready()
        devices.set_ai(self.user.id, d.id, ["reboot"], False, direct=True)
        with db.connect() as conn:
            asked = devices.request_action(conn, self.user.id, self.project.id, "Roadster", "reboot", "Kernel update")
        other = users.create_user("b@example.com", "Bbbb!pass12")
        devices.run_direct(other.id, [asked])                                    # not his: nothing happens
        self.assertEqual(self.calls, [])
        devices.run_direct(self.user.id, [asked])
        self.assertEqual((self.calls[-1][0], self.calls[-1][2]["action"]), ("start", "reboot"))
        self.assertEqual(devices.open_requests(self.user.id, self.project.id), [])
        devices.run_direct(self.user.id, [asked])                                # once only
        self.assertEqual(len(self.calls), 1)

    def test_the_manager_answer_creates_the_request(self):
        d = self.ready()
        devices.set_ai(self.user.id, d.id, ["updates_check"], False)
        from app import claude_link
        claude_link.begin(self.user.id)
        claude_link.complete(self.user.id, True)
        chat.send(self.user.id, self.project.id, "Gibt es Updates?")
        job = chat.claim_next()
        self.assertIn("you may ask for: updates_check", job.prompt)
        chat.finish(job.chat_id, True, 'Ich frage nach. <device name="Roadster" action="updates_check">Lange nicht geprüft</device>')
        self.assertEqual([a.action for a in devices.open_requests(self.user.id, self.project.id)], ["updates_check"])
        self.assertNotIn("<device", chat.list_messages(self.user.id, self.project.id)[0].answer)

    def test_switching_on_needs_a_mac_and_the_home_network(self):
        d = self.ready()
        self.assertEqual(R.device_action(FakeRequest(), d.id, "wake", "", user=self.user).status_code, 400)   # no MAC
        devices.set_login(self.user.id, d.id, "pi", 22, "dc:a6:32:01:02:03")
        self.assertEqual(R.device_action(FakeRequest(), d.id, "wake", "", user=self.user).status_code, 400)   # not the owner's network
        with db.connect() as conn:
            conn.execute("UPDATE users SET role = 'owner' WHERE id = ?", (self.user.id,))
        self.assertEqual(R.device_action(FakeRequest(), d.id, "wake", "", user=self.user)["action"], "wake")
        self.assertEqual(devices.claim_wake(), "dc:a6:32:01:02:03")
        self.assertIsNone(devices.claim_wake())                                   # handed out once


class FakeSocket:
    """The browser's side of the shell WebSocket: what it says, what it is sent, how it was closed."""
    def __init__(self, token, messages):
        self.cookies = {COOKIE_NAME: token}
        self.headers = {"origin": "http://hub.test", "host": "hub.test"}
        self.query_params = {"cols": "80", "rows": "24"}
        self.messages, self.sent, self.closed, self.done = list(messages), [], None, asyncio.Event()

    async def accept(self):
        pass

    async def receive_text(self):
        if self.messages:
            return self.messages.pop(0)
        self.done.set()
        await asyncio.sleep(0.3)
        raise WebSocketDisconnect()

    async def send_text(self, text):
        self.sent.append(("text", json.loads(text)))

    async def send_bytes(self, data):
        self.sent.append(("bytes", data))

    async def close(self, code=1000):
        self.closed = code


class FakeLines:
    """The broker's side: lines the web service writes to it."""
    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(json.loads(data))

    async def drain(self):
        pass

    def close(self):
        pass


class ShellRelayTest(unittest.TestCase):
    """The shell WebSocket (routes/devices.py device_shell): the first frame says end to end or plain; end to end the web
    service passes frames on without looking inside and ignores anything in the clear."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.saved = os.environ.get("HUB_VAULT_PUBLIC")
        os.environ["HUB_VAULT_PUBLIC"] = str(pyrage.x25519.Identity.generate().to_public())
        self.user = users.create_user("a@example.com", "Aaaa!pass12")
        project = projects.create_project(self.user.id, "Project")
        self.device = devices.create(self.user.id, project.id, "Roadster", "roadster.local", "Car", "", ssh_user="pi")
        self.token = users.create_session(self.user.id)
        R._grants[(R._session_key(self.token), self.device.id)] = time.time() + 600
        self.saved_open = broker.open_shell

    def tearDown(self):
        broker.open_shell = self.saved_open
        if self.saved is None:
            os.environ.pop("HUB_VAULT_PUBLIC", None)
        else:
            os.environ["HUB_VAULT_PUBLIC"] = self.saved
        self.tmp.cleanup()

    def run_shell(self, messages, device_lines=()):
        opened, writer = [], FakeLines()

        async def go():
            reader = asyncio.StreamReader()
            for line in device_lines:
                reader.feed_data(json.dumps(line).encode() + b"\n")

            async def fake_open(payload, cols, rows, wrapped=None):
                opened.append(wrapped)
                return reader, writer
            broker.open_shell = fake_open
            sock = FakeSocket(self.token, messages)

            async def end_of_device():
                await sock.done.wait()
                reader.feed_eof()
            task = asyncio.ensure_future(end_of_device())
            await R.device_shell(sock, self.device.id)
            task.cancel()
            return sock
        sock = asyncio.run(go())
        return sock, opened, writer.lines

    def test_end_to_end_the_service_passes_frames_on_and_ignores_the_clear(self):
        box = {"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}
        sock, opened, lines = self.run_shell(
            [json.dumps({"seal": box}), json.dumps({"e": "AAAA"}), json.dumps({"in": "rm -rf /\r"}), json.dumps({"size": [100, 30]})],
            [{"e": base64.b64encode(b"cipher").decode()}])
        self.assertEqual(opened, [box])                                      # the broker got the sealed key, nobody else read it
        self.assertEqual(lines, [{"e": "AAAA"}])                              # the frame as it came, nothing in the clear went on
        self.assertIn(("bytes", b"cipher"), sock.sent)                        # the broker's frame as it came

    def test_a_plain_page_still_works_until_the_hub_answers_on_https_only(self):
        sock, opened, lines = self.run_shell([json.dumps({"plain": True}), json.dumps({"in": "ls\r"}), json.dumps({"size": [90, 20]})],
                                             [{"out": base64.b64encode(b"hi").decode()}])
        self.assertEqual(opened, [None])
        self.assertEqual(lines, [{"in": base64.b64encode(b"ls\r").decode()}, {"size": [90, 20]}])
        self.assertIn(("bytes", b"hi"), sock.sent)

    def test_a_first_frame_that_says_nothing_clear_ends_it(self):
        for first in ("not json", "[]", json.dumps({"hello": 1}), json.dumps({"seal": {"k": 1}}), json.dumps({"plain": "yes"})):
            sock, opened, lines = self.run_shell([first])
            self.assertEqual((opened, lines), ([], []), first)               # the broker is never asked
            self.assertEqual(sock.sent[0][0], "text", first)                  # the page is told

    def test_the_heartbeat_keeps_the_grant_and_goes_nowhere(self):
        key = (R._session_key(self.token), self.device.id)
        R._grants[key] = time.time() + 5
        box = {"k": "a2V5", "iv": "aXY=", "c": "Y2lwaGVy"}
        sock, opened, lines = self.run_shell([json.dumps({"seal": box}), json.dumps({"ping": 1}), json.dumps({"e": "AAAA"})])
        self.assertEqual(lines, [{"e": "AAAA"}])                              # the heartbeat never reaches the device
        self.assertGreater(R._grants[key], time.time() + R.GRANT_SECONDS - 60)

    def test_a_grant_lives_while_it_is_used(self):
        key = (R._session_key(self.token), self.device.id)
        cookies = {COOKIE_NAME: self.token}
        R._grants[key] = time.time() + 5
        self.assertTrue(R._granted(cookies, self.device.id))
        self.assertGreater(R._grants[key], time.time() + R.GRANT_SECONDS - 60)   # a use renews it
        R._grants[key] = time.time() - 1
        self.assertFalse(R._granted(cookies, self.device.id))                    # unused too long: the password again

    def test_without_the_grant_there_is_no_shell(self):
        R._grants.clear()
        sock, opened, lines = self.run_shell([json.dumps({"plain": True})])
        self.assertEqual((sock.closed, opened), (4403, []))


if __name__ == "__main__":
    unittest.main()
