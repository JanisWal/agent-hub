"""The launcher: the command is fixed and safe, the answer is read strictly.

Run inside the web image with both folders mounted (see PROJEKT.md, "Tests"):
    docker compose run --rm --no-deps -v "$PWD/runner:/app/runner" web python -W ignore -m unittest runner.test_launcher
"""
import json
import os
import tempfile
import unittest

from runner import launcher as L

TICKET = "hubrun-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
GOOD = dict(run_id=7, user_id=2, model="sonnet", work_dir="/workspaces/task-7", ticket=TICKET)


def answer(text, **extra):
    return json.dumps({"result": text, "usage": {"input_tokens": 10, "cache_read_input_tokens": 5,
                                                  "output_tokens": 3}, **extra})


class PowerCommandTest(unittest.TestCase):
    PLACES = {"base": "/opt/agent-hub", "app": "/opt/agent-hub/app", "data": "/opt/agent-hub/data",
              "claude": "/opt/agent-hub/claude", "work": "/opt/agent-hub/work", "backups": "/mnt/usb/backups",
              "name": "agent-hub"}

    def test_the_hubctl_command_is_fixed_and_detached(self):
        cmd = L.build_hubctl_command(12, self.PLACES)
        self.assertEqual(cmd[:4], ["docker", "run", "-d", "--rm"])
        self.assertEqual(cmd[-6:], [L.POWER_IMAGE, "python", "-u", "-m", "runner.hubctl", "12"])
        self.assertIn("--network=none", cmd)
        self.assertIn("--pull=never", cmd)
        self.assertIn("agent-hub-hubctl-12", cmd)
        self.assertIn("/opt/agent-hub:/opt/agent-hub", cmd)           # the base folder, at its host path
        self.assertIn("/mnt/usb/backups:/mnt/usb/backups", cmd)       # the backup folder lies outside: its own mount
        self.assertNotIn("--privileged", cmd)
        inside = dict(self.PLACES, backups="/opt/agent-hub/backups")
        self.assertEqual(L.build_hubctl_command(1, inside).count("-v"), 3)   # socket, base and the clock zone only
        self.assertIn("/etc/localtime:/etc/localtime:ro", cmd)

    def test_only_the_update_gets_a_network(self):
        """It fetches the new code (28.11.2026); every other job stays without a network."""
        self.assertIn("--network=bridge", L.build_hubctl_command(3, self.PLACES, "update"))
        for action in ("backup", "restore-apply", "settings", "restart", ""):
            cmd = L.build_hubctl_command(3, self.PLACES, action)
            self.assertIn("--network=none", cmd)
            self.assertNotIn("--network=bridge", cmd)

    def test_only_backup_and_drives_see_the_servers_drives(self):
        """The extra drive (29.11.2026): /mnt and /media of the server, under /scan; no other job sees them."""
        for action in ("backup", "drives"):
            cmd = L.build_hubctl_command(3, self.PLACES, action)
            self.assertIn("/mnt:/scan/mnt", cmd)
            self.assertIn("/media:/scan/media", cmd)
        for action in ("restore-apply", "settings", "update", ""):
            self.assertNotIn("/mnt:/scan/mnt", L.build_hubctl_command(3, self.PLACES, action))

    def test_only_joining_the_network_runs_on_the_server_itself(self):
        cmd = L.build_hubctl_command(3, self.PLACES, "tailnet")
        for flag in ("--privileged", "--pid=host", "--network=host"):
            self.assertIn(flag, cmd)
        self.assertNotIn("/mnt:/scan/mnt", cmd)
        for action in L.HUBCTL_ACTIONS:
            if action != "tailnet":
                cmd = L.build_hubctl_command(3, self.PLACES, action)
                self.assertNotIn("--privileged", cmd)
                self.assertNotIn("--pid=host", cmd)
                self.assertIn("ALL", cmd)

    def test_the_hubctl_command_takes_no_odd_places(self):
        for key, bad in (("app", "/etc"), ("data", "/opt/agent-hub/../etc"), ("work", "relative"),
                         ("backups", "/mnt/a b"), ("claude", "/opt/agent-hubx/claude"), ("name", "Agent Hub"),
                         ("name", "-x")):
            with self.assertRaises(ValueError, msg=(key, bad)):
                L.build_hubctl_command(1, dict(self.PLACES, **{key: bad}))
        for job in (0, -1, "1", None):
            with self.assertRaises(ValueError):
                L.build_hubctl_command(job, self.PLACES)

    def test_the_server_itself_is_never_switched_off_or_restarted(self):
        self.assertFalse(hasattr(L, "build_power_command"))    # restart and stop are hubctl jobs (28.11.2026)
        self.assertIn("restart", L.HUBCTL_ACTIONS)
        self.assertNotIn("reboot", L.HUBCTL_ACTIONS)
        self.assertNotIn("poweroff", L.HUBCTL_ACTIONS)

    def test_an_agent_run_never_gets_these_rights(self):
        for flag in ("--privileged", "--pid=host", "nsenter"):
            self.assertNotIn(flag, L.build_command(**GOOD))


class CommandTest(unittest.TestCase):
    def test_template(self):
        cmd = L.build_command(**GOOD)
        text = " ".join(cmd)
        self.assertEqual(cmd[:3], ["docker", "run", "--rm"])
        for flag in ("--cap-drop ALL", "--security-opt no-new-privileges", "--read-only",
                     "--user 10002:10002", "--network agent-hub-job", "--memory 480m", "--memory-swap 480m"):
            self.assertIn(flag, text)
        self.assertEqual(sum(1 for c in cmd if c == "--mount"), 1)        # only the work folder, no Claude login
        self.assertIn("src=/workspaces/task-7,dst=/work", text)
        self.assertNotIn("/claude,", text)

    def test_nothing_dangerous_in_the_command(self):
        cmd = L.build_command(**GOOD)
        text = " ".join(cmd)
        for bad in ("docker.sock", "hub.db", ".env", "backups", "vault"):
            self.assertNotIn(bad, text)
        for flag in ("--privileged", "--pid", "--ipc", "--device", "--volume", "-v", "--cap-add", "--userns"):
            self.assertNotIn(flag, cmd)                       # whole arguments, so --pids-limit is fine
        self.assertNotIn("host", cmd)
        self.assertFalse(any(part.startswith(("0:", "root")) for part in cmd))

    def test_different_users_get_different_users_and_folders(self):
        a = L.build_command(**GOOD)
        b = L.build_command(**{**GOOD, "user_id": 3, "ticket": "hubrun-" + "B" * 43})
        self.assertIn("10002:10002", a)
        self.assertIn("10003:10003", b)
        self.assertNotIn(TICKET, " ".join(b))

    def test_bad_values_are_refused(self):
        for change in ({"run_id": 0}, {"run_id": "7"}, {"run_id": True}, {"user_id": -1}, {"user_id": "2; rm"},
                       {"model": "-gpt"}, {"model": "Sonnet"}, {"model": "sonnet --x"}, {"model": ""},
                       {"effort": "-x"}, {"effort": "high --x"}, {"effort": "HIGH"}, {"work_dir": "relative/dir"},
                       {"work_dir": "/work,dst=/etc"}, {"work_dir": "/work dir"}, {"ticket": "sk-ant-oat01-" + "x" * 30},
                       {"ticket": "hubrun-short"}, {"ticket": TICKET + " -e X=1"}, {"memory": "64"}, {"memory": "1g --privileged"},
                       {"image": "x --privileged"}, {"network": "host --pid=host"}):
            with self.assertRaises(ValueError, msg=str(change)):
                L.build_command(**{**GOOD, **change})

    def test_the_effort_level_goes_with_the_model(self):
        cmd = L.build_command(**GOOD, effort="xhigh")
        self.assertEqual(cmd[cmd.index("--model"):cmd.index("--model") + 4], ["--model", "sonnet", "--effort", "xhigh"])
        self.assertNotIn("--effort", L.build_command(**GOOD))                 # empty: Claude Code's own default
        chat = L.build_chat_command(chat_id=5, user_id=2, model="fable", ticket=TICKET, effort="max")
        self.assertEqual(chat[chat.index("--model"):chat.index("--model") + 4], ["--model", "fable", "--effort", "max"])

    def test_task_text_never_reaches_the_command(self):
        # there is simply no parameter for it: the prompt travels through stdin
        self.assertNotIn("prompt", L.build_command.__code__.co_varnames)

    @unittest.skipUnless(os.geteuid() == 0, "chown needs root")
    def test_prepare_folder_hands_it_to_the_run_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "claude", "2")
            L.prepare_folder(target, 2)
            info = os.stat(target)
            self.assertEqual((info.st_uid, info.st_mode & 0o777), (10002, 0o700))
            with self.assertRaises(ValueError):
                L.prepare_folder("relative", 2)


class ChatCommandTest(unittest.TestCase):
    """The manager chat: no project files, web search and a shell without internet."""

    def test_no_work_folder_and_no_tool_that_touches_files(self):
        cmd = L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET)
        text = " ".join(cmd)
        self.assertNotIn("--mount", cmd)                                      # no folder at all, no Claude login
        self.assertNotIn("dst=/work", text)
        for tool in ("Edit", "Write", "Read", "Glob", "Grep", "NotebookEdit", "Task"):
            self.assertNotIn(tool, text)
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        for flag in ("--read-only", "--cap-drop", "--no-session-persistence", "-i"):
            self.assertIn(flag, cmd)
        for bad in ("--privileged", "--volume", "-v", "--device", "docker.sock"):
            self.assertNotIn(bad, text.split())
        self.assertIn("10002:10002", cmd)

    def test_web_and_code_apart_has_no_internet_for_code(self):
        cmd = L.build_chat_command(chat_id=7, user_id=2, model="haiku", ticket=TICKET, mode="apart")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "WebSearch,Bash")          # search runs at Anthropic
        self.assertIn("HTTPS_PROXY=http://egress:3129", cmd)                       # Anthropic only: code is offline
        self.assertNotIn("HTTPS_PROXY=http://egress:3128", cmd)
        self.assertNotIn("WebFetch", " ".join(cmd))

    def test_the_status_round_has_no_tools_one_turn_and_only_anthropic(self):
        cmd = L.build_chat_command(chat_id=8, user_id=2, model="haiku", ticket=TICKET, mode="brief", effort="low")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertNotIn("--allowedTools", cmd)
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "1")
        self.assertIn("HTTPS_PROXY=http://egress:3129", cmd)
        vibe = L.build_vibe_command(name="agent-hub-job-chat-8", user_id=2, model="mistral-small-2603", ticket=TICKET,
                                    job="chat-brief", effort="none")
        self.assertIn("HUB_JOB=chat-brief", vibe)
        self.assertIn("HUB_TURNS=1", vibe)

    def test_the_wake_command_has_no_rights_and_only_the_mac(self):
        cmd = L.build_wake_command("dc:a6:32:01:02:03")
        self.assertEqual(cmd[-1], "dc:a6:32:01:02:03")
        self.assertIn("--network=host", cmd)
        for flag in ("--cap-drop", "--read-only", "no-new-privileges"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--privileged", cmd)
        for bad in ("DC:A6:32:01:02:03", "dc:a6:32:01:02", "dc:a6:32:01:02:03 x", "", None):
            with self.assertRaises(ValueError):
                L.build_wake_command(bad)

    def test_only_the_manager_modes_exist(self):
        self.assertEqual(tuple(L.CHAT_MODES), ("all", "apart", "brief", "sort"))   # the old single modes are gone
        for old in ("plain", "web", "code", "everything"):
            with self.assertRaises(ValueError):
                L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET, mode=old)

    def test_sorting_files_only_reads_without_web_and_has_many_steps(self):
        cmd = L.build_chat_command(chat_id=6, user_id=2, model="sonnet", ticket=TICKET, mode="sort",
                                   files_dir="/opt/agent-hub/work/views/p1-f1/files",
                                   hub_tools=["look", "run", "fetch", "write_file"])
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Glob,Grep")
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "Read Glob Grep mcp__hub__look")
        self.assertIn('"HUB_TOOLS":"look"', cmd[cmd.index("--mcp-config") + 1])
        self.assertIn("HTTPS_PROXY=http://egress:3129", cmd)
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "60")
        vibe = L.build_vibe_command(name="agent-hub-job-chat-8", user_id=2, model="mistral-small-2603", ticket=TICKET,
                                    job="chat-sort", effort="none")
        self.assertIn("HUB_TURNS=60", vibe)
        self.assertIn("HTTPS_PROXY=http://egress:3129", vibe)
        loop = L.build_hubloop_command(name="agent-hub-job-chat-8", user_id=2, model="m", ticket=TICKET, job="chat-sort")
        self.assertIn("HUB_JOB=chat-sort", loop)
        from runner import adapters, codex_entry, hubloop, vibe_entry
        job = adapters.CHAT_JOBS["sort"]
        self.assertEqual(hubloop.JOB_TOOLS[job], ("look", "list_files", "read_file", "grep"))
        self.assertIn(job, vibe_entry.OFF_JOB)
        for chat in ("chat-all", "chat-apart", job):   # the chat writes no files: memory only by tags
            self.assertTrue({"edit", "write_file"} <= set(vibe_entry.OFF_JOB[chat]))
        self.assertEqual(vibe_entry.OFF_JOB["run"], ())
        self.assertIn(job, codex_entry.JOBS)
        self.assertIn(job, L.CODEX_JOBS)
        self.assertIn("web_search = false", codex_entry.config("m", "", job))

    def test_the_manager_chat_has_the_open_internet_but_never_the_home_network(self):
        cmd = L.build_chat_command(chat_id=6, user_id=2, model="sonnet", ticket=TICKET, mode="all")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "WebSearch,WebFetch,Bash")   # the open internet is chosen
        self.assertEqual(cmd[cmd.index("--allowedTools") + 1], "WebSearch WebFetch Bash")
        self.assertIn("HTTPS_PROXY=http://egress:3128", cmd)                       # public hosts only (egress.py)
        self.assertEqual(cmd[cmd.index("--network") + 1], "agent-hub-job")         # replaced by the job's own network (jobnet.py)
        self.assertIn("size=128m", " ".join(cmd))
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "40")
        self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")

    def test_each_agent_has_its_own_switch(self):
        apart = L.build_command(run_id=1, user_id=2, model="sonnet", work_dir="/w/1", ticket=TICKET, net="apart")
        self.assertIn("HTTPS_PROXY=http://egress:3129", apart)                     # code without internet
        self.assertNotIn("HTTPS_PROXY=http://egress:3128", apart)
        for bad in ("", "open", "together; x", None):
            with self.assertRaises(ValueError):
                L.build_command(run_id=1, user_id=2, model="sonnet", work_dir="/w/1", ticket=TICKET, net=bad)

    def test_every_run_goes_through_the_proxy(self):
        run = L.build_command(run_id=1, user_id=2, model="sonnet", work_dir="/w/1", ticket=TICKET)
        login = L.build_login_command(user_id=2)
        self.assertIn("HTTPS_PROXY=http://egress:3128", run)                       # agents: public internet, no home network
        self.assertIn("HTTPS_PROXY=http://egress:3129", login)                     # sign-ins: Anthropic only
        for cmd in (run, login):
            self.assertIn("https_proxy=http://egress:" + ("3128" if cmd is run else "3129"), cmd)
            self.assertNotIn("host", cmd)
            self.assertNotIn("bridge", cmd)

    def test_unknown_mode_is_refused(self):
        for mode in ("", "root", "web,code", None, "CODE"):
            with self.assertRaises(ValueError, msg=str(mode)):
                L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET, mode=mode)
    def test_bad_values(self):
        for change in ({"chat_id": 0}, {"chat_id": "5"}, {"user_id": 0}, {"model": "-gpt"}, {"effort": "--max"},
                       {"ticket": ""}, {"ticket": None}, {"memory": "x"}):
            with self.assertRaises(ValueError, msg=str(change)):
                L.build_chat_command(**{"chat_id": 5, "user_id": 2, "model": "haiku",
                                        "ticket": TICKET, **change})


class ReadOnlyFolderTest(unittest.TestCase):
    """the user's files at /files and the code at /code, never writable."""

    def test_runs_and_chats_mount_them_read_only(self):
        run = L.build_command(**GOOD, files_dir="/opt/agent-hub/work/views/run-7/files")
        self.assertIn("type=bind,src=/opt/agent-hub/work/views/run-7/files,dst=/files,readonly", run)
        chat = L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET,
                                    files_dir="/v/chat-5/files", code_dir="/v/chat-5/code")
        self.assertIn("type=bind,src=/v/chat-5/files,dst=/files,readonly", chat)
        self.assertIn("type=bind,src=/v/chat-5/code,dst=/code,readonly", chat)
        tools = chat[chat.index("--tools") + 1]
        self.assertTrue({"Read", "Glob", "Grep"} <= set(tools.split(",")))      # to open them
        vibe = L.build_vibe_command(name="agent-hub-job-run-7", user_id=2, model="mistral-small-2603", ticket=TICKET,
                                    job="run", work_dir="/w/7", files_dir="/v/run-7/files")
        self.assertIn("type=bind,src=/v/run-7/files,dst=/files,readonly", vibe)

    def test_without_them_nothing_is_mounted_and_bad_paths_are_refused(self):
        chat = L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET)
        self.assertFalse(any("dst=/files" in part or "dst=/code" in part for part in chat))
        self.assertNotIn("Read", chat[chat.index("--tools") + 1].split(","))
        for bad in ("relative/files", "/v/a,dst=/etc", "/v/../etc", "/v/a b"):
            with self.assertRaises(ValueError):
                L.build_command(**GOOD, files_dir=bad)


class TokenTest(unittest.TestCase):
    """Since 14.11.2026 no run holds the user's Claude token: only a ticket, and every request goes to the gateway."""

    def test_runs_reach_claude_only_through_the_gateway(self):
        for cmd in (L.build_command(**GOOD), L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET)):
            self.assertIn(f"CLAUDE_CODE_OAUTH_TOKEN={TICKET}", cmd)
            self.assertIn("ANTHROPIC_BASE_URL=http://egress:3130", cmd)
            self.assertIn("NO_PROXY=egress", cmd)                                # straight to the gateway, not the proxy
            self.assertIn("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1", cmd)      # nothing else goes to Anthropic
            self.assertIn("HOME=/home/claude", cmd)
            self.assertIn("/home/claude:rw,size=32m,mode=1777", cmd)            # an empty home in memory
            self.assertFalse(any("sk-ant-" in part for part in cmd))
            self.assertFalse(any("dst=/claude" in part for part in cmd))

    def test_the_sign_in_makes_a_setup_token_and_keeps_nothing(self):
        cmd = L.build_login_command(user_id=2)
        self.assertEqual(cmd[-2:], ["claude", "setup-token"])
        self.assertNotIn("--mount", cmd)
        self.assertIn("HOME=/home/claude", cmd)
        self.assertIn("-t", cmd)


class ChatOutputTest(unittest.TestCase):
    def test_the_chat_streams_with_thought_summaries(self):
        cmd = L.build_chat_command(chat_id=5, user_id=2, model="haiku", ticket=TICKET)
        at = cmd.index("--output-format")
        self.assertEqual(cmd[at + 1], "stream-json")
        for flag in ("--verbose", "--include-partial-messages"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--thinking-display") + 1], "summarized")
        run = L.build_command(run_id=1, user_id=2, model="haiku", work_dir="/opt/agent-hub/work/1", ticket=TICKET)
        self.assertEqual(run[run.index("--output-format") + 1], "stream-json")   # agent runs stream too (22.11.2026):
        self.assertIn("--include-partial-messages", run)                          # the runner sees that they move on

    def test_the_result_line_of_a_stream(self):
        lines = [{"type": "system", "subtype": "init"},
                 {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}}},
                 {"type": "result", "subtype": "success", "is_error": False, "result": " Hi! ",
                  "usage": {"input_tokens": 3, "output_tokens": 2}}]
        out = "\n".join(json.dumps(x) for x in lines) + "\n"
        self.assertEqual(L.parse_chat_output(out), (True, "Hi!", 3, 2, False))
        self.assertFalse(L.parse_chat_output("\n".join(json.dumps(x) for x in lines[:2]))[0])   # no result: failure
        broken = '{"type": "system"}\nnot json\n' + json.dumps(lines[2])
        self.assertTrue(L.parse_chat_output(broken)[0])

    def test_thought_pieces(self):
        def line(event):
            return json.dumps({"type": "stream_event", "event": event})
        start = line({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}})
        piece = line({"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Farbe "}})
        self.assertEqual(L.claude_thought(start), "\n\n")                  # a new block starts a paragraph
        self.assertEqual(L.claude_thought(piece), "Farbe ")
        for other in (line({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "thinking"}}),
                      line({"type": "content_block_delta", "delta": {"type": "signature_delta", "signature": "x"}}),
                      line({"type": "content_block_start", "content_block": {"type": "text", "text": "thinking"}}),
                      json.dumps({"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "x"}]}}),
                      json.dumps({"type": "result", "result": "thinking"}), '"thinking', "[1]", ""):
            self.assertEqual(L.claude_thought(other), "", other)
        self.assertEqual(L.vibe_thought(json.dumps({"thought": "Rot?"})), "\n\nRot?")
        for other in (json.dumps({"ok": True, "text": "thought"}), json.dumps({"thought": 3}), json.dumps({"thought": " "}),
                      '{"thought": broken', ""):
            self.assertEqual(L.vibe_thought(other), "", other)

    def test_answer(self):
        out = json.dumps({"result": " Hi! ", "usage": {"input_tokens": 3, "cache_read_input_tokens": 4,
                                                          "output_tokens": 2}})
        self.assertEqual(L.parse_chat_output(out), (True, "Hi!", 7, 2, False))

    def test_search_limit_reached_is_a_clear_failure(self):
        out = json.dumps({"is_error": True, "subtype": "error_max_turns", "result": "", "usage": {"output_tokens": 9}})
        ok, text, tokens_in, tokens_out, login = L.parse_chat_output(out)
        self.assertEqual((ok, login, tokens_out), (False, False, 9))
        self.assertIn("search limit", text)

    def test_errors_are_not_answers(self):
        self.assertFalse(L.parse_chat_output(json.dumps({"is_error": True, "result": "Overloaded"}))[0])
        self.assertFalse(L.parse_chat_output(json.dumps({"result": ""}))[0])
        self.assertFalse(L.parse_chat_output("not json")[0])
        self.assertFalse(L.parse_chat_output(json.dumps(["x"]))[0])

    def test_a_lost_login_is_recognised(self):
        for text in ("Invalid API key · Please run /login", "Not logged in", "OAuth token has expired",
                     "authentication_error 401"):
            out = json.dumps({"is_error": True, "result": text})
            self.assertTrue(L.parse_chat_output(out)[4], text)
        self.assertFalse(L.parse_chat_output(json.dumps({"is_error": True, "result": "Overloaded"}))[4])
        self.assertFalse(L.parse_chat_output(json.dumps({"result": "You can log in with /login"}))[4])  # an answer
        for text in ("The login page fails: log in shows an OAuth error", "authenticate the user first"):
            self.assertFalse(L.parse_chat_output(json.dumps({"is_error": True, "result": text}))[4], text)

    def result(self, role, out):
        from runner import adapters
        ok, text, tokens_in, tokens_out, _ = adapters.Claude().parse_run(out)
        return (*L.result_of(text, failed=not ok), tokens_in, tokens_out)

    def test_result_marker_report_and_tokens(self):
        result = self.result("tester", answer("All good.\nChecked 3 things.\nRESULT: pass"))
        self.assertEqual(result, ("pass", "All good.\nChecked 3 things.", 15, 3))

    def test_everything_unclear_is_failed_and_a_missing_line_is_none(self):
        cases = [
            ("programmer", "not json at all"),
            ("programmer", answer("x\nRESULT: done", is_error=True)),
            ("programmer", answer("")),
            ("reviewer", json.dumps(["list"])),
        ]
        for role, out in cases:
            self.assertEqual(self.result(role, out)[0], "failed", (role, out))
        # an answer without the line: the hub asks the same AI once more for it
        self.assertEqual(self.result("programmer", answer("Done, but no marker"))[0], "none")
        # whether a value fits the role, the hub decides (agents.finish_run): the runner passes it on as it is
        self.assertEqual(self.result("programmer", answer("x\nRESULT: pass"))[0], "pass")

    def test_marker_near_the_end(self):
        result, report = self.result("programmer", answer("Built.\n**RESULT: done**\nand then more text"))[:2]
        self.assertEqual((result, report), ("done", "Built.\nand then more text"))   # a word after it is fine
        self.assertEqual(self.result("programmer", answer("RESULT: done.\n"))[0], "done")
        far = "RESULT: done\n" + "\n".join(f"line {n}" for n in range(L.RESULT_LOOK))
        self.assertEqual(self.result("programmer", answer(far))[0], "none")       # not near the end: no guess
        self.assertEqual(self.result("programmer", answer("The RESULT: done line follows"))[0], "none")

    def test_report_is_capped(self):
        self.assertEqual(len(self.result("chef", answer("x" * 150000 + "\nRESULT: done"))[1]), L.MAX_REPORT)


class ConsistencyTest(unittest.TestCase):
    """The launcher repeats a few lists of the hub (it lives in another image): they must agree."""

    def test_same_lists_as_the_hub(self):
        try:
            from app import catalog
        except ImportError:
            self.skipTest("hub code not available")
        # models and levels are a list of the hub; the launcher only checks the same safe patterns
        self.assertEqual(L._MODEL.pattern, catalog._ID.pattern)
        self.assertEqual(L._EFFORT.pattern, catalog._EFFORT.pattern)


class UsageTest(unittest.TestCase):
    """What a job used, read from its output for the usage ledger (22.11.2026): nothing estimated."""

    def test_the_final_result_of_claude_code_with_the_cache_apart(self):
        out = "\n".join(json.dumps(x) for x in (
            {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 1, "output_tokens": 1}}},
            {"type": "result", "result": "ok", "usage": {"input_tokens": 100, "cache_read_input_tokens": 900,
                                                         "cache_creation_input_tokens": 50, "output_tokens": 40}}))
        self.assertEqual(L.usage_of(out), {"tokens_in": 1050, "tokens_out": 40, "cache_read": 900, "cache_write": 50,
                                           "partial": False})

    def test_a_run_that_was_ended_counts_each_finished_message_once(self):
        msg = lambda i, n: json.dumps({"type": "assistant", "message": {"id": i, "usage": {   # noqa: E731
            "input_tokens": n, "cache_read_input_tokens": 10, "output_tokens": 5}}})
        out = "\n".join([msg("m1", 100), msg("m1", 100), msg("m2", 200),
                         json.dumps({"type": "stream_event", "event": {"usage": {"input_tokens": 999}}})])
        self.assertEqual(L.usage_of(out), {"tokens_in": 320, "tokens_out": 10, "cache_read": 20, "cache_write": 0,
                                           "partial": True})

    def test_the_entry_scripts_summary_or_their_usage_so_far(self):
        summary = json.dumps({"ok": True, "text": "x", "tokens_in": 30, "tokens_out": 9, "cache_read": 4})
        self.assertEqual(L.usage_of(summary)["tokens_in"], 30)
        self.assertFalse(L.usage_of(summary)["partial"])
        so_far = "\n".join([json.dumps({"thought": "hm"}), json.dumps({"usage_so_far": {"tokens_in": 12, "tokens_out": 3,
                                                                                      "cache_read": 2}}),
                            json.dumps({"usage_so_far": {"tokens_in": 40, "tokens_out": 8, "cache_read": 6}})])
        self.assertEqual(L.usage_of(so_far), {"tokens_in": 40, "tokens_out": 8, "cache_read": 6, "cache_write": 0,
                                              "partial": True})
        self.assertEqual(L.usage_of("nothing readable"), {"tokens_in": 0, "tokens_out": 0, "cache_read": 0,
                                                          "cache_write": 0, "partial": False})


if __name__ == "__main__":
    unittest.main()
