"""The run report (trace.py): what it holds, that secrets and addresses are out, and only for the owner."""
import json
import os
import tempfile
import unittest

from app import db, projects, trace, usage, users
from app.routes import chat as chat_routes


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.b = users.create_user("b@example.com", "Bbbb!pass12")
        self.project = projects.create_project(self.a.id, "Project of A")
        with db.connect() as conn:
            chat_id = conn.execute(
                "INSERT INTO chat_messages (user_id, project_id, prompt, status, answer, created_at, started_at, thoughts)"
                " VALUES (?, ?, ?, 'done', ?, 100, 104, 'read MEMORY.md')",
                (self.a.id, self.project.id, "Mein Schlüssel ist sk-ant-api03-abcdefghijklmnopqrstuv, password: hunter2",
                 "Schreib an jan@example.com, der Pi hat 192.168.178.20")).lastrowid
            usage.record(conn, user_id=self.a.id, project_id=self.project.id, provider="claude", model="haiku",
                         credential="plan", kind="chat", role="chef", ref=chat_id, tokens_in=900, tokens_out=50,
                         cache_read=600, seconds=7)
            task = conn.execute("INSERT INTO agent_tasks (project_id, title, kind, stage, created_at) VALUES (?, 'Fix', 'bug',"
                                " 'testing', 100)", (self.project.id,)).lastrowid
            run = conn.execute("INSERT INTO agent_runs (task_id, role, model, status, result, report, created_at)"
                               " VALUES (?, 'programmer', 'sonnet', 'done', 'done', 'RESULT: done', 100)", (task,)).lastrowid
            usage.record(conn, user_id=self.a.id, project_id=self.project.id, provider="claude", model="sonnet",
                         credential="plan", kind="run", role="programmer", purpose="work", ref=run, tokens_in=5000,
                         tokens_out=300, seconds=60)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_report_holds_chats_runs_and_their_usage(self):
        data = trace.report(self.a.id, self.project.id)
        chat = data["chats"][0]
        self.assertEqual((chat["wait_seconds"], chat["thoughts"]), (4, "read MEMORY.md"))
        self.assertEqual(chat["usage"][0]["cache_read"], 600)
        self.assertEqual(data["runs"][0]["usage"][0]["tokens_in"], 5000)
        self.assertEqual(data["tasks"][0]["stage"], "testing")

    def test_secrets_and_addresses_are_taken_out(self):
        text = json.dumps(trace.report(self.a.id, self.project.id))
        for secret in ("sk-ant-api03", "hunter2", "jan@example.com", "192.168.178.20", "a@example.com"):
            self.assertNotIn(secret, text)
        self.assertEqual(trace.scrub('token="xyz" Bearer abc.def'), 'token="[removed]" Bearer [removed]')
        self.assertIn("[removed: key]", trace.scrub("-----BEGIN OPENSSH PRIVATE KEY-----\nAAA\n-----END OPENSSH PRIVATE KEY-----"))
        self.assertEqual(trace.scrub("/opt/agent-hub/workspaces/agent-hub/web/app/static/x.js"),
                         "/opt/agent-hub/workspaces/agent-hub/web/app/static/x.js")      # paths stay
        self.assertTrue(trace.scrub("ab " * 3000).endswith("more characters]"))

    def test_only_the_owner_gets_it(self):
        self.assertIsNone(trace.report(self.b.id, self.project.id))
        self.assertEqual(chat_routes.run_report(self.project.id, self.b).status_code, 404)
        answer = chat_routes.run_report(self.project.id, self.a)
        self.assertIn("attachment", answer.headers["content-disposition"])
        self.assertEqual(json.loads(answer.body)["format"], "run-report-1")


if __name__ == "__main__":
    unittest.main()
