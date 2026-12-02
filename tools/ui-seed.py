"""A throwaway hub with every state a person can meet, for walking through the whole interface. Empty /data; the logins
go to /data/login.txt. Run in the web image with the tests folder mounted (tests.helpers)."""
import os, secrets, struct, sys, time, zlib

sys.path.insert(0, "/app")
os.environ.setdefault("HUB_DB", "/data/p.db")
import pyrage  # noqa: E402
os.environ.setdefault("HUB_VAULT_PUBLIC", str(pyrage.x25519.Identity.generate().to_public()))
from app import agents, ai_link, board, chat, checks, claude_link, db, devices, files, projects, questions, reply, todos, users  # noqa: E402
from tests.helpers import upload_part  # noqa: E402

files.free_bytes = lambda: 10 ** 12
lang = sys.argv[1] if len(sys.argv) > 1 else "de"
pw = lambda: "Prev!" + secrets.token_hex(6) + "9a"
owner_pw, admin_pw, user_pw = pw(), pw(), pw()
owner = users.create_user("owner@example.com", owner_pw, role="owner")
users.set_profile(owner.id, "Alex", lang)
admin = users.add_user(owner, "admin@example.com", admin_pw); users.set_role(owner, admin.id, "admin") if hasattr(users, "set_role") else None
member = users.add_user(owner, "member@example.com", user_pw)
for u in (admin, member):
    users.set_profile(u.id, "Sam" if u is admin else "Kim", lang)
    with db.connect() as c:
        c.execute("UPDATE users SET must_change_password = 0 WHERE id = ?", (u.id,))
open("/data/login.txt", "w").write(f"owner@example.com {owner_pw}\nadmin@example.com {admin_pw}\nmember@example.com {user_pw}\n")
claude_link.begin(owner.id); claude_link.complete(owner.id, True, now=int(time.time()) - 345 * 86400)
ai_link.submit_key(owner.id, "mistral", "m" * 32); ai_link.complete(owner.id, "mistral", True)

def png(w=96, h=96):
    rows = b"".join(b"\x00" + b"".join(bytes((230 - y, 130 + x // 2, 90 + (x + y) // 3)) for x in range(w)) for y in range(h))
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")

# Roadster: files, links, devices, chat, finished runs
road = projects.create_project(owner.id, "Roadster")
def put(name, data):
    item = files.start_upload(owner.id, road.id, name, len(data)); upload_part(owner.id, item.id, 0, data); return files.finish_upload(owner.id, item.id)
put("stand.md", b"# Stand\n\nHeizung verkabelt.\n"); put("controller.py", b"print(1)\n"); put("schaltplan.png", png())
put("Anleitung Relais.pdf", b"x" * 240_000); put("sehr-langer-dateiname-der-nicht-in-die-zeile-passt-und-abgeschnitten-werden-muss.pdf", b"x" * 5)
files.add_link(owner.id, road.id, "https://docs.example.com/relay-guide", "Relais-Anleitung")
for n in range(1, 13): put(f"bild-{n:02d}.png", png())
pi = devices.create(owner.id, road.id, "Server", "server.fritz.box", "Der Hub selbst", kind="raspberry_pi", ssh_user="pi")
devices.trust_host(owner.id, pi.id, "ssh-ed25519 AAAA", "SHA256:4Hn0bQm2x9LkFz1o0c8uR6sWkq3yTt7VYpZcE5aJx2M", "192.168.178.20")
devices.set_system(owner.id, pi.id, "debian", "Debian GNU/Linux 13 (trixie)", True); devices.set_updates(owner.id, pi.id, found=4)
for name, kind in (("Werkstatt-PC", "windows_pc"), ("NAS", "linux_server"), ("MacBook", "mac"), ("ESP32", "microcontroller"), ("Fritzbox", "router")):
    devices.create(owner.id, road.id, name, name.lower() + ".local", kind=kind)
with db.connect() as conn:
    conn.execute("INSERT INTO project_status (project_id, level, title, text, source, created_at) VALUES (?, 'green', 'Heizungssteuerung im Test', 'Die Abschaltung ist eingegrenzt.', 'ai', ?)", (road.id, int(time.time()) - 900))
first = chat.send(owner.id, road.id, "Welches Relais nehme ich für die Sitzheizung?"); chat.claim_next()
chat.add_thoughts(first.id, "\n\nDie Sitzheizung zieht etwa 4 A je Sitz."); chat.finish(first.id, True, "Nimm das **30-A-Relais**, sichere jeden Sitz mit 10 A ab.")
todos.create(owner.id, road.id, "Sicherung 10 A im Motorraum nachrüsten")
board.create_item(owner.id, road.id, "bug", "Anzeige flackert beim Start", "Nur im Dunkeln.")
board.create_item(owner.id, road.id, "major", "Relais per Knopf schalten")
with db.connect() as conn:
    board.add_from_ai(conn, road.id, "minor", "Export als PDF", "Wäre praktisch.", approved=False, source="manager")
checks.create(owner.id, road.id, "Sind alle Sicherungen noch ganz?", "weekly")
checks.create(owner.id, road.id, "Reifendruck prüfen", "monthly")

# the chain in several states, like seed-chain.py
calc = projects.create_project(owner.id, "Kassenbuch")
board.create_item(owner.id, calc.id, "major", "CSV laden und Fehlerzeilen zeigen", "Parser mit Tests.")
board.create_item(owner.id, calc.id, "minor", "Summen nach Kategorie", "Baut auf dem CSV-Laden auf.")
job = agents.claim_next(); agents.alive(job.run_id, "Ich lese zuerst die vorhandenen Dateien in /work.\n")
todos.create(owner.id, calc.id, "kassenbuch.csv hochladen")
heater = projects.create_project(owner.id, "Heizung")
board.create_item(owner.id, heater.id, "bug", "Relais klickt doppelt", "Beim Einschalten zweimal.")
with db.connect() as conn: agents.take_next(conn, 2_000_000_000)
ht = agents.list_tasks(owner.id, heater.id)[0]
with db.connect() as conn:
    conn.execute("UPDATE agent_runs SET status = 'cancelled' WHERE task_id = ?", (ht.id,))
    qid = questions.add(conn, heater.id, "programmer", reply.Ask("12 oder 24 V?", "choice", "small", ["12 V", "24 V"]), ht.id, blocks=True)
    conn.execute("UPDATE agent_tasks SET hold = 'question' WHERE id = ?", (ht.id,))
light = projects.create_project(owner.id, "Licht")
board.create_item(owner.id, light.id, "minor", "Dimmen nachts", "Zwischen 22 und 6 Uhr auf 30 %.")
with db.connect() as conn: agents.take_next(conn, 2_000_000_000)
lt = agents.list_tasks(owner.id, light.id)[0]
with db.connect() as conn:
    conn.execute("UPDATE agent_runs SET status = 'cancelled' WHERE task_id = ?", (lt.id,))
    conn.execute("UPDATE agent_tasks SET hold = 'decision', hold_why = 'returns', returns = 6, held_since = 1, advice = 'Der Prüfer bemängelt sechsmal dasselbe.', advice_pick = 'accept', diff = '+dim()' WHERE id = ?", (lt.id,))
projects.create_project(owner.id, "Garten")
# a second account's own project (isolation)
other = projects.create_project(member.id, "Kims Projekt"); board.create_item(member.id, other.id, "minor", "Etwas von Kim")
print("seeded", flush=True)
import uvicorn  # noqa: E402
uvicorn.run("app.main:app", host="0.0.0.0", port=8000, log_level="warning")
