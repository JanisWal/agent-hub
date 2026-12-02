"""What every container of a user's job may do is decided in one place (launcher.sandbox). These tests hold for every
builder, and fail for a new one that goes past it."""
import inspect
import re
import unittest
from unittest import mock

from runner import launcher as L

TICKET = "hubrun-" + "A" * 43
WORK, FILES, CODE = "/srv/work/tasks/7", "/srv/work/views/p1/files", "/srv/work/views/p1/code"


def jobs():
    """(label, command) for every kind of job container."""
    base = {"user_id": 5, "ticket": TICKET}
    yield "claude run", L.build_command(run_id=7, model="sonnet", work_dir=WORK, files_dir=FILES, **base)
    yield "tests", L.build_test_command(run_id=7, user_id=5, work_dir=WORK)
    for mode in L.CHAT_MODES:
        yield f"claude chat {mode}", L.build_chat_command(chat_id=9, model="sonnet", mode=mode, files_dir=FILES,
                                                          code_dir=CODE, **base)
    yield "claude sign-in", L.build_login_command(user_id=5)
    for job in L.VIBE_JOBS:
        work, name = (WORK if job == "run" else None), "agent-hub-job-run-7" if job.startswith("run") else "agent-hub-job-chat-9"
        yield f"mistral {job}", L.build_vibe_command(name=name, model="mistral-small-2603", job=job, work_dir=work,
                                                     files_dir=FILES, **base)
        yield f"own ai {job}", L.build_hubloop_command(name=name, model="llama3", job=job, work_dir=work,
                                                       files_dir=FILES, **base)
    for job in L.CODEX_JOBS:
        work, name = (WORK if job == "run" else None), "agent-hub-job-run-7" if job.startswith("run") else "agent-hub-job-chat-9"
        yield f"chatgpt {job}", L.build_codex_command(name=name, user_id=5, model="" if job == "models" else "gpt-6-luna",
                                                      effort="", auth="", key_ticket=TICKET, job=job, work_dir=work)
    yield "chatgpt sign-in", L.build_codex_login_command(user_id=5, folder="/srv/claude/keys/chatgpt-login/5")


def after(command, flag):
    return [command[i + 1] for i, part in enumerate(command[:-1]) if part == flag]


class SandboxTest(unittest.TestCase):
    def test_no_job_container_has_more_rights_than_these(self):
        for label, command in jobs():
            with self.subTest(label):
                image = next(i for i, part in enumerate(command) if part.startswith("agent-hub-"))
                options = command[:image]                              # docker's own options, not the program's
                for flag in ("--read-only", "--pull=never", "--rm", "--init"):
                    self.assertIn(flag, command)
                self.assertEqual(after(command, "--cap-drop"), ["ALL"])
                self.assertEqual(after(command, "--security-opt"), ["no-new-privileges"])
                self.assertEqual(after(command, "--user"), ["10005:10005"])
                self.assertEqual(after(command, "--network"), [L.NETWORK])
                for flag in ("--memory", "--memory-swap", "--pids-limit", "--cpus"):
                    self.assertEqual(len(after(command, flag)), 1, flag)
                for forbidden in ("--privileged", "--cap-add", "-v", "--volume", "--device", "--pid", "--ipc", "-p"):
                    self.assertNotIn(forbidden, options, forbidden)
                self.assertFalse([part for part in command if "docker.sock" in part])

    def test_at_most_one_folder_of_the_server_can_be_written(self):
        for label, command in jobs():
            with self.subTest(label):
                writable = []
                for mount in after(command, "--mount"):
                    parts = dict(p.split("=", 1) for p in mount.split(",") if "=" in p)
                    if not mount.endswith(",readonly"):
                        writable.append(parts["dst"])
                    if parts["dst"] in ("/files", "/code"):
                        self.assertTrue(mount.endswith(",readonly"), mount)
                self.assertLessEqual(len(writable), 1)
                self.assertTrue(set(writable) <= {"/work", "/login"}, writable)
                if label.endswith((" run", "tests")):
                    self.assertEqual(writable, ["/work"])
                elif label == "chatgpt sign-in":
                    self.assertEqual(writable, ["/login"])
                else:
                    self.assertEqual(writable, [], label)

    def test_nothing_else_is_writable_and_no_other_name_passes(self):
        good = dict(name="agent-hub-job-run-1", user_id=1, image="agent-hub-agent", program=["true"], proxy=L.API_PROXY)
        for bad in (dict(writable=("/srv/x", "/etc")), dict(writable=("relative", "/work")), dict(name="web"),
                    dict(name="agent-hub-job-run-1 --privileged"), dict(user_id=0), dict(memory="1;rm"),
                    dict(network="host --x"), dict(files_dir="/srv/a,dst=/etc")):
            with self.subTest(bad), self.assertRaises(ValueError):
                L.sandbox(**{**good, **bad})

    def test_never_more_cores_than_the_server_has(self):
        with mock.patch.object(L.os, "cpu_count", return_value=1):
            command = L.build_command(run_id=7, user_id=5, model="sonnet", work_dir=WORK, ticket=TICKET)
            self.assertEqual(after(command, "--cpus"), ["1"])
            self.assertEqual(after(L.apply_limits(command, {"cpus": 8}), "--cpus"), ["1"])
        with mock.patch.object(L.os, "cpu_count", return_value=16):
            self.assertEqual(L.cores(8), "8")

    def test_only_the_two_server_helpers_start_containers_besides(self):
        """Waking a device (the server's network for one packet) and the server actions need other rights, on purpose.
        Anything else that starts a container goes through sandbox."""
        source = inspect.getsource(L)
        starts = [m.start() for m in re.finditer(r'"docker", "run"', source)]
        owners = [re.findall(r"^def (\w+)\(", source[:at], re.M)[-1] for at in starts]
        self.assertEqual(sorted(owners), ["build_hubctl_command", "build_wake_command", "sandbox"])


if __name__ == "__main__":
    unittest.main()
