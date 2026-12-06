"""The three jobs with Tailscale's API (broker/tailnet_api.py), against a stand-in for the API."""
import json
import unittest

from broker import tailnet_api as T

NAME = "hub-0123456789abcdef"


class FakeApi:
    def __init__(self, devices=()):
        self.devices, self.calls = list(devices), []

    def __call__(self, request):
        path = request.full_url.removeprefix(T.API)
        self.calls.append((request.get_method(), path, request.data, request.headers.get("Authorization")))
        if path == "/oauth/token":
            return {"access_token": "token-for-an-hour"}
        if path == "/tailnet/-/devices":
            return {"devices": self.devices}
        if path == "/tailnet/-/keys":
            return {"id": "kAbc123", "key": "tskey-auth-kAbc123-xyz"}
        return {}


def device(node, hostname, tags=(T.DEVICE_TAG,), address="100.64.0.7"):
    return {"nodeId": node, "hostname": hostname, "tags": list(tags), "addresses": [address, "fd7a::1"]}


class TailnetTest(unittest.TestCase):
    def client(self, api):
        return T.Tailscale("client1", "secret-of-the-owner", send=api)

    def test_a_key_is_for_one_tagged_device(self):
        api = FakeApi()
        made = self.client(api).make_key()
        self.assertEqual(made["id"], "kAbc123")
        body = json.loads(api.calls[-1][2])
        create = body["capabilities"]["devices"]["create"]
        self.assertEqual((create["reusable"], create["tags"]), (False, [T.DEVICE_TAG]))
        self.assertEqual(body["expirySeconds"], T.KEY_SECONDS)
        self.assertEqual(api.calls[-1][3], "Bearer token-for-an-hour")

    def test_a_key_lives_an_hour_at_most_and_a_device_gets_no_way_out(self):
        """The hub's devices reach nothing and are reached only by the server on SSH: no rule has their tag as source, none
        lets a device advertise routes or an exit node, and a key is single-use, tagged and short."""
        self.assertLessEqual(T.KEY_SECONDS, 3600)
        for rules in (T.hub_lines("owner@example.com"), T.full_rules("owner@example.com", False), T.full_rules("owner@example.com", True)):
            for grant in rules.get("grants", []):
                self.assertNotIn(T.DEVICE_TAG, grant["src"], grant)
                self.assertFalse("*" in grant["src"], grant)
            self.assertFalse(rules.get("acls"))
            for forbidden in ("autoApprovers", "ssh", "nodeAttrs"):
                self.assertNotIn(forbidden, rules)
            self.assertEqual(rules["grants"][0], {"src": [T.SERVER_TAG], "dst": [T.DEVICE_TAG], "ip": ["tcp:22"]})
        api = FakeApi()
        self.client(api).make_key()
        create = json.loads(api.calls[-1][2])["capabilities"]["devices"]["create"]
        self.assertEqual((create["reusable"], create["ephemeral"], create["preauthorized"], create["tags"]),
                         (False, False, True, [T.DEVICE_TAG]))
        # rules of the owner that would let the devices open connections are not trusted
        loose = dict(T.hub_lines("owner@example.com"), acls=[{"action": "accept", "src": ["*"], "dst": ["*:*"]}])
        self.assertEqual(T.judge(loose, "owner@example.com"), "own")
        tagged = dict(T.hub_lines("owner@example.com"))
        tagged["grants"] = tagged["grants"] + [{"src": [T.DEVICE_TAG], "dst": ["*"], "ip": ["*"]}]
        self.assertEqual(T.judge(tagged, "owner@example.com"), "own")

    def test_only_devices_with_the_hubs_tag_are_seen_or_removed(self):
        api = FakeApi([device("nOwner", NAME, tags=()), device("nOther", NAME, tags=("tag:hub",))])
        client = self.client(api)
        with self.assertRaises(T.TailnetError) as none:
            client.find(NAME)
        self.assertEqual(none.exception.code, "missing")
        client.remove(node="nOwner")
        client.remove(name=NAME)
        self.assertFalse([c for c in api.calls if c[0] == "DELETE"])

    def test_finding_and_removing_the_right_one(self):
        api = FakeApi([device("n1", NAME), device("n2", "hub-ffffffffffffffff", address="100.64.0.8")])
        client = self.client(api)
        self.assertEqual(client.find(NAME), {"node": "n1", "name": NAME, "ip": "100.64.0.7"})
        client.remove(node="n1", key_id="kAbc123")
        self.assertEqual([c[1] for c in api.calls if c[0] == "DELETE"], ["/tailnet/-/keys/kAbc123", "/device/n1"])

    def test_two_with_one_name_and_odd_input_are_refused(self):
        api = FakeApi([device("n1", NAME), device("n2", NAME)])
        with self.assertRaises(T.TailnetError) as two:
            self.client(api).find(NAME)
        self.assertEqual(two.exception.code, "exists")
        for name in ("owners-laptop", "hub-xyz", ""):
            with self.assertRaises(T.TailnetError):
                self.client(api).find(name)
        for client_id, secret in (("", "s"), ("a/b", "s"), ("ok", ""), ("ok", "with space")):
            with self.assertRaises(T.TailnetError):
                T.Tailscale(client_id, secret, send=api)



class FakeHeadscale:
    def __init__(self, nodes=()):
        self.nodes, self.calls = list(nodes), []

    def __call__(self, request):
        path = request.full_url.removeprefix(SERVER + "/api/v1")
        self.calls.append((request.get_method(), path, request.data, request.headers.get("Authorization")))
        if path == "/node":
            return {"nodes": self.nodes}
        if path == "/preauthkey":
            return {"preAuthKey": {"id": "17", "key": "f3a1c0ffee0123456789abcdef0123456789abcdef012345", "aclTags": [T.DEVICE_TAG]}}
        return {}


SERVER = "https://hs.example.org"


def node(node_id, name, tags=(T.DEVICE_TAG,), address="100.64.0.9"):
    return {"id": node_id, "name": name, "givenName": name, "tags": list(tags), "ipAddresses": [address, "fd7a:115c::9"]}


class HeadscaleTest(unittest.TestCase):
    def client(self, api):
        return T.client({"server": SERVER}, "api-key-of-the-owner", send=api)

    def test_the_server_decides_which_network(self):
        self.assertIsInstance(self.client(FakeHeadscale()), T.Headscale)
        self.assertIsInstance(T.client({"client_id": "client1"}, "secret", send=FakeApi()), T.Tailscale)

    def test_only_a_plain_https_address(self):
        for bad in ("http://hs.example.org", "https://user:pw@hs.example.org", "https://hs.example.org/x",
                    "https://hs.example.org?a=1", "https://hs.example.org#f", "ftp://hs.example.org", "https://",
                    "https://hs.example.org\n", "https://häuschen.example", "https://" + "a" * 200 + ".org", 42):
            with self.assertRaises(T.TailnetError, msg=bad):
                T.Headscale(bad, "key")
        for bad_key in ("", "with space", "x" * 301):
            with self.assertRaises(T.TailnetError):
                T.Headscale(SERVER, bad_key)
        T.Headscale(SERVER + "/", "key")
        T.Headscale("https://100.64.0.1:8443", "key")

    def test_a_key_is_for_one_tagged_device_and_a_day(self):
        api = FakeHeadscale()
        made = self.client(api).make_key()
        self.assertEqual(made["id"], "17")
        method, path, body, auth = api.calls[-1]
        self.assertEqual((method, path, auth), ("POST", "/preauthkey", "Bearer api-key-of-the-owner"))
        body = json.loads(body)
        self.assertEqual((body["reusable"], body["ephemeral"], body["aclTags"]), (False, False, [T.DEVICE_TAG]))
        self.assertNotIn("user", body)
        self.assertRegex(body["expiration"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_strange_answer_gives_no_key(self):
        for answer in ({}, {"preAuthKey": {"id": "x", "key": "f" * 40}}, {"preAuthKey": {"id": "3", "key": "short"}},
                       {"preAuthKey": {"id": "3", "key": "with space in it, long enough"}}):
            with self.assertRaises(T.TailnetError):
                self.client(lambda request, a=answer: a).make_key()

    def test_only_tagged_devices_are_seen(self):
        api = FakeHeadscale([node("3", NAME), node("4", "owners-laptop", tags=()), node("5", "hub-ffffffffffffffff", address="10.0.0.5")])
        self.assertEqual(self.client(api).devices(), [{"node": "3", "name": NAME, "ip": "100.64.0.9"}])
        self.assertEqual(self.client(api).find(NAME)["ip"], "100.64.0.9")

    def test_two_with_one_name_are_both_refused(self):
        api = FakeHeadscale([node("3", NAME), node("6", NAME, address="100.64.0.10")])
        with self.assertRaises(T.TailnetError) as caught:
            self.client(api).find(NAME)
        self.assertEqual(caught.exception.code, "exists")

    def test_remove_ends_the_key_and_takes_only_a_tagged_device(self):
        api = FakeHeadscale([node("3", NAME), node("4", NAME, tags=())])
        self.client(api).remove(name=NAME, key_id="17")
        self.assertIn(("POST", "/preauthkey/expire", b'{"id": "17"}', "Bearer api-key-of-the-owner"), api.calls)
        deleted = [c[1] for c in api.calls if c[0] == "DELETE"]
        self.assertEqual(deleted, ["/node/3"])

    def test_remove_with_a_strange_node_id_touches_nothing(self):
        api = FakeHeadscale([node("3", NAME)])
        self.client(api).remove(node="3/../../apikey", key_id="1; drop")
        self.assertEqual([c for c in api.calls if c[0] != "GET"], [])


DEFAULT_POLICY = {"acls": T.OPEN_DEFAULT,
                  "ssh": [{"action": "check", "src": ["autogroup:member"], "dst": ["autogroup:self"],
                           "users": ["autogroup:nonroot", "root"]}]}


class SetupApi:
    """Tailscale's API as an API access token sees it: the rules, keys and OAuth clients."""

    def __init__(self, policy):
        self.policy, self.calls = policy, []

    def __call__(self, request):
        path = request.full_url.removeprefix(T.API)
        body = json.loads(request.data) if request.data else None
        self.calls.append((request.get_method(), path, body, request.headers.get("Authorization"),
                           request.headers.get("Accept")))
        if path == "/tailnet/-/acl":
            if request.get_method() == "POST":
                self.policy = body
            return self.policy
        if path == "/tailnet/-/keys" and body.get("keyType") == "client":
            return {"id": "kClient9", "key": "tskey-client-kClient9-secret"}
        if path == "/tailnet/-/keys":
            return {"id": "kServer1", "key": "tskey-auth-kServer1-abc"}
        return {}

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]


class SetupTest(unittest.TestCase):
    def test_a_new_network_gets_the_rules_a_client_and_a_server_key(self):
        api = SetupApi(dict(DEFAULT_POLICY))
        made = T.setup_tailscale("tskey-api-owner", send=api)
        self.assertEqual(made, {"client_id": "kClient9", "client_secret": "tskey-client-kClient9-secret",
                                "server_key": "tskey-auth-kServer1-abc"})
        self.assertEqual((api.calls[0][0], api.calls[0][4]), ("GET", "application/json"))
        self.assertEqual(api.calls[0][3], "Bearer tskey-api-owner")
        written = api.writes()[0][2]
        self.assertEqual(written["acls"], [])                                   # nothing open any more
        self.assertEqual(written["ssh"], DEFAULT_POLICY["ssh"])                 # what was his stays
        self.assertIn({"src": [T.SERVER_TAG], "dst": [T.DEVICE_TAG], "ip": ["tcp:22"]}, written["grants"])
        self.assertFalse([g for g in written["grants"] if T.DEVICE_TAG in g["src"]])
        client = api.writes()[1][2]
        self.assertEqual((client["scopes"], client["tags"]), (["auth_keys", "devices:core"], [T.DEVICE_TAG]))
        server = api.writes()[2][2]["capabilities"]["devices"]["create"]
        self.assertEqual((server["tags"], server["reusable"]), ([T.SERVER_TAG], False))
        self.assertEqual(api.writes()[2][2]["expirySeconds"], T.SERVER_KEY_SECONDS)
        self.assertEqual(T.judge(api.policy, "autogroup:admin"), "ours")   # a second setup keeps them

    def test_the_newer_open_default_counts_too(self):
        api = SetupApi({"grants": T.OPEN_GRANTS})
        T.setup_tailscale("tskey-api-owner", send=api)
        self.assertEqual(api.writes()[0][1], "/tailnet/-/acl")

    def test_rules_with_the_hubs_lines_are_kept_and_the_old_client_ends(self):
        policy = {**T.hub_lines("autogroup:admin"), "acls": [{"action": "accept", "src": ["group:family"], "dst": ["*:*"]}],
                  "groups": {"group:family": ["a@example.com"]}}
        api = SetupApi(policy)
        T.setup_tailscale("tskey-api-owner", old_client="kOld1", send=api)
        self.assertNotIn("/tailnet/-/acl", [c[1] for c in api.writes()])
        self.assertEqual(api.writes()[-1][:2], ("DELETE", "/tailnet/-/keys/kOld1"))

    def test_own_rules_change_nothing(self):
        lines = T.hub_lines("autogroup:admin")
        for policy in ({"acls": [{"action": "accept", "src": ["group:a"], "dst": ["*:*"]}], "groups": {"group:a": []}},
                       {**lines, "acls": T.OPEN_DEFAULT},                                    # the hub's lines, but all open
                       {**lines, "grants": lines["grants"] + [{"src": ["autogroup:tagged"], "dst": ["*"], "ip": ["*"]}]},
                       {**lines, "grants": lines["grants"] + [{"src": [T.DEVICE_TAG], "dst": ["*"], "ip": ["*"]}]},
                       {**lines, "grants": lines["grants"] + [{"src": ["100.64.0.0/10"], "dst": ["*"], "ip": ["*"]}]},
                       {**lines, "postures": {}}, "not a dict"):
            api = SetupApi(policy)
            made = T.setup_tailscale("tskey-api-owner", send=api)
            self.assertEqual(list(made), ["rules"], policy)
            self.assertEqual(json.loads(made["rules"]), lines)
            self.assertEqual(api.writes(), [], policy)

    def test_only_an_api_token(self):
        for bad in ("", "tskey-auth-x", "tskey-api-with space", "tskey-api-" + "x" * 300):
            with self.assertRaises(T.TailnetError):
                T.setup_tailscale(bad, send=SetupApi(dict(DEFAULT_POLICY)))


class HeadscaleSetupApi:
    def __init__(self, policy="", users=(), file_mode=False):
        self.policy, self.users, self.file_mode, self.calls = policy, list(users), file_mode, []

    def __call__(self, request):
        path = request.full_url.removeprefix(SERVER + "/api/v1")
        body = json.loads(request.data) if request.data else None
        self.calls.append((request.get_method(), path, body))
        if path == "/user" and request.get_method() == "GET":
            return {"users": self.users}
        if path == "/user":
            return {"user": {"id": "4", "name": body["name"]}}
        if path == "/policy":
            if self.file_mode:
                raise T.TailnetError("failed")
            if request.get_method() == "PUT":
                self.policy = body["policy"]
            return {"policy": self.policy}
        if path == "/preauthkey":
            return {"preAuthKey": {"id": "1", "key": "hskey-auth-0123456789abcdef"}}
        return {}


class HeadscaleSetupTest(unittest.TestCase):
    def test_an_empty_server_gets_the_user_the_rules_and_a_server_key(self):
        api = HeadscaleSetupApi()
        self.assertEqual(T.setup_headscale(SERVER, "api-key", send=api), {"server_key": "hskey-auth-0123456789abcdef"})
        self.assertIn(("POST", "/user", {"name": "hub"}), api.calls)
        self.assertEqual(T.judge(json.loads(api.policy), "hub@"), "ours")
        key = [c[2] for c in api.calls if c[1] == "/preauthkey"][0]
        self.assertEqual((key["user"], key["aclTags"]), ("4", [T.SERVER_TAG]))

    def test_the_user_is_taken_when_there_and_comments_are_his(self):
        api = HeadscaleSetupApi(policy="// mine\n{}", users=[{"id": "2", "name": "hub"}])
        made = T.setup_headscale(SERVER, "api-key", send=api)
        self.assertEqual(json.loads(made["rules"]), T.hub_lines("hub@"))
        self.assertEqual([c for c in api.calls if c[0] in ("POST", "PUT")], [])

    def test_a_policy_file_gets_the_whole_text(self):
        made = T.setup_headscale(SERVER, "api-key", send=HeadscaleSetupApi(file_mode=True, users=[{"id": "2", "name": "hub"}]))
        self.assertEqual(T.judge(json.loads(made["rules"]), "hub@"), "ours")


if __name__ == "__main__":
    unittest.main()
