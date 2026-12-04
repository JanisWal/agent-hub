"""A whole project as one ZIP and back (projectzip.py): the round trip, and what a hostile file can not do."""
import io
import json
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path

from app import board, db, files, projects, projectzip, todos, users
from tests.helpers import upload_part


def zip_of(entries: dict, manifest: dict | None = None, links=()) -> bytes:
    """A ZIP in memory; `entries` name -> bytes; `links` names stored as symbolic links."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
        for name in links:
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
        z.writestr("manifest.json", json.dumps(manifest or {"format": projectzip.FORMAT, "version": 1, "entries": {}}))
    return out.getvalue()


def good(extra: dict | None = None) -> dict:
    base = {"project.json": json.dumps({"name": "Fremd", "description": "d"}),
            "files.json": json.dumps([{"kind": "file", "path": "a.txt", "label": "documents", "n": 1, "size": 3}]),
            "files/1": b"abc", "board.json": "[]", "todos.json": "[]", "checks.json": "[]", "chat.json": "[]"}
    base.update(extra or {})
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.original = files.FILES_DIR
        files.FILES_DIR = Path(self.tmp.name) / "files"
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.b = users.create_user("b@example.com", "Bbbb!pass12")

    def tearDown(self):
        files.FILES_DIR = self.original
        self.tmp.cleanup()

    def bring_in(self, user, data: bytes) -> dict:
        """Upload in pieces of 5 bytes, start and run the import; the state at the end."""
        total = len(data)
        for offset in range(0, total, 7):
            answer = projectzip.receive(user.id, offset, data[offset:offset + 7], total)
        self.assertEqual(answer, "done")
        import_id = projectzip.begin(user.id)
        projectzip.run(import_id)
        return projectzip.state(user.id, import_id)

    def projects_of(self, user):
        return [p for page in projects.layout(user.id) for p in page]


class RoundTripTest(Base):
    def test_everything_of_a_project_arrives_as_a_new_project_of_somebody_else(self):
        source = projects.create_project(self.a.id, "Heizung")
        with db.connect() as conn:
            conn.execute("UPDATE projects SET description = 'Relais und Pumpe', review_focus = 'Sicherheit' WHERE id = ?", (source.id,))
        folder = files.create_folder(self.a.id, source.id, "Fotos")
        item = files.start_upload(self.a.id, source.id, "relais.jpg", 6, folder_id=folder.id)
        upload_part(self.a.id, item.id, 0, b"\xff\xd8\xff\xe0ab")
        files.finish_upload(self.a.id, item.id)
        files.create_text_file(self.a.id, source.id, "MEMORY.md", "# Stand\nPumpe läuft\n")
        files.add_link(self.a.id, source.id, "https://example.com/relais", "Datenblatt", folder_id=folder.id)
        for title, kind in (("Relais tauschen", "minor"), ("Pumpe lärmt", "bug")):
            board.create_item(self.a.id, source.id, kind, title, "Kontext zu " + title)
        done = board.create_item(self.a.id, source.id, "minor", "Alt")
        trash = board.create_item(self.a.id, source.id, "minor", "Weg")
        with db.connect() as conn:
            conn.execute("UPDATE board_items SET status = 'archived' WHERE id = ?", (done.id,))
            conn.execute("UPDATE board_items SET status = 'trash' WHERE id = ?", (trash.id,))
            conn.execute("INSERT INTO chat_archive (user_id, project_id, prompt, answer, status, model, effort, created_at,"
                         " answered_at) VALUES (?, ?, 'Frage?', 'Antwort.', 'done', 'sonnet', 'high', 5, 6)", (self.a.id, source.id))
            conn.execute("INSERT INTO chat_messages (user_id, project_id, prompt, answer, status, model, effort, created_at)"
                         " VALUES (?, ?, 'Und jetzt?', 'Jetzt das Relais.', 'done', 'sonnet', 'high', 9)", (self.a.id, source.id))
            conn.execute("INSERT INTO chat_messages (user_id, project_id, prompt, answer, status, model, created_at)"
                         " VALUES (?, ?, 'Noch offen', '', 'running', 'sonnet', 10)", (self.a.id, source.id))      # not taken along
            conn.execute("UPDATE board_items SET status = 'proposed', source = 'manager' WHERE title = 'Pumpe lärmt'")
        todos.create(self.a.id, source.id, "Sicherung prüfen")
        data = b"".join(projectzip.export_stream(self.a.id, source.id))

        state = self.bring_in(self.b, data)
        self.assertEqual((state["state"], state["reason"]), ("ok", ""))
        [mine] = self.projects_of(self.b)
        self.assertEqual(mine.name, "Heizung")
        self.assertNotEqual(state["project"], source.id)                                # a new project, a new number
        tree = {(f.name, f.is_folder, f.category, f.url) for f in files.list_files(self.b.id, state["project"])}
        self.assertEqual(tree, {("Fotos", True, "", None), ("relais.jpg", False, "media", None),
                                ("MEMORY.md", False, "memory", None), ("Datenblatt", False, "links", "https://example.com/relais")})
        jpg = next(f for f in files.list_files(self.b.id, state["project"]) if f.name == "relais.jpg")
        self.assertEqual(files.path_of(state["project"], jpg.id).read_bytes(), b"\xff\xd8\xff\xe0ab")
        self.assertNotEqual(jpg.parent_id, None)                                        # still in its folder
        items = {i.title: (i.kind, i.status) for i in board.list_items(self.b.id, state["project"])}
        self.assertEqual(items, {"Relais tauschen": ("minor", "open"), "Pumpe lärmt": ("bug", "proposed"),
                                 "Alt": ("minor", "archived")})                          # as it was; no trash
        self.assertEqual({i.title: i.source for i in board.list_items(self.b.id, state["project"])}["Pumpe lärmt"], "manager")
        self.assertEqual([i.details for i in board.list_items(self.b.id, state["project"]) if i.title == "Relais tauschen"],
                         ["Kontext zu Relais tauschen"])
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT description, review_focus FROM projects WHERE id = ?", (state["project"],)).fetchone()[:],
                             ("Relais und Pumpe", "Sicherheit"))
            self.assertEqual(conn.execute("SELECT user_id, prompt, answer FROM chat_archive WHERE project_id = ?",
                                          (state["project"],)).fetchall()[0][:], (self.b.id, "Frage?", "Antwort."))
            self.assertEqual([tuple(r) for r in conn.execute("SELECT prompt, answer, status FROM chat_messages WHERE project_id = ?",
                                                             (state["project"],))], [("Und jetzt?", "Jetzt das Relais.", "done")])
        self.assertEqual([t.text for t in todos.list_todos(self.b.id, state["project"])], ["Sicherung prüfen"])
        self.assertEqual(files.list_files(self.a.id, source.id).__len__(), 4)            # the original is untouched

    def test_the_export_never_holds_a_secret_or_a_device(self):
        source = projects.create_project(self.a.id, "Heizung")
        with db.connect() as conn:
            conn.execute("INSERT INTO devices (project_id, name, kind, hostname, ip, description, key_enc, created_at)"
                         " VALUES (?, 'Pi', 'raspberry_pi', 'pi.local', '10.0.0.5', '', 'age:SECRETSECRET', 1)", (source.id,))
        data = b"".join(projectzip.export_stream(self.a.id, source.id))
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        self.assertEqual(set(names), {"board.json", "checks.json", "chat.json", "files.json", "manifest.json", "project.json", "todos.json"})
        self.assertNotIn(b"SECRETSECRET", data)
        self.assertNotIn(b"pi.local", data)

    def test_a_foreign_project_gives_nothing(self):
        source = projects.create_project(self.a.id, "Heizung")
        self.assertIsNone(projectzip.export_stream(self.b.id, source.id))

    def test_the_code_of_the_runner_comes_along_and_is_the_runners_to_commit(self):
        source = projects.create_project(self.a.id, "Code")
        code = Path(self.tmp.name) / "code.zip"
        with zipfile.ZipFile(code, "w") as z:
            z.writestr("main.py", "print(1)\n")
            z.writestr("src/util.py", "x = 1\n")
        data = b"".join(projectzip.export_stream(self.a.id, source.id, code))
        self.assertEqual(sorted(n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.startswith("code/")),
                         ["code/main.py", "code/src/util.py"])
        state = self.bring_in(self.b, data)
        self.assertEqual(state["state"], "code")                                         # the hub part is done, the code waits
        self.assertEqual(projectzip.pending_code(), [{"id": 1, "project_id": state["project"]}])
        self.assertTrue(projectzip.code_done(1, True))
        self.assertEqual(projectzip.state(self.b.id, 1)["state"], "ok")
        self.assertFalse((projectzip.imports_dir() / "1.zip").exists())                  # the ZIP goes when it is done


class HostileTest(Base):
    def fails(self, data: bytes, reason: str):
        state = self.bring_in(self.b, data)
        self.assertEqual((state["state"], state["reason"]), ("failed", reason))
        self.assertEqual(self.projects_of(self.b), [])                                   # no project is left behind
        self.assertEqual([p for p in files.files_dir().glob("*") if p.name.isdigit()], [])   # nor files on the disk
        self.assertEqual(list(projectzip.imports_dir().glob("*.zip")), [])               # nor the ZIP

    def test_the_good_one_works(self):
        self.assertEqual(self.bring_in(self.b, zip_of(good()))["state"], "ok")

    def test_names_that_leave_the_zip_are_refused(self):
        for bad in ("../evil", "/etc/cron.d/x", "a/../../b", "C:/x", "a\\b", "dir//file"):
            self.fails(zip_of(good({bad: b"x"})), "unsafe")

    def test_a_link_in_the_zip_is_refused(self):
        self.fails(zip_of(good(), links=("code/passwd",)), "unsafe")

    def test_the_same_name_twice_is_refused(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, data in good().items():
                z.writestr(name, data)
            z.writestr("files/1", b"other")
            z.writestr("manifest.json", json.dumps({"format": projectzip.FORMAT, "version": 1}))
        self.fails(out.getvalue(), "unsafe")

    def test_code_under_a_git_folder_is_refused(self):
        self.fails(zip_of(good({"code/.git/config": b"[core]\n\tfsmonitor = evil"})), "unsafe")

    def test_a_file_that_is_not_what_it_says_is_refused(self):
        wrong_hash = [{"kind": "file", "path": "a.txt", "label": "documents", "n": 1, "size": 3, "sha256": "0" * 64}]
        self.fails(zip_of(good({"files.json": json.dumps(wrong_hash)})), "bad_zip")
        wrong_size = [{"kind": "file", "path": "a.txt", "label": "documents", "n": 1, "size": 99}]
        self.fails(zip_of(good({"files.json": json.dumps(wrong_size)})), "bad_zip")
        missing = [{"kind": "file", "path": "a.txt", "label": "documents", "n": 7, "size": 3}]
        self.fails(zip_of(good({"files.json": json.dumps(missing)})), "bad_zip")

    def test_paths_inside_the_list_can_not_leave_the_project(self):
        for path in ("../x.txt", "a//b.txt", " /x", "a/./b"):
            listed = [{"kind": "file", "path": path, "label": "documents", "n": 1, "size": 3}]
            state = self.bring_in(self.b, zip_of(good({"files.json": json.dumps(listed)})))
            self.assertEqual(state["state"], "failed", path)
        self.assertEqual(self.projects_of(self.b), [])

    def test_not_a_zip_a_wrong_format_and_a_newer_one(self):
        self.fails(b"this is not a zip file at all", "bad_zip")
        self.fails(zip_of(good(), {"format": "something-else", "version": 1}), "bad_format")
        self.fails(zip_of(good(), {"format": projectzip.FORMAT, "version": 99}), "newer")
        self.fails(zip_of(good({"project.json": "{broken"})), "bad_format")

    def test_what_the_file_says_is_checked_like_input(self):
        wild = {"project.json": json.dumps({"name": "x" * 500, "description": "d" * 9000, "review_focus": 5}),
                "files.json": json.dumps([{"kind": "file", "path": "n" * 300 + ".txt", "label": "<script>", "n": 1, "size": 3},
                                          {"kind": "link", "path": "l", "url": "javascript:alert(1)"}, "junk", 7]),
                "board.json": json.dumps([{"kind": "bug", "title": "T" * 999, "status": "open", "details": "x" * 99999},
                                          {"kind": "evil", "title": "nope"}, {"kind": "bug", "title": ""}]),
                "todos.json": json.dumps([{"text": "t" * 900}, {"text": "ok", "done": "yes"}]),
                "checks.json": json.dumps([{"text": "c", "cycle": "hourly"}, {"text": "c", "cycle": "weekly"}]),
                "chat.json": json.dumps([{"prompt": "p", "answer": "a", "status": "weird", "created_at": -5}])}
        state = self.bring_in(self.b, zip_of(good(wild)))
        self.assertEqual(state["state"], "failed")                                      # a javascript: link is not a link
        wild["files.json"] = json.dumps([{"kind": "file", "path": "n" * 300 + ".txt", "label": "<script>", "n": 1, "size": 3}, "junk", 7])
        state = self.bring_in(self.b, zip_of(good(wild)))
        self.assertEqual(state["state"], "ok")
        [mine] = self.projects_of(self.b)
        self.assertLessEqual(len(mine.name), projects.MAX_NAME)
        [stored] = files.list_files(self.b.id, state["project"])
        self.assertLessEqual(len(stored.name), files.MAX_NAME)
        self.assertEqual(stored.category, "documents")                                   # an unknown label: by its ending
        [item] = board.list_items(self.b.id, state["project"])
        self.assertEqual((item.kind, item.status, len(item.title), len(item.details)), ("bug", "open", 200, 4000))
        self.assertEqual(sorted(len(x.text) for x in todos.list_todos(self.b.id, state["project"])), [2, todos.MAX_TEXT])   # cut, not kept as is
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM checks WHERE project_id = ?", (state["project"],)).fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT status FROM chat_archive WHERE project_id = ?", (state["project"],)).fetchone()[0], "done")


class UploadAndStateTest(Base):
    def test_the_pieces_must_come_in_order_and_one_import_runs_at_a_time(self):
        data = zip_of(good())
        self.assertEqual(projectzip.receive(self.b.id, 0, data[:10], len(data)), "more")
        with self.assertRaises(ValueError) as wrong:
            projectzip.receive(self.b.id, 5, data[5:20], len(data))
        self.assertEqual(str(wrong.exception), "offset")
        with self.assertRaises(ValueError):
            projectzip.receive(self.b.id, 10, data[10:] + b"more", len(data))
        with self.assertRaises(projectzip.ImportError_) as nothing:
            projectzip.begin(self.a.id)                                                   # A has uploaded nothing
        self.assertEqual(nothing.exception.code, "no_upload")
        self.assertEqual(projectzip.receive(self.b.id, 10, data[10:], len(data)), "done")
        first = projectzip.begin(self.b.id)
        self.assertEqual(projectzip.receive(self.b.id, 0, data, len(data)), "done")
        with self.assertRaises(projectzip.ImportError_) as busy:
            projectzip.begin(self.b.id)
        self.assertEqual(busy.exception.code, "busy")
        projectzip.run(first)

    def test_an_import_is_only_the_ones_who_made_it(self):
        state = self.bring_in(self.b, zip_of(good()))
        self.assertEqual(state["state"], "ok")
        self.assertIsNone(projectzip.state(self.a.id, 1))
        self.assertIsNone(projectzip.state(self.b.id, 99))

    def test_an_import_that_stands_still_ends_and_its_zip_goes(self):
        data = zip_of(good())
        projectzip.receive(self.b.id, 0, data, len(data))
        import_id = projectzip.begin(self.b.id)
        projectzip.sweep(now=2 ** 31)
        self.assertEqual(projectzip.state(self.b.id, import_id), None)                    # old results are gone, too
        self.assertEqual(list(projectzip.imports_dir().glob("*.zip")), [])


if __name__ == "__main__":
    unittest.main()


class FileNameTest(Base):
    def test_the_name_is_made_of_plain_letters_and_digits(self):
        slug = projectzip.file_slug
        self.assertEqual(slug("Küche & Bäder"), "Kueche-Baeder")
        self.assertEqual(slug("Größe ÄÖÜ"), "Groesse-AeOeUe")
        self.assertEqual(slug("Café Création – Øresund"), "Cafe-Creation-Oresund")
        self.assertEqual(slug("  ../etc/passwd  "), "etc-passwd")                   # no path, no dots
        self.assertEqual(slug("日本語"), "Projekt")                                # nothing left: the fallback
        self.assertEqual(len(slug("x" * 200)), 40)

    def test_the_download_is_named_after_the_project_and_is_not_a_zip_to_safari(self):
        project = projects.create_project(self.a.id, "Küche 2026")
        name = projectzip.download_name(self.a.id, project.id)
        self.assertEqual(name, "Hub-Kueche-2026.hubproject")
        self.assertTrue(name.isascii())
        self.assertIsNone(projectzip.download_name(self.b.id, project.id))           # a foreign project has no name here
