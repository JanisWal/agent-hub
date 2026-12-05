"""The second factor at the login (totp.py): codes of the app, recovery codes, the step between password and code,
and that nothing goes around it."""
import os
import tempfile
import types
import unittest

from app import accountpage, db, i18n, resets, throttle, totp, users
from app.deps import COOKIE_NAME
from app.routes import account, accounts, auth


def request(cookies=None, host="203.0.113.9"):
    return types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host=host), cookies=cookies or {},
                                 url=types.SimpleNamespace(scheme="http"), method="POST")


def cookie_of(response, name):
    for header, value in response.raw_headers:
        if header == b"set-cookie" and value.startswith(name.encode() + b"="):
            return value.split(b";")[0].split(b"=", 1)[1].decode()
    return None


class TotpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "test.db")
        self.owner = users.create_user("owner@example.com", "Own3r!pass", role="owner")
        self.user = users.add_user(self.owner, "user@example.com", "Start1234")
        users.change_own_password(self.user, "", "Mein!Pass12")
        self.user = users.get_by_id(self.user.id)

    def tearDown(self):
        self.tmp.cleanup()

    def switch_on(self, user=None):
        user = user or self.user
        secret = totp.begin(user.id)
        codes = totp.confirm(user.id, totp.code_at(secret, int(1_000_000 // totp.STEP)), now=1_000_000)
        self.assertEqual(len(codes), totp.RECOVERY_COUNT)
        return secret, codes

    def test_the_codes_of_rfc_6238(self):
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"      # "12345678901234567890", the test key of the RFC
        for seconds, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
            self.assertEqual(totp.code_at(secret, seconds // 30), code)

    def test_switching_on_needs_a_right_code_of_the_new_key(self):
        secret = totp.begin(self.user.id)
        self.assertFalse(totp.enabled(self.user.id))
        self.assertIsNone(totp.confirm(self.user.id, "000000" if totp.code_at(secret, 33333) != "000000" else "111111",
                                       now=33333 * 30))
        self.assertFalse(totp.enabled(self.user.id))
        self.assertIsNotNone(totp.confirm(self.user.id, totp.code_at(secret, 33333), now=33333 * 30))
        self.assertTrue(totp.enabled(self.user.id))
        self.assertTrue(users.get_by_id(self.user.id).totp_on)
        self.assertEqual(totp.begin(self.user.id) != secret, True)      # a new setup never replaces the key in use
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT totp_secret FROM users WHERE id = ?", (self.user.id,)).fetchone()[0], secret)

    def test_a_code_counts_once_and_only_near_now(self):
        secret, _ = self.switch_on()
        now = 1_000_000 + 300
        code = totp.code_at(secret, int(now // 30))
        self.assertTrue(totp.check(self.user.id, code, now=now))
        self.assertFalse(totp.check(self.user.id, code, now=now))                       # the same code again
        later = now + 30 * 10
        self.assertFalse(totp.check(self.user.id, totp.code_at(secret, int(later // 30) + 3), now=later))
        self.assertTrue(totp.check(self.user.id, totp.code_at(secret, int(later // 30) + 1), now=later))   # half a minute off
        self.assertFalse(totp.check(self.user.id, totp.code_at(secret, int(later // 30)), now=later))      # older than the last

    def test_a_recovery_code_works_once(self):
        _, codes = self.switch_on()
        self.assertTrue(totp.check(self.user.id, codes[0].upper().replace("-", " "), now=2_000_000))
        self.assertFalse(totp.check(self.user.id, codes[0], now=2_000_000))
        self.assertEqual(totp.recovery_left(self.user.id), totp.RECOVERY_COUNT - 1)
        with db.connect() as conn:
            stored = [row[0] for row in conn.execute("SELECT code_hash FROM recovery_codes")]
        self.assertFalse(any(c.replace("-", "") in stored for c in codes))           # only hashes are stored

    def test_codes_of_one_account_never_open_another(self):
        secret, codes = self.switch_on()
        other, other_codes = self.switch_on(self.owner)
        now = 1_000_000 + 900
        self.assertFalse(totp.check(self.owner.id, codes[1], now=now))
        if totp.code_at(secret, int(now // 30)) != totp.code_at(other, int(now // 30)):
            self.assertFalse(totp.check(self.owner.id, totp.code_at(secret, int(now // 30)), now=now))

    def test_switching_on_ends_the_other_sessions(self):
        mine, elsewhere = users.create_session(self.user.id), users.create_session(self.user.id)
        secret = totp.begin(self.user.id)
        totp.confirm(self.user.id, totp.code_at(secret, 50000), keep_token=mine, now=50000 * 30)
        self.assertIsNotNone(users.get_user(mine))
        self.assertIsNone(users.get_user(elsewhere))

    def test_the_login_waits_for_the_code(self):
        secret, _ = self.switch_on()
        answer = auth.login(request(), "user@example.com", "Mein!Pass12")
        self.assertEqual(answer.status_code, 200)
        self.assertIsNone(cookie_of(answer, COOKIE_NAME))                       # no session yet
        pending = cookie_of(answer, auth.PENDING_COOKIE)
        self.assertTrue(pending)
        self.assertIn(i18n.t("de", "login_code_title"), answer.body.decode())
        wrong = auth.login_code(request({auth.PENDING_COOKIE: pending}), "000000x")
        self.assertEqual(wrong.status_code, 401)
        import time
        right = auth.login_code(request({auth.PENDING_COOKIE: pending}), totp.code_at(secret, int(time.time() // 30)))
        self.assertEqual(right.status_code, 303)
        self.assertEqual(users.get_user(cookie_of(right, COOKIE_NAME)).id, self.user.id)
        again = auth.login_code(request({auth.PENDING_COOKIE: pending}), "anything")
        self.assertEqual(again.headers["location"], "/login")                   # the pending step is used up

    def test_without_the_factor_the_password_is_enough(self):
        answer = auth.login(request(), "user@example.com", "Mein!Pass12")
        self.assertEqual(answer.status_code, 303)
        self.assertTrue(cookie_of(answer, COOKIE_NAME))

    def test_the_code_page_needs_the_password_first(self):
        self.switch_on()
        for cookies in ({}, {auth.PENDING_COOKIE: "made-up"}):
            answer = auth.login_code(request(cookies), "123456")
            self.assertEqual(answer.headers["location"], "/login")

    def test_five_wrong_codes_send_back_to_the_password(self):
        self.switch_on()
        pending = cookie_of(auth.login(request(), "user@example.com", "Mein!Pass12"), auth.PENDING_COOKIE)
        for _ in range(totp.PENDING_TRIES - 1):
            self.assertEqual(auth.login_code(request({auth.PENDING_COOKIE: pending}), "abc").status_code, 401)
        self.assertEqual(auth.login_code(request({auth.PENDING_COOKIE: pending}), "abc").headers["location"], "/login")
        self.assertIsNone(totp.pending_user(pending))

    def test_guessing_from_many_addresses_locks_the_account_code(self):
        self.switch_on()
        for n in range(throttle.MAX_FAILURES):
            pending = cookie_of(auth.login(request(host=f"198.51.100.{n}"), "user@example.com", "Mein!Pass12"),
                                auth.PENDING_COOKIE)
            auth.login_code(request({auth.PENDING_COOKIE: pending}, host=f"198.51.100.{n}"), "abc")
        pending = cookie_of(auth.login(request(host="192.0.2.77"), "user@example.com", "Mein!Pass12"), auth.PENDING_COOKIE)
        self.assertEqual(auth.login_code(request({auth.PENDING_COOKIE: pending}, host="192.0.2.77"), "abc").status_code, 429)

    def test_a_pending_step_runs_out(self):
        self.switch_on()
        token = totp.start_pending(self.user.id, now=1000)
        self.assertEqual(totp.pending_user(token, now=1000 + totp.PENDING_SECONDS - 1), self.user.id)
        self.assertIsNone(totp.pending_user(token, now=1000 + totp.PENDING_SECONDS))

    def test_a_reset_link_does_not_go_around_the_code(self):
        self.switch_on()
        created = resets.create_token("user@example.com")
        self.assertTrue(resets.consume(created[1], "Neu!Pass123"))
        self.assertTrue(totp.enabled(self.user.id))
        answer = auth.login(request(), "user@example.com", "Neu!Pass123")
        self.assertIsNone(cookie_of(answer, COOKIE_NAME))

    def test_a_deleted_account_has_no_pending_step(self):
        self.switch_on()
        pending = cookie_of(auth.login(request(), "user@example.com", "Mein!Pass12"), auth.PENDING_COOKIE)
        users.delete_user(self.owner, self.user.id)
        self.assertIsNone(totp.pending_user(pending))

    def test_account_routes(self):
        start = account.totp_start(self.user)
        self.assertTrue(start["ok"])
        self.assertTrue(start["uri"].startswith("otpauth://totp/Agent-Hub%3Auser%40example.com?secret="))
        self.assertTrue(start["qr"].startswith("data:image/svg+xml"))
        secret = start["key"].replace(" ", "")
        import time
        code = totp.code_at(secret, int(time.time() // 30))
        self.assertEqual(account.totp_confirm(request(), code, "wrong", self.user).status_code, 403)
        self.assertFalse(totp.enabled(self.user.id))
        answer = account.totp_confirm(request(), code, "Mein!Pass12", self.user)
        self.assertEqual(len(answer["codes"]), totp.RECOVERY_COUNT)
        user = users.get_by_id(self.user.id)
        self.assertEqual(account.totp_start(user).status_code, 409)
        self.assertIn('data-totp="on"', accountpage.render(user))
        self.assertEqual(account.totp_off(request(), "wrong", user).status_code, 403)
        self.assertTrue(totp.enabled(user.id))
        self.assertTrue(account.totp_off(request(), "Mein!Pass12", user)["ok"])
        self.assertFalse(totp.enabled(user.id))
        self.assertIn('data-totp="off"', accountpage.render(users.get_by_id(user.id)))

    def test_a_new_start_password_turns_the_factor_off(self):
        self.switch_on()
        answer = accounts.reset_password(request(), self.user.id, "Start5678", "Own3r!pass", self.owner)
        self.assertTrue(answer["ok"])
        self.assertFalse(totp.enabled(self.user.id))

    def test_only_who_manages_the_account_turns_it_off(self):
        self.switch_on(self.owner)
        admin = users.add_user(self.owner, "admin@example.com", "Start1234")
        users.set_admin(self.owner, admin.id, True)
        users.change_own_password(users.get_by_id(admin.id), "", "Adm1n!Pass12")
        admin = users.get_by_id(admin.id)
        answer = accounts.reset_password(request(), self.owner.id, "Start5678", "Adm1n!Pass12", admin)
        self.assertEqual(answer.status_code, 403)
        self.assertTrue(totp.enabled(self.owner.id))
        self.assertEqual(accounts.reset_password(request(), self.owner.id, "Start5678", "x", self.user).status_code, 403)
        self.assertTrue(totp.enabled(self.owner.id))


if __name__ == "__main__":
    unittest.main()
