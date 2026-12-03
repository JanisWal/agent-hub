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
        return T.Client("client1", "secret-of-the-owner", send=api)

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
                T.Client(client_id, secret, send=api)


if __name__ == "__main__":
    unittest.main()
