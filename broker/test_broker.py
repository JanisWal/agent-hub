"""The broker (broker.py) against a real SSH server made with asyncssh in the test: host key, login with key and
password, the system test, actions as jobs, logs, files over SFTP, the shell, and the rules (targets, origin, token).
Runs in the broker image: python -m unittest broker.test_broker"""
import asyncio
import base64
import hmac
import json
import os
import shlex
import subprocess
import tempfile
import time
import unittest

import asyncssh
import pyrage

from . import broker as B

OS_RELEASE = 'Linux\nPRETTY_NAME="Debian GNU/Linux 13"\nID=debian\n'
ALPINE = 'Linux\nPRETTY_NAME="Alpine Linux"\nID=alpine\n'
SETTINGS = {"os": OS_RELEASE, "uid": "1000", "sudo_n_refuses": False, "sudo_s_refuses": False, "groups": "pi sudo", "sudo_all": False}   # what the fake device is like, per test


class FakeServer(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "pi" and password == "pw"


class FileKeyServer(FakeServer):
    """Like a real sshd: a key logs in when its line is in <root>/.ssh/authorized_keys (what setup_key writes)."""
    root = ""
    reject_keys = False

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        if self.reject_keys:
            return False
        try:
            lines = open(os.path.join(self.root, ".ssh", "authorized_keys"), "rb").read().splitlines()
        except FileNotFoundError:
            return False
        mine = key.export_public_key("openssh").decode().strip().encode()
        return any(line.split(b" ")[:2] == mine.split(b" ")[:2] for line in lines)


async def really(process: asyncssh.SSHServerProcess, command: str) -> None:
    """Run a command of the AI for real, here, as sshd would: in a session of its own, output as it comes."""
    proc = await asyncio.create_subprocess_shell(command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                 stdin=asyncio.subprocess.DEVNULL, start_new_session=True)

    async def pump(source, target):
        while True:
            data = await source.read(65536)
            if not data:
                return
            target.write(data.decode("utf-8", "replace"))
            await target.drain()

    try:
        await asyncio.gather(pump(proc.stdout, process.stdout), pump(proc.stderr, process.stderr))
        process.exit(await proc.wait())
    except (OSError, asyncssh.Error):
        pass


async def handle(process: asyncssh.SSHServerProcess):
    command = process.command or ""
    COMMANDS.append(command)
    if command.startswith("exec sh -c ") or command.startswith("kill -KILL"):   # the AI's commands, and ending them
        await really(process, command)
        return
    if command is None or command == "" or command.startswith("sh -c 'if [ -r"):   # the console: the hub's own command is a shell too
        process.stdout.write("$ ")
        data = (await process.stdin.readline()).strip()   # the server's line editor gives whole lines
        process.stdout.write(f"got:{data}")
        process.exit(0)
        return
    if command.startswith("uname"):
        process.stdout.write(SETTINGS["os"])
    elif command == "id -u":
        process.stdout.write(SETTINGS["uid"] + "\n")
    elif command == "id -nG":
        process.stdout.write(SETTINGS["groups"] + "\n")
    elif "sudo -n -l" in command:
        if not (SETTINGS["sudo_all"] or SETTINGS.get("sudo_rule") or SETTINGS.get("sudo_other")):
            process.stderr.write("sudo: a password is required\n")
            process.exit(1)
            return
        process.stdout.write("Matching Defaults entries for pi on box:\n    env_reset, secure_path=/usr/bin\n\n"
                             "User pi may run the following commands on box:\n    (ALL : ALL) ALL\n")
        if SETTINGS["sudo_all"]:
            process.stdout.write("    (ALL) NOPASSWD: ALL\n")
        if SETTINGS.get("sudo_rule"):
            rule = B.profiles.sudoers("debian", "pi").split("ALL=", 1)[1]
            process.stdout.write(f"    {rule}\n")
        if SETTINGS.get("sudo_other"):
            process.stdout.write("    (root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/tee\n")
    elif command == "sudo -n /usr/bin/true":
        process.exit(0 if SETTINGS["sudo_all"] else 1)
        return
    elif command.startswith("echo "):
        process.stdout.write(command[5:] + "\n")
    elif command.startswith("sudo -n") and SETTINGS["sudo_n_refuses"]:
        process.stderr.write("sudo: a password is required\n")
        process.exit(1)
        return
    elif "updates" in command or "upgradable" in command:
        process.stdout.write("AGENTHUB_UPDATES=3\n")
    elif "/sys/class/net" in command:
        process.stdout.write("dc:a6:32:01:02:03\n")
    elif "journalctl" in command:
        process.stdout.write("boot ok\n")
    elif command.startswith("sudo -S"):
        password = (await process.stdin.readline()).strip()
        if password != "pw":                                 # what sudo says to a wrong password
            process.stderr.write("Sorry, try again.\nsudo: 1 incorrect password attempt\n")
            process.exit(1)
            return
        if SETTINGS["sudo_s_refuses"]:
            process.stderr.write("Sorry, user u is not allowed to execute '/usr/bin/apt-get' as root on test.\n")
            process.exit(1)
            return
    process.exit(0)


COMMANDS: list[str] = []


class BrokerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.identity = pyrage.x25519.Identity.generate()
        os.environ["HUB_VAULT_IDENTITY"] = str(self.identity)
        os.environ["HUB_BROKER_TOKEN"] = "token-1"
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        self.client_key = asyncssh.generate_private_key("ssh-ed25519")
        authorized = asyncssh.import_authorized_keys(self.client_key.export_public_key().decode())
        root = self.tmp.name
        self.server = await asyncssh.create_server(
            FakeServer, "127.0.0.1", 0, server_host_keys=[self.host_key], authorized_client_keys=authorized,
            process_factory=handle, sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=root))
        self.port = self.server.sockets[0].getsockname()[1]
        self.saved_allowed = B.allowed
        B.allowed = lambda address, lan_ok, networks=None, ts_ip="": True    # the test server is on loopback
        COMMANDS.clear()
        B.JOBS.clear()
        SETTINGS.update(os=OS_RELEASE, uid="1000", sudo_n_refuses=False, sudo_s_refuses=False, groups="pi sudo", sudo_all=False, sudo_rule=False, sudo_other=False)
        B._ai_busy.clear()

    async def asyncTearDown(self):
        B.allowed = self.saved_allowed
        self.server.close()
        self.tmp.cleanup()

    def device(self, **kw):
        d = {"id": 1, "host": "127.0.0.1", "ip": "127.0.0.1", "port": self.port, "user": "pi", "auth": "key",
             "secret": B.seal(self.client_key.export_private_key().decode()),
             "host_key": self.host_key.export_public_key().decode(), "pinned_ip": "", "lan_ok": True,
             "family": "debian", "ai_password": False}
        d.update(kw)
        return d

    async def ask(self, op, device=None, origin="human", token="token-1", follow=(), **args):
        """One request through the real server loop; returns all answer lines."""
        server = await asyncio.start_server(B.handle, "127.0.0.1", 0, limit=B.MAX_LINE + 1024)
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=B.MAX_LINE + 1024)
        writer.write(json.dumps({"token": token, "op": op, "device": device or {}, "origin": origin,
                                 "args": args}).encode() + b"\n")
        for line in follow:
            writer.write(json.dumps(line).encode() + b"\n")
        await writer.drain()
        lines = []
        while True:
            line = await asyncio.wait_for(reader.readline(), 20)
            if not line:
                break
            lines.append(json.loads(line))
        writer.close()
        server.close()
        return lines

    async def test_the_token_is_needed(self):
        self.assertEqual((await self.ask("online", self.device(), token="wrong"))[0], {"ok": False, "error": "token"})

    async def test_hostkey_reads_the_key_without_login(self):
        answer = (await self.ask("hostkey", self.device(host_key="")))[0]
        self.assertTrue(answer["ok"])
        self.assertEqual(answer["fingerprint"], self.host_key.get_fingerprint("sha256"))
        self.assertEqual(answer["scope"], "home")                  # the test server is on a private address
        self.assertEqual(COMMANDS, [])

    async def test_no_connection_without_or_with_a_wrong_host_key(self):
        self.assertEqual((await self.ask("test", self.device(host_key="")))[0]["error"], "host_key_unknown")
        other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
        self.assertEqual((await self.ask("test", self.device(host_key=other)))[0]["error"], "host_key_changed")

    async def test_the_test_finds_the_system_with_a_key_and_with_a_password(self):
        answer = (await self.ask("test", self.device()))[0]
        self.assertEqual((answer["family"], answer["name"], answer["sudo"], answer["mac"]),
                         ("debian", "Debian GNU/Linux 13", True, "dc:a6:32:01:02:03"))
        answer = (await self.ask("test", self.device(secret="", password=B.seal("pw"))))[0]
        self.assertTrue(answer["ok"])
        self.assertTrue(any(c.startswith("sudo -S -p ''") for c in COMMANDS))     # the password goes on stdin
        self.assertEqual((await self.ask("test", self.device(secret="", password=B.seal("bad"))))[0]["error"], "auth")

    async def test_guessing_logins_at_one_address_stops_and_stops_for_everybody(self):
        B._TRIES.clear()
        bad = self.device(secret="", password=B.seal("wrong"))
        for _ in range(B.BAD_LOGINS[0]):
            self.assertEqual((await self.ask("test", bad))[0]["error"], "auth")
        self.assertEqual((await self.ask("test", bad))[0]["error"], "too_many")                 # no further guess is made
        self.assertEqual((await self.ask("test", self.device(id=2)))[0]["error"], "too_many")  # also not with the right key
        other = self.device(port=self.port + 1)                                                  # another port is another place
        self.assertEqual((await self.ask("test", other))[0]["error"], "refused")
        B._TRIES.clear()
        self.assertTrue((await self.ask("test", self.device()))[0]["ok"])

    async def test_reading_host_keys_is_limited_for_each_user(self):
        B._TRIES.clear()
        for _ in range(B.PROBES[0]):
            self.assertTrue((await self.ask("hostkey", self.device(host_key="", user_id=7)))[0]["ok"])
        self.assertEqual((await self.ask("hostkey", self.device(host_key="", user_id=7)))[0]["error"], "too_many")
        self.assertTrue((await self.ask("hostkey", self.device(host_key="", user_id=8)))[0]["ok"])   # somebody else may
        B._TRIES.clear()

    async def test_an_action_runs_as_a_job_with_the_profile_command(self):
        self.assertTrue((await self.ask("start", self.device(), action="updates_check", key="d1"))[0]["ok"])
        for _ in range(50):
            job = (await self.ask("job", key="d1"))[0]
            if job["state"] != "running":
                break
            await asyncio.sleep(0.1)
        self.assertEqual((job["state"], job["result"]), ("done", {"count": 3}))
        self.assertTrue(any(c.startswith("sudo -n /usr/bin/apt-get update -qq") for c in COMMANDS))
        self.assertEqual((await self.ask("start", self.device(), action="rm -rf /", key="d1"))[0]["error"], "bad")

    async def test_the_ai_never_gets_shell_files_logs_or_a_password(self):
        for op in ("shell", "ls", "get", "logs", "keygen", "test"):
            self.assertEqual((await self.ask(op, self.device(), origin="ai"))[0]["error"], "not_allowed", op)
        device = self.device(secret="", password=B.seal("pw"))
        self.assertEqual((await self.ask("start", device, origin="ai", action="reboot", key="d2"))[0]["error"], "not_allowed")
        device["ai_password"] = True
        self.assertTrue((await self.ask("start", device, origin="ai", action="reboot", key="d2"))[0]["ok"])

    async def test_logs_files_and_shell(self):
        self.assertEqual((await self.ask("logs", self.device(), source="journal"))[0]["text"], "boot ok\n")
        self.assertTrue((await self.ask("write", self.device(), path="/note.txt", text="hello"))[0]["ok"])
        listing = (await self.ask("ls", self.device(), path="/"))[0]
        self.assertIn({"name": "note.txt", "kind": "file", "size": 5}, [{k: e[k] for k in ("name", "kind", "size")} for e in listing["entries"]])
        self.assertEqual((await self.ask("read", self.device(), path="/note.txt"))[0]["text"], "hello")
        lines = await self.ask("get", self.device(), path="/note.txt")
        self.assertEqual(base64.b64decode(lines[1]["data"]), b"hello")
        data = base64.b64encode(b"abc").decode()
        put = await self.ask("put", self.device(), path="/up.bin", size=3, follow=({"data": data}, {"end": True}))
        self.assertEqual(put[-1], {"ok": True, "size": 3})
        self.assertTrue((await self.ask("mkdir", self.device(), path="/d"))[0]["ok"])
        self.assertTrue((await self.ask("mkdir", self.device(), path="/full"))[0]["ok"])
        self.assertTrue((await self.ask("mkdir", self.device(), path="/full/inner"))[0]["ok"])
        marks = {e["name"]: e.get("sub") for e in (await self.ask("ls", self.device(), path="/"))[0]["entries"] if e["kind"] == "dir"}
        self.assertEqual((marks["d"], marks["full"]), (False, True))    # an arrow only where a folder holds folders
        self.assertTrue((await self.ask("delete", self.device(), path="/full/inner"))[0]["ok"])
        self.assertTrue((await self.ask("delete", self.device(), path="/full"))[0]["ok"])
        self.assertTrue((await self.ask("delete", self.device(), path="/d"))[0]["ok"])
        self.assertEqual((await self.ask("delete", self.device(), path="/nothing"))[0]["error"], "missing")
        shell = await self.ask("shell", self.device(), size=[80, 24],
                               follow=({"in": base64.b64encode(b"hello\r").decode()},))
        self.assertTrue(shell[0]["ok"])
        out = b"".join(base64.b64decode(m["out"]) for m in shell if "out" in m)
        self.assertIn(b"got:hello", out)
        self.assertIn("exit", shell[-1])

    async def test_end_to_end_from_the_browser(self):
        """What the browser does with WebCrypto: AES-GCM for the secret, its key wrapped with RSA-OAEP SHA-256."""
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        spki = (await self.ask("browser_key"))[0]["spki"]
        public = serialization.load_der_public_key(base64.b64decode(spki))
        def wrap(text):
            aes, iv = AESGCM.generate_key(bit_length=256), os.urandom(12)
            k = public.encrypt(aes, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
            c = AESGCM(aes).encrypt(iv, text.encode(), None)
            return {"k": base64.b64encode(k).decode(), "iv": base64.b64encode(iv).decode(), "c": base64.b64encode(c).decode()}
        sealed = (await self.ask("reseal", wrapped=wrap("geheim!"), kind="password"))[0]["sealed"]
        self.assertEqual(B.unseal(sealed), "geheim!")
        key = self.client_key.export_private_key().decode()
        self.assertEqual(B.unseal((await self.ask("reseal", wrapped=wrap(key), kind="key"))[0]["sealed"]).strip(), key.strip())
        self.assertEqual((await self.ask("reseal", wrapped=wrap("not a key"), kind="key"))[0]["error"], "secret")
        broken = wrap("x"); broken["c"] = base64.b64encode(b"tampered").decode()
        self.assertEqual((await self.ask("reseal", wrapped=broken, kind="password"))[0]["error"], "secret")
        self.assertEqual((await self.ask("reseal", origin="ai", wrapped=wrap("x"), kind="password"))[0]["error"], "not_allowed")

    async def setup_server(self, reject=False):
        """A server with the password of the test device and keys from authorized_keys; closed in tearDown."""
        class Server(FileKeyServer):
            root = self.tmp.name
            reject_keys = reject
        self.setup_srv = await asyncssh.create_server(
            Server, "127.0.0.1", 0, server_host_keys=[self.host_key], process_factory=handle,
            sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=self.tmp.name))
        self.addAsyncCleanup(self._close_setup)
        return self.setup_srv.sockets[0].getsockname()[1]

    async def _close_setup(self):
        self.setup_srv.close()

    async def wrapped(self, text):
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        spki = (await self.ask("browser_key"))[0]["spki"]
        public = serialization.load_der_public_key(base64.b64decode(spki))
        aes, iv = AESGCM.generate_key(bit_length=256), os.urandom(12)
        k = public.encrypt(aes, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
        c = AESGCM(aes).encrypt(iv, text.encode(), None)
        return {"k": base64.b64encode(k).decode(), "iv": base64.b64encode(iv).decode(), "c": base64.b64encode(c).decode()}

    async def test_setup_key_puts_a_new_key_on_the_device_and_keeps_no_password(self):
        port = await self.setup_server()
        device = self.device(port=port, secret="", password="")
        answer = (await self.ask("setup_key", device, wrapped=await self.wrapped("pw")))[0]
        self.assertTrue(answer["ok"], answer)
        self.assertTrue(answer["public"].startswith("ssh-ed25519 "))
        self.assertIn("PRIVATE KEY", B.unseal(answer["sealed"]))
        listed = open(os.path.join(self.tmp.name, ".ssh", "authorized_keys")).read()
        self.assertEqual(listed, answer["public"] + "\n")                          # the line, nothing else
        self.assertNotIn("pw", json.dumps(answer).replace(answer["sealed"], ""))   # the password is nowhere in the answer
        again = (await self.ask("test", self.device(port=port, secret=answer["sealed"], password="")))[0]
        self.assertTrue(again["ok"], again)                                         # the new key logs in alone
        self.assertEqual(oct(os.stat(os.path.join(self.tmp.name, ".ssh", "authorized_keys")).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(os.path.join(self.tmp.name, ".ssh")).st_mode & 0o777), "0o700")

    async def test_setup_key_keeps_the_lines_that_are_already_there(self):
        port = await self.setup_server()
        os.makedirs(os.path.join(self.tmp.name, ".ssh"))
        path = os.path.join(self.tmp.name, ".ssh", "authorized_keys")
        open(path, "w").write("ssh-ed25519 AAAAold other@pc")                       # no newline at the end
        device = self.device(port=port, secret="", password="")
        answer = (await self.ask("setup_key", device, wrapped=await self.wrapped("pw")))[0]
        self.assertEqual(open(path).read(), "ssh-ed25519 AAAAold other@pc\n" + answer["public"] + "\n")

    async def test_setup_key_needs_the_right_password_a_trusted_host_and_a_human(self):
        port = await self.setup_server()
        device = self.device(port=port, secret="", password="")
        self.assertEqual((await self.ask("setup_key", device, wrapped=await self.wrapped("wrong")))[0]["error"], "auth")
        self.assertEqual((await self.ask("setup_key", self.device(port=port, host_key=""), wrapped=await self.wrapped("pw")))[0]["error"],
                         "host_key_unknown")                                        # no password to a host that was not checked
        self.assertEqual((await self.ask("setup_key", device, origin="ai", wrapped=await self.wrapped("pw")))[0]["error"], "not_allowed")
        self.assertEqual((await self.ask("setup_key", device, wrapped={"k": "x"}))[0]["error"], "secret")
        self.assertEqual((await self.ask("setup_key", device))[0]["error"], "bad")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, ".ssh")))        # nothing was written

    async def test_setup_key_takes_its_line_back_when_the_key_is_not_accepted(self):
        port = await self.setup_server(reject=True)
        device = self.device(port=port, secret="", password="")
        answer = (await self.ask("setup_key", device, wrapped=await self.wrapped("pw")))[0]
        self.assertEqual(answer["error"], "key_rejected")
        self.assertEqual(open(os.path.join(self.tmp.name, ".ssh", "authorized_keys")).read(), "")   # the device is as it was

    async def shell_session(self):
        """A session key as the browser makes it (sealed for the broker) and helpers for the frames both ways."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key = AESGCM.generate_key(bit_length=256)
        aes = AESGCM(key)
        wrapped = await self.wrapped(base64.b64encode(key).decode())

        def frame(n, data, direction=1):
            iv = direction.to_bytes(4, "big") + n.to_bytes(8, "big")
            return {"e": base64.b64encode(iv + aes.encrypt(iv, data, B.SHELL_AAD)).decode()}

        def output(lines):
            """What the device said: the frames opened in order (each must be the next counter, from the broker)."""
            plain, n = b"", 0
            for m in lines[1:]:
                self.assertNotIn("out", m)                               # nothing in the clear
                if "e" in m:
                    raw = base64.b64decode(m["e"])
                    iv = (2).to_bytes(4, "big") + n.to_bytes(8, "big")
                    self.assertEqual(raw[:12], iv)
                    plain += aes.decrypt(iv, raw[12:], B.SHELL_AAD)
                    n += 1
            return plain
        return wrapped, frame, output

    async def test_the_end_to_end_shell_carries_only_frames(self):
        wrapped, frame, output = await self.shell_session()
        send = lambda text: json.dumps({"in": text}).encode()
        lines = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped, follow=(frame(0, send("hello\r")),))
        self.assertTrue(lines[0]["ok"])
        self.assertIn(b"got:hello", output(lines))
        self.assertNotIn(b"got:hello", json.dumps(lines).encode())      # on the wire it is ciphertext

    async def test_the_end_to_end_shell_takes_the_size_inside_a_frame(self):
        wrapped, frame, output = await self.shell_session()
        lines = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped, follow=(
            frame(0, json.dumps({"size": [100, 30]}).encode()), frame(1, json.dumps({"in": "hello\r"}).encode())))
        self.assertIn(b"hello", output(lines))                  # the session went on after the size frame (counters 0, 1)

    async def test_the_end_to_end_shell_ends_on_a_replayed_forged_or_plain_frame(self):
        wrapped, frame, output = await self.shell_session()
        said = lambda text: json.dumps({"in": text}).encode()
        replay = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped,
                                follow=(frame(0, said("x")), frame(0, said("hello\r"))))      # the counter 0 twice
        self.assertNotIn(b"got:hello", output(replay))
        plain = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped,
                               follow=({"in": base64.b64encode(b"hello\r").decode()},))      # the web service types
        self.assertNotIn(b"got:hello", output(plain))
        forged = frame(0, said("hello\r"))
        raw = bytearray(base64.b64decode(forged["e"]))
        raw[-1] ^= 1
        tampered = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped,
                                  follow=({"e": base64.b64encode(bytes(raw)).decode()},))
        self.assertNotIn(b"got:hello", output(tampered))
        wrong_direction = await self.ask("shell", self.device(), size=[80, 24], wrapped=wrapped,
                                         follow=(frame(0, said("hello\r"), direction=2),))      # a frame of the other way
        self.assertNotIn(b"got:hello", output(wrong_direction))

    async def test_a_session_key_that_does_not_open_or_has_the_wrong_size_is_refused(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        short = await self.wrapped(base64.b64encode(b"x" * 16).decode())
        self.assertEqual((await self.ask("shell", self.device(), size=[80, 24], wrapped=short))[0]["error"], "secret")
        self.assertEqual((await self.ask("shell", self.device(), size=[80, 24], wrapped={"k": "x", "iv": "y", "c": "z"}))[0]["error"], "secret")
        self.assertEqual((await self.ask("shell", self.device(), size=[80, 24], wrapped="text"))[0]["error"], "bad")

    def zshrc(self):
        return open(os.path.join(self.tmp.name, ".config", "hub-console", ".zshrc")).read()

    async def finished(self, key="d1"):
        """The device's job once it is no longer running, as the answer of a call: ok, error and its result."""
        for _ in range(400):
            job = (await self.ask("job", None, key=key))[0]
            if job.get("state") != "running":
                break
            await asyncio.sleep(0.05)
        return {"ok": job.get("state") == "done", "error": job.get("error", ""), **(job.get("result") or {})}

    async def comfort(self, device, **args):
        """The comfortable console runs as a job (it can take minutes): started, then followed to its end."""
        B.JOBS.clear()
        started = (await self.ask("comfort", device, key="d1", **args))[0]
        if not started.get("ok"):
            return started
        self.assertEqual(started["state"], "running")
        return await self.finished()

    async def test_comfort_installs_the_helpers_and_writes_the_hub_s_own_zsh_folder(self):
        answer = await self.comfort(self.device(), wrapped=await self.wrapped("pw"))
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["packages"], ["zsh", "tmux", "zsh-autosuggestions", "zsh-syntax-highlighting", "fzf", "bash-completion"])
        installs = [c for c in COMMANDS if "apt-get " in c and " install " in c]
        self.assertEqual(len(installs), 6)                                           # each package on its own
        self.assertTrue(all(c.startswith("sudo -S -p ''") for c in installs))         # the password goes on stdin, never on the line
        self.assertFalse(any("pw" in c.split("apt-get")[0] for c in COMMANDS))
        for name in (".zshenv", ".zprofile", ".zshrc", "tmux.conf", "start"):
            self.assertTrue(os.path.exists(os.path.join(self.tmp.name, ".config", "hub-console", name)), name)
        self.assertIn("zsh-syntax-highlighting", self.zshrc())
        start = open(os.path.join(self.tmp.name, ".config", "hub-console", "start")).read()
        self.assertIn("tmux", start)                                                 # the session stays when the browser is closed
        self.assertIn("status off", open(os.path.join(self.tmp.name, ".config", "hub-console", "tmux.conf")).read())
        self.assertEqual(oct(os.stat(os.path.join(self.tmp.name, ".config", "hub-console")).st_mode & 0o777), "0o700")

    async def test_comfort_needs_the_right_rights_and_a_debian_family_device(self):
        SETTINGS["sudo_n_refuses"] = True                                             # no password, and sudo wants one
        self.assertEqual((await self.comfort(self.device()))["error"], "sudo")
        self.assertEqual((await self.comfort(self.device(), wrapped=await self.wrapped("typo")))["error"],
                         "sudo_password")                                             # a typo: the page asks again
        SETTINGS["sudo_s_refuses"] = True                                             # the right password, but no sudo
        self.assertEqual((await self.comfort(self.device(), wrapped=await self.wrapped("pw")))["error"], "sudo")
        SETTINGS["sudo_s_refuses"] = False
        SETTINGS["os"] = ALPINE
        self.assertEqual((await self.comfort(self.device(), wrapped=await self.wrapped("pw")))["error"], "unsupported")
        self.assertEqual((await self.comfort(self.device(), origin="ai"))["error"], "not_allowed")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, ".config")))      # nothing written without rights

    async def test_comfort_as_root_uses_no_sudo(self):
        SETTINGS["uid"] = "0"
        answer = await self.comfort(self.device())
        self.assertTrue(answer["ok"], answer)
        self.assertFalse(any(c.startswith("sudo") for c in COMMANDS))

    async def test_setup_key_only_sets_the_key_and_the_same_sealed_password_then_makes_the_console(self):
        port = await self.setup_server()
        device = self.device(port=port, secret="", password="")
        B.JOBS.clear()
        answer = (await self.ask("setup_key", device, wrapped=await self.wrapped("pw"), comfort=True, key="d1"))[0]
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["comfort"], "running")                                # the key is back at once, the packages follow
        done = await self.finished()
        self.assertTrue(done["ok"], done)
        self.assertEqual(len(done["packages"]), 6)
        SETTINGS["sudo_s_refuses"] = True                                             # a user that may not use sudo: the key is set up anyway
        again = (await self.ask("setup_key", device, wrapped=await self.wrapped("pw"), comfort=True, key="d1"))[0]
        self.assertTrue(again["ok"], again)
        self.assertEqual((await self.finished())["error"], "sudo")
        self.assertNotIn("comfort", (await self.ask("setup_key", device, wrapped=await self.wrapped("pw")))[0])   # not asked for: not done

    async def test_the_console_of_a_debian_device_starts_the_hub_s_zsh_and_others_their_own_shell(self):
        await self.ask("shell", self.device(), size=[80, 24], follow=({"in": base64.b64encode(b"x\r").decode()},))
        self.assertTrue(any(c.startswith("sh -c 'if [ -r") and ".config/hub-console/start" in c for c in COMMANDS))
        COMMANDS.clear()
        await self.ask("shell", self.device(family="windows"), size=[80, 24], follow=({"in": base64.b64encode(b"x\r").decode()},))
        self.assertFalse(any("zsh" in c for c in COMMANDS))                           # a device that is not Debian-like: the shell as it is

    def ai(self, **kw):
        return self.device(**{"ai_shell": True, **kw})

    async def test_the_ai_runs_commands_as_the_user_with_limits(self):
        run = lambda command, **a: self.ask("ai_exec", self.ai(), origin="ai", command=command, **a)
        self.assertEqual((await run("echo hallo"))[0], {"ok": True, "exit": 0, "output": "hallo\n", "truncated": False})
        failed = (await run("echo boom >&2; exit 3"))[0]
        self.assertEqual((failed["exit"], failed["output"]), (3, "boom\n"))
        folder = os.path.join(self.tmp.name, "my project")
        os.mkdir(folder)
        self.assertEqual((await run("pwd", cwd=folder))[0]["output"].strip(), os.path.realpath(folder))   # quoted
        big = (await run("head -c 30000 /dev/zero | tr '\\0' x; printf END"))[0]
        self.assertEqual((big["truncated"], len(big["output"]), big["output"].endswith("END")), (True, B.AI_OUTPUT, True))
        self.assertEqual((await run("sleep 3", timeout=1))[0].get("error") or "slept", "slept")   # at least 5 seconds: it ends in time
        saved = B.AI_EXEC_TIMEOUT
        B.AI_EXEC_TIMEOUT = (1, 1, 1)
        try:
            self.assertEqual((await run("sleep 3"))[0]["error"], "timeout")
        finally:
            B.AI_EXEC_TIMEOUT = saved
        for bad in ("", "  ", "a\x00b", 5):
            self.assertEqual((await run(bad))[0]["error"], "bad", repr(bad))

    async def test_a_command_that_prints_a_lot_is_held_to_its_end(self):
        """F4 (05.12.2026): 60 MB of output grew the broker by 117 MB. Only the end is kept while it runs."""
        saved = B.AI_KEEP
        B.AI_KEEP = 4096
        try:
            answer = (await self.ask("ai_exec", self.ai(), origin="ai",
                                     command="head -c 3000000 /dev/zero | tr '\\0' y; printf END"))[0]
        finally:
            B.AI_KEEP = saved
        self.assertEqual((answer["exit"], answer["truncated"]), (0, True))
        self.assertTrue(answer["output"].endswith("yyyEND"))
        self.assertLessEqual(len(answer["output"]), 4096)

    async def test_a_command_past_its_time_is_really_ended_with_what_it_started(self):
        """F5 (05.12.2026): after the time limit the command went on on the device though the answer said ended."""
        marker = os.path.join(self.tmp.name, "child.pid")
        saved = B.AI_EXEC_TIMEOUT
        B.AI_EXEC_TIMEOUT = (1, 1, 1)
        try:
            answer = (await self.ask("ai_exec", self.ai(), origin="ai",
                                     command=f"sleep 60 & echo $! > {marker}; wait"))[0]
        finally:
            B.AI_EXEC_TIMEOUT = saved
        self.assertEqual(answer["error"], "timeout")
        child = int(open(marker).read())
        def running():   # a killed child nobody waited for stays a zombie: that is not running
            try:
                return open(f"/proc/{child}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"
            except (FileNotFoundError, ProcessLookupError):
                return False
        for _ in range(50):
            if not running():
                break
            await asyncio.sleep(0.1)
        else:
            self.fail("the command's child still runs")

    async def test_the_test_tells_what_the_user_could_give_the_ai(self):
        risk = lambda: self.ask("test", self.device())
        self.assertEqual((await risk())[0]["ai_risk"], "none")
        SETTINGS["groups"] = "pi docker"
        self.assertEqual((await risk())[0]["ai_risk"], "wide")
        SETTINGS["groups"] = "pi"
        SETTINGS["sudo_all"] = True
        self.assertEqual((await risk())[0]["ai_risk"], "wide")
        SETTINGS["sudo_all"] = False
        SETTINGS["sudo_rule"] = True              # only the rule of the buttons (reboot, poweroff, updates)
        self.assertEqual((await risk())[0]["ai_risk"], "buttons")
        SETTINGS["sudo_other"] = True             # one more command beside it
        self.assertEqual((await risk())[0]["ai_risk"], "wide")
        SETTINGS["sudo_rule"] = SETTINGS["sudo_other"] = False
        SETTINGS["uid"] = "0"
        self.assertEqual((await risk())[0]["ai_risk"], "root")

    async def test_the_ai_needs_the_switch_the_ai_route_a_key_and_a_system_that_is_not_windows(self):
        ask = lambda **kw: self.ask("ai_exec", kw.pop("device", self.ai()), command="echo hi", **kw)
        self.assertEqual((await ask(device=self.device(), origin="ai"))[0]["error"], "not_allowed")     # the owner did not switch it on
        self.assertEqual((await ask(device=self.ai(ai_shell=False), origin="ai"))[0]["error"], "not_allowed")
        self.assertEqual((await ask(origin="human"))[0]["error"], "not_allowed")                           # only the AI's route
        self.assertEqual((await ask(device=self.ai(family="windows"), origin="ai"))[0]["error"], "not_allowed")
        password_only = self.ai(secret="", password=B.seal("pw"), ai_password=True)
        self.assertEqual((await ask(device=password_only, origin="ai"))[0]["error"], "not_allowed")        # never a password for the AI
        self.assertTrue((await ask(origin="ai"))[0]["ok"])

    async def test_the_ai_never_works_as_root_and_a_wide_user_only_with_the_owner_s_yes(self):
        ask = lambda device: self.ask("ai_exec", device, origin="ai", command="echo hi")
        SETTINGS["uid"] = "0"
        self.assertEqual((await ask(self.ai()))[0]["error"], "root_user")
        self.assertEqual((await ask(self.ai(ai_shell_wide=True)))[0]["error"], "root_user")                 # not even with the yes
        SETTINGS["uid"] = "1000"
        SETTINGS["groups"] = "pi docker"
        self.assertEqual((await ask(self.ai()))[0]["error"], "root_like")
        self.assertTrue((await ask(self.ai(ai_shell_wide=True)))[0]["ok"])
        SETTINGS["groups"] = "pi"
        SETTINGS["sudo_all"] = True                                                                         # sudo without a password for anything
        self.assertEqual((await ask(self.ai()))[0]["error"], "root_like")
        self.assertEqual((await ask(self.ai(ai_direct=True)))[0]["error"], "root_like")                     # the switch is only for the buttons
        SETTINGS["sudo_all"] = False
        SETTINGS["sudo_rule"] = True                                                                        # the buttons' rule only
        self.assertEqual((await ask(self.ai()))[0]["error"], "root_like")
        self.assertTrue((await ask(self.ai(ai_direct=True)))[0]["ok"])                                      # buttons without asking: on
        self.assertTrue((await ask(self.ai(ai_shell_wide=True)))[0]["ok"])
        self.assertTrue((await ask(self.ai(ai_shell_wide=True)))[0]["ok"])

    async def ai_file(self, op, **a):
        """One file operation of the AI; `text` goes in and comes out as the hub sends it (base64 on the wire)."""
        if op == "ai_write":
            a["data"] = base64.b64encode(a.pop("text").encode()).decode()
        lines = await self.ask(op, self.ai(), origin="ai", **a)
        if "data" in lines[0]:
            lines[0]["text"] = base64.b64decode(lines[0].pop("data")).decode()
        return lines

    async def test_the_ai_reads_writes_edits_and_lists_files_like_an_editor(self):
        go = self.ai_file
        self.assertEqual((await go("ai_write", path="proj/src/a.txt", text="eins\nzwei\nzwei\n"))[0], {"ok": True, "size": 15})
        self.assertEqual((await go("ai_read", path="proj/src/a.txt"))[0]["text"], "eins\nzwei\nzwei\n")
        self.assertEqual((await go("ai_edit", path="proj/src/a.txt", old="eins", new="1"))[0], {"ok": True, "replaced": 1})
        self.assertEqual((await go("ai_edit", path="proj/src/a.txt", old="zwei", new="2"))[0]["error"], "ambiguous")
        self.assertEqual((await go("ai_edit", path="proj/src/a.txt", old="zwei", new="2", all=True))[0]["replaced"], 2)
        self.assertEqual((await go("ai_edit", path="proj/src/a.txt", old="nirgends", new="x"))[0]["error"], "not_found")
        self.assertEqual((await go("ai_edit", path="proj/src/a.txt", old="1", new="1"))[0]["error"], "bad")
        self.assertEqual((await go("ai_read", path="proj/src/a.txt"))[0]["text"], "1\n2\n2\n")
        listing = (await go("ai_ls", path="proj"))[0]["entries"]
        self.assertEqual([(e["name"], e["kind"]) for e in listing], [("src", "dir")])
        self.assertEqual([e["name"] for e in (await go("ai_ls", path="proj/src"))[0]["entries"]], ["a.txt"])   # no leftovers of the rename
        self.assertEqual((await go("ai_read", path="proj/missing.txt"))[0]["error"], "missing")
        for path in ("", "a\x00b", "x" * 5000):
            self.assertEqual((await go("ai_read", path=path))[0]["error"], "bad")

    async def test_the_ai_writes_through_a_link_and_leaves_nothing_behind_when_a_write_fails(self):
        root = self.tmp.name
        open(os.path.join(root, "real.conf"), "w").write("old\n")
        os.symlink("real.conf", os.path.join(root, "link.conf"))
        os.mkdir(os.path.join(root, "folder"))
        write = lambda path: self.ask("ai_write", self.ai(), origin="ai", path=path, data=base64.b64encode(b"new\n").decode())
        self.assertTrue((await write("link.conf"))[0]["ok"])
        self.assertTrue(os.path.islink(os.path.join(root, "link.conf")))
        self.assertEqual(open(os.path.join(root, "real.conf")).read(), "new\n")
        self.assertFalse((await write("folder"))[0]["ok"])
        self.assertEqual([n for n in os.listdir(root) if ".hub-" in n], [])

    async def test_the_ai_keeps_the_rights_of_a_file_and_refuses_binaries_and_huge_files(self):
        go = self.ai_file
        path = os.path.join(self.tmp.name, "run.sh")
        open(path, "w").write("echo a\n")
        os.chmod(path, 0o755)
        await go("ai_edit", path="run.sh", old="echo a", new="echo b")
        self.assertEqual((oct(os.stat(path).st_mode & 0o777), open(path).read()), ("0o755", "echo b\n"))   # the rights stay
        open(os.path.join(self.tmp.name, "pic.bin"), "wb").write(b"\x89PNG\x00\x01")
        self.assertEqual((await go("ai_read", path="pic.bin"))[0]["error"], "binary")
        self.assertEqual((await go("ai_write", path="big.txt", text="x" * (B.AI_ONCE + 1)))[0]["error"], "too_big")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "big.txt")))
        full = "ü" * (B.AI_ONCE // 2)                                                    # the largest write, not ASCII: fits the line
        self.assertTrue((await go("ai_write", path="full.txt", text=full))[0]["ok"])
        self.assertEqual((await go("ai_read", path="full.txt"))[0]["text"], full)
        open(os.path.join(self.tmp.name, "long.txt"), "w").write("y" * (B.AI_READ + 50))
        read = (await go("ai_read", path="long.txt"))[0]
        self.assertEqual((len(read["text"]), read["truncated"]), (B.AI_READ, True))
        guarded = [(op, a) for op, a in (("ai_read", {"path": "a"}), ("ai_write", {"path": "a", "data": "eA=="}), ("ai_ls", {}))]
        SETTINGS["uid"] = "0"
        for op, a in guarded:
            self.assertEqual((await self.ask(op, self.ai(), origin="ai", **a))[0]["error"], "root_user", op)   # files are guarded like commands

    async def root_server(self, **settings):
        """A device whose root helper starts an SFTP server over the channel after checking the signed line, like
        `sudo -n helper` with the real helper would. Returns (device, commands, used numbers)."""
        state = {"missing": False, "gone": False, **settings}
        commands, used = [], set()
        key = "k" * 40
        os.makedirs(os.path.join(self.tmp.name, "etc"), exist_ok=True)
        with open(os.path.join(self.tmp.name, "etc", "shadow"), "w") as f:
            f.write("root:x\n")

        async def helper(process):
            commands.append(process.command)
            if state["gone"]:
                process.stderr.write(b"sudo: a password is required\n")
                process.exit(1)
                return
            request = json.loads((await process.stdin.readline()).decode())
            good = hmac.new(key.encode(), f"{request['d']}\n{request['n']}\n{request['e']}\n{request['c']}".encode(),
                            "sha256").hexdigest()
            if not hmac.compare_digest(good, request["m"]) or request["c"] != B.profiles.ROOT_SFTP or request["n"] in used:
                process.stderr.write(b"agenthub-root: not signed\n")
                process.exit(1)
                return
            used.add(request["n"])
            if state["missing"]:
                process.exit(127)
                return
            await asyncssh.sftp.run_sftp_server(asyncssh.SFTPServer(process.channel, chroot=self.tmp.name),
                                                process.stdin, process.stdout, 3)
            process.exit(0)
        server = await asyncssh.create_server(
            FakeServer, "127.0.0.1", 0, server_host_keys=[self.host_key], process_factory=helper, encoding=None,
            authorized_client_keys=asyncssh.import_authorized_keys(self.client_key.export_public_key().decode()))
        self.addCleanup(server.close)
        device = self.device(port=server.sockets[0].getsockname()[1], root_key=B.seal(key))
        return device, commands, used

    async def test_the_owner_reads_as_root_through_the_helper_with_no_password_anywhere(self):
        device, commands, used = await self.root_server()
        answer = (await self.ask("ls", device, path="/etc", root=True))[0]
        self.assertTrue(answer["ok"], answer)
        self.assertEqual([e["name"] for e in answer["entries"]], ["shadow"])
        read = (await self.ask("read", device, path="/etc/shadow", root=True))[0]
        self.assertEqual(read["text"], "root:x\n")
        self.assertEqual(set(commands), {"sudo -n " + B.profiles.ROOT_HELPER})            # only the helper, never a password
        self.assertEqual(len(used), 2)                                                    # every use signed on its own
        self.assertIn(" -R", B.profiles.ROOT_SFTP)                                        # the SFTP server is read only

    async def test_reading_as_root_says_what_is_missing_and_never_writes(self):
        device, _, _ = await self.root_server()
        for op in ("write", "delete", "rename", "mkdir", "put"):
            self.assertEqual((await self.ask(op, device, path="/etc/shadow", root=True, text="x", to="/y"))[0]["error"],
                             "not_allowed", op)
        self.assertEqual(open(os.path.join(self.tmp.name, "etc", "shadow")).read(), "root:x\n")
        self.assertEqual((await self.ask("ls", device, origin="ai", path="/", root=True))[0]["error"], "not_allowed")
        self.assertEqual((await self.ask("ls", dict(device, root_key=""), path="/", root=True))[0]["error"], "root_off")
        wrong = dict(device, root_key=B.seal("another key" * 4))
        self.assertEqual((await self.ask("ls", wrong, path="/", root=True))[0]["error"], "failed")   # the device does not trust it
        gone, _, _ = await self.root_server(gone=True)
        self.assertEqual((await self.ask("ls", gone, path="/", root=True))[0]["error"], "root_off")  # helper or rule removed
        missing, _, _ = await self.root_server(missing=True)
        self.assertEqual((await self.ask("ls", missing, path="/", root=True))[0]["error"], "unsupported")

    def test_the_helper_hands_the_rest_of_its_input_to_the_command(self):
        """An SFTP session needs the input after the signed line: the helper reads that one line and nothing more."""
        folder = self.tmp.name
        key = "s" * 40
        open(os.path.join(folder, "key"), "w").write(key)
        text = B.profiles.ROOT_HELPER_TEXT.replace(B.profiles.ROOT_KEY, os.path.join(folder, "key")).replace(
            B.profiles.ROOT_USED, os.path.join(folder, "used", "used")).replace("#!/usr/bin/python3", "")
        soon = int(time.time()) + 60
        mac = hmac.new(key.encode(), f"1\nn9\n{soon}\ncat".encode(), "sha256").hexdigest()
        line = json.dumps({"d": 1, "n": "n9", "e": soon, "c": "cat", "m": mac}).encode() + b"\n"
        done = subprocess.run(["python3", "-c", text], input=line + b"\x00\x00sftp-bytes\n", capture_output=True)
        self.assertEqual((done.returncode, done.stdout), (0, b"\x00\x00sftp-bytes\n"))

    async def helper_server(self):
        """A device with the root helper: the setup command is run as the real sudo would (password line, key line, then
        the helper's text), the helper itself is the real one with its paths moved into the test folder."""
        folder = self.tmp.name
        paths = {B.profiles.ROOT_KEY: os.path.join(folder, "key"), B.profiles.ROOT_USED: os.path.join(folder, "used", "used")}
        helper = os.path.join(folder, "helper.py")
        seen = []

        def helper_text():
            text = open(helper).read()
            for real, here in paths.items():
                text = text.replace(real, here)
            return text.replace("#!/usr/bin/python3", "")

        async def run_helper(process, request: bytes):
            done = await asyncio.create_subprocess_exec("python3", "-c", helper_text(), stdin=asyncio.subprocess.PIPE,
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await done.communicate(request)
            process.stdout.write((out + err).decode())
            process.exit(done.returncode)

        async def fake(process):
            command = process.command or ""
            seen.append(command)
            if command == "id -u":
                process.stdout.write("1000\n")
            elif command == "id -nG":
                process.stdout.write("pi\n")
            elif command == "sudo -n -l" or command.endswith("sudo -n -l"):
                process.stdout.write("User pi may run the following commands on box:\n    (ALL : ALL) ALL\n"
                                     f"    (root) NOPASSWD: {B.profiles.ROOT_HELPER}\n")
            elif command.endswith("sudo -n /usr/bin/true"):
                process.exit(1)
                return
            elif command.startswith("sudo -k -S -p '' sh -c "):
                if (await process.stdin.readline()).strip() != "pw":
                    process.stderr.write("Sorry, try again.\nsudo: 1 incorrect password attempt\n")
                    process.exit(1)
                    return
                key = (await process.stdin.readline()).rstrip("\n")
                open(paths[B.profiles.ROOT_KEY], "w").write(key)
                open(helper, "w").write(await process.stdin.read())
            elif command.startswith("sudo -n " + B.profiles.ROOT_HELPER):
                await run_helper(process, b"")
                return
            elif command.startswith("exec sh -c ") and "sudo -n " + B.profiles.ROOT_HELPER in command:
                await run_helper(process, (await process.stdin.read()).encode())
                return
            elif command.startswith("exec sh -c "):
                await really(process, command)
                return
            process.exit(0)
        server = await asyncssh.create_server(
            FakeServer, "127.0.0.1", 0, server_host_keys=[self.host_key], process_factory=fake,
            authorized_client_keys=asyncssh.import_authorized_keys(self.client_key.export_public_key().decode()))
        self.addCleanup(server.close)
        return self.device(port=server.sockets[0].getsockname()[1]), seen

    async def test_the_root_helper_is_set_up_with_the_password_and_runs_only_what_the_hub_signed(self):
        device, seen = await self.helper_server()
        setup = (await self.ask("root_setup", device, wrapped=await self.wrapped("pw")))[0]
        self.assertTrue(setup["ok"], setup)
        self.assertFalse(any("pw" in c for c in seen))                                   # never on a command line
        key = B.unseal(setup["key"])
        self.assertEqual(open(os.path.join(self.tmp.name, "key")).read(), key)
        ai = dict(device, ai_shell=True, root_key=setup["key"])
        answer = (await self.ask("ai_root", ai, origin="ai", command="echo as-root-$((6*7))"))[0]
        self.assertEqual((answer["ok"], answer["exit"], answer["output"]), (True, 0, "as-root-42\n"))
        # the AI as the user can call the helper but can not sign: other keys, other commands, replays and old requests fail
        mac = lambda k, n, e, c: hmac.new(k.encode(), f"1\n{n}\n{e}\n{c}".encode(), "sha256").hexdigest()
        soon = int(time.time()) + 60
        helper = os.path.join(self.tmp.name, "helper.py")
        text = open(helper).read().replace(B.profiles.ROOT_KEY, os.path.join(self.tmp.name, "key")).replace(
            B.profiles.ROOT_USED, os.path.join(self.tmp.name, "used", "used")).replace("#!/usr/bin/python3", "")

        def call(request: dict):
            done = subprocess.run(["python3", "-c", text], input=json.dumps(request), capture_output=True, text=True)
            return done.returncode, (done.stdout + done.stderr).strip()
        wrong = {"d": 1, "n": "n1", "e": soon, "c": "echo pwned", "m": mac("not-the-key", "n1", soon, "echo pwned")}
        self.assertEqual(call(wrong), (1, "agenthub-root: not signed"))
        right = {"d": 1, "n": "n2", "e": soon, "c": "echo fine", "m": mac(key, "n2", soon, "echo fine")}
        self.assertEqual(call(right), (0, "fine"))
        self.assertEqual(call(right), (1, "agenthub-root: used already"))                # once only
        other_command = dict(right, n="n3", m=mac(key, "n3", soon, "echo fine"), c="echo other")
        self.assertEqual(call(other_command), (1, "agenthub-root: not signed"))           # the signature covers the command
        old = {"d": 1, "n": "n4", "e": soon - 1000, "c": "echo x", "m": mac(key, "n4", soon - 1000, "echo x")}
        self.assertEqual(call(old), (1, "agenthub-root: not signed"))                    # expired

    async def test_root_setup_and_root_commands_have_their_conditions(self):
        device, _ = await self.helper_server()
        self.assertEqual((await self.ask("root_setup", device))[0]["error"], "bad")                       # no password
        self.assertEqual((await self.ask("root_setup", device, wrapped=await self.wrapped("typo")))[0]["error"], "sudo_password")
        self.assertEqual((await self.ask("root_setup", device, origin="ai", wrapped=await self.wrapped("pw")))[0]["error"],
                         "not_allowed")                                                                    # a human's job only
        self.assertEqual((await self.ask("root_setup", dict(device, family="windows"), wrapped=await self.wrapped("pw")))[0]["error"],
                         "unsupported")
        self.assertEqual((await self.ask("ai_root", dict(device, ai_shell=True), origin="ai", command="id"))[0]["error"], "root_off")   # no helper yet
        self.assertEqual((await self.ask("ai_root", self.ai(root_key="x"), command="id"))[0]["error"], "not_allowed")  # not as a human
        self.assertEqual((await self.ask("ai_root", dict(self.ai(root_key="x"), ai_shell=False), origin="ai", command="id"))[0]["error"],
                         "not_allowed")                                                                    # the device is not open for the AI

    def test_a_sudo_rule_for_the_helper_alone_is_no_risk_for_the_ai_s_shell(self):
        listing = ("User pi may run the following commands on box:\n    (ALL : ALL) ALL\n"
                   f"    (root) NOPASSWD: {B.profiles.ROOT_HELPER}\n")
        self.assertEqual(B.profiles.sudo_rights("debian", listing), "none")
        self.assertEqual(B.profiles.sudo_rights("debian", listing + "    (root) NOPASSWD: /usr/bin/tee\n"), "wide")

    async def test_keygen_seals_the_private_part(self):
        answer = (await self.ask("keygen"))[0]
        self.assertTrue(answer["public"].startswith("ssh-ed25519 "))
        self.assertIn("PRIVATE KEY", B.unseal(answer["sealed"]))
        self.assertNotIn("PRIVATE", json.dumps(answer).replace(answer["sealed"], ""))


class RulesTest(unittest.TestCase):
    def test_the_scope_of_an_address(self):
        for address, scope in (("192.168.178.20", "home"), ("10.1.2.3", "home"), ("172.20.0.9", "home"), ("fd12::1", "home"),
                               ("100.101.1.2", "tailnet"), ("8.8.8.8", "internet"), ("2001:4860:4860::8888", "internet")):
            self.assertEqual(B.scope_of(address), scope, address)

    def test_targets(self):
        import ipaddress
        nets = [ipaddress.ip_network("172.18.0.0/16"), ipaddress.ip_network("172.18.0.1/32")]
        allowed = lambda a, lan=False: B.allowed(a, lan, nets)
        self.assertFalse(allowed("127.0.0.1", True))
        self.assertFalse(allowed("::1", True))
        self.assertFalse(allowed("169.254.1.1", True))
        self.assertFalse(allowed("172.18.0.5", True))            # the Docker network of the services
        self.assertFalse(allowed("224.0.0.1", True))
        self.assertFalse(allowed("192.168.178.20"))              # home network without the owner's approval
        self.assertTrue(allowed("192.168.178.20", True))
        self.assertFalse(allowed("100.101.1.2"))                 # Tailscale: the owner's network, closed to others
        self.assertTrue(allowed("100.101.1.2", True))
        mine = lambda a: B.allowed(a, False, nets, ts_ip="100.101.1.2")   # brought in by the hub for this user
        self.assertTrue(mine("100.101.1.2"))
        for other in ("100.101.1.3", "192.168.178.20", "127.0.0.1", "172.18.0.5"):
            self.assertFalse(mine(other), other)
        self.assertFalse(B.allowed("192.168.1.9", False, nets, ts_ip="192.168.1.9"))   # only Tailscale addresses
        self.assertTrue(allowed("8.8.8.8"))
        self.assertFalse(allowed("::ffff:127.0.0.1", True))
        self.assertFalse(allowed("not an ip", True))

    def test_pinned_address_and_bad_secret(self):
        async def run():
            device = {"host": "localhost", "pinned_ip": "10.9.9.9", "lan_ok": True}
            with self.assertRaises(B.BrokerError) as ctx:
                await B.target(device)
            self.assertEqual(ctx.exception.code, "address_changed")
        asyncio.run(run())
        os.environ["HUB_VAULT_IDENTITY"] = str(pyrage.x25519.Identity.generate())
        with self.assertRaises(B.BrokerError):
            B.unseal("plain text")


if __name__ == "__main__":
    unittest.main()
