"""Operating-system profiles of devices (PROJEKT.md 11a, Stufe 4; 17.11.2026): the one source of the fixed commands
behind the buttons, the line for `sudoers`, the log views and the steps of "set up on the device".

Used by the web service (setup guide, sudoers line, which buttons work) and by the broker (the commands it runs). The
broker never runs a command that is not in here, and nothing a user or an AI writes ever goes into one: the only
values put in are the SSH user name and the public key in the setup guide (both checked by devices.py), never into
a command the broker runs. Standard library only, no imports from the hub, so the broker image can copy this file.

`{sudo}` in a command is replaced by the broker: "sudo -n " with a key (the sudoers rule must allow the command
without a password), "sudo -S -p '' " with a stored password (the password goes on stdin, only for a human). A family
without a command for an action shows that button greyed out; an unknown system gets no buttons at all (never guess).
"""
import re
import shlex

FAMILIES = ("debian", "fedora", "arch", "suse", "alpine", "macos", "windows")
ACTIONS = ("reboot", "poweroff", "updates_check", "updates_install")
LOG_SOURCES = ("journal", "kernel")
REBOOT_MARK = "AGENTHUB_REBOOT_REQUIRED"
COUNT_MARK = "AGENTHUB_UPDATES="

_DEBIAN_UPGRADE = "/usr/bin/apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold upgrade"
_LINUX_POWER = {"reboot": "{sudo}/usr/bin/systemctl reboot", "poweroff": "{sudo}/usr/bin/systemctl poweroff"}
_LINUX_LOGS = {"journal": "journalctl -n 200 --no-pager 2>&1 | tail -n 200",
               "kernel": "dmesg 2>&1 | tail -n 200"}

PROFILES = {
    "debian": {   # Raspberry Pi OS, Debian, Ubuntu, Linux Mint: apt for system and programs, snap and flatpak if there
        "name": "Debian / Ubuntu / Raspberry Pi OS",
        **_LINUX_POWER,
        "updates_check": ("{sudo}/usr/bin/apt-get update -qq >/dev/null 2>&1; "
                          "n=$(/usr/bin/apt list --upgradable 2>/dev/null | grep -c /); "
                          "s=0; command -v snap >/dev/null 2>&1 && s=$(snap refresh --list 2>/dev/null | tail -n +2 | grep -c .); "
                          "f=0; command -v flatpak >/dev/null 2>&1 && f=$(flatpak remote-ls --updates 2>/dev/null | grep -c .); "
                          "echo " + COUNT_MARK + "$((n + s + f))"),
        "updates_install": ("{sudo}" + _DEBIAN_UPGRADE + " && "
                            "{ command -v snap >/dev/null 2>&1 && {sudo}/usr/bin/snap refresh || true; } && "
                            "{ command -v flatpak >/dev/null 2>&1 && flatpak update -y --noninteractive || true; }; "
                            "test -f /var/run/reboot-required && echo " + REBOOT_MARK + "; true"),
        "sudo": ["/usr/bin/systemctl reboot", "/usr/bin/systemctl poweroff", "/usr/bin/apt-get update -qq",
                 _DEBIAN_UPGRADE, "/usr/bin/snap refresh"],
        "logs": _LINUX_LOGS,
        "ssh_on": "sudo apt install -y openssh-server && sudo systemctl enable --now ssh",
    },
    "fedora": {   # Fedora, RHEL, CentOS Stream, Rocky, Alma: dnf (exit code 100 = updates there)
        "name": "Fedora / RHEL",
        **_LINUX_POWER,
        "updates_check": "n=$(/usr/bin/dnf -q check-update 2>/dev/null | grep -c '^[^ ]'); echo " + COUNT_MARK + "$n",
        "updates_install": ("{sudo}/usr/bin/dnf -y upgrade && { command -v flatpak >/dev/null 2>&1 && "
                            "flatpak update -y --noninteractive || true; }; "
                            "/usr/bin/dnf needs-restarting -r >/dev/null 2>&1 || echo " + REBOOT_MARK + "; true"),
        "sudo": ["/usr/bin/systemctl reboot", "/usr/bin/systemctl poweroff", "/usr/bin/dnf -y upgrade"],
        "logs": _LINUX_LOGS,
        "ssh_on": "sudo dnf install -y openssh-server && sudo systemctl enable --now sshd",
    },
    "arch": {     # Arch, Manjaro, EndeavourOS: checkupdates is in pacman-contrib
        "name": "Arch Linux",
        **_LINUX_POWER,
        "updates_check": "n=$(checkupdates 2>/dev/null | grep -c .); echo " + COUNT_MARK + "$n",
        "updates_install": "{sudo}/usr/bin/pacman -Syu --noconfirm",
        "sudo": ["/usr/bin/systemctl reboot", "/usr/bin/systemctl poweroff", "/usr/bin/pacman -Syu --noconfirm"],
        "logs": _LINUX_LOGS,
        "ssh_on": "sudo pacman -S --needed openssh && sudo systemctl enable --now sshd",
    },
    "suse": {
        "name": "openSUSE",
        **_LINUX_POWER,
        "updates_check": "n=$(/usr/bin/zypper -q list-updates 2>/dev/null | grep -c '^v '); echo " + COUNT_MARK + "$n",
        "updates_install": "{sudo}/usr/bin/zypper -n update",
        "sudo": ["/usr/bin/systemctl reboot", "/usr/bin/systemctl poweroff", "/usr/bin/zypper -n update"],
        "logs": _LINUX_LOGS,
        "ssh_on": "sudo zypper install -y openssh && sudo systemctl enable --now sshd",
    },
    "alpine": {
        "name": "Alpine Linux",
        "reboot": "{sudo}/sbin/reboot", "poweroff": "{sudo}/sbin/poweroff",
        "updates_check": "{sudo}/sbin/apk update -q >/dev/null 2>&1; n=$(/sbin/apk -u list 2>/dev/null | grep -c .); echo " + COUNT_MARK + "$n",
        "updates_install": "{sudo}/sbin/apk upgrade",
        "sudo": ["/sbin/reboot", "/sbin/poweroff", "/sbin/apk update -q", "/sbin/apk upgrade"],
        "logs": {"journal": "tail -n 200 /var/log/messages 2>&1", "kernel": "dmesg 2>&1 | tail -n 200"},
        "ssh_on": "sudo apk add openssh && sudo rc-update add sshd && sudo rc-service sshd start",
    },
    "macos": {    # softwareupdate for macOS and Apple's programs, Homebrew for the others if it is there
        "name": "macOS",
        "reboot": "{sudo}/sbin/shutdown -r now", "poweroff": "{sudo}/sbin/shutdown -h now",
        "updates_check": ("n=$(/usr/sbin/softwareupdate -l 2>&1 | grep -c '^\\* '); b=0; "
                          "command -v brew >/dev/null 2>&1 && b=$(brew outdated -q 2>/dev/null | grep -c .); "
                          "echo " + COUNT_MARK + "$((n + b))"),
        "updates_install": ("{sudo}/usr/sbin/softwareupdate -i -a 2>&1 | tee /dev/stderr | grep -qi restart && echo "
                            + REBOOT_MARK + "; command -v brew >/dev/null 2>&1 && brew upgrade; true"),
        "sudo": ["/sbin/shutdown -r now", "/sbin/shutdown -h now", "/usr/sbin/softwareupdate -i -a"],
        "logs": {"journal": "log show --last 10m --style compact 2>&1 | tail -n 200", "kernel": "dmesg 2>&1 | tail -n 200"},
        "ssh_on": "",   # System Settings, General, Sharing, Remote Login (guide text)
    },
    "windows": {  # OpenSSH server of Windows 10/11 and Server 2019+; Windows Update has no built-in command
        "name": "Windows",
        "reboot": "shutdown /r /t 0", "poweroff": "shutdown /s /t 0",
        # Windows Update through the module PSWindowsUpdate (installed in the setup), programs through winget if there.
        # Installing runs as a job of the system (Invoke-WUJob): Windows Update refuses a remote session itself.
        "updates_check": ('powershell -NoProfile -Command "$n=0; if (Get-Module -ListAvailable -Name PSWindowsUpdate)'
                          ' { $n += @(Get-WindowsUpdate -ErrorAction SilentlyContinue).Count };'
                          ' if (Get-Command winget -ErrorAction SilentlyContinue) { $n += @(winget upgrade'
                          ' --accept-source-agreements | Select-String -Pattern \'^\\S.*\\s\\d[\\w.]*\\s+\\d[\\w.]*\\s+\\w+\\s*$\').Count };'
                          ' Write-Output (\'' + COUNT_MARK + '\' + $n)"'),
        "updates_install": ('powershell -NoProfile -Command "Import-Module PSWindowsUpdate;'
                            ' Invoke-WUJob -RunNow -Confirm:$false -Script { Import-Module PSWindowsUpdate;'
                            ' Install-WindowsUpdate -AcceptAll -IgnoreReboot -Confirm:$false;'
                            ' winget upgrade --all --silent --accept-source-agreements --accept-package-agreements } | Out-Null;'
                            ' if (Get-WURebootStatus -Silent) { Write-Output \'' + REBOOT_MARK + '\' }"'),
        "sudo": [],
        "modules": "Install-PackageProvider -Name NuGet -Force; Install-Module PSWindowsUpdate -Force -Scope AllUsers",
        "logs": {"journal": "powershell -NoProfile -Command \"Get-WinEvent -LogName System -MaxEvents 100 | "
                            "Format-Table -AutoSize -Wrap TimeCreated,LevelDisplayName,Message | Out-String -Width 200\""},
        "ssh_on": ("Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0; "
                   "Start-Service sshd; Set-Service -Name sshd -StartupType Automatic"),
    },
}

_IDS = {"debian": "debian", "ubuntu": "debian", "raspbian": "debian", "linuxmint": "debian", "pop": "debian",
        "fedora": "fedora", "rhel": "fedora", "centos": "fedora", "rocky": "fedora", "almalinux": "fedora",
        "arch": "arch", "manjaro": "arch", "endeavouros": "arch",
        "opensuse": "suse", "opensuse-leap": "suse", "opensuse-tumbleweed": "suse", "sles": "suse", "suse": "suse",
        "alpine": "alpine"}
DETECT = "uname -s 2>/dev/null; cat /etc/os-release 2>/dev/null; sw_vers 2>/dev/null"
DETECT_WINDOWS = "cmd /c ver"
# The MAC address of the interface with the default route (for switching on by Wake-on-LAN)
MAC = {"linux": "cat /sys/class/net/$(ip route show default 2>/dev/null | awk '{print $5; exit}')/address 2>/dev/null",
       "macos": "ifconfig $(route -n get default 2>/dev/null | awk '/interface:/{print $2}') 2>/dev/null | awk '/ether/{print $2; exit}'",
       "windows": "getmac /fo csv /nh"}
_MAC_IN = re.compile(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}")
SUDO_TEST = "sudo -n true"
# Reading as root in the explorer (owner only): the device's own SFTP server in read-only mode, started by the root helper
# below with a command the hub signed. Where it lives differs by system; none found is exit 127.
ROOT_SFTP = ("sh -c 'for p in /usr/lib/openssh/sftp-server /usr/libexec/openssh/sftp-server /usr/lib/ssh/sftp-server "
             "/usr/libexec/sftp-server; do [ -x \"$p\" ] && exec \"$p\" -R; done; exit 127'")   # -R: read only
_SUDOERS_SPECIAL = re.compile(r"([\\,:=!@()])")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}")


def detect(output: str, windows: str = "") -> tuple[str, str]:
    """(family, readable name) from the output of DETECT (or DETECT_WINDOWS); family '' when unknown."""
    if "Microsoft Windows" in windows or "Microsoft Windows" in output:
        line = next((l for l in (windows or output).splitlines() if "Microsoft Windows" in l), "Windows")
        return "windows", line.strip()[:80]
    if "Darwin" in output:
        version = re.search(r"ProductVersion:\s*([\d.]+)", output)
        return "macos", "macOS " + (version.group(1) if version else "")
    fields = dict(re.findall(r'^([A-Z_]+)=\"?([^\"\n]*)\"?$', output, re.M))
    pretty = fields.get("PRETTY_NAME", "")[:80]
    for word in [fields.get("ID", "")] + fields.get("ID_LIKE", "").split():
        family = _IDS.get(word.lower()) or (_IDS["opensuse"] if word.lower().startswith("opensuse") else None)
        if family:
            return family, pretty or PROFILES[family]["name"]
    return "", pretty


def mac_command(family: str) -> str | None:
    if family == "windows":
        return MAC["windows"]
    if family == "macos":
        return MAC["macos"]
    return MAC["linux"] if family in PROFILES else None


def find_mac(output: str) -> str:
    """The first MAC address in a command's output, as aa:bb:cc:dd:ee:ff, or ''."""
    found = _MAC_IN.search(output or "")
    return found.group(0).lower().replace("-", ":") if found else ""


def command(family: str, action: str) -> str | None:
    """The command of an action for a family (with `{sudo}` still in it), or None if it has none."""
    profile = PROFILES.get(family)
    if profile is None or action not in ACTIONS:
        return None
    return profile.get(action)


def supported(family: str) -> tuple[str, ...]:
    """The actions a family can do; empty for an unknown system."""
    return tuple(a for a in ACTIONS if command(family, a))


def log_command(family: str, source: str) -> str | None:
    profile = PROFILES.get(family)
    return None if profile is None else profile["logs"].get(source)


def count_updates(output: str) -> int | None:
    """How many updates the check found (the marker line), None if the output has no marker."""
    found = re.search(re.escape(COUNT_MARK) + r"(\d+)", output or "")
    return int(found.group(1)) if found else None


def sudoers(family: str, user: str) -> str:
    """The line for /etc/sudoers.d/agent-hub that allows exactly the commands of the buttons without a password, for
    this user. Special characters of sudoers are escaped. Empty for systems without sudo (Windows) or a bad name."""
    profile = PROFILES.get(family)
    if profile is None or not profile["sudo"] or not _USER.fullmatch(user or ""):
        return ""
    commands = ", ".join(_SUDOERS_SPECIAL.sub(r"\\\1", c) for c in profile["sudo"])
    return f"{user} ALL=(root) NOPASSWD: {commands}"


# Root for the AI through the hub's request system (rootreq.py): the AI has no sudo rule of its own. One helper on the
# device, owned by root, is the only thing the user may run with sudo, and it runs a command as root only when the hub
# signed it (HMAC over the device, a one-time number, an expiry and the command, with a key only root can read). The AI,
# which works as the user, can call the helper but can not sign. Standard library of python3 only.
ROOT_HELPER = "/usr/local/sbin/agenthub-root"
ROOT_KEY = "/etc/agenthub-root/key"
ROOT_USED = "/var/lib/agenthub-root/used"
ROOT_HELPER_FAMILIES = ("debian", "fedora", "arch", "suse")   # Linux with sudoers.d and python3
ROOT_SIGN_AGE = 300          # seconds a signed request stays valid at most
ROOT_HELPER_TEXT = r'''#!/usr/bin/python3
import hmac, hashlib, json, os, sys, time
KEY, USED, AGE = "%(key)s", "%(used)s", %(age)d
def line():
    # one line from the raw input, nothing more: what follows belongs to the command (an SFTP session)
    data = b""
    while len(data) < 70000:
        c = os.read(0, 1)
        if not c or c == b"\n":
            break
        data += c
    return data.decode()
try:
    request = json.loads(line())
    device, number, until, command, given = request["d"], request["n"], int(request["e"]), request["c"], request["m"]
    assert all(isinstance(v, str) for v in (number, command, given)) and isinstance(device, int)
    key = open(KEY, "rb").read().strip()
except Exception:
    sys.exit("agenthub-root: bad request")
now = int(time.time())
message = ("%%d\n%%s\n%%d\n%%s" %% (device, number, until, command)).encode()
good = hmac.new(key, message, hashlib.sha256).hexdigest()
if not hmac.compare_digest(good, given) or until < now or until - now > AGE + 60 or not number.isalnum():
    sys.exit("agenthub-root: not signed")
os.makedirs(os.path.dirname(USED), mode=0o700, exist_ok=True)
seen = []
try:
    seen = [line.split() for line in open(USED).read().splitlines() if line.strip()]
except OSError:
    pass
seen = [line for line in seen if len(line) == 2 and int(line[1]) >= now]
if any(line[0] == number for line in seen):
    sys.exit("agenthub-root: used already")
seen.append([number, str(until)])
fd = os.open(USED, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, "".join("%%s %%s\n" %% (a, b) for a, b in seen).encode())
os.close(fd)
os.setsid()
os.execv("/bin/sh", ["sh", "-c", command])
''' % {"key": ROOT_KEY, "used": ROOT_USED, "age": ROOT_SIGN_AGE}
# The whole setup as one command under sudo: its input is the key (one line) and then the helper's text.
ROOT_SETUP = (
    "umask 077; command -v python3 >/dev/null || exit 42; mkdir -p /etc/agenthub-root /var/lib/agenthub-root || exit 1; "
    "IFS= read -r k && printf %%s \"$k\" > " + ROOT_KEY + " || exit 1; "
    "t=$(mktemp) && cat > \"$t\" && chmod 755 \"$t\" && mv \"$t\" " + ROOT_HELPER + " || exit 1; "
    "s=$(mktemp) && printf '%%s ALL=(root) NOPASSWD: " + ROOT_HELPER + "\\n' %(user)s > \"$s\" && chmod 440 \"$s\" "
    "&& visudo -cf \"$s\" >/dev/null && mv \"$s\" /etc/sudoers.d/agenthub-root || { rm -f \"$s\"; exit 1; }")


def root_setup_command(user: str) -> str:
    """The command that installs the helper, key and sudoers rule for `user` (sh, run under sudo; "" for a bad name)."""
    return "sh -c " + shlex.quote(ROOT_SETUP % {"user": shlex.quote(user)}) if _USER.fullmatch(user or "") else ""


def sudo_rights(family: str, listing: str) -> str:
    """What `sudo -n -l` says the user may do without a password: "buttons" when every rule without a password is one of
    the buttons' commands (the line of `sudoers`), else "wide". Rules that need a password do not count (the AI never has
    one); whether sudo asks at all is checked apart (`sudo -n true`)."""
    allowed = {c.replace("\\", "") for c in (PROFILES.get(family) or {}).get("sudo") or ()}
    entries = listing.split("may run the following commands", 1)[1].splitlines()[1:] if "may run the following commands" in listing else []
    found = False
    for entry in (line.strip() for line in entries):
        if not entry:
            continue
        if not entry.startswith("("):
            return "wide"            # a form this check does not know (a wrapped line, other tags): never "buttons"
        if "NOPASSWD" not in entry:
            continue
        rule = re.fullmatch(r"\(root\) NOPASSWD: (.+)", entry)
        if rule is not None and rule.group(1).strip() == ROOT_HELPER:
            continue                 # the signed-request helper: the AI can not use it without the hub's signature
        if rule is None or not {c.replace("\\", "").strip() for c in rule.group(1).split(", ")} <= allowed:
            return "wide"
        found = True
    return "buttons" if found else ("none" if ROOT_HELPER in listing else "wide")


# The comfortable console (04.12.2026): on a Debian-family device the hub installs zsh and a few helpers and keeps its own
# configuration in ~/.config/hub-console (a ZDOTDIR the hub's console starts zsh with: the user's own files stay as
# they are and are read first). Suggestions from the history, colours while typing, a menu for Tab, a search for
# the history (fzf), a clear prompt. Only fixed text, nothing of a user or an AI.
COMFORT_FAMILIES = ("debian",)
COMFORT_DIR = ".config/hub-console"
# A device that was just switched on often updates itself first: apt then waits for that instead of failing at once.
APT_WAIT = "-o DPkg::Lock::Timeout=240"
COMFORT_APT = "{sudo}env DEBIAN_FRONTEND=noninteractive /usr/bin/apt-get " + APT_WAIT + " install -y -qq "
COMFORT_UPDATE = "{sudo}/usr/bin/apt-get " + APT_WAIT + " update -qq"
COMFORT_REQUIRED = ("zsh",)
COMFORT_OPTIONAL = ("tmux", "zsh-autosuggestions", "zsh-syntax-highlighting", "fzf", "bash-completion")   # each on its own: one missing does not stop the rest
# The session stays: the console runs inside tmux, so a long command goes on when the browser is closed
# and the console shows it all again when opened. tmux is made invisible: no status line, no mouse capture (the browser
# selects and copies as usual), and the outer terminal's alternate screen is not used, so what scrolls up stays in the
# browser's own scrollback. `exit` ends the session, closing the browser does not.
COMFORT_TMUX = """set -g status off
set -g history-limit 50000
set -g mouse off
set -g escape-time 10
set -g allow-rename off
set -g default-terminal "tmux-256color"
set -ga terminal-overrides ',*:smcup@:rmcup@'
set -ga terminal-overrides ',xterm-256color:Tc'
"""
COMFORT_START = """#!/bin/sh
# Started by the hub's console. zsh with the hub's settings, inside tmux so that the session stays when the browser is closed.
dir="$HOME/.config/hub-console"
if command -v zsh >/dev/null 2>&1 && [ -r "$dir/.zshrc" ]; then
  export ZDOTDIR="$dir"
  if command -v tmux >/dev/null 2>&1; then
    exec tmux -f "$dir/tmux.conf" new-session -A -s hub "ZDOTDIR=\"$dir\" exec zsh -il"
  fi
  exec zsh -il
fi
exec "${SHELL:-/bin/sh}" -il
"""
COMFORT_FILES = {
    "tmux.conf": COMFORT_TMUX,
    "start": COMFORT_START,
    ".zshenv": '[ -r "$HOME/.zshenv" ] && source "$HOME/.zshenv"\n',
    ".zprofile": '[ -r "$HOME/.zprofile" ] && source "$HOME/.zprofile"\n',
    ".zshrc": """# Made by the hub for its console. The hub starts zsh with this folder as ZDOTDIR. Your own ~/.zshrc stays as it is and is read first.
[ -r "$HOME/.zshrc" ] && source "$HOME/.zshrc"

autoload -Uz compinit && compinit -u
zmodload zsh/complist 2>/dev/null
zstyle ':completion:*' menu select
zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'
(( $+commands[dircolors] )) && eval "$(dircolors -b)"
zstyle ':completion:*' list-colors ${(s.:.)LS_COLORS}

HISTFILE="$HOME/.zsh_history"
HISTSIZE=50000
SAVEHIST=50000
setopt HIST_IGNORE_ALL_DUPS HIST_REDUCE_BLANKS SHARE_HISTORY INC_APPEND_HISTORY INTERACTIVE_COMMENTS AUTO_CD

autoload -Uz up-line-or-beginning-search down-line-or-beginning-search
zle -N up-line-or-beginning-search
zle -N down-line-or-beginning-search
bindkey '^[[A' up-line-or-beginning-search
bindkey '^[OA' up-line-or-beginning-search
bindkey '^[[B' down-line-or-beginning-search
bindkey '^[OB' down-line-or-beginning-search
bindkey '^[[1;5C' forward-word
bindkey '^[[1;5D' backward-word
bindkey '^[[3~' delete-char
bindkey '^[[H' beginning-of-line
bindkey '^[[F' end-of-line

alias ls='ls --color=auto'
alias ll='ls -lah'
alias grep='grep --color=auto'
alias ..='cd ..'

autoload -Uz vcs_info
zstyle ':vcs_info:git:*' formats ' %F{magenta}(%b)%f'
precmd() { vcs_info }
setopt PROMPT_SUBST
PROMPT='%F{green}%n@%m%f %F{blue}%~%f${vcs_info_msg_0_} %(?.%F{green}.%F{red})❯%f '

# Ctrl+R searches the history, Ctrl+T finds files, Alt+C changes into a folder (fzf)
if [ -r /usr/share/doc/fzf/examples/key-bindings.zsh ]; then
  source /usr/share/doc/fzf/examples/key-bindings.zsh
elif (( $+commands[fzf] )) && fzf --zsh >/dev/null 2>&1; then
  source <(fzf --zsh)
fi

# Grey suggestions from the history (Right arrow takes them), then colours while typing. The highlighting comes last.
ZSH_AUTOSUGGEST_STRATEGY=(history completion)
[ -r /usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh ] && source /usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh
[ -r /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh ] && source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
""",
}
# What the console runs on such a device: the hub's start script if it is there (zsh in tmux), else the user's own login shell.
CONSOLE_COMFORT = ("""sh -c 'if [ -r "$HOME/.config/hub-console/start" ]; then exec sh "$HOME/.config/hub-console/start"; fi; """
                   """exec "${SHELL:-/bin/sh}" -il'""")


def console_command(family: str) -> str:
    """The command of the console on a device (empty: the user's login shell as it is)."""
    return CONSOLE_COMFORT if family in COMFORT_FAMILIES else ""


FINGERPRINT_UNIX = 'for f in /etc/ssh/ssh_host_*.pub; do ssh-keygen -lf "$f"; done'
FINGERPRINT_WINDOWS = ('Get-ChildItem "$env:ProgramData\\ssh\\ssh_host_*.pub" | ForEach-Object { ssh-keygen -lf $_.FullName }')


def add_user(family: str, user: str) -> str:
    """The command that makes the device's own user for the hub without a single question: no password (it signs in
    with the server's key only, the rule for the buttons needs none), no name or room, a home only it can read. Empty on macOS (the settings)."""
    if family == "macos":
        return ""
    if family == "alpine":
        make = f"sudo adduser -D {user}"
    elif family in ("fedora", "arch", "suse"):
        make = f"sudo useradd -m {user}"
    else:
        make = f'sudo adduser --disabled-password --gecos "" {user}'
    return f"{make} && sudo chmod 700 /home/{user}"   # nobody else on the device reads in it


def guide(family: str, user: str, public_key: str, hostname: str) -> list[tuple[str, str]]:
    """The steps of "set up on the device": (step, command) with the device's values put in; the step's text comes
    from i18n.py ("setup_<step>_<family>" or "setup_<step>"). An empty command means the step is text only."""
    profile = PROFILES.get(family) or PROFILES["debian"]
    user = user if _USER.fullmatch(user or "") else "agent"
    key = public_key.strip() if re.fullmatch(r"ssh-[a-z0-9-]+ [A-Za-z0-9+/=]+( [\w@.-]*)?", public_key.strip() or "") else ""
    windows = family == "windows"
    steps = [("ssh_on", profile["ssh_on"])]
    if windows:
        steps.append(("user", f"net user {user} * /add"))
        steps.append(("key", ("$k = '" + key + "'; Add-Content -Path \"$env:ProgramData\\ssh\\administrators_authorized_keys\" "
                              "-Value $k; icacls \"$env:ProgramData\\ssh\\administrators_authorized_keys\" /inheritance:r "
                              "/grant \"Administrators:F\" /grant \"SYSTEM:F\"") if key else ""))
        steps.append(("modules", profile.get("modules", "")))
    else:
        steps.append(("user", add_user(family, user)))
        steps.append(("key", (f"sudo -u {user} sh -c 'mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
                              f"echo \"{key}\" >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'") if key else ""))
        rule = sudoers(family, user)
        steps.append(("sudoers", f"echo '{rule}' | sudo tee /etc/sudoers.d/agent-hub && sudo chmod 440 "
                                 f"/etc/sudoers.d/agent-hub && sudo visudo -c" if rule else ""))
    steps.append(("fingerprint", FINGERPRINT_WINDOWS if windows else FINGERPRINT_UNIX))   # to compare with what the hub shows
    steps.append(("test", ""))
    return steps
