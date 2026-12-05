"""The fixed actions on the server (runner/hubctl.py): backup, checking and putting back a backup, settings in .env,
the update.
Real files and real age encryption in throwaway folders; Docker Compose is replaced by a recorder.

    docker run --rm -v "$PWD/runner:/app/runner" agent-hub-hub-runner python -m unittest runner.test_hubctl
"""
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pyrage

from runner import hubctl


def make_db(path: Path, owner: str = "owner@example.com", projects: int = 2) -> None:
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, role TEXT, deleted_at INTEGER);"
                       "CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT);"
                       "CREATE TABLE files (id INTEGER PRIMARY KEY, is_folder INTEGER);")
    conn.execute("INSERT INTO users (email, role) VALUES (?, 'owner')", (owner,))
    conn.execute("INSERT INTO users (email, role) VALUES ('friend@example.com', 'user')")
    conn.executemany("INSERT INTO projects (name) VALUES (?)", [(f"p{i}",) for i in range(projects)])
    conn.execute("INSERT INTO files (is_folder) VALUES (0)")
    conn.commit()
    conn.close()


class HubctlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.env = {"HUB_BASE_DIR": str(base), "HUB_APP_DIR": str(base / "app"), "HUB_DATA_DIR": str(base / "data"),
                    "HUB_CLAUDE_DIR": str(base / "claude"), "HUB_WORK_DIR": str(base / "work"),
                    "HUB_BACKUP_DIR": str(base / "backups"), "HUB_NAME": "agent-hub"}
        self.paths = hubctl.Paths(self.env)
        for folder in ("app", "data/files/1", "claude/1", "claude/keys", "work/repos/3.git", "work/tasks/9"):
            (base / folder).mkdir(parents=True)
        make_db(self.paths.data / "hub.db")
        (self.paths.data / "files" / "1" / "5").write_bytes(b"a picture")
        (self.paths.claude / "1" / "token.enc").write_bytes(b"sealed token")
        (self.paths.claude / "keys" / "mistral-1.enc").write_bytes(b"sealed key")
        (self.paths.work / "repos" / "3.git" / "HEAD").write_text("ref: refs/heads/main\n")
        (self.paths.work / "tasks" / "9" / "half.py").write_text("work in progress")
        (self.paths.app / ".env").write_text("# hub\nHUB_TOKEN_KEY=old-key\nRUNNER_TOKEN=device-token\n"
                                             "HUB_BASE_URL=https://hub.example.de\nHUB_PORT=8080\n")
        self.secret = pyrage.x25519.Identity.generate()
        self.calls = []
        patcher = mock.patch.object(hubctl, "compose", side_effect=lambda paths, *args: self.calls.append(args))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def backup(self) -> Path:
        made = hubctl.make_backup(self.paths, str(self.secret.to_public()), now=datetime.datetime(2026, 11, 27, 3, 15).timestamp())
        return self.paths.backups / made["name"]

    def upload(self, path: Path) -> Path:
        target = self.paths.data / "restore" / "upload.age"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
        return target

    def change_everything(self) -> None:
        (self.paths.data / "hub.db").unlink()
        make_db(self.paths.data / "hub.db", owner="other@example.com", projects=7)
        (self.paths.data / "files" / "1" / "5").write_bytes(b"changed")
        (self.paths.claude / "1" / "token.enc").write_bytes(b"other token")
        (self.paths.app / ".env").write_text("HUB_TOKEN_KEY=new-key\nRUNNER_TOKEN=device-token\nHUB_PORT=8080\n")

    # --- backup
    def test_a_backup_is_an_encrypted_zip_with_the_fixed_layout(self):
        path = self.backup()
        self.assertEqual(path.name, "agent-hub-backup-2026-11-27-0315.zip.age")
        raw = path.read_bytes()
        self.assertFalse(raw.startswith(b"PK"))                           # not a readable ZIP on the drive
        for secret in (b"old-key", b"sealed token", b"a picture"):
            self.assertNotIn(secret, raw)
        out = Path(self.tmp.name) / "open.zip"
        pyrage.decrypt_file(str(path), str(out), [self.secret])             # = age -d -i key.txt
        with zipfile.ZipFile(out) as archive:
            names = set(archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
            secrets_env = archive.read("secrets.env").decode()
        self.assertEqual(names, {"manifest.json", "database/hub.db", "files/1/5", "repos/3.git/HEAD", "logins/1/token.enc",
                                 "logins/keys/mistral-1.enc", "secrets.env"})
        self.assertEqual((manifest["format"], manifest["version"], manifest["config"]), ("agent-hub-backup", 2, True))
        self.assertEqual(manifest["counts"], {"users": 2, "projects": 2, "files": 1})
        self.assertEqual(manifest["files"]["files/1/5"]["sha256"], hashlib.sha256(b"a picture").hexdigest())
        self.assertIn("HUB_TOKEN_KEY=old-key", secrets_env)
        self.assertNotIn("RUNNER_TOKEN", secrets_env)                       # belongs to the device
        self.assertNotIn("HUB_PORT", secrets_env)
        self.assertFalse(any(n.startswith("tasks/") or "half.py" in n for n in names))   # work in progress stays out
        self.assertEqual(list(self.paths.jobs.glob("backup*")), [])         # nothing unencrypted left behind

    def test_files_that_are_packed_already_are_only_stored(self):
        conn = sqlite3.connect(self.paths.data / "hub.db")
        conn.execute("ALTER TABLE files ADD COLUMN project_id INTEGER")
        conn.execute("ALTER TABLE files ADD COLUMN name TEXT")
        conn.execute("UPDATE files SET project_id = 1, name = 'Urlaub.JPG'")
        conn.execute("INSERT INTO files (id, is_folder, project_id, name) VALUES (6, 0, 1, 'notes.md')")
        conn.commit()
        conn.close()
        (self.paths.data / "files" / "1" / "1").write_bytes(b"\xff\xd8 a photo")
        (self.paths.data / "files" / "1" / "6").write_text("text " * 200)
        (self.paths.data / "files" / "1" / "1.thumb").write_bytes(b"small picture")
        out = Path(self.tmp.name) / "open.zip"
        pyrage.decrypt_file(str(self.backup()), str(out), [self.secret])
        with zipfile.ZipFile(out) as archive:
            kinds = {info.filename: info.compress_type for info in archive.infolist()}
            self.assertEqual(archive.read("files/1/1"), b"\xff\xd8 a photo")
        self.assertEqual(kinds["files/1/1"], zipfile.ZIP_STORED)        # by the real name, any case
        self.assertEqual(kinds["files/1/1.thumb"], zipfile.ZIP_STORED)
        self.assertEqual(kinds["files/1/6"], zipfile.ZIP_DEFLATED)
        self.assertEqual(kinds["database/hub.db"], zipfile.ZIP_DEFLATED)

    def test_repositories_from_a_backup_come_back_without_their_own_settings(self):
        repo = self.paths.work / "repos" / "3.git"
        (repo / "hooks").mkdir()
        (repo / "hooks" / "post-update").write_text("#!/bin/sh\n")
        (repo / "config").write_text('[filter "x"]\n\tclean = touch /tmp/x\n')
        (repo / "objects" / "info").mkdir(parents=True)
        (repo / "objects" / "info" / "alternates").write_text("/somewhere/else\n")
        path = self.backup()
        self.change_everything()
        hubctl.check_restore(self.paths, str(self.secret), self.upload(path))
        hubctl.apply_restore(self.paths)
        self.assertEqual((repo / "config").read_text(), hubctl._REPO_CONFIG)
        self.assertFalse((repo / "hooks").exists())
        self.assertFalse((repo / "objects" / "info" / "alternates").exists())
        self.assertEqual((repo / "HEAD").read_text(), "ref: refs/heads/main\n")

    def test_no_key_no_backup(self):
        with self.assertRaises(hubctl.Failed) as failed:
            hubctl.make_backup(self.paths, "")
        self.assertEqual(str(failed.exception), "no_key")

    def test_old_backups_go_seven_days_and_four_sundays_stay(self):
        folder = self.paths.backups
        folder.mkdir()
        day = datetime.date(2026, 11, 30)
        for n in range(40):
            (folder / f"agent-hub-backup-{day - datetime.timedelta(days=n):%Y-%m-%d}-0315.zip.age").write_bytes(b"x")
        (folder / "hub-2026-11-01.tar.gz.gpg").write_bytes(b"old format")   # the old backups are not ours to delete
        hubctl.prune(folder)
        left = sorted(p.name for p in folder.glob("agent-hub-backup-*"))
        self.assertEqual(len(left), 11)
        sundays = [n for n in left[:-7] if datetime.date.fromisoformat(n[17:27]).isoweekday() == 7]
        self.assertEqual(len(sundays), 4)
        self.assertTrue((folder / "hub-2026-11-01.tar.gz.gpg").exists())

    # --- putting a backup back
    def test_a_backup_comes_back_exactly_and_the_state_before_is_kept(self):
        upload = self.upload(self.backup())
        self.change_everything()
        hubctl.check_restore(self.paths, f"# a comment\n{self.secret}\n", upload)
        summary = json.loads((self.paths.data / "restore" / "summary.json").read_text())
        self.assertEqual((summary["owner"], summary["counts"]["projects"]), ("owner@example.com", 2))
        self.assertNotIn("old-key", json.dumps(summary))                    # the page never sees a secret
        self.assertFalse(upload.exists())
        self.assertEqual(self.calls, [])                                    # checking changes nothing
        hubctl.apply_restore(self.paths, now=datetime.datetime(2026, 11, 28, 10, 0).timestamp())
        conn = sqlite3.connect(self.paths.data / "hub.db")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 2)
        conn.close()
        self.assertEqual((self.paths.data / "files" / "1" / "5").read_bytes(), b"a picture")
        self.assertEqual((self.paths.claude / "1" / "token.enc").read_bytes(), b"sealed token")
        self.assertTrue((self.paths.work / "repos" / "3.git" / "HEAD").exists())
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertEqual(env["HUB_TOKEN_KEY"], "old-key")                   # opens the logins of the backup
        self.assertEqual(env["RUNNER_TOKEN"], "device-token")               # the device keeps its own
        self.assertEqual(env["HUB_PORT"], "8080")
        before = self.paths.base / "before-restore-2026-11-28-100000"
        self.assertEqual((before / "data" / "files" / "1" / "5").read_bytes(), b"changed")
        self.assertTrue((before / "work" / "tasks" / "9" / "half.py").exists())
        self.assertEqual(json.loads((self.paths.results / "restore.json").read_text())["ok"], True)
        self.assertEqual(self.calls[0], ("stop", *hubctl.SERVICES))
        self.assertEqual(self.calls[-1], ("up", "-d", "--no-build"))
        self.assertFalse(self.paths.staging.exists())
        self.assertEqual(oct((self.paths.claude / "1" / "token.enc").stat().st_mode & 0o777), oct(0o600))

    def test_a_backup_of_the_list_is_checked_where_it_lies_and_stays(self):
        path = self.backup()
        self.paths.jobs.mkdir(parents=True, exist_ok=True)
        (self.paths.jobs / "8.json").write_text(json.dumps({"action": "restore-check",
                                                            "payload": {"identity": str(self.secret), "source": path.name}}))
        self.assertEqual(hubctl.run(self.paths, 8), 0)
        self.assertTrue(path.exists())                                       # the server's backup is not used up
        self.assertTrue((self.paths.staging / ".checked").exists())
        (self.paths.jobs / "9.json").write_text(json.dumps({"action": "restore-check",
                                                            "payload": {"identity": str(self.secret), "source": "../app/.env"}}))
        self.assertEqual(hubctl.run(self.paths, 9), 1)                       # only names of backups

    def test_the_wrong_key_changes_nothing_and_the_upload_may_be_tried_again(self):
        upload = self.upload(self.backup())
        with self.assertRaises(hubctl.Failed) as failed:
            hubctl.check_restore(self.paths, str(pyrage.x25519.Identity.generate()), upload)
        self.assertEqual(str(failed.exception), "wrong_key")
        self.assertTrue(upload.exists())
        self.assertFalse(self.paths.staging.exists())
        with self.assertRaises(hubctl.Failed) as failed:
            hubctl.check_restore(self.paths, "no key at all", upload)
        self.assertEqual(str(failed.exception), "bad_key")

    def sealed(self, files: dict, manifest: dict | None = None) -> Path:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
            listed = {n: {"size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()}
            archive.writestr("manifest.json", json.dumps(manifest or {"format": "agent-hub-backup", "version": 2, "config": True, "files": listed}))
        plain = Path(self.tmp.name) / "plain.zip"
        plain.write_bytes(buffer.getvalue())
        sealed = Path(self.tmp.name) / "sealed.age"
        pyrage.encrypt_file(str(plain), str(sealed), [self.secret.to_public()])
        return sealed

    def test_paths_out_of_the_backup_are_refused(self):
        db_bytes = (self.paths.data / "hub.db").read_bytes()
        for evil in ("../evil", "files/../../evil", "/etc/evil", "other/x", "files/a\\b"):
            upload = self.upload(self.sealed({"database/hub.db": db_bytes, evil: b"x"}))
            with self.assertRaises(hubctl.Failed, msg=evil) as failed:
                hubctl.check_restore(self.paths, str(self.secret), upload)
            self.assertEqual(str(failed.exception), "damaged")
        self.assertFalse((Path(self.tmp.name).parent / "evil").exists())
        self.assertFalse(self.paths.staging.exists())

    def test_a_changed_file_or_another_format_is_refused(self):
        db_bytes = (self.paths.data / "hub.db").read_bytes()
        listed = {"database/hub.db": {"size": len(db_bytes), "sha256": "0" * 64}}
        for manifest, reason in (({"format": "agent-hub-backup", "version": 2, "config": True, "files": listed}, "damaged"),
                                 ({"format": "agent-hub-backup", "version": 3, "files": {}}, "newer"),
                                 ({"format": "agent-hub-backup", "version": 1, "files": {}}, "old"),
                                 ({"format": "agent-hub-backup", "version": 2, "files": {}}, "old")):   # no kind
            upload = self.upload(self.sealed({"database/hub.db": db_bytes}, manifest))
            with self.assertRaises(hubctl.Failed, msg=reason) as failed:
                hubctl.check_restore(self.paths, str(self.secret), upload)
            self.assertEqual(str(failed.exception), reason)

    def first_server(self, config: bool) -> Path:
        """A backup of a server with a tunnel, settings of its administration and a finished set-up."""
        conn = sqlite3.connect(self.paths.data / "hub.db")
        conn.execute("CREATE TABLE server_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.executemany("INSERT INTO server_settings VALUES (?, ?)",
                         [("backup_hour", "3"), ("backup.recipient", "age1first"), ("setup.done", "1")])
        conn.commit()
        conn.close()
        with open(self.paths.app / ".env", "a") as env:
            env.write("TUNNEL_TOKEN=first-tunnel\nRESEND_API_KEY=first-mail\n")
        made = hubctl.make_backup(self.paths, str(self.secret.to_public()), now=datetime.datetime(2026, 11, 29, 9, 5).timestamp(),
                                  config=config)
        return self.upload(self.paths.backups / made["name"])

    def second_server(self, done: bool) -> None:
        """The server it goes onto: its own address, mail and HTTPS port, its own settings; set up or still in its set-up."""
        self.change_everything()
        conn = sqlite3.connect(self.paths.data / "hub.db")
        conn.execute("CREATE TABLE server_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        rows = [("backup_hour", "22"), ("backup.recipient", "age1second")] + ([("setup.done", "1")] if done else [])
        conn.executemany("INSERT INTO server_settings VALUES (?, ?)", rows)
        conn.commit()
        conn.close()
        (self.paths.app / ".env").write_text("HUB_TOKEN_KEY=new-key\nHUB_BASE_URL=https://hub2.example.de\n"
                                             "RESEND_API_KEY=second-mail\nHUB_TLS_PORT=443\n")

    def settings(self) -> dict:
        conn = sqlite3.connect(self.paths.data / "hub.db")
        rows = dict(conn.execute("SELECT key, value FROM server_settings").fetchall())
        conn.close()
        return rows

    def test_a_data_backup_holds_only_what_opens_the_data(self):
        upload = self.first_server(config=False)
        self.assertTrue(upload.name.endswith(".age"))
        name = next(self.paths.backups.glob("agent-hub-data-*"))
        self.assertEqual(name.name, "agent-hub-data-2026-11-29-0905.zip.age")
        out = Path(self.tmp.name) / "open.zip"
        pyrage.decrypt_file(str(name), str(out), [self.secret])
        with zipfile.ZipFile(out) as archive:
            secrets_env = archive.read("secrets.env").decode()
            self.assertIs(json.loads(archive.read("manifest.json"))["config"], False)
        self.assertIn("HUB_TOKEN_KEY=old-key", secrets_env)
        for setting in ("HUB_BASE_URL", "TUNNEL_TOKEN", "RESEND_API_KEY"):
            self.assertNotIn(setting, secrets_env)

    def test_data_only_keeps_this_servers_settings(self):
        upload = self.first_server(config=False)
        self.second_server(done=True)
        hubctl.check_restore(self.paths, str(self.secret), upload)
        summary = json.loads((self.paths.data / "restore" / "summary.json").read_text())
        self.assertEqual((summary["config"], summary["tunnel"]), (False, False))
        hubctl.apply_restore(self.paths, now=1_800_000_000)
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertEqual(env["HUB_TOKEN_KEY"], "old-key")                   # the data opens
        self.assertEqual((env["HUB_BASE_URL"], env["RESEND_API_KEY"], env["HUB_TLS_PORT"]),
                         ("https://hub2.example.de", "second-mail", "443"))
        self.assertNotIn("TUNNEL_TOKEN", env)
        self.assertNotIn("COMPOSE_PROFILES", env)
        self.assertNotIn(("rm", "-sf", "tunnel"), self.calls)
        self.assertEqual(self.settings(), {"backup_hour": "22", "backup.recipient": "age1second", "setup.done": "1"})
        conn = sqlite3.connect(self.paths.data / "hub.db")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 2)   # the data of the backup
        conn.close()
        self.assertIs(json.loads((self.paths.results / "restore.json").read_text())["config"], False)

    def test_data_only_in_a_set_up_lets_the_set_up_go_on(self):
        upload = self.first_server(config=False)
        self.second_server(done=False)
        hubctl.check_restore(self.paths, str(self.secret), upload)
        hubctl.apply_restore(self.paths)
        self.assertEqual(self.settings(), {"backup_hour": "22", "backup.recipient": "age1second", "setup.started": "1"})

    def test_with_settings_everything_comes_back(self):
        upload = self.first_server(config=True)
        self.second_server(done=False)
        hubctl.check_restore(self.paths, str(self.secret), upload)
        summary = json.loads((self.paths.data / "restore" / "summary.json").read_text())
        self.assertEqual((summary["config"], summary["tunnel"]), (True, True))
        hubctl.apply_restore(self.paths)
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertEqual((env["TUNNEL_TOKEN"], env["COMPOSE_PROFILES"]), ("first-tunnel", "tunnel"))
        self.assertEqual((env["HUB_BASE_URL"], env["RESEND_API_KEY"]), ("https://hub.example.de", "first-mail"))
        self.assertEqual(env["HUB_TLS_PORT"], "443")                        # the device's port stays
        self.assertEqual(self.settings(), {"backup_hour": "3", "backup.recipient": "age1first", "setup.done": "1"})

    def test_both_kinds_are_kept_together_by_time(self):
        folder = self.paths.backups
        folder.mkdir()
        day = datetime.date(2026, 11, 30)
        for n in range(12):
            kind = "data" if n % 2 else "backup"
            (folder / f"agent-hub-{kind}-{day - datetime.timedelta(days=n):%Y-%m-%d}-0315.zip.age").write_bytes(b"x")
        gone = hubctl.prune(folder)
        self.assertIn("agent-hub-data-2026-11-23-0315.zip.age", gone)          # the 8th newest, a Monday
        self.assertTrue((folder / "agent-hub-data-2026-11-29-0315.zip.age").exists())
        self.assertTrue((folder / "agent-hub-backup-2026-11-24-0315.zip.age").exists())   # the 7th newest
        self.assertTrue((folder / "agent-hub-backup-2026-11-22-0315.zip.age").exists())   # a Sunday

    # --- the extra drive
    def drive(self, own: bool = True) -> Path:
        """/scan/mnt/stick of the test: a folder here; folders under /scan/mnt get an st_dev of their own when `own`."""
        scan = Path(self.tmp.name) / "scan"
        stick = scan / "mnt" / "stick"
        stick.mkdir(parents=True)
        patch = mock.patch.object(hubctl, "SCAN", scan)
        patch.start()
        self.addCleanup(patch.stop)
        real = os.stat
        def stat(path, *args, **kwargs):
            result = real(path, *args, **kwargs)
            if own and Path(path).parent == stick.parent:   # every drive under /scan/mnt of the test
                return os.stat_result((result.st_mode, result.st_ino, result.st_dev + 1, *tuple(result)[3:]))
            return result
        patch = mock.patch.object(hubctl.os, "stat", stat)
        patch.start()
        self.addCleanup(patch.stop)
        # the mount table: a whole file system at /mnt/stick, or (unplugged) only the bind of /mnt itself
        table = f"31 25 8:17 /mnt {scan}/mnt rw - ext4 /dev/sda2 rw\n"
        if own:
            table += f"32 31 8:33 / {scan}/mnt/stick rw - exfat /dev/sdb1 rw\n"
        patch = mock.patch.object(hubctl, "_mountinfo", lambda: table)
        patch.start()
        self.addCleanup(patch.stop)
        return stick

    def test_a_backup_goes_to_the_drive_too_and_is_kept_there_like_here(self):
        stick = self.drive()
        made = hubctl.make_backup(self.paths, str(self.secret.to_public()))
        self.assertEqual(hubctl.copy_to_drive(self.paths, made["name"], "/mnt/stick"), "ok")
        copied = stick / "agent-hub-backups" / made["name"]
        self.assertEqual(copied.read_bytes(), (self.paths.backups / made["name"]).read_bytes())
        self.assertEqual([p.name for p in (stick / "agent-hub-backups").iterdir()], [made["name"]])   # no test file left

    def test_an_unplugged_drive_is_never_written_to(self):
        stick = self.drive(own=False)   # only the empty folder on the system disk is left
        real = os.stat
        other = mock.patch.object(hubctl.os, "stat", lambda path, *a, **k: os.stat_result(
            (*tuple(real(path))[:2], real(path).st_dev + (Path(path) == stick), *tuple(real(path))[3:])))
        other.start()   # even when the hub's data lie on a disk of their own (the folder has another st_dev)
        self.addCleanup(other.stop)
        made = hubctl.make_backup(self.paths, str(self.secret.to_public()))
        self.assertEqual(hubctl.copy_to_drive(self.paths, made["name"], "/mnt/stick"), "missing")
        self.assertEqual(list(stick.iterdir()), [])

    def test_only_plain_paths_under_mnt_or_media_are_drives(self):
        for bad in ("/etc", "/mnt/../etc", "mnt/x", "/mnt/a/../../etc", "/media/x;rm", "", None, "/mnt/a\nb"):
            self.assertIsNone(hubctl.drive_path(bad), bad)
        self.assertEqual(hubctl.drive_path("/media/alex/USB STICK"), hubctl.SCAN / "media/alex/USB STICK")
        self.assertEqual(hubctl.test_drive(self.paths, "/etc"), "missing")

    def test_the_drives_are_read_from_the_mount_table(self):
        stick = self.drive()
        scan = stick.parent.parent
        info = (f"31 25 8:17 /mnt {scan}/mnt rw - ext4 /dev/sda2 rw\n"              # the folder /mnt of the system disk
                f"32 31 8:33 / {scan}/mnt/stick rw,relatime - exfat /dev/sdb1 rw\n"
                f"33 31 0:40 / {scan}/mnt/ram rw - tmpfs tmpfs rw\n"
                f"34 31 0:51 /backup {scan}/mnt/nas rw - cifs //nas/share rw\n")    # a NAS share (its folder)
        (scan / "mnt" / "nas").mkdir()
        found = hubctl.list_drives(self.paths, info)
        self.assertEqual([(d["path"], d["type"]) for d in found], [("/mnt/nas", "cifs"), ("/mnt/stick", "exfat")])
        self.assertGreater(found[0]["size"], 0)
        self.assertTrue(stick.exists())

    def test_a_put_back_that_breaks_goes_back_to_the_state_before(self):
        upload = self.upload(self.backup())
        self.change_everything()
        hubctl.check_restore(self.paths, str(self.secret), upload)
        with mock.patch.object(hubctl, "merge_env", side_effect=OSError("disk full")):
            with self.assertRaises(hubctl.Failed) as failed:
                hubctl.apply_restore(self.paths)
        self.assertEqual(str(failed.exception), "apply")
        self.assertEqual((self.paths.data / "files" / "1" / "5").read_bytes(), b"changed")
        self.assertEqual((self.paths.claude / "1" / "token.enc").read_bytes(), b"other token")
        self.assertTrue((self.paths.work / "tasks" / "9" / "half.py").exists())
        self.assertEqual(hubctl.read_env(self.paths.app / ".env")["HUB_TOKEN_KEY"], "new-key")
        self.assertEqual(self.calls[-1], ("up", "-d", "--no-build"))       # the hub runs again

    def test_nothing_is_put_back_without_a_check(self):
        with self.assertRaises(hubctl.Failed) as failed:
            hubctl.apply_restore(self.paths)
        self.assertEqual(str(failed.exception), "not_checked")
        self.assertEqual(self.calls, [])

    # --- .env
    def test_merge_env_keeps_the_rest_and_refuses_a_second_line(self):
        path = self.paths.app / ".env"
        hubctl.merge_env(path, {"HUB_BASE_URL": "https://new.example.de", "RUNNER_TOKEN": None, "MAIL_FROM": "a@b.de"})
        text = path.read_text()
        self.assertIn("# hub\n", text)
        self.assertIn("HUB_BASE_URL=https://new.example.de\n", text)
        self.assertNotIn("RUNNER_TOKEN", text)
        self.assertIn("MAIL_FROM=a@b.de\n", text)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        for bad in ({"HUB_BASE_URL": "x\nRUNNER_TOKEN=evil"}, {"bad key": "x"}, {"X": "\x00"}):
            with self.assertRaises(hubctl.Failed):
                hubctl.merge_env(path, bad)
        self.assertNotIn("evil", path.read_text())

    def test_settings_switch_the_tunnel_with_its_token(self):
        saved = []
        hubctl.apply_settings(self.paths, {"TUNNEL_TOKEN": "eyJ" + "a" * 60}, lambda: saved.append(1))
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertEqual(env["COMPOSE_PROFILES"], "tunnel")
        self.assertEqual(saved, [1])
        self.assertEqual(self.calls[-1], ("up", "-d", "--no-build"))
        hubctl.apply_settings(self.paths, {"TUNNEL_TOKEN": ""})
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertNotIn("TUNNEL_TOKEN", env)
        self.assertNotIn("COMPOSE_PROFILES", env)
        self.assertIn(("rm", "-sf", "tunnel"), self.calls)
        for bad in ({"RUNNER_TOKEN": "x"}, {"HUB_PORT": "1"}, {}):
            with self.assertRaises(hubctl.Failed):
                hubctl.apply_settings(self.paths, bad)

    # --- one job
    def test_a_job_reads_and_deletes_its_payload_and_answers_in_the_data_folder(self):
        self.paths.jobs.mkdir(parents=True)
        payload = self.paths.jobs / "4.json"
        payload.write_text(json.dumps({"action": "backup", "payload": {"recipient": str(self.secret.to_public())}}))
        self.assertEqual(hubctl.run(self.paths, 4), 0)
        self.assertFalse(payload.exists())
        answer = json.loads((self.paths.results / "4.json").read_text())
        self.assertTrue(answer["ok"])
        self.assertTrue(answer["name"].startswith("agent-hub-backup-"))
        payload.write_text(json.dumps({"action": "format-disk", "payload": {}}))
        self.assertEqual(hubctl.run(self.paths, 4), 1)
        self.assertEqual(json.loads((self.paths.results / "4.json").read_text()), {"ok": False, "reason": "unknown"})
        self.assertEqual(hubctl.run(self.paths, 99), 1)                     # no payload: a clean failure
        for action in ("restart", "stop"):
            payload.write_text(json.dumps({"action": action, "payload": {}}))
            self.calls.clear()
            self.assertEqual(hubctl.run(self.paths, 4), 0)
            self.assertEqual(self.calls, [(action, *hubctl.SERVICES)])     # the services behind the gate, nothing else
        self.assertNotIn("gate", hubctl.SERVICES)
        self.assertNotIn("tunnel", hubctl.SERVICES)
        self.assertEqual(json.loads((self.paths.results / "99.json").read_text())["reason"], "no_job")


# A stand-in for deploy/steps/run.sh: as 30-code.sh it moves the code to app.old, puts the new one in place and writes
# web/app/VERSION; it fails when the new version carries a file FAIL. Run with the old code itself, it only notes that.
STEPS = """set -e
APP=$HUB_DIR/app
if [ "$SRC" = "$APP" ]; then echo old-steps >> "$HUB_DIR/ran"; exit 0; fi
mv "$APP" "$APP.old"; mkdir -p "$APP/web/app"; cp "$APP.old/.env" "$APP/.env"; cp -r "$SRC/deploy" "$APP/"
git -C "$SRC" log -1 --format='%H %cs' > "$APP/web/app/VERSION"
echo new-steps >> "$HUB_DIR/ran"
echo "== Images bauen"
[ ! -f "$SRC/FAIL" ]
"""
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.base = base
        self.env = {"HUB_BASE_DIR": str(base), "HUB_APP_DIR": str(base / "app"), "HUB_DATA_DIR": str(base / "data"),
                    "HUB_CLAUDE_DIR": str(base / "claude"), "HUB_WORK_DIR": str(base / "work"),
                    "HUB_BACKUP_DIR": str(base / "backups"), "HUB_NAME": "agent-hub"}
        self.paths = hubctl.Paths(self.env)
        self.source = base / "source"
        (self.source / "deploy" / "steps").mkdir(parents=True)
        (self.source / "deploy" / "steps" / "run.sh").write_text(STEPS)
        self.commit = self.save("first")
        app = self.paths.app
        (app / "web" / "app").mkdir(parents=True)
        (app / "deploy" / "steps").mkdir(parents=True)
        (app / "deploy" / "steps" / "run.sh").write_text(STEPS)
        (app / "web" / "app" / "VERSION").write_text("a" * 40 + " 2026-11-01\n")
        (app / ".env").write_text(f"HUB_DATA_HOST_DIR={base}/data\nHUB_SOURCE={self.source}\nHUB_BRANCH=main\n")
        self.paths.data.mkdir()
        # The real check wants https; the throwaway source is a folder.
        self.real_source = hubctl._SOURCE
        patcher = mock.patch.object(hubctl, "_SOURCE", re.compile(re.escape(str(self.source))))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, text: str) -> str:
        if not (self.source / ".git").exists():
            subprocess.run([*GIT, "init", "-q", str(self.source)], check=True)
        (self.source / "note.txt").write_text(text)
        subprocess.run([*GIT, "-C", str(self.source), "add", "-A"], check=True)
        subprocess.run([*GIT, "-C", str(self.source), "commit", "-qm", text], check=True)
        return subprocess.run(["git", "-C", str(self.source), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    def ran(self) -> list[str]:
        path = self.base / "ran"
        return path.read_text().split() if path.exists() else []

    def test_the_newest_version_is_put_in_place_by_its_own_steps(self):
        result = hubctl.update(self.paths)
        self.assertEqual(result, {"commit": self.commit, "before": "a" * 40})
        self.assertEqual(hubctl.installed_version(self.paths), self.commit)
        self.assertTrue((self.base / "app.old").is_dir())
        self.assertEqual(self.ran(), ["new-steps"])
        self.assertFalse((self.base / "update-src").exists())      # the fetched copy goes
        self.assertIn("Images bauen", (self.paths.results / "update.log").read_text())

    def test_nothing_new_nothing_done(self):
        hubctl.update(self.paths)
        self.assertEqual(hubctl.update(self.paths), {"commit": self.commit, "same": True})
        self.assertEqual(self.ran(), ["new-steps"])

    def test_a_version_that_does_not_come_up_goes_back_to_the_old_one(self):
        (self.source / "FAIL").write_text("")
        self.save("broken")
        with self.assertRaisesRegex(hubctl.Failed, "rolled_back"):
            hubctl.update(self.paths)
        self.assertEqual(hubctl.installed_version(self.paths), "a" * 40)   # the old code is back in place
        self.assertTrue((self.base / "app.failed").is_dir())               # the new one stays aside to look at
        self.assertEqual(self.ran(), ["new-steps", "old-steps"])           # the old code was built and started again
        self.assertIn("Zurück zur vorigen Version", (self.paths.results / "update.log").read_text())

    def test_a_failure_before_the_swap_leaves_the_code_alone(self):
        broken = self.source / "deploy" / "steps" / "run.sh"
        broken.write_text("echo Voraussetzungen; exit 1\n")
        self.save("check fails")
        with self.assertRaisesRegex(hubctl.Failed, "steps"):
            hubctl.update(self.paths)
        self.assertEqual(hubctl.installed_version(self.paths), "a" * 40)
        self.assertEqual(self.ran(), [])

    def test_only_a_hub_with_its_data_outside_and_a_plain_source(self):
        env = self.paths.app / ".env"
        env.write_text(f"HUB_SOURCE={self.source}\n")                    # the first hub: data in the code folder
        with self.assertRaisesRegex(hubctl.Failed, "no_source"):
            hubctl.update(self.paths)
        bad = [("http://github.com/x/y.git", "main"), ("https://github.com/x/y.git --upload-pack=sh", "main"),
               ("file:///etc", "main"), ("-uhttps://x/y", "main"), ("git@github.com:x/y.git", "main"), ("", "main"),
               ("https://github.com/x/y.git", "-b"), ("https://github.com/x/y.git", "main; rm"),
               ("https://github.com/x/y.git", "../x")]
        with mock.patch.object(hubctl, "_SOURCE", self.real_source):
            for source, branch in bad:
                env.write_text(f"HUB_DATA_HOST_DIR=/d\nHUB_SOURCE={source}\nHUB_BRANCH={branch}\n")
                with self.assertRaisesRegex(hubctl.Failed, "no_source", msg=(source, branch)):
                    hubctl.update(self.paths)
        self.assertEqual(self.ran(), [])

    def test_the_job_answers_with_the_end_of_the_log_when_it_fails(self):
        (self.source / "FAIL").write_text("")
        self.save("broken")
        self.paths.jobs.mkdir(parents=True)
        (self.paths.jobs / "7.json").write_text(json.dumps({"action": "update", "payload": {}}))
        self.assertEqual(hubctl.run(self.paths, 7), 1)
        answer = json.loads((self.paths.results / "7.json").read_text())
        self.assertEqual((answer["ok"], answer["reason"]), (False, "rolled_back"))
        self.assertIn("== Images bauen", answer["log"])
        self.assertLessEqual(len(answer["log"]), hubctl.LOG_LINES)


def make_pair() -> tuple[str, str]:
    """A throwaway certificate and its key in PEM, as Cloudflare's origin certificate comes."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hub2.example.de")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=30)).sign(key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM).decode(),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode())


class TlsTest(unittest.TestCase):
    """The gate's HTTPS door for a server with its own public IP (28.11.2026)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        env = {"HUB_BASE_DIR": str(base), "HUB_APP_DIR": str(base / "app"), "HUB_DATA_DIR": str(base / "data"),
               "HUB_CLAUDE_DIR": str(base / "claude"), "HUB_WORK_DIR": str(base / "work"),
               "HUB_BACKUP_DIR": str(base / "backups"), "HUB_NAME": "agent-hub"}
        self.paths = hubctl.Paths(env)
        for folder in ("app", "data", "work"):
            (base / folder).mkdir()
        (self.paths.app / ".env").write_text("HUB_PORT=8080\n")
        self.calls, self.asked = [], []
        for patcher in (mock.patch.object(hubctl, "compose", side_effect=lambda paths, *args: self.calls.append(args)),
                        mock.patch.object(hubctl, "port_free", side_effect=lambda port: self.asked.append(port) or port != 443)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cert, self.key = make_pair()

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_pair_goes_in_place_for_the_gate_only(self):
        changes = hubctl.apply_tls(self.paths, {"cert": self.cert, "key": self.key, "port": 8443})
        folder = self.paths.base / "tls"
        self.assertEqual(changes, {"HUB_TLS_HOST_DIR": str(folder), "HUB_TLS_BIND": "0.0.0.0", "HUB_TLS_PORT": "8443"})
        self.assertEqual((folder / "key.pem").read_text(), self.key)
        self.assertEqual(os.stat(folder / "key.pem").st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(folder / "key.pem").st_uid, hubctl.GATE_UID)
        self.assertEqual((folder / "enable.on").read_text(), "include /etc/nginx/hub/tls.conf;\n")
        self.assertEqual(self.asked, [8443])
        self.assertFalse((self.paths.jobs / "tls-check").exists())       # the trial copy of the key is gone

    def test_no_pair_no_change(self):
        _, other_key = make_pair()
        for tls in ({"cert": self.cert, "key": other_key, "port": 443}, {"cert": "x", "key": self.key, "port": 443},
                    {"cert": self.cert, "key": self.key.replace("PRIVATE", "PUBLIC"), "port": 443}):
            with self.assertRaisesRegex(hubctl.Failed, "bad_cert"):
                hubctl.apply_tls(self.paths, tls)
        for port in (0, 70000, "x"):
            with self.assertRaisesRegex(hubctl.Failed, "bad_value"):
                hubctl.apply_tls(self.paths, {"cert": self.cert, "key": self.key, "port": port})
        self.assertFalse((self.paths.base / "tls").exists())

    def test_a_port_in_use_is_refused_and_the_own_port_is_not_asked_again(self):
        with self.assertRaisesRegex(hubctl.Failed, "port_taken"):
            hubctl.apply_tls(self.paths, {"cert": self.cert, "key": self.key, "port": 443})
        (self.paths.app / ".env").write_text("HUB_TLS_PORT=443\n")      # the gate holds it already: a new certificate
        self.asked.clear()
        hubctl.apply_tls(self.paths, {"cert": self.cert, "key": self.key, "port": 443})
        self.assertEqual(self.asked, [])

    def test_a_new_port_keeps_the_saved_pair(self):
        hubctl.apply_tls(self.paths, {"cert": self.cert, "key": self.key, "port": 8443})
        (self.paths.app / ".env").write_text("HUB_TLS_PORT=8443\n")
        changes = hubctl.apply_tls(self.paths, {"port": 9443, "keep": True})
        self.assertEqual(changes["HUB_TLS_PORT"], "9443")
        self.assertEqual((self.paths.base / "tls" / "cert.pem").read_text(), self.cert)
        shutil.rmtree(self.paths.base / "tls")
        with self.assertRaisesRegex(hubctl.Failed, "bad_cert"):              # nothing saved to keep
            hubctl.apply_tls(self.paths, {"port": 9443, "keep": True})

    def test_settings_switch_the_door_and_off_removes_it(self):
        hubctl.apply_settings(self.paths, {}, tls={"cert": self.cert, "key": self.key, "port": 8443})
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertEqual((env["HUB_TLS_PORT"], env["HUB_TLS_BIND"]), ("8443", "0.0.0.0"))
        self.assertIn(("up", "-d", "--no-build", "--force-recreate", "gate"), self.calls)
        hubctl.apply_settings(self.paths, {"HUB_BASE_URL": "https://hub2.example.de"}, tls="off")
        env = hubctl.read_env(self.paths.app / ".env")
        self.assertNotIn("HUB_TLS_PORT", env)
        self.assertFalse((self.paths.base / "tls").exists())
        with self.assertRaisesRegex(hubctl.Failed, "bad_value"):
            hubctl.apply_settings(self.paths, {})


class TailnetJoinTest(unittest.TestCase):
    """The server joins the owner's network: the fixed script in the server's namespaces, the key only in a root-only
    file for the time of the run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        env = {"HUB_BASE_DIR": str(base), "HUB_APP_DIR": str(base / "app"), "HUB_DATA_DIR": str(base / "data"),
               "HUB_CLAUDE_DIR": str(base / "claude"), "HUB_WORK_DIR": str(base / "work"),
               "HUB_BACKUP_DIR": str(base / "backups"), "HUB_NAME": "agent-hub"}
        self.paths = hubctl.Paths(env)
        script = base / "tailnet.sh"
        script.write_text("echo the script")
        patcher = mock.patch.object(hubctl, "TAILNET_SCRIPT", script)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.seen = {}

    def fake(self, code=0, out="ADDRESS=100.101.2.3\n"):
        def run(command, **options):
            keyfile = Path(command[command.index("--auth-key-file") + 1])
            self.seen.update(command=command, key=keyfile.read_text(), mode=keyfile.stat().st_mode & 0o777, **options)
            return subprocess.CompletedProcess(command, code, out, "")
        return run

    def test_the_script_runs_on_the_server_and_the_key_is_gone(self):
        found = hubctl.join_tailnet(self.paths, "tskey-auth-abcdef0123456789", run=self.fake())
        self.assertEqual(found, {"address": "100.101.2.3"})
        command = self.seen["command"]
        self.assertEqual(command[:9], ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--"])
        self.assertEqual(command[9:12], ["bash", "-c", "echo the script"])
        self.assertNotIn("tskey-auth-abcdef0123456789", " ".join(command))       # never on a command line
        self.assertEqual((self.seen["key"], self.seen["mode"]), ("tskey-auth-abcdef0123456789", 0o600))
        self.assertFalse((self.paths.jobs / "tailnet.key").exists())
        hubctl.join_tailnet(self.paths, "hskey-auth-0123456789ab", "https://hs.example.org", run=self.fake())
        self.assertEqual(self.seen["command"][-2:], ["--login-server", "https://hs.example.org"])

    def test_failures_say_why_and_leave_no_key(self):
        for code, out, reason in ((3, "", "tailnet_settings"), (1, "", "tailnet_failed"), (0, "no address", "tailnet_failed")):
            with self.assertRaises(hubctl.Failed) as caught:
                hubctl.join_tailnet(self.paths, "tskey-auth-abcdef0123456789", run=self.fake(code, out))
            self.assertEqual(str(caught.exception), reason)
            self.assertFalse((self.paths.jobs / "tailnet.key").exists())

    def test_odd_input_runs_nothing(self):
        for key, server in (("short", ""), ("tskey with space 0123456789", ""), ("tskey-auth-abcdef0123456789", "http://x"),
                            ("tskey-auth-abcdef0123456789", "https://x/../y"), ("tskey-auth-abcdef0123456789", "https://a;b")):
            with self.assertRaises(hubctl.Failed):
                hubctl.join_tailnet(self.paths, key, server, run=self.fake())
        self.assertEqual(self.seen, {})


if __name__ == "__main__":
    unittest.main()
