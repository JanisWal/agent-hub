"""Walk every GET route of the hub as each kind of visitor and report what is wrong (run inside the preview container)."""
import collections, json, re, sys, urllib.error, urllib.parse, urllib.request, http.cookiejar
sys.path.insert(0, "/app")
import os
os.environ.setdefault("HUB_DB", "/data/p.db")
from app import db  # noqa: E402
from app.main import app  # noqa: E402

BASE = "http://127.0.0.1:8000"
logins = [l.split() for l in open("/data/login.txt").read().strip().splitlines()]
def ids(sql):
    with db.connect() as c:
        return [r[0] for r in c.execute(sql)]
first = lambda sql, default=1: (ids(sql) or [default])[0]
vals = {
    "project_id": first("SELECT id FROM projects WHERE name = 'Roadster'"), "file_id": first("SELECT id FROM files WHERE is_folder = 0 AND url IS NULL ORDER BY id"),
    "device_id": first("SELECT id FROM devices ORDER BY id"), "task_id": first("SELECT id FROM agent_tasks ORDER BY id"), "run_id": first("SELECT id FROM agent_runs ORDER BY id"),
    "user_id": first("SELECT id FROM users WHERE email LIKE 'admin%'"), "check_id": first("SELECT id FROM checks ORDER BY id"), "todo_id": first("SELECT id FROM todos ORDER BY id"),
    "item_id": first("SELECT id FROM board_items ORDER BY id"), "question_id": first("SELECT id FROM questions ORDER BY id"), "chat_id": first("SELECT id FROM chat_messages ORDER BY id"),
    "provider": "claude", "role": "programmer", "name": "MEMORY.md", "version_id": 1, "message_id": 1, "area": "memory", "token": "x", "key": "x", "kind": "run", "slot": "custom-1", "step": "check",
}
from app.routes import (account, accounts, admin, ai, auth, backup, board, chat, checks, claude, devices, exports, files,
                        manager, memory, projects, resets, roles, runner, setup, system, todos, update)
all_routes = list(app.routes)
for module in (account, accounts, admin, ai, auth, backup, board, chat, checks, claude, devices, exports, files, manager, memory, projects, resets, roles, runner, setup, system, todos, update):
    all_routes += list(module.router.routes)
routes = []
for r in all_routes:
    if "GET" in getattr(r, "methods", ()) and hasattr(r, "path") and not r.path.startswith(("/static", "/docs", "/openapi", "/redoc", "/runner")):
        path = r.path
        for p in re.findall(r"\{([a-z_]+)(?::[a-z]+)?\}", path):
            path = re.sub(r"\{" + p + r"(?::[a-z]+)?\}", str(vals.get(p, 1)), path, count=1)
        routes.append((r.path, path))
routes = sorted(set(routes))
print("GET routes:", len(routes), flush=True)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None

def visitor(email, password):
    """An opener that sends the session cookie itself (the cookie is Secure; this talks plain http to localhost)."""
    op = urllib.request.build_opener(NoRedirect)
    if email:
        data = urllib.parse.urlencode({"email": email, "password": password}).encode()
        try: resp = op.open(BASE + "/login", data, timeout=20); headers = resp.headers
        except urllib.error.HTTPError as e: headers = e.headers
        cookie = [h.split(";")[0] for h in headers.get_all("set-cookie") or [] if h.startswith("session=")]
        if not cookie: print("login failed for", email)
        else: op.addheaders = [("Cookie", cookie[0])]
    return op

BAD = [("traceback", re.compile(r"Traceback \(most recent|Internal Server Error")), ("placeholder", re.compile(r"%[A-Z][A-Z_]{3,}%|\{\{|%t\.")),
       ("inline script", re.compile(r"<script(?![^>]*\bsrc=)[^>]*>\s*\S")), ("inline handler", re.compile(r"\son(?:click|change|submit|load|input|error)=")),
       ("alert/confirm", re.compile(r"\b(?:alert|confirm|prompt)\(")),
       ("undefined/NaN text", re.compile(r">[^<]*\b(?:undefined|NaN|\[object Object\])\b[^<]*<")), ("img without alt", re.compile(r"<img(?![^>]*\balt=)[^>]*>"))]
lang_check = len(sys.argv) > 1 and sys.argv[1] == "en"; german = {}
nonok = []; html200 = []
report = collections.defaultdict(list); status = collections.defaultdict(collections.Counter)
for who, creds in (("owner", logins[0]), ("admin", logins[1]), ("member", logins[2]), ("anonymous", (None, None))):
    op = visitor(*creds)
    for pattern, url in routes:
        try:
            resp = op.open(BASE + url, timeout=30); code = resp.status; body = resp.read(2_000_000).decode("utf-8", "replace"); ctype = resp.headers.get("content-type", ""); headers = resp.headers
        except urllib.error.HTTPError as e:
            code = e.code; body = e.read(200_000).decode("utf-8", "replace"); ctype = e.headers.get("content-type", ""); headers = e.headers
        except Exception as e:
            code = 0; body = ""; ctype = ""; headers = {}; report[who].append((url, "EXCEPTION " + type(e).__name__))
        status[who][code] += 1
        if who == 'owner' and code != 200: nonok.append((url, code))
        if code >= 500 or code == 0: report[who].append((url, f"status {code}"))
        if who == 'owner' and code == 200 and 'html' in ctype: html200.append(url)
        if code == 200 and "html" in ctype:
            for name, rx in BAD:
                m = rx.search(body)
                if m: report[who].append((url, f"{name}: {m.group(0)[:80]!r}"))
            dup = [k for k, v in collections.Counter(re.findall(r'(?<![\w-])id="([^"]+)"', body)).items() if v > 1]
            if dup: report[who].append((url, "duplicate ids: " + ",".join(dup[:5])))
            if lang_check:
                text = re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", body, flags=re.S)
                for m in re.finditer(r"[^\s]{0,18}[äöüßÄÖÜ][^\s]{0,18}|\b(?:und|nicht|oder|für|wird|werden|kein|keine|dein|deine|Aufgabe|Projekt)\b", text):
                    german.setdefault(m.group(0), set()).add(url)
            if who == "owner" and not all(h in headers for h in ("content-security-policy", "x-content-type-options")): report[who].append((url, "missing security header"))
        if code == 200 and "json" in ctype:
            try: json.loads(body)
            except Exception: report[who].append((url, "invalid json"))
        if who == "anonymous" and code == 200 and not url.startswith(("/login", "/forgot", "/reset", "/health", "/setup", "/static")) and url not in ("/",):
            report[who].append((url, "answers 200 without a login"))
        if who == "member" and code == 200 and re.search(r"^/(users|system|admin|backup|update)", url):
            report[who].append((url, "answers 200 to a plain user"))
        if who == "member" and code == 200 and ("/projects/" + str(vals["project_id"])) in url:
            report[who].append((url, "a plain user can open the owner's project"))
for who in status: print(who, dict(sorted(status[who].items())))
if lang_check:
    print("--- German words on English pages:", len(german))
    for w, urls in sorted(german.items(), key=lambda kv: -len(kv[1]))[:40]: print("  ", repr(w), "on", len(urls), "pages, e.g.", sorted(urls)[0])
else:
    print("--- owner html pages:", html200)
    print("--- owner non-200:", sorted({(u, c) for u, c in nonok}))
for who in report:
    print(f"--- {who}: {len(report[who])} findings")
    for url, what in sorted(set(report[who]))[:40]: print("  ", url, "|", what)
