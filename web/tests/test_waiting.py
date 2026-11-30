"""When a run waits and when it does not: a task never starts the same run over and over, never stands still with
nothing to wait for, and the next run keeps hearing where the work stands until one went through."""
import os
import tempfile
import unittest

from app import agents, ai_link, aichoice, board, claude_link, credentials, db, projects, statusnote, todos, users

DIFF = ("a | 1 +", "diff --git a/a b/a\n+x\n")
# The hub reads this as a refused sign-in; the runner may not, and then the AI keeps counting as connected.
REFUSED = "API Error: 403 OAuth authentication is currently not allowed for this organization."


class WaitingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        ai_link._keys.clear()
        statusnote._LAST_SCAN["at"] = 2 ** 40
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.pa = projects.create_project(self.a.id, "Rechner")
        claude_link.begin(self.a.id)
        claude_link.complete(self.a.id, True)

    def tearDown(self):
        self.tmp.cleanup()
        ai_link._keys.clear()

    def start(self):
        board.create_item(self.a.id, self.pa.id, "minor", "Addieren")
        job = agents.claim_next(can_mac=False)
        return agents.list_tasks(self.a.id, self.pa.id)[0], job

    def task(self):
        return agents.list_tasks(self.a.id, self.pa.id)[0]

    def test_a_refusal_the_runner_does_not_recognise_ends_with_the_users_decision(self):
        _, job = self.start()
        agents.finish_run(job.run_id, "failed", REFUSED)
        second = agents.claim_next(can_mac=False)                      # the stage runs once more, as a new run
        self.assertNotEqual(second.run_id, job.run_id)
        agents.finish_run(second.run_id, "failed", REFUSED)
        self.assertEqual((self.task().hold, self.task().hold_why), ("decision", "failed"))
        explain = agents.claim_next(can_mac=False)                     # only the manager's explanation is left
        self.assertEqual((explain.role, explain.purpose), ("chef", "explain"))

    def test_a_signed_out_ai_makes_the_run_wait(self):
        _, job = self.start()
        claude_link.mark_expired(self.a.id)                            # as the runner does before it reports
        agents.finish_run(job.run_id, "failed", "Not logged in. Please run /login")
        self.assertIsNone(agents.claim_next(can_mac=False))
        self.assertEqual(self.task().hold, "")
        claude_link.begin(self.a.id)
        claude_link.complete(self.a.id, True)
        self.assertEqual(agents.claim_next(can_mac=False).run_id, job.run_id)

    def test_a_key_without_credit_waits_for_the_rest_to_end(self):
        ai_link.submit_key(self.a.id, "claude-api", "sk-ant-api03-" + "A1b2C3d4" * 5)
        ai_link.take_keys()
        ai_link.complete(self.a.id, "claude-api", True)
        with db.connect() as conn:
            credentials.configure_in(conn, self.a.id, "claude", "fallback", "all", 0)
        _, job = self.start()
        agents.finish_run(job.run_id, "failed", "Claude usage limit reached")
        with_key = agents.claim_next(can_mac=False)
        self.assertEqual((with_key.run_id, with_key.credential), (job.run_id, "api"))
        agents.finish_run(job.run_id, "failed", "API Error: 400 Your credit balance is too low.")
        self.assertIsNone(agents.claim_next(can_mac=False))            # not again at once
        self.assertEqual(self.task().hold, "")
        with db.connect() as conn:                                     # the rest is over: the plan goes first again
            conn.execute("DELETE FROM agent_settings WHERE key = ?", (aichoice.REST + "claude",))
        again = agents.claim_next(can_mac=False)
        self.assertEqual((again.run_id, again.credential), (job.run_id, "plan"))

    def test_with_a_full_list_the_user_decides_instead_of_waiting_for_nothing(self):
        with db.connect() as conn:
            for n in range(todos.MAX_PER_PROJECT):
                conn.execute("INSERT INTO todos (project_id, text, source, task_id, created_at, done_at)"
                             " VALUES (?, ?, 'user', NULL, 1, 2)", (self.pa.id, f"old {n}"))
        _, job = self.start()
        agents.finish_run(job.run_id, "blocked", "Ohne Gerät geht nichts. <env>Gerät anschließen</env>",
                          change=DIFF, committed=True)
        self.assertEqual(self.task().hold, "decision")

    def test_where_it_stands_is_told_until_a_run_went_through(self):
        _, job = self.start()
        agents.finish_run(job.run_id, "stopped", "ended", change=DIFF, committed=True)
        second = agents.claim_next(can_mac=False)
        self.assertIn("<where-it-stands>", second.prompt)
        agents.requeue_running()                                       # the runner restarts before the run ends
        third = agents.claim_next(can_mac=False)
        self.assertIn("<where-it-stands>", third.prompt)
        agents.finish_run(third.run_id, "done", "Gebaut.", change=DIFF, committed=True, tests=(0, "ok\n"))
        tester = agents.claim_next(can_mac=False)
        self.assertEqual(tester.role, "tester")
        self.assertNotIn("<where-it-stands>", tester.prompt)


if __name__ == "__main__":
    unittest.main()
