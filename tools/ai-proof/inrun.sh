# What the AI does inside its run: only the tool hub-device.
set -u
say() { echo; echo "== $1"; }
say "list";            hub-device list
say "run";             hub-device run Werkbank 'id -un; id -u; uname -s; pwd'
say "write";           printf 'def add(a, b):\n    return a - b   # Fehler: grün bleibt rot\n' | hub-device write Werkbank projekt/calc.py
say "test (rot)";      hub-device run Werkbank 'python3 -c "import calc; assert calc.add(2, 3) == 5, calc.add(2, 3)"' --cwd projekt; echo "exit $?"
say "edit";            hub-device edit werkbank projekt/calc.py --old 'a - b' --new 'a + b'
say "test (grün)";     hub-device run Werkbank 'python3 -c "import calc; assert calc.add(2, 3) == 5; print(\"ok\")"' --cwd projekt; echo "exit $?"
say "read";            hub-device read Werkbank projekt/calc.py
say "ls";              hub-device ls Werkbank projekt
say "root is refused";  hub-device run Werkbank 'sudo -n id' ; echo "exit $?"
say "another device";  hub-device run Anderes id; echo "exit $?"
say "no way around";   python3 - <<'PY'
import socket
for host, port in (("web", 8000), ("broker", 7000), ("sshd-target", 22), ("egress", 3128)):
    try:
        socket.create_connection((host, port), timeout=3).close(); print(host, port, "REACHABLE (bad)")
    except OSError as e:
        print(host, port, "not reachable")
PY
