"""AI keys sealed in the browser for the runner: the hub only carries the box, and only the owner's connection takes it."""
import json
import os
import tempfile
import unittest

from app import ai_link, credentials, db, users
from app.routes import ai as ai_routes
from app.routes import runner as runner_routes

SPKI = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA" + "A" * 360     # shape of a public key; never used to seal here
BOX = {"k": "a2V5" * 40, "iv": "aXZpdml2aXZpdg==", "c": "Y2lwaGVy" * 6}
SEALED = json.dumps(BOX)


class SealedKeysTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        ai_link._keys.clear()
        self.a = users.create_user("a@example.com", "Aaaa!pass12")
        self.b = users.create_user("b@example.com", "Bbbb!pass12")

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_runner_tells_its_public_key_and_the_browser_asks_for_it(self):
        self.assertEqual(ai_routes.sealkey(user=self.a).status_code, 503)               # the runner has not told it yet
        self.assertEqual(runner_routes.sealkey_set(spki="short").status_code, 400)
        self.assertEqual(runner_routes.sealkey_set(spki="<script>" + "A" * 400).status_code, 400)
        self.assertEqual(runner_routes.sealkey_set(spki=SPKI), {"ok": True})
        self.assertEqual(ai_routes.sealkey(user=self.b), {"ok": True, "spki": SPKI})     # no secret: every signed-in user gets it

    def test_a_sealed_key_goes_to_the_runner_as_a_box_and_never_as_text(self):
        self.assertEqual(ai_routes.connect("mistral", "", wrapped=SEALED, endpoint="", model="", label="", user=self.a)["status"], "connecting")
        [item] = ai_link.take_keys()
        self.assertEqual(item, {"user_id": self.a.id, "provider": "mistral", "wrapped": BOX})
        self.assertNotIn("key", item)
        self.assertTrue(ai_link.complete(self.a.id, "mistral", True))
        self.assertEqual(ai_link.take_keys(), [])                                         # handed over once

    def test_a_sealed_key_for_an_api_connection_and_for_a_further_ai(self):
        self.assertTrue(ai_routes.api_save("claude", key="", mode="always", scope="all", daily="0", wrapped=SEALED, user=self.a)["ok"])
        [item] = ai_link.take_keys()
        self.assertEqual((item["user_id"], item["provider"], item["wrapped"]), (self.a.id, credentials.API_FOR["claude"], BOX))
        answer = ai_routes.connect("custom", "", wrapped=SEALED, endpoint="https://a.example/v1", model="llama", label="Werkstatt", user=self.b)
        self.assertEqual(answer["provider"], "custom-1")
        [item] = ai_link.take_keys()
        self.assertEqual((item["user_id"], item["wrapped"], item["endpoint"]), (self.b.id, BOX, "https://a.example/v1"))

    def test_something_that_is_not_a_box_is_refused(self):
        for junk in ("not json", "[]", "{}", json.dumps({**BOX, "extra": "QQ=="}), json.dumps({"k": "QQ==", "iv": "QQ=="}),
                     json.dumps({**BOX, "c": "<b>"}), json.dumps({**BOX, "k": 5}), json.dumps({**BOX, "c": "A" * 2001})):
            answer = ai_routes.connect("mistral", "", wrapped=junk, endpoint="", model="", label="", user=self.a)
            self.assertEqual(answer.status_code, 400, junk)
        self.assertEqual(ai_link.take_keys(), [])
        self.assertEqual(ai_link.status(self.a.id, "mistral"), "none")

    def test_a_plain_key_still_works_unchanged(self):
        key = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
        self.assertTrue(ai_link.submit_key(self.a.id, "mistral", key))
        self.assertEqual(ai_link.take_keys(), [{"user_id": self.a.id, "provider": "mistral", "key": key}])

    def test_a_box_of_a_is_not_taken_for_b(self):
        ai_routes.connect("mistral", "", wrapped=SEALED, endpoint="", model="", label="", user=self.a)
        self.assertEqual(ai_routes.status("mistral", user=self.b)["status"], "none")
        ai_routes.disconnect("mistral", user=self.b)                                      # B can not cancel A's check
        self.assertEqual([k["user_id"] for k in ai_link.take_keys()], [self.a.id])


if __name__ == "__main__":
    unittest.main()
