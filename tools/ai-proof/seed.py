# Runs inside the throwaway web container: a user, a project, a device with the key, the host key trusted through the
# broker, the connection test, the AI switch, and a board item for the programmer.
import os, sys
from app import agents, board, broker, claude_link, db, devices, projects, users
key = open("/keys/id").read()
u = users.create_user("proof@example.com", "Proof!pass12")
p = projects.create_project(u.id, "Proof")
claude_link.begin(u.id); claude_link.complete(u.id, True)
d = devices.create(u.id, p.id, "Werkbank", "sshd-target", "throwaway", key, ssh_user="pi")
with db.connect() as conn:
    conn.execute("UPDATE devices SET lan_ok = 1 WHERE id = ?", (d.id,))
hk = broker.call("hostkey", devices.payload(u.id, d.id))
devices.trust_host(u.id, d.id, hk["key"], hk["fingerprint"], hk["address"])
t = broker.call("test", devices.payload(u.id, d.id))
devices.set_system(u.id, d.id, t["family"], t["name"], t["sudo"], ai_risk=t["ai_risk"])
print("test:", t["family"], "| risk of the user:", t["ai_risk"], "| switch:", devices.set_ai_shell(u.id, d.id, 1) or "on")
board.create_item(u.id, p.id, "minor", "Am Gerät arbeiten")
