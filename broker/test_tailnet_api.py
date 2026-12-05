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


if __name__ == "__main__":
    unittest.main()
