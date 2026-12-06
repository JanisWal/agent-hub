"""The broker's jobs with the owner's network: make a key for one device, list and find the hub's devices, remove one
again. Two kinds of network give the same jobs: Tailscale (its API, an OAuth client of the owner) and Headscale, the
open control server the owner runs himself (its API at the address he gives, an API key). Standard library only.

The secret (client secret or API key) is sealed like every secret and only the broker opens it, for the one request at
hand. Every device the hub brings in carries the tag DEVICE_TAG. The owner's access rules let such a device be reached
by the server on SSH only and let it open no connection at all. Everything here keeps to that tag: a device without it
is never reported and never removed, so the hub can not touch the owner's other devices.

The setup (`setup_tailscale`, `setup_headscale`) takes one key of the owner and does the rest: it writes the rules when
his network still has the open default ones, keeps them when they already hold the hub's lines, and changes nothing
when he wrote his own (then he gets the lines to add, his comments and rules stay his). It makes the hub's lasting
access (Tailscale: an OAuth client limited to keys and devices with DEVICE_TAG) and a short key for the server itself.

API shapes: Tailscale's own Go client (tailscale/tailscale-client-go-v2: keys.go, devices.go, oauth.go); Headscale's
OpenAPI description (gen/openapiv2/headscale/v1/headscale.swagger.json, version 0.29).
"""
import datetime
import ipaddress
import json
import re
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.tailscale.com/api/v2"
DEVICE_TAG = "tag:hub-device"
SERVER_TAG = "tag:hub"
SERVER_KEY_SECONDS = 15 * 60     # the server's own key is used by the setup right away
KEY_SECONDS = 3600               # a key is for one device, usable once, and has to be used within an hour
TIMEOUT = 12
CGNAT = ipaddress.ip_network("100.64.0.0/10")
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_NAME = re.compile(r"hub-[0-9a-f]{16}")


class TailnetError(Exception):
    """`code`: "auth" (the client is refused or lacks a right), "missing", "exists", "bad", "failed"."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _send(request: urllib.request.Request):
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            body = answer.read(4_000_000)
    except urllib.error.HTTPError as problem:
        raise TailnetError("auth" if problem.code in (400, 401, 403) else
                           "missing" if problem.code == 404 else "failed") from None
    except (OSError, ValueError):
        raise TailnetError("failed") from None
    try:
        return json.loads(body) if body else {}
    except ValueError:
        raise TailnetError("failed") from None


class Tailscale:
    def __init__(self, client_id: str, secret: str, send=_send):
        if not _ID.fullmatch(client_id or "") or not secret or any(c.isspace() for c in secret):
            raise TailnetError("bad")
        self.send = send
        form = urllib.parse.urlencode({"client_id": client_id, "client_secret": secret}).encode()
        got = send(urllib.request.Request(f"{API}/oauth/token", data=form, method="POST"))
        self.token = str(got.get("access_token") or "")
        if not self.token:
            raise TailnetError("auth")

    def _call(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(f"{API}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode())
        request.add_header("Authorization", f"Bearer {self.token}")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        return self.send(request)

    def make_key(self) -> dict:
        """{"key", "id"}: a key for exactly one device, tagged, usable once."""
        create = {"reusable": False, "ephemeral": False, "preauthorized": True, "tags": [DEVICE_TAG]}
        got = self._call("POST", "/tailnet/-/keys", {"capabilities": {"devices": {"create": create}},
                                                     "expirySeconds": KEY_SECONDS, "description": "agenthub"})   # letters and digits only
        key, key_id = str(got.get("key") or ""), str(got.get("id") or "")
        if not key.startswith("tskey-") or not _ID.fullmatch(key_id):
            raise TailnetError("failed")
        return {"key": key, "id": key_id}

    def devices(self) -> list[dict]:
        """The hub's devices only: [{"node", "name", "ip"}]."""
        got = self._call("GET", "/tailnet/-/devices")
        found = []
        for item in got.get("devices") or []:
            if DEVICE_TAG not in (item.get("tags") or []):
                continue
            address = next((a for a in item.get("addresses") or [] if _tail_address(a)), "")
            node = str(item.get("nodeId") or "")
            if address and _ID.fullmatch(node):
                found.append({"node": node, "name": str(item.get("hostname") or ""), "ip": address})
        return found

    def find(self, name: str) -> dict:
        return _find(self.devices(), name)

    def remove(self, node: str = "", name: str = "", key_id: str = "") -> None:
        """Take a device out of the network (by its node, else by its name) and end its unused key. Gone already is
        fine."""
        if key_id and _ID.fullmatch(key_id):
            try:
                self._call("DELETE", f"/tailnet/-/keys/{key_id}")
            except TailnetError as problem:
                if problem.code not in ("missing", "auth"):   # a used or expired key may be refused: nothing to end
                    raise
        for device in self.devices():                          # only a device with the hub's tag is ever removed
            if (node and device["node"] == node) or (not node and name and device["name"].lower() == name):
                try:
                    self._call("DELETE", f"/device/{device['node']}")
                except TailnetError as problem:
                    if problem.code != "missing":
                        raise


class Headscale:
    """The same jobs with a Headscale server of the owner (https only). Keys carry the tag and no user, so a device the
    hub brings in belongs to the tag alone."""

    def __init__(self, server: str, api_key: str, send=_send):
        if not _server_ok(server) or not api_key or len(api_key) > 300 or any(c.isspace() for c in api_key):
            raise TailnetError("bad")
        self.base, self.api_key, self.send = server.rstrip("/") + "/api/v1", api_key, send

    def _call(self, method: str, path: str, body: dict | None = None):
        request = urllib.request.Request(f"{self.base}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode())
        request.add_header("Authorization", f"Bearer {self.api_key}")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        return self.send(request)

    def make_key(self) -> dict:
        until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=KEY_SECONDS)
        got = self._call("POST", "/preauthkey", {"reusable": False, "ephemeral": False, "aclTags": [DEVICE_TAG],
                                                 "expiration": until.strftime("%Y-%m-%dT%H:%M:%SZ")})
        made = got.get("preAuthKey") or got.get("pre_auth_key") or {}
        key, key_id = str(made.get("key") or ""), str(made.get("id") or "")
        if len(key) < 16 or any(c.isspace() for c in key) or not key_id.isdigit():
            raise TailnetError("failed")
        return {"key": key, "id": key_id}

    def devices(self) -> list[dict]:
        found = []
        for item in self._call("GET", "/node").get("nodes") or []:
            if DEVICE_TAG not in (item.get("tags") or []):
                continue
            addresses = item.get("ipAddresses") or item.get("ip_addresses") or []
            address = next((a for a in addresses if _tail_address(a)), "")
            node = str(item.get("id") or "")
            if address and node.isdigit():
                found.append({"node": node, "name": str(item.get("name") or ""), "ip": address})
        return found

    def find(self, name: str) -> dict:
        return _find(self.devices(), name)

    def remove(self, node: str = "", name: str = "", key_id: str = "") -> None:
        if key_id.isdigit():
            try:
                self._call("POST", "/preauthkey/expire", {"id": key_id})   # a key a device used can not be deleted
            except TailnetError as problem:
                if problem.code not in ("missing", "auth"):
                    raise
        for device in self.devices():                          # only a device with the hub's tag is ever removed
            if (node and device["node"] == node) or (not node and name and device["name"].lower() == name):
                try:
                    self._call("DELETE", f"/node/{device['node']}")
                except TailnetError as problem:
                    if problem.code != "missing":
                        raise


# --- the setup ---------------------------------------------------------------------------------------------------------
# The hub's lines in the owner's rules: the server reaches the hub's devices on SSH and nothing else is said about them,
# so they reach nothing (a network with rules allows only what they say). Who owns the tags differs: the admins in
# Tailscale, the user "hub" in Headscale.
HEADSCALE_USER = "hub"
OPEN_DEFAULT = [{"action": "accept", "src": ["*"], "dst": ["*:*"]}]
OPEN_GRANTS = [{"src": ["*"], "dst": ["*"], "ip": ["*"]}]         # the same in the newer form
_PLAIN_KEYS = {"acls", "grants", "ssh", "tagOwners", "groups", "hosts", "tests", "nodeAttrs", "autoApprovers"}
# Sources that never stand for a tagged device; anything else ("*", addresses, hosts, autogroup:tagged) could mean the
# hub's devices may open connections, then the hub does not trust the rules.
_SAFE_SOURCE = re.compile(r"(autogroup:(member|admin|owner|it|network-admin|billing-admin|auditor|self)|group:[\w.-]+|"
                          r"[^@\s]+@[^@\s]*|tag:[\w-]+)")


def hub_lines(owner: str) -> dict:
    return {"tagOwners": {SERVER_TAG: [owner], DEVICE_TAG: [owner]},
            "grants": [{"src": [SERVER_TAG], "dst": [DEVICE_TAG], "ip": ["tcp:22"]}]}


def full_rules(owner: str, member_to_server: bool) -> dict:
    """The whole set for a network that had the open default: everyone keeps his own devices, the server is reached by
    its owner."""
    lines = hub_lines(owner)
    return {"tagOwners": lines["tagOwners"], "acls": [],
            "grants": lines["grants"] + [{"src": ["autogroup:member"], "dst": ["autogroup:self"], "ip": ["*"]},
                                         {"src": ["autogroup:member" if member_to_server else "autogroup:admin"],
                                          "dst": [SERVER_TAG], "ip": ["*"]}]}


def _sources(policy: dict):
    for section in ("acls", "grants", "ssh"):
        for rule in policy.get(section) or []:
            for source in (rule.get("src") or []) if isinstance(rule, dict) else ["*"]:
                yield source


def judge(policy, owner: str) -> str:
    """"ours" (the hub's lines are there and nothing lets its devices open a connection), "default" (the open rules a
    new network starts with, nothing of the owner's own) or "own"."""
    if not isinstance(policy, dict) or not set(policy) <= _PLAIN_KEYS:
        return "own"
    acls, grants = policy.get("acls") or [], policy.get("grants") or []
    if ((acls, grants) in ((OPEN_DEFAULT, []), ([], OPEN_GRANTS)) and not policy.get("tagOwners")
            and not policy.get("groups") and not policy.get("hosts") and not policy.get("autoApprovers")):
        return "default"
    lines = hub_lines(owner)
    owners = policy.get("tagOwners") or {}
    has = (all(owner in (owners.get(tag) or []) for tag in lines["tagOwners"])
           and lines["grants"][0] in (policy.get("grants") or []))
    devices_quiet = all(isinstance(s, str) and _SAFE_SOURCE.fullmatch(s) and s != DEVICE_TAG for s in _sources(policy))
    return "ours" if has and devices_quiet else "own"


def _rules_text(owner: str) -> str:
    return json.dumps(hub_lines(owner), indent=2)


def setup_tailscale(token: str, old_client: str = "", send=_send) -> dict:
    """With an API access token of the owner (Settings, Keys): the rules, an OAuth client for the hub, a key for the
    server. {"client_id", "client_secret", "server_key"}, or {"rules": text} when his own rules need the hub's lines
    first (nothing changed then). The token is not kept; the OAuth client made before (`old_client`) is ended."""
    if not token.startswith("tskey-api-") or len(token) > 300 or any(c.isspace() for c in token):
        raise TailnetError("bad")

    def call(method: str, path: str, body=None, accept_json=False):
        request = urllib.request.Request(f"{API}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode())
        request.add_header("Authorization", f"Bearer {token}")
        if body is not None:
            request.add_header("Content-Type", "application/json")
        if accept_json:
            request.add_header("Accept", "application/json")
        return send(request)

    policy = call("GET", "/tailnet/-/acl", accept_json=True)
    found = judge(policy, "autogroup:admin")
    if found == "own":
        return {"rules": _rules_text("autogroup:admin")}
    if found == "default":
        kept = {k: v for k, v in policy.items() if k in ("ssh", "tests", "nodeAttrs")}
        call("POST", "/tailnet/-/acl", {**kept, **full_rules("autogroup:admin", member_to_server=False)})
    made = call("POST", "/tailnet/-/keys", {"keyType": "client", "scopes": ["auth_keys", "devices:core"],
                                           "tags": [DEVICE_TAG], "description": "agenthub"})
    client_id, secret = str(made.get("id") or ""), str(made.get("key") or "")
    if not _ID.fullmatch(client_id) or not secret or any(c.isspace() for c in secret):
        raise TailnetError("failed")
    create = {"reusable": False, "ephemeral": False, "preauthorized": True, "tags": [SERVER_TAG]}
    server = call("POST", "/tailnet/-/keys", {"capabilities": {"devices": {"create": create}},
                                              "expirySeconds": SERVER_KEY_SECONDS, "description": "agenthub server"})
    server_key = str(server.get("key") or "")
    if not server_key.startswith("tskey-"):
        raise TailnetError("failed")
    if old_client and _ID.fullmatch(old_client) and old_client != client_id:
        try:
            call("DELETE", f"/tailnet/-/keys/{old_client}")
        except TailnetError:
            pass                                               # gone already, or ended by the owner himself
    return {"client_id": client_id, "client_secret": secret, "server_key": server_key}


def setup_headscale(server: str, api_key: str, send=_send) -> dict:
    """The same with the owner's Headscale: the user that owns the tags, the rules (only when its policy lives in the
    database, else he gets the text), a key for the server. {"server_key"} or {"rules": text}."""
    client = Headscale(server, api_key, send)
    users = client._call("GET", "/user").get("users") or []
    user = next((u for u in users if u.get("name") == HEADSCALE_USER), None)
    if user is None:
        user = client._call("POST", "/user", {"name": HEADSCALE_USER}).get("user") or {}
    user_id = str(user.get("id") or "")
    if not user_id.isdigit():
        raise TailnetError("failed")
    owner = HEADSCALE_USER + "@"
    try:
        text = str(client._call("GET", "/policy").get("policy") or "")
    except TailnetError as problem:
        if problem.code == "auth":
            raise
        text = None                                            # the policy is a file on his server: not the hub's
    try:
        policy = json.loads(text) if text else {"acls": OPEN_DEFAULT}
    except ValueError:
        policy = None                                          # comments: his own text
    found = "own" if text is None or policy is None else judge(policy, owner)
    if found == "own":
        return {"rules": json.dumps(full_rules(owner, member_to_server=True), indent=2) if not text
                else _rules_text(owner)}
    if found == "default":
        client._call("PUT", "/policy", {"policy": json.dumps(full_rules(owner, member_to_server=True), indent=2)})
    until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=SERVER_KEY_SECONDS)
    got = client._call("POST", "/preauthkey", {"user": user_id, "reusable": False, "ephemeral": False,
                                               "aclTags": [SERVER_TAG], "expiration": until.strftime("%Y-%m-%dT%H:%M:%SZ")})
    key = str((got.get("preAuthKey") or got.get("pre_auth_key") or {}).get("key") or "")
    if len(key) < 16 or any(c.isspace() for c in key):
        raise TailnetError("failed")
    return {"server_key": key}


def client(args: dict, secret: str, send=_send):
    """The owner's network as the hub stored it: a Headscale server when `server` is given, else Tailscale."""
    server = str(args.get("server") or "")
    if server:
        return Headscale(server, secret, send)
    return Tailscale(str(args.get("client_id") or ""), secret, send)


def _find(devices: list[dict], name: str) -> dict:
    """The one device that joined under this random name. "missing" while there is none; "exists" when two claim it,
    then neither is taken."""
    if not _NAME.fullmatch(name or ""):
        raise TailnetError("bad")
    found = [d for d in devices if d["name"].lower() == name]
    if len(found) != 1:
        raise TailnetError("exists" if found else "missing")
    return found[0]


def _server_ok(server) -> bool:
    """An https address of a host, nothing else (no user, path, query or fragment)."""
    if not isinstance(server, str) or len(server) > 200:
        return False
    parts = urllib.parse.urlsplit(server)
    return (parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password
            and parts.path in ("", "/") and not parts.query and not parts.fragment and server.isascii()
            and not any(c.isspace() for c in server))


def _tail_address(text) -> bool:
    try:
        address = ipaddress.ip_address(str(text))
    except ValueError:
        return False
    return address.version == 4 and address in CGNAT
