"""Agent runs for every AI (15.11.2026): tickets per AI, the Vibe container, the work folders with real git, the runner
doing a run, merging and cleaning up. Needs git (the runner image has it).

    docker run --rm -v ~/hub-test/runner:/app/runner agent-hub-runner-test python -m unittest runner.test_agent_runs
"""
import json
import os
import stat
import subprocess
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

from runner import view, egress, launcher, runner, tokens, vibe_entry, workspace

KEY = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
CLAUDE = "sk-ant-oat01-" + "t" * 80
TICKET = "hubrun-" + "x" * 43


def lookup(*args, **kwargs):
    """The credential behind a ticket, as the gateway reads it (tokens.lookup_route)."""
    found = tokens.lookup_route(*args, **kwargs)
    return None if found is None else found[0]


class TicketTest(unittest.TestCase):
    def test_a_ticket_only_works_at_the_gateway_of_its_ai(self):
        with tempfile.TemporaryDirectory() as folder:
            tickets = tokens.Tickets(folder)
            ticket = tickets.issue(KEY, "mistral")
            self.assertEqual(lookup(folder, ticket, provider="mistral"), KEY)
            self.assertIsNone(lookup(folder, ticket))                  # not at Claude's gateway
            claude = tickets.issue(CLAUDE)
            self.assertEqual(lookup(folder, claude), CLAUDE)
            self.assertIsNone(lookup(folder, claude, provider="mistral"))
            bare = "hubrun-" + "o" * 43                                       # a file that does not name its AI
            (Path(folder) / tokens.ticket_name(bare)).write_text(CLAUDE)
            self.assertIsNone(lookup(folder, bare))
            with self.assertRaises(ValueError):
                tickets.issue("not a key!", "mistral")                         # not a Mistral key
            with self.assertRaises(ValueError):
                tickets.issue(KEY, "chatgpt")

    def test_the_mistral_gateway(self):
        self.assertEqual(egress.GATEWAYS["mistral"], ("api.mistral.ai", 3131))
        head = egress.rewrite("POST", "/v1/chat/completions", [("Authorization", f"Bearer {TICKET}")], KEY, 2,
                              "api.mistral.ai").decode()
        self.assertIn("Host: api.mistral.ai", head)
        self.assertIn(f"Authorization: Bearer {KEY}", head)
        self.assertNotIn(TICKET, head)
        self.assertIsNone(egress.parse_request(b"GET /api/v1/code/managed-config HTTP/1.1\r\nHost: x\r\n\r\n"))


class VibeCommandTest(unittest.TestCase):
    def test_chat_and_run(self):
        cmd = launcher.build_vibe_command(name="agent-hub-job-chat-9", user_id=5, model="mistral-small-2603", ticket=TICKET,
                                          job="chat-all", effort="none")
        line = " ".join(cmd)
        for part in ("--read-only", "--user 10005:10005", "--network agent-hub-job", "--cap-drop ALL",
                     f"MISTRAL_API_KEY={TICKET}", "HUB_GATEWAY=http://egress:3131", "HUB_JOB=chat-all",
                     "HTTPS_PROXY=http://egress:3128", "NO_PROXY=egress", "agent-hub-vibe python3 /opt/hub/vibe_entry.py"):
            self.assertIn(part, line)
        self.assertNotIn("--mount", line)                                     # no folder of any project in a chat
        apart = " ".join(launcher.build_vibe_command(name="agent-hub-job-chat-9", user_id=5, model="mistral-small-2603",
                                                     ticket=TICKET, job="chat-apart"))
        self.assertIn("HTTPS_PROXY=http://egress:3129", apart)
        with tempfile.TemporaryDirectory() as work:
            run = launcher.build_vibe_command(name="agent-hub-job-run-3", user_id=5, model="mistral-large-4", ticket=TICKET,
                                              job="run", effort="high", net="apart", work_dir=work)
        self.assertIn(f"type=bind,src={work},dst=/work", run)
        self.assertIn("HUB_SECONDS=172800", run)   # the runner's Watch ends it, not Vibe
        for bad in (dict(model="-rf"), dict(effort="x y"), dict(ticket="sk-real"), dict(job="shell"),
                    dict(name="other")):
            args = dict(name="agent-hub-job-chat-1", user_id=5, model="mistral-small-2603", ticket=TICKET, job="chat-all")
            args.update(bad)
            with self.assertRaises(ValueError):
                launcher.build_vibe_command(**args)

    def test_reading_the_answer(self):
        good = json.dumps({"ok": True, "text": "Hi\nRESULT: done", "tokens_in": 3, "tokens_out": 2, "outcome": "finished"})
        self.assertEqual(launcher.parse_vibe("noise\n" + good), (True, "Hi\nRESULT: done", 3, 2, False))
        refused = json.dumps({"ok": False, "text": "", "outcome": "infrastructure_failure", "error": "401 Unauthorized"})
        ok, text, _, _, login = launcher.parse_vibe(refused)
        self.assertEqual((ok, login), (False, True))
        self.assertTrue(text.startswith("Not logged in"))
        self.assertFalse(launcher.parse_vibe("")[0])
        self.assertEqual(launcher.result_of("All good\nRESULT: pass"), ("pass", "All good"))
        self.assertEqual(launcher.result_of("no marker")[0], "none")             # the hub asks once more for it
        self.assertEqual(launcher.result_of("RESULT: done", failed=True)[0], "failed")

    def test_the_entry_script(self):
        config = vibe_entry.config("mistral-small-2603", "off")
        for part in ('api_base = "http://egress:3131/v1"', "enable_telemetry = false", "enable_update_checks = false",
                     'vibe_base_url = "http://egress:3131"', 'name = "mistral-small-2603"'):
            self.assertIn(part, config)
        self.assertNotIn("thinking", config)     # no level: Mistral's default, never "none" (GLM 5.3 refuses it)
        self.assertEqual(__import__("tomllib").loads(vibe_entry.config("mistral-large-4", "high"))["models"][0]["thinking"], "high")
        stdout = json.dumps([{"type": "message", "role": "user", "content": [{"type": "text", "text": "Q"}]},
                             {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "A1"}]},
                             {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "Final"}]}])
        out = vibe_entry.summary(stdout, {"outcome": "finished", "usage": {"input_tokens": 7, "output_tokens": 3}}, 0)
        self.assertEqual((out["ok"], out["text"], out["tokens_in"], out["tokens_out"]), (True, "Final", 7, 3))
        self.assertFalse(vibe_entry.summary("", {"outcome": "turn_limit"}, 3)["ok"])

    def test_vibe_streams_its_entries_and_each_thought_once(self):
        reasoning = {"id": "r1", "type": "reasoning", "generationStatus": "completed", "text": " Was will er? "}
        lines = [json.dumps({"id": "u", "type": "message", "role": "user", "content": [{"type": "text", "text": "Q"}]}),
                 json.dumps(dict(reasoning, generationStatus="generating", text="Was")), json.dumps(reasoning),
                 json.dumps(reasoning), "not json",
                 json.dumps({"id": "a", "type": "message", "role": "assistant", "content": [{"type": "text", "text": "Rot."}]})]
        seen = set()
        self.assertEqual([vibe_entry.thought(x, seen) for x in lines], ["", "", "Was will er?", "", "", ""])
        out = vibe_entry.summary("\n".join(lines), {"outcome": "finished"}, 0)
        self.assertEqual((out["ok"], out["text"]), (True, "Rot."))

    def test_vibe_gets_the_look_tool_and_sees_pictures_only_when_the_model_can(self):
        tomllib = __import__("tomllib")
        seeing = tomllib.loads(vibe_entry.config("mistral-small-2603", "off", images=True))
        self.assertTrue(seeing["models"][0]["supports_images"])
        server = seeing["mcp_servers"][0]
        self.assertEqual((server["name"], server["transport"]), ("hub", "stdio"))
        self.assertEqual(server["command"], ["/usr/local/bin/python", "/opt/hub/hub_tools.py"])
        self.assertEqual(server["env"], {"HUB_IMAGES": "1", "HUB_TOOLS": "look"})   # Vibe brings the rest itself
        blind = tomllib.loads(vibe_entry.config("mistral-small-2603", "off"))
        self.assertFalse(blind["models"][0]["supports_images"])
        self.assertEqual(blind["mcp_servers"][0]["env"], {"HUB_IMAGES": "0", "HUB_TOOLS": "look"})   # PDFs still give their text
        self.assertNotIn("mcp_servers", tomllib.loads(vibe_entry.config("mistral-small-2603", "off", True, look=False)))
        cmd = launcher.build_vibe_command(name="agent-hub-job-run-7", user_id=2, model="mistral-small-2603", ticket=TICKET,
                                          job="run", work_dir="/opt/w", images=True)
        self.assertIn("HUB_IMAGES=1", cmd)
        cmd = launcher.build_vibe_command(name="agent-hub-job-run-7", user_id=2, model="mistral-small-2603", ticket=TICKET,
                                          job="run", work_dir="/opt/w", images="1")      # only a real True counts
        self.assertIn("HUB_IMAGES=0", cmd)


def git(*args, cwd=None):
    return subprocess.run(["git", "-c", "safe.directory=*", *args], capture_output=True, text=True, cwd=cwd).stdout.strip()


class FakeApi2:
    """The hub as far as the import steps need it."""
    def __init__(self):
        self.imports, self.told = [], []

    def call(self, method, path, **form):
        if path == "/runner/imports":
            return {"ok": True, "imports": self.imports}
        self.told.append((path, form))
        return {"ok": True}


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = workspace.Workspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_task_from_its_folder_to_main(self):
        tree = self.work.prepare(7, 1, "agent/task-7")
        self.assertFalse((tree / ".git").exists())                            # the run never sees git
        (tree / "relay.py").write_text("ON = True\n")
        self.assertTrue(self.work.commit(7, "agent/task-7", "Task 7: programmer"))
        self.assertFalse(self.work.commit(7, "agent/task-7", "nothing new"))
        repo = self.work.repo(1)
        self.assertIn("relay.py", git(f"--git-dir={repo}", "ls-tree", "--name-only", "agent/task-7"))
        self.assertNotIn("relay.py", git(f"--git-dir={repo}", "ls-tree", "--name-only", "main"))
        self.assertTrue(self.work.merge(1, "agent/task-7"))
        self.assertIn("relay.py", git(f"--git-dir={repo}", "ls-tree", "--name-only", "main"))
        self.work.remove(7)
        self.assertFalse(tree.exists() or self.work.gitdir(7).exists())

    def test_caches_of_running_the_code_are_not_committed(self):
        tree = self.work.prepare(9, 1, "agent/task-9")
        (tree / "__pycache__").mkdir()
        (tree / "__pycache__" / "a.cpython-313.pyc").write_bytes(b"x")
        (tree / "a.py").write_text("A = 1\n")
        self.work.commit(9, "agent/task-9", "Task 9")
        names = git(f"--git-dir={self.work.repo(1)}", "ls-tree", "-r", "--name-only", "agent/task-9")
        self.assertIn("a.py", names)
        self.assertNotIn("pyc", names)

    def test_a_zip_of_main_and_of_a_tasks_branch_for_the_user(self):
        import io
        import zipfile
        self.work.ensure_repo(1)
        self.assertTrue(self.work.archive(1, "main").startswith(b"PK"))           # an empty project: an empty ZIP
        tree = self.work.prepare(11, 1, "agent/task-11")
        (tree / "calc.js").write_text("export const add = (a, b) => a + b;\n")
        self.work.commit(11, "agent/task-11", "Task 11")
        names = zipfile.ZipFile(io.BytesIO(self.work.archive(1, "agent/task-11"))).namelist()
        self.assertIn("calc.js", names)
        for bad in ("agent/task-99", "HEAD", "main; rm -rf /", "--output=/tmp/x"):
            with self.assertRaises(ValueError):
                self.work.archive(1, bad)

    def test_caches_already_in_the_project_are_taken_out_and_its_own_files_stay(self):
        repo = self.work.ensure_repo(1)
        seed = Path(self.tmp.name) / "seed"
        (seed / "__pycache__").mkdir(parents=True)
        (seed / "__pycache__" / "old.pyc").write_bytes(b"x")
        (seed / "keep.txt").write_text("k")
        (seed / ".gitignore").write_text("keep.txt\n")                     # the project tracks it on purpose
        git("init", "-q", "-b", "main", cwd=seed)
        git("add", "-A", "-f", cwd=seed)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "old", cwd=seed)
        git("push", "-q", "-f", str(repo), "main", cwd=seed)
        tree = self.work.prepare(10, 1, "agent/task-10")
        (tree / "b.py").write_text("B = 1\n")
        self.work.commit(10, "agent/task-10", "Task 10")
        names = git(f"--git-dir={repo}", "ls-tree", "-r", "--name-only", "agent/task-10")
        self.assertIn("b.py", names)
        self.assertIn("keep.txt", names)
        self.assertNotIn("old.pyc", names)
        self.assertTrue((tree / "__pycache__" / "old.pyc").exists())        # the file itself stays in the folder

    def test_hooks_and_settings_in_the_folder_do_nothing(self):
        tree = self.work.prepare(8, 1, "agent/task-8")
        (tree / ".git").mkdir()                                               # a run plants a fake git folder
        (tree / ".git" / "config").write_text("[core]\n\tfsmonitor = touch /tmp/pwned-by-run\n")
        (tree / "a.txt").write_text("a")
        self.work.commit(8, "agent/task-8", "Task 8")
        self.assertFalse(Path("/tmp/pwned-by-run").exists())
        self.assertNotIn(".git", git(f"--git-dir={self.work.repo(1)}", "ls-tree", "-r", "--name-only", "agent/task-8"))

    def test_a_copy_for_a_run_keeps_nothing_and_follows_no_link(self):
        tree = self.work.prepare(11, 1, "agent/task-11")
        (tree / "a.txt").write_text("the programmer's")
        (tree / ".hub-shots").mkdir()
        (tree / ".hub-shots" / "note.png").write_text("left for the next one")
        secret = Path(self.work.base) / "not-for-runs"
        secret.write_text("of the server")
        (tree / "link").symlink_to(secret)
        os.mkfifo(tree / "pipe")
        copy = self.work.scratch(11, 500)
        self.assertEqual((copy / "a.txt").read_text(), "the programmer's")
        self.assertTrue((copy / "link").is_symlink())                       # a link, not the file it points to
        self.assertFalse((copy / "pipe").exists())
        self.assertFalse((copy / ".hub-shots").exists())
        (copy / "a.txt").write_text("changed by the tester")
        (copy / "message-for-later.txt").write_text("hello")
        self.work.drop_scratch(500)
        self.assertFalse(copy.exists())
        self.assertEqual((tree / "a.txt").read_text(), "the programmer's")
        self.assertFalse((tree / "message-for-later.txt").exists())
        self.assertEqual(secret.read_text(), "of the server")

    def test_a_repository_inside_the_folder_runs_nothing(self):
        tree = self.work.prepare(9, 1, "agent/task-9")
        marker = Path(tree).parents[1] / "ran-by-the-runner"
        sub = tree / "lib"
        sub.mkdir()
        git("-C", str(sub), "init", "-q")
        (sub / "a.txt").write_text("one\n")
        git("-C", str(sub), "add", "a.txt")
        git("-C", str(sub), "-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-qm", "x")
        (sub / ".git" / "info").mkdir(exist_ok=True)
        (sub / ".git" / "info" / "attributes").write_text("* filter=probe\n")
        with open(sub / ".git" / "config", "a") as config:
            config.write(f'[filter "probe"]\n\tclean = "touch {marker}; cat"\n')
        (sub / "a.txt").write_text("two\n")
        self.work.commit(9, "agent/task-9", "round 1")
        self.work.diff(9)
        self.work.commit(9, "agent/task-9", "round 2")
        self.work.reset(9)
        self.assertFalse(marker.exists())
        self.assertFalse((sub / ".git").exists())
        self.assertIn("lib/a.txt", git(f"--git-dir={self.work.repo(1)}", "ls-tree", "-r", "--name-only", "agent/task-9"))

    def import_zip(self, entries: dict, links=()) -> Path:
        path = Path(self.tmp.name) / "import.zip"
        with zipfile.ZipFile(path, "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)
            for name in links:
                info = zipfile.ZipInfo(name)
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(info, "/etc/passwd")
        return path

    def test_the_code_of_an_imported_project_becomes_its_first_commit(self):
        archive = self.import_zip({"code/main.py": "print(1)\n", "code/src/util.py": "X = 1\n", "files/1": "not code",
                                   "project.json": "{}"})
        self.assertTrue(self.work.import_code(4, archive))
        repo = f"--git-dir={self.work.repo(4)}"
        self.assertEqual(sorted(git(repo, "ls-tree", "-r", "--name-only", "main").split()), ["main.py", "src/util.py"])
        self.assertEqual(git(repo, "show", "main:src/util.py"), "X = 1")
        self.assertEqual(len(git(repo, "rev-list", "main").split()), 2)           # the empty start and the import
        tree = self.work.prepare(9, 4, "agent/task-9")                              # a task starts from it
        self.assertEqual((tree / "main.py").read_text(), "print(1)\n")
        self.assertEqual(sorted(p.name for p in (Path(self.tmp.name) / "imports").glob("*")), [])   # nothing is left over

    def test_a_hostile_import_changes_nothing_and_runs_nothing(self):
        marker = Path(self.tmp.name) / "ran-by-the-import"
        before = None
        for bad in ({"code/../evil.txt": "x"}, {"code//x": "x"}, {"code/a/./b": "x"}, {"code/.git/config": "x"},
                    {"code/sub/.GIT/hooks/post-commit": "x"}, {"code/a\\b": "x"}):
            self.assertFalse(self.work.import_code(5, self.import_zip(bad)), bad)
        self.assertFalse(self.work.import_code(5, self.import_zip({"code/ok.txt": "ok"}, links=("code/passwd",))))
        self.assertFalse(self.work.import_code(5, self.import_zip({"code/a": "file", "code/a/b": "under a file"})))
        self.assertFalse(self.work.import_code(5, Path(self.tmp.name) / "missing.zip"))
        self.assertFalse((Path(self.tmp.name) / "evil.txt").exists())
        repo = f"--git-dir={self.work.repo(5)}"
        self.assertEqual(git(repo, "ls-tree", "-r", "--name-only", "main"), "")     # main is still the empty start
        self.assertFalse(marker.exists())

    def test_entries_outside_the_code_folder_are_never_touched(self):
        self.assertTrue(self.work.import_code(7, self.import_zip({"/etc/x": "x", "../y": "y", "files/1": "z", "code/ok.txt": "ok"})))
        self.assertEqual(git(f"--git-dir={self.work.repo(7)}", "ls-tree", "-r", "--name-only", "main"), "ok.txt")
        self.assertFalse((Path(self.tmp.name).parent / "y").exists())

    def test_settings_and_attributes_of_an_imported_project_do_not_run_anything(self):
        marker = Path(self.tmp.name) / "ran-by-the-import"
        archive = self.import_zip({"code/.gitattributes": "* filter=probe\n", "code/a.txt": "one\n",
                                   "code/.gitmodules": f'[submodule "x"]\n\tpath = x\n\turl = {marker}\n'})
        self.assertTrue(self.work.import_code(6, archive))
        self.assertFalse(marker.exists())
        self.assertIn("a.txt", git(f"--git-dir={self.work.repo(6)}", "ls-tree", "-r", "--name-only", "main"))

    def test_the_runner_commits_what_the_hub_lists_and_always_tells_how_it_went(self):
        hub = FakeApi2()
        source = Path(self.tmp.name) / "storage"
        (source / ".imports").mkdir(parents=True)
        self.import_zip({"code/app.py": "x = 1\n"}).rename(source / ".imports" / "3.zip")
        hub.imports = [{"id": 3, "project_id": 8}, {"id": 4, "project_id": 9}]          # the second one has no ZIP
        r = runner.Runner(hub, "/nowhere", vault=object(), tickets=object(), keys=object(), work=self.work, background=False)
        r.views = view.Views(self.work.base, source)
        r.REPORT_WAIT = 0
        r.handle_imports()
        self.assertEqual(hub.told, [("/runner/imports/3/done", {"success": "1"}), ("/runner/imports/4/done", {"success": "0"})])

    def test_main_only_moves_forward(self):
        one, two = self.work.prepare(1, 1, "agent/task-1"), self.work.prepare(2, 1, "agent/task-2")
        (one / "a.txt").write_text("one\n")
        (two / "b.txt").write_text("two\n")
        self.work.commit(1, "agent/task-1", "1")
        self.work.commit(2, "agent/task-2", "2")
        self.assertTrue(self.work.merge(1, "agent/task-1"))
        before = git(f"--git-dir={self.work.repo(1)}", "rev-parse", "main")
        self.assertFalse(self.work.merge(1, "agent/task-2"))                 # not ahead of main: nothing changes
        self.assertEqual(git(f"--git-dir={self.work.repo(1)}", "rev-parse", "main"), before)
        self.assertTrue(self.work.merge(1, "agent/task-9"))                  # no branch: nothing was committed

    def test_the_change_against_main_and_back_to_the_commit(self):
        tree = self.work.prepare(11, 1, "agent/task-11")
        (tree / "calc.js").write_text("export const add = (a, b) => a + b;\n")
        self.work.commit(11, "agent/task-11", "11")
        stat, patch = self.work.diff(11)
        self.assertIn("calc.js", stat)
        self.assertIn("+export const add", patch)
        self.assertFalse(self.work.has_tests(11))
        (tree / "hub-test.sh").write_text("node --test\n")
        self.assertTrue(self.work.has_tests(11))
        (tree / "calc.js").write_text("broken by a test\n")                  # what running the tests left
        (tree / "out.log").write_text("x")
        (tree / "node_modules").mkdir()
        self.work.reset(11)
        self.assertEqual((tree / "calc.js").read_text(), "export const add = (a, b) => a + b;\n")
        self.assertFalse((tree / "out.log").exists() or (tree / "hub-test.sh").exists())
        self.assertTrue((tree / "node_modules").exists())                    # ignored: kept for the next round


def answer(text, tokens_in, tokens_out):
    """What run_agent gives back for a finished run of an AI with a JSON summary (Vibe, the hub's loop)."""
    return json.dumps({"ok": True, "text": text, "tokens_in": tokens_in, "tokens_out": tokens_out}), 0, ""


class FakeKeys:
    def __init__(self, saved=None):
        self.saved = dict(saved or {})

    def load(self, user_id, provider):
        return self.saved.get((user_id, provider))

    def forget(self, user_id, provider):
        return self.saved.pop((user_id, provider), None) is not None


class FakeTickets:
    def __init__(self):
        self.issued, self.revoked = [], []

    def issue(self, secret, provider="claude"):
        self.issued.append((secret, provider))
        return TICKET

    def revoke(self, ticket):
        self.revoked.append(ticket)

    def touch(self, ticket):
        pass


class FakeHub:
    def __init__(self, job=None, merges=(), cleanups=(), wipes=()):
        self.job, self.merges, self.cleanups, self.calls = job, list(merges), list(cleanups), []
        self.wipes = list(wipes)

    def call(self, method, path, **form):
        self.calls.append((path, form))
        if path == "/runner/claim":
            job, self.job = self.job, None
            return {"ok": True, "job": job}
        if path == "/runner/merges":
            return {"ok": True, "merges": self.merges}
        if path == "/runner/cleanups":
            return {"ok": True, "task_ids": self.cleanups, "wipes": self.wipes}
        return {"ok": True}

    def posted(self, suffix):
        return [form for path, form in self.calls if path.endswith(suffix)]


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = workspace.Workspace(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def runner(self, hub, keys=None):
        return runner.Runner(hub, "/nowhere", vault=object(), tickets=FakeTickets(),
                             keys=keys or FakeKeys({(5, "mistral"): KEY}), work=self.work, background=False)

    def job(self, role="programmer"):
        return {"run_id": 3, "user_id": 5, "project_id": 1, "task_id": 7, "role": role, "model": "mistral-small-2603",
                "branch": "agent/task-7", "net": "together", "effort": "none", "provider": "mistral",
                "prompt": "The package", "purpose": "work"}

    def test_a_run_sees_the_users_files_read_only_and_they_are_gone_afterwards(self):
        source = Path(self.tmp.name) / "storage" / "1"
        source.mkdir(parents=True)
        (source / "40").write_bytes(b"%PDF wiring")
        job = {**self.job(), "files": [{"id": 40, "name": "Schaltplan.pdf", "area": "documents", "size": 11}],
               "links": [{"name": "Guide", "url": "https://example.com"}]}
        hub, seen = FakeHub(job=job), []
        r = self.runner(hub)
        r.views = view.Views(self.work.base, source.parent)

        def fake_run(command, prompt, watch):
            mount = next(part for part in command if "dst=/files" in part)
            folder = Path(mount.split("src=")[1].split(",")[0])
            seen.append((mount, (folder / "Schaltplan.pdf").read_bytes()))
            return answer("Read it.\nRESULT: done", 5, 2)
        r.run_agent = fake_run
        if os.geteuid() != 0:
            self.skipTest("needs root (the folder is handed to the run user)")
        r.handle_runs()
        mount, data = seen[0]
        self.assertTrue(mount.endswith(",dst=/files,readonly"))
        self.assertEqual(data, b"%PDF wiring")
        self.assertEqual(sum(r.views.users.values()), 0)                       # given back at the end of the run

    def test_a_programmer_run_of_mistral_is_committed_and_reported(self):
        hub, seen = FakeHub(job=self.job()), []

        def fake_run(command, prompt, watch):
            seen.append((command, prompt))
            (self.work.tree(7) / "relay.py").write_text("ON = True\n")       # what the agent wrote
            return answer("Built it.\nRESULT: done", 50, 20)
        r = self.runner(hub)
        r.run_agent = fake_run
        if os.geteuid() != 0:
            self.skipTest("needs root (the folder is handed to the run user)")
        r.handle_runs()
        command, prompt = seen[0]
        self.assertEqual(prompt, "The package")
        self.assertIn("HUB_JOB=run", command)
        self.assertIn(f"type=bind,src={self.work.tree(7)},dst=/work", command)
        finish = hub.posted("/runner/runs/3/finish")[0]
        self.assertEqual((finish["result"], finish["report"], finish["tokens_in"], finish["committed"]),
                         ("done", "Built it.", 50, "1"))
        self.assertIn("relay.py", git(f"--git-dir={self.work.repo(1)}", "ls-tree", "--name-only", "agent/task-7"))

    def test_the_hub_runs_the_projects_tests_after_the_programmer(self):
        hub, tests = FakeHub(job=self.job()), []

        def fake_run(command, prompt, watch):
            (self.work.tree(7) / "calc.py").write_text("ADD = 1\n")
            (self.work.tree(7) / "hub-test.sh").write_text("python3 -m unittest\n")
            return answer("Built.\n\n**RESULT: done**\nThanks", 5, 2)
        r = self.runner(hub)
        r.run_agent = fake_run
        r.run_tests = lambda command: tests.append(command) or types.SimpleNamespace(
            returncode=1, stdout="FAILED (failures=1)\n", stderr="")
        if os.geteuid() != 0:
            self.skipTest("needs root (the folder is handed to the run user)")
        r.handle_runs()
        command = tests[0]
        self.assertEqual(command[-2:], ["sh", "hub-test.sh"])
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", " ".join(command))        # no AI, no ticket
        finish = hub.posted("/runner/runs/3/finish")[0]
        self.assertEqual((finish["result"], finish["tests_exit"]), ("done", 1))
        self.assertIn("FAILED", finish["tests"])
        self.assertIn("calc.py", finish["diff_stat"])
        self.assertNotIn("RESULT", finish["report"])

    def test_a_brief_run_has_no_tools_no_work_folder_and_commits_nothing(self):
        job = {**self.job("reviewer"), "mode": "brief"}
        hub, seen = FakeHub(job=job), []

        def fake_run(command, prompt, watch):
            seen.append(command)
            return answer("Sauber.\nRESULT: ok", 4, 2)
        r = self.runner(hub)
        r.run_agent = fake_run
        r.handle_runs()
        command = seen[0]
        self.assertIn("HUB_JOB=run-brief", command)
        self.assertIn("agent-hub-job-run-3", command)
        self.assertFalse(any("dst=/work" in part or "dst=/files" in part for part in command))
        self.assertFalse(self.work.tree(7).exists())                            # no folder was made
        finish = hub.posted("/runner/runs/3/finish")[0]
        self.assertEqual((finish["result"], finish["report"]), ("ok", "Sauber."))
        self.assertNotIn("diff", finish)

    def test_a_stopped_run_keeps_its_work_and_says_why(self):
        hub = FakeHub(job=self.job())

        def fake_run(command, prompt, watch):
            (self.work.tree(7) / "half.py").write_text("HALF = 1\n")         # done so far
            return "", -9, "silence"
        r = self.runner(hub)
        r.run_agent = fake_run
        if os.geteuid() != 0:
            self.skipTest("needs root (the folder is handed to the run user)")
        r.handle_runs()
        finish = hub.posted("/runner/runs/3/finish")[0]
        self.assertEqual(finish["result"], "stopped")
        self.assertIn("15 minutes", finish["report"])
        self.assertIn("half.py", git(f"--git-dir={self.work.repo(1)}", "ls-tree", "--name-only", "agent/task-7"))
        self.assertNotIn("tests_exit", finish)

    def test_a_cancelled_run_reports_only_what_it_used(self):
        hub = FakeHub(job=self.job("reviewer"))
        r = self.runner(hub)
        r.run_agent = lambda command, prompt, watch: ("", -9, "stop")
        if os.geteuid() != 0:
            self.skipTest("needs root (the folder is handed to the run user)")
        r.handle_runs()
        [finish] = hub.posted("/runner/runs/3/finish")                         # the hub counts it, nothing else
        self.assertEqual((finish["result"], finish["tokens_in"]), ("stopped", 0))

    def test_a_brief_run_of_claude_is_a_chat_container_with_the_runs_name(self):
        cmd = launcher.build_chat_command(chat_id=3, user_id=5, model="sonnet", ticket=TICKET, mode="brief",
                                          name="agent-hub-job-run-3")
        self.assertIn("agent-hub-job-run-3", cmd)
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "1")
        with self.assertRaises(ValueError):
            launcher.build_chat_command(chat_id=3, user_id=5, model="sonnet", ticket=TICKET, name="x; rm")

    def test_without_a_key_the_run_fails_and_the_menu_hears_it(self):
        hub = FakeHub(job=self.job())
        self.runner(hub, FakeKeys()).handle_runs()
        self.assertEqual(hub.posted("/runner/runs/3/finish")[0]["result"], "failed")
        self.assertEqual(len(hub.posted("/runner/keys/5/mistral/expired")), 1)

    def test_merges_and_cleanups(self):
        tree = self.work.prepare(7, 1, "agent/task-7")
        (tree / "x.txt").write_text("x")
        self.work.commit(7, "agent/task-7", "7")
        hub = FakeHub(merges=[{"task_id": 7, "project_id": 1, "user_id": 5, "branch": "agent/task-7"}], cleanups=[7])
        r = self.runner(hub)
        r.handle_merges()
        self.assertEqual(hub.posted("/runner/merges/7/done"), [{"success": "1"}])
        r.handle_cleanups()
        self.assertFalse(tree.exists())

    def test_the_folders_of_a_deleted_project_go_and_are_reported(self):
        tree = self.work.prepare(7, 1, "agent/task-7")
        other = self.work.prepare(8, 2, "agent/task-8")
        hub = FakeHub(wipes=[{"kind": "task", "ref": 7}, {"kind": "project", "ref": 1}, {"kind": "disk", "ref": 1},
                             {"kind": "project", "ref": 0}])
        self.runner(hub).handle_cleanups()
        self.assertFalse(tree.exists())
        self.assertFalse(self.work.gitdir(7).exists())
        self.assertFalse(self.work.repo(1).exists())
        self.assertTrue(other.exists() and self.work.repo(2).exists())         # another project is not touched
        self.assertEqual(hub.posted("/runner/cleanups/done"),
                         [{"kind": "task", "ref": 7}, {"kind": "project", "ref": 1}])   # unknown kinds: nothing


if __name__ == "__main__":
    unittest.main()
