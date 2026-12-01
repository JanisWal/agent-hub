"""Jobs on the server (hostjobs.py) and the backup around them (backups.py, routes/backup.py): one job at a time, the
payload is handed out once and cleared, answers come as files, the nightly backup, the recovery key, uploads in pieces,
downloads with the password, and who may do what."""
import json
import os
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from app import backuppage, backups, db, hostjobs, users
from app.routes import backup as routes, runner


def request(ip="192.168.1.20", **headers):
    return types.SimpleNamespace(headers=headers, client=types.SimpleNamespace(host=ip), cookies={})


class HostJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "hub.db")
        self.owner = users.create_user("owner@example.com", "Own3r!pass", role="owner")

    def tearDown(self):
        self.tmp.cleanup()

    def answer(self, job_id, **result):
        folder = hostjobs.results_dir()
        folder.mkdir(exist_ok=True)
        (folder / f"{job_id}.json").write_text(json.dumps(result))

    def test_a_job_is_handed_out_once_and_its_payload_is_cleared(self):
        job = hostjobs.request("restore-check", {"identity": "AGE-SECRET-KEY-1ABC"}, self.owner.id)
        claimed = hostjobs.claim_next()
        self.assertEqual(claimed, {"id": job, "action": "restore-check", "payload": {"identity": "AGE-SECRET-KEY-1ABC"}})
        self.assertIsNone(hostjobs.claim_next())
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT payload FROM host_jobs").fetchone()[0], "{}")   # the key is gone
        self.assertEqual(hostjobs.state(job_id=job)["state"], "running")

    def test_one_job_at_a_time_and_the_answer_comes_as_a_file(self):
        first = hostjobs.request("backup", {"recipient": "age1x"})
        self.assertIsNone(hostjobs.request("settings", {"values": {}}))
        hostjobs.claim_next()
        self.assertIsNone(hostjobs.request("backup"))
        self.answer(first, ok=True, name="agent-hub-backup-2026-11-27-0315.zip.age", size=1234)
        state = hostjobs.state(job_id=first)
        self.assertEqual((state["state"], state["detail"]["size"]), ("ok", 1234))
        self.assertFalse((hostjobs.results_dir() / f"{first}.json").exists())
        self.assertIsNotNone(hostjobs.request("settings", {"values": {}}))

    def test_jobs_that_nobody_took_or_that_never_answered_count_as_failed(self):
        job = hostjobs.request("backup")
        later = int(time.time()) + hostjobs.FRESH_SECONDS + 5
        self.assertEqual(hostjobs.state(job_id=job, now=later)["detail"], {"reason": "not_taken"})
        job = hostjobs.request("settings", now=later)
        hostjobs.claim_next(now=later)
        much_later = later + hostjobs.TIMEOUT["settings"] + 5
        self.assertEqual(hostjobs.state(job_id=job, now=much_later)["detail"], {"reason": "timeout"})
        self.assertFalse(hostjobs.busy(now=much_later))

    def test_unknown_actions_are_refused(self):
        for action in ("", "format", "backup; rm -rf /"):
            with self.assertRaises(ValueError):
                hostjobs.request(action)

    def test_the_runner_routes(self):
        job = hostjobs.request("backup", {"recipient": "age1x"})
        self.assertEqual(runner.host_claim()["job"]["id"], job)
        self.assertEqual(runner.host_claim(), {"ok": True, "job": None})
        self.assertEqual(runner.host_failed(job), {"ok": True})
        self.assertEqual(hostjobs.state(job_id=job)["detail"], {"reason": "not_started"})
        self.assertEqual(runner.host_failed(job).status_code, 409)

    # --- the nightly backup
    def test_the_nightly_backup_needs_a_key_and_comes_once_a_day_at_its_hour(self):
        night = time.mktime((2026, 11, 27, 2, 0, 0, 0, 0, -1))
        self.assertIsNone(hostjobs.claim_next(now=int(night) + 3600))     # no key: no backup
        backups.new_key()
        self.assertIsNone(hostjobs.claim_next(now=int(night)))            # 02:00, the hour is 03
        job = hostjobs.claim_next(now=int(night) + 3600)                   # 03:00
        self.assertEqual((job["action"], job["payload"]["recipient"]), ("backup", backups.recipient()))
        self.answer(job["id"], ok=True, size=1)
        self.assertIsNone(hostjobs.claim_next(now=int(night) + 7200))     # once a day
        self.assertIsNotNone(hostjobs.claim_next(now=int(night) + 86400 + 3600))   # the next night again
        self.assertTrue(hostjobs.state(action="backup")["auto"])
        self.assertIs(job["payload"]["config"], True)                      # the regular one holds the settings

    def test_the_schedule_has_hour_minute_and_weekdays(self):
        backups.new_key()
        backups.set_schedule(22, 30, 1 | 4)                                # Monday and Wednesday, 22:30
        monday = time.mktime((2026, 11, 30, 22, 29, 0, 0, 0, -1))           # 30.11.2026 is a Monday
        self.assertEqual(backups.due(monday), "")                          # a minute early
        self.assertTrue(backups.due(monday + 60))
        self.assertEqual(backups.due(monday + 86400 + 60), "")             # Tuesday: not one of its days
        self.assertTrue(backups.due(monday + 2 * 86400 + 60))              # Wednesday
        backups.set_schedule(22, 30, 0)
        self.assertEqual(backups.due(monday + 60), "")                     # never
        for bad in ((24, 0, 1), (3, 10, 1), (3, 0, 128), (3, 0, -1)):
            with self.assertRaises(ValueError, msg=bad):
                backups.set_schedule(*bad)
        self.assertEqual(backups.schedule(), (22, 30, 0))


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "hub.db")
        self.owner = users.create_user("owner@example.com", "Own3r!pass", role="owner")
        self.sup = users.create_user("super@example.com", "Sup3r!pass", role="superadmin")
        self.admin = users.create_user("admin@example.com", "Adm1n!pass", role="admin")
        self.user = users.create_user("user@example.com", "Us3r!pass1", role="user")
        self.folder = Path(self.tmp.name) / "backups"
        self.folder.mkdir()
        patcher = mock.patch.dict(os.environ, {"HUB_BACKUP_DIR": str(self.folder)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_recovery_key_keeps_only_its_public_half_on_the_server(self):
        text = backups.new_key()
        line = backups.key_line(text)
        self.assertTrue(line.startswith("AGE-SECRET-KEY-1"))
        self.assertTrue(backups.recipient().startswith("age1"))
        with db.connect() as conn:
            stored = " ".join(row[0] for row in conn.execute("SELECT value FROM server_settings"))
        self.assertNotIn(line, stored)
        self.assertEqual(backups.key_line("# only a comment\nAGE-SECRET-KEY-1NOTREAL"), "")
        self.assertEqual(backups.key_line(f"# my key\n  {line}  \n"), line)

    def test_only_the_owner_makes_a_key_and_replacing_one_asks_for_the_password(self):
        for who in (self.sup, self.admin, self.user):
            self.assertEqual(routes.make_key(request(), "", who).status_code, 403)
        first = routes.make_key(request(), "", self.owner)
        self.assertTrue(first["ok"] and "AGE-SECRET-KEY-1" in first["key"])
        self.assertEqual(routes.make_key(request(), "wrong", self.owner).status_code, 403)
        self.assertEqual(backups.key_line(first["key"]), backups.key_line(first["key"]))
        second = routes.make_key(request(), "Own3r!pass", self.owner)
        self.assertNotEqual(backups.key_line(second["key"]), backups.key_line(first["key"]))

    def test_back_up_now_needs_a_key_and_is_for_owner_and_superadmin(self):
        self.assertEqual(routes.backup_now("all", self.owner).status_code, 409)       # no key yet
        backups.new_key()
        for who in (self.admin, self.user):
            self.assertEqual(routes.backup_now("all", who).status_code, 403)
        self.assertEqual(routes.backup_now("all", self.sup), {"ok": True})
        self.assertEqual(routes.backup_now("all", self.owner).status_code, 409)       # one at a time
        self.assertEqual(routes.backup_state(self.owner)["job"]["state"], "running")
        self.assertEqual(routes.backup_state(self.user).status_code, 403)

    def test_a_download_needs_the_password_and_works_once(self):
        name = "agent-hub-backup-2026-11-27-0315.zip.age"
        (self.folder / name).write_bytes(b"sealed")
        (self.folder / "notes.txt").write_text("not a backup")
        self.assertEqual([item["name"] for item in backups.listing()], [name])
        self.assertEqual(routes.ask_download(request(), name, "wrong", self.owner).status_code, 403)
        self.assertEqual(routes.ask_download(request(), "notes.txt", "Own3r!pass", self.owner).status_code, 404)
        self.assertEqual(routes.ask_download(request(), name, "Adm1n!pass", self.admin).status_code, 403)
        url = routes.ask_download(request(), name, "Own3r!pass", self.owner)["url"]
        token = url.split("t=", 1)[1]
        self.assertEqual(Path(routes.download(token, self.owner).path).name, name)
        with self.assertRaises(routes.HTTPException):
            routes.download(token, self.owner)                                   # once

    def test_an_upload_comes_in_order_and_needs_room(self):
        self.assertEqual(backups.receive(0, b"abc", 6), "more")
        with self.assertRaises(ValueError) as wrong:
            backups.receive(5, b"x", 6)
        self.assertEqual(str(wrong.exception), "offset")
        with self.assertRaises(ValueError):
            backups.receive(3, b"defg", 6)                                       # more than said
        self.assertEqual(backups.received(), 3)                              # where the page goes on after a lost answer
        self.assertEqual(backups.receive(3, b"def", 6), "done")
        self.assertTrue(backups.uploaded())
        self.assertEqual((backups.restore_dir() / "upload.age").read_bytes(), b"abcdef")
        with mock.patch.object(backups.shutil, "disk_usage", return_value=types.SimpleNamespace(free=10)):
            with self.assertRaises(ValueError) as full:
                backups.receive(0, b"a", 6)
        self.assertEqual(str(full.exception), "size")

    def test_a_backup_from_a_newer_hub_is_recognised(self):
        with db.connect() as conn:
            ours = {row[0]: [c[1] for c in conn.execute(f'PRAGMA table_info("{row[0]}")')]
                    for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
        self.assertFalse(backups.newer_than_us({"schema": ours}))
        older = dict(ours, users=[c for c in ours["users"] if c != "deleted_at"])
        self.assertFalse(backups.newer_than_us({"schema": older}))               # db.py adds what is missing
        from_before = dict(ours, board_items=ours["board_items"] + ["needs"], agent_tasks=ours["agent_tasks"] + ["needs"])
        self.assertFalse(backups.newer_than_us({"schema": from_before}))         # columns taken out since (db.RETIRED)
        self.assertTrue(backups.newer_than_us({"schema": dict(ours, users=ours["users"] + ["future"])}))
        self.assertTrue(backups.newer_than_us({"schema": dict(ours, future_table=["id"])}))

    def test_putting_back_is_the_owners_and_never_through_the_tunnel(self):
        owner_req = request()
        with mock.patch.object(routes.setup, "open_for", return_value=False):
            for who in (self.sup, self.admin, self.user, None):
                owner_req.cookies = {routes.COOKIE_NAME: users.create_session(who.id)} if who else {}
                with self.assertRaises(routes.HTTPException):
                    routes.restorer(owner_req)
            owner_req.cookies = {routes.COOKIE_NAME: users.create_session(self.owner.id)}
            self.assertEqual(routes.restorer(owner_req).id, self.owner.id)

    def test_checking_needs_a_valid_key_and_an_upload_and_applying_a_checked_backup(self):
        self.assertEqual(routes.check(request(), "nonsense", self.owner).status_code, 400)
        key = backups.key_line(backups.new_key())
        self.assertEqual(routes.check(request(), key, self.owner).status_code, 409)   # nothing uploaded
        backups.receive(0, b"abc", 3)
        job = routes.check(request(), key, self.owner)["job"]
        self.assertEqual(routes.state(request(), job, self.owner), {"ok": True, "stage": "checking"})
        self.assertEqual(routes.apply(request(), "Own3r!pass", self.owner).status_code, 409)   # not checked
        hostjobs.end_open("restore-check", "x")
        summary = {"created": "2026-11-27T03:15:00", "owner": "owner@example.com", "size": 2048,
                   "counts": {"users": 2, "projects": 3, "files": 4}, "schema": {}, "tunnel": True}
        (backups.restore_dir() / "summary.json").write_text(json.dumps(summary))
        shown = routes.state(request(), 0, self.owner)
        self.assertEqual((shown["stage"], shown["summary"]["created"], shown["summary"]["projects"]),
                         ("summary", "27.11.2026 03:15", 3))
        self.assertNotIn("schema", shown["summary"])
        self.assertEqual(routes.apply(request(), "wrong", self.owner).status_code, 403)
        self.assertTrue(routes.apply(request(), "Own3r!pass", self.owner)["ok"])
        claimed = hostjobs.claim_next()
        self.assertEqual((claimed["action"], claimed["payload"]), ("restore-apply", {}))   # the content decides

    def test_back_up_now_with_the_settings_or_only_the_data_and_onto_the_drive(self):
        backups.new_key()
        backups.set_drive("/mnt/backup")
        self.assertEqual(routes.backup_now("other", self.owner).status_code, 400)
        self.assertTrue(routes.backup_now("data", self.owner)["ok"])
        payload = hostjobs.claim_next()["payload"]
        self.assertEqual((payload["config"], payload["drive"]), (False, "/mnt/backup"))

    def test_both_kinds_are_listed_by_time_with_their_content(self):
        for name in ("agent-hub-backup-2026-11-28-0300.zip.age", "agent-hub-data-2026-11-29-1015.zip.age", "other.zip"):
            (self.folder / name).write_bytes(b"x")
        found = backups.listing()
        self.assertEqual([(i["date"], i["config"]) for i in found], [("2026-11-29", False), ("2026-11-28", True)])
        html = backuppage.list_rows("de", owner=True)
        self.assertIn("Nur Daten · 1 KB", html)
        self.assertIn('data-backup-restore="agent-hub-data-2026-11-29-1015.zip.age"', html)
        self.assertNotIn("data-backup-restore", backuppage.list_rows("de", owner=False))
        self.assertEqual(html.count('class="bk-group"'), 1)                  # one card: the older ones fold open in it
        newest, rest = html.split('class="fold', 1)                         # the newest shows, the others are folded
        self.assertIn("2026-11-29-1015", newest)
        self.assertIn("Weitere Backups (1)", rest)
        self.assertIn("2026-11-28-0300", rest)
        (self.folder / "agent-hub-data-2026-11-29-1015.zip.age").unlink()
        self.assertNotIn('class="fold', backuppage.list_rows("de", owner=True))   # one backup: nothing to fold

    def test_the_drive_is_a_path_under_mnt_or_media_and_is_checked_when_chosen(self):
        for who in (self.sup, self.admin, self.user):
            self.assertEqual(routes.ask_drives("", "", who).status_code, 403)
        for bad in ("/etc", "/mnt/../etc", "mnt/x", "/mnt/a;b"):
            self.assertEqual(routes.ask_drives("1", bad, self.owner).status_code, 400, bad)
        self.assertEqual(backups.drive(), "")
        job = routes.ask_drives("1", "/mnt/backup", self.owner)["job"]
        self.assertEqual(hostjobs.claim_next()["payload"], {"path": "/mnt/backup"})
        self.assertEqual(routes.drives_state(job, self.owner), {"ok": True, "state": "running"})
        folder = hostjobs.results_dir()
        folder.mkdir(exist_ok=True)
        (folder / f"{job}.json").write_text(json.dumps({"ok": True, "test": "ok", "drives": [
            {"path": "/mnt/backup", "type": "exfat", "size": 64e9, "free": 12e9}]}))
        shown = routes.drives_state(job, self.owner)
        self.assertEqual((shown["state"], shown["chosen"], shown["text"]), ("ok", "/mnt/backup", "Das Laufwerk ist bereit."))
        self.assertEqual(shown["options"][1], ("/mnt/backup", "/mnt/backup · 12,0 GB frei"))
        self.assertEqual(backups.drive(), "/mnt/backup")
        job = routes.ask_drives("1", "", self.owner)["job"]                 # back to the server only
        self.assertEqual(hostjobs.claim_next()["payload"], {})
        self.assertEqual(backups.drive(), "")

    def test_the_weekdays_read_short(self):
        for days, text in ((127, "Täglich"), (0, "Nie"), (31, "Mo–Fr"), (1 | 4 | 16, "Mo, Mi, Fr"), (3, "Mo, Di"),
                           (64 | 32 | 1, "Mo, Sa, So"), (1 | 2 | 4 | 32 | 64, "Mo–Mi, Sa, So")):
            self.assertEqual(backuppage.days_text("de", days), text, days)

    def test_an_unplugged_drive_is_named_in_the_choices(self):
        backups.set_drive("/media/stick")
        options = backuppage.drive_options("de", [])
        self.assertEqual(options[-1], ("/media/stick", "/media/stick · nicht verbunden"))
        self.assertEqual(backuppage.drive_options("de")[-1], ("/media/stick", "/media/stick"))   # not asked yet

    def test_the_window_has_one_kind_of_control(self):
        html = backuppage.dialog("de", True)
        for part in ("data-backup-plan", "data-backup-drives", "data-backup-now", "data-backup-upload",
                     'data-bk-view="restore"', 'class="fold-head"', "lsblk -f"):
            self.assertIn(part, html)
        self.assertNotIn('class="link', html)                               # no links as buttons
        self.assertNotIn('type="checkbox"', html)                           # the tick is only in the set-up
        self.assertLess(html.index("data-backup-plan"), html.index("backup-list"))
        self.assertLess(html.index("backup-list"), html.index("data-backup-key"))   # the key at the bottom
        sup = backuppage.dialog("de", False)
        for part in ("data-backup-drives", "data-backup-key", "data-restore", "data-backup-upload"):
            self.assertNotIn(part, sup)
        self.assertIn('type="checkbox"', backuppage.setup_part("de"))
        self.assertIn('<option value="3" selected>03</option>', html)        # hour, minute, weekdays; no colon
        self.assertIn('<option value="45">45</option>', html)
        self.assertIn('id="backup-dialog" tabindex="-1"', html)             # the window can take the focus, not an "i"

    def test_the_end_of_a_backup_says_whether_the_drive_got_it(self):
        backups.new_key()
        for drive, text in ((None, "Das Backup wurde erstellt (1,2 GB)."),
                            ("ok", "Das Backup wurde erstellt (1,2 GB) und auf das Laufwerk kopiert."),
                            ("missing", "Das Backup wurde erstellt (1,2 GB). Das Laufwerk war nicht verfügbar.")):
            job = hostjobs.request("backup", {"recipient": "age1x"})
            result = {"ok": True, "name": "x", "size": 1_200_000_000}
            if drive:
                result["drive"] = drive
            folder = hostjobs.results_dir()
            folder.mkdir(exist_ok=True)
            (folder / f"{job}.json").write_text(json.dumps(result))
            self.assertEqual(backuppage.job_text("de")["text"], text)

    def test_the_summary_names_the_content(self):
        summary = {"created": "2026-11-29T09:05:00", "owner": "o@example.com", "size": 10, "counts": {}, "schema": {},
                   "config": False, "tunnel": False}
        (backups.restore_dir()).mkdir(parents=True, exist_ok=True)
        (backups.restore_dir() / "summary.json").write_text(json.dumps(summary))
        shown = routes.state(request(), 0, self.owner)["summary"]
        self.assertEqual((shown["kind"], shown["config"]), ("Nur Daten", False))

    def test_one_of_the_servers_own_backups_can_be_put_back_without_downloading(self):
        name = "agent-hub-backup-2026-11-27-0315.zip.age"
        (self.folder / name).write_bytes(b"sealed")
        key = backups.key_line(backups.new_key())
        self.assertEqual(routes.check(request(), key, self.owner, "agent-hub-backup-2026-01-01-0000.zip.age").status_code, 409)
        self.assertEqual(routes.check(request(), key, self.owner, "../etc/passwd").status_code, 409)
        job = routes.check(request(), key, self.owner, name)["job"]
        claimed = hostjobs.claim_next()
        self.assertEqual((claimed["id"], claimed["payload"]["source"]), (job, name))
        self.assertIn('data-backup-restore="%s"' % name, routes.backup_state(self.owner)["list"])
        self.assertNotIn("data-backup-restore", routes.backup_state(self.sup)["list"])   # putting back is the owner's

    def test_the_end_of_a_put_back_is_told_without_a_login_but_only_for_an_hour(self):
        self.assertEqual(routes.done(), {"ok": True, "done": None})
        folder = hostjobs.results_dir()
        folder.mkdir()
        (folder / "restore.json").write_text(json.dumps({"ok": True, "at": time.time(), "before": "before-restore-x"}))
        self.assertEqual(routes.done(), {"ok": True, "done": True, "reason": ""})
        (folder / "restore.json").write_text(json.dumps({"ok": True, "at": time.time() - 4000}))
        self.assertEqual(routes.done(), {"ok": True, "done": None})


if __name__ == "__main__":
    unittest.main()
