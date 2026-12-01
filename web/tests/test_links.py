"""A sign-in that still works is never lost by renewing it, and work only goes to an AI that may take that kind of job
(an API key can be allowed for the chat or for agent runs only)."""
import os
import tempfile
import time
import unittest

from app import agents, ai_link, aichoice, board, chat, claude_link, credentials, db, projects, statusnote, users
from app.routes import ai as ai_routes, claude as claude_routes

CLAUDE_KEY = "sk-ant-api03-" + "A1b2C3d4" * 5
SOON_OUT = 345 * 86400          # a sign-in made this long ago runs out in 20 days


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        ai_link._keys.clear()
        statusnote._LAST_SCAN["at"] = 2 ** 40
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.pa = projects.create_project(self.a.id, "Rechner")

    def tearDown(self):
        self.tmp.cleanup()
        ai_link._keys.clear()

    def usable(self, provider="claude", kind=None):
        with db.connect() as conn:
            return aichoice.connected_in(conn, self.a.id, provider, kind)

    def key(self, name, value):
        ai_link.submit_key(self.a.id, name, value)
        ai_link.take_keys()
        self.assertTrue(ai_link.complete(self.a.id, name, True))

    def claude_key(self, scope):
        self.key("claude-api", CLAUDE_KEY)
        with db.connect() as conn:
            credentials.configure_in(conn, self.a.id, "claude", "fallback", scope, 0)


class RenewalTest(Base):
    def sign_in(self, ago=SOON_OUT):
        claude_link.begin(self.a.id)
        claude_link.complete(self.a.id, True, now=int(time.time()) - ago)

    def test_the_old_sign_in_counts_while_it_is_renewed_and_stays_when_the_dialog_closes(self):
        self.sign_in()
        self.assertEqual(claude_link.status(self.a.id), "expiring")
        claude_routes.connect(user=self.a)
        self.assertEqual(claude_link.status(self.a.id), "connecting")
        self.assertTrue(self.usable())
        self.assertEqual(claude_routes.cancel(user=self.a), {"ok": True})        # what closing the dialog sends
        self.assertEqual(claude_link.status(self.a.id), "expiring")
        self.assertNotIn(self.a.id, claude_link.pending_wipes())
        self.assertNotIn(self.a.id, claude_link.expired_users())

    def test_closing_after_the_new_sign_in_arrived_changes_nothing(self):
        claude_routes.connect(user=self.a)
        claude_link.complete(self.a.id, True)
        claude_routes.cancel(user=self.a)
        self.assertEqual(claude_link.status(self.a.id), "connected")

    def test_a_first_sign_in_that_is_closed_leaves_nothing(self):
        claude_routes.connect(user=self.a)
        self.assertFalse(self.usable())
        claude_routes.cancel(user=self.a)
        self.assertEqual(claude_link.status(self.a.id), "none")

    def test_an_old_sign_in_refused_during_the_renewal_is_out_and_gets_deleted(self):
        self.sign_in()
        claude_routes.connect(user=self.a)
        self.assertTrue(claude_link.mark_expired(self.a.id))
        self.assertFalse(self.usable())
        self.assertEqual(claude_link.status(self.a.id), "connecting")            # the new sign-in goes on
        claude_routes.cancel(user=self.a)
        self.assertEqual(claude_link.status(self.a.id), "expired")
        self.assertIn(self.a.id, claude_link.expired_users())                    # the runner deletes the saved token

    def test_a_sign_in_right_after_disconnecting_never_brings_the_old_one_back(self):
        self.sign_in()
        claude_routes.disconnect(user=self.a)
        claude_routes.connect(user=self.a)                                       # before the runner deleted anything
        self.assertFalse(self.usable())
        claude_routes.cancel(user=self.a)
        self.assertEqual(claude_link.status(self.a.id), "none")

    def test_a_key_counts_while_a_new_one_is_checked_unless_the_old_one_was_refused(self):
        self.key("mistral", "m" * 32)
        ai_link.submit_key(self.a.id, "mistral", "n" * 32)
        self.assertEqual(ai_link.status(self.a.id, "mistral"), "connecting")
        self.assertTrue(self.usable("mistral"))
        self.assertTrue(ai_link.mark_expired(self.a.id, "mistral"))
        self.assertFalse(self.usable("mistral"))
        ai_link.complete(self.a.id, "mistral", False)                            # the new one is refused, too
        self.assertEqual(ai_link.status(self.a.id, "mistral"), "expired")

    def test_the_open_tile_can_not_be_disconnected(self):
        self.assertEqual(ai_routes.disconnect("custom", user=self.a).status_code, 404)


class ScopeTest(Base):
    def test_a_key_for_the_chat_never_takes_an_agent_run(self):
        self.claude_key("chat")
        board.create_item(self.a.id, self.pa.id, "minor", "Addieren")
        self.assertIsNone(agents.claim_next())
        self.assertEqual(agents.list_tasks(self.a.id, self.pa.id), [])           # the item stays on the board
        self.key("mistral", "m" * 32)
        job = agents.claim_next()
        self.assertEqual((job.provider, job.credential), ("mistral", "plan"))

    def test_a_key_for_agent_runs_never_takes_a_chat_question(self):
        self.claude_key("runs")
        with self.assertRaises(ValueError) as refused:
            chat.send(self.a.id, self.pa.id, "Hallo")
        self.assertEqual(str(refused.exception), "none")
        self.key("mistral", "m" * 32)
        chat.send(self.a.id, self.pa.id, "Hallo")
        job = chat.claim_next()
        self.assertEqual(job.provider, "mistral")

    def test_an_api_key_used_by_one_ai_is_not_carried_to_the_next_ones_question(self):
        claude_link.begin(self.a.id)
        claude_link.complete(self.a.id, True)
        ai_link.begin_login(self.a.id, "chatgpt")
        ai_link.complete(self.a.id, "chatgpt", True)
        self.claude_key("all")
        self.key("chatgpt-api", "sk-proj-" + "Z9y8X7w6" * 5)
        aichoice.set_default(self.a.id, "claude")
        chat.send(self.a.id, self.pa.id, "Hallo")
        job = chat.claim_next()
        chat.finish(job.chat_id, False, "Claude usage limit reached", 10, 0)
        job = chat.claim_next()
        self.assertEqual((job.provider, job.credential), ("claude", "api"))
        chat.finish(job.chat_id, False, "API Error: 429 rate limit", 10, 0)
        job = chat.claim_next()
        self.assertEqual((job.provider, job.credential), ("chatgpt", "plan"))     # its plan is there and fresh

    def test_a_key_alone_takes_the_work_it_is_allowed_for(self):
        self.claude_key("runs")
        self.assertEqual((self.usable(kind="run"), self.usable(kind="chat")), (True, False))
        board.create_item(self.a.id, self.pa.id, "minor", "Addieren")
        job = agents.claim_next()
        self.assertEqual((job.provider, job.credential), ("claude", "api"))


if __name__ == "__main__":
    unittest.main()
