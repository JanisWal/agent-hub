"""Fixed actions on the server itself (27.11.2026): backup, checking and putting back a backup, the settings that live
in `.env`, restarting the hub's containers, and updating the hub to the newest version of its source (28.11.2026). Runs as root in a short-lived container of the runner's image (launcher.build_hubctl_command), started by
the runner for a job of the hub (web/app/hostjobs.py). Standard library plus pyrage (age encryption, as in the web
service).

Why a container of its own: the web service may not touch the host, and the runner must not hold the database or `.env`.
This container sees the hub's base folder (data, logins, code of the projects, `.env`), the backup folder and the Docker
socket, does exactly one job and is gone. It is started detached, so it may stop and start the hub's services (the
runner too) while it works. Its result is a file `<data>/jobs/<id>.json` the web service reads (hostjobs.py); a put-back
backup writes `<data>/jobs/restore.json` into the data it put back, since the old database moved aside with the rest.

The backup file (format 2): a ZIP encrypted with age to the owner's recovery key (the server keeps only the public half),
of two kinds: `agent-hub-backup-YYYY-MM-DD-HHMM.zip.age` holds the data and the settings of the server
(a move: everything comes back), `agent-hub-data-YYYY-MM-DD-HHMM.zip.age` only the data (put back, the server keeps its own
address, tunnel, mail and administration settings). Which one a file is says its manifest (`config`). Inside:
    manifest.json      format, version, created, hub version, size and sha256 of every file, counts, database schema,
                       config (true: with the settings)
    database/hub.db    a consistent copy (SQLite's own backup call)
    files/...          the file storage as it is kept (data/files)
    repos/<n>.git      the code of the projects with all branches
    logins/...         the AI logins and keys (still encrypted with HUB_TOKEN_KEY, which is in secrets.env)
    secrets.env        SECRET_KEYS with the settings, DATA_KEYS without; paths, port, the HTTPS certificate and the
                       runner's token belong to the device
A second copy goes to the extra drive the owner chose (`<drive>/agent-hub-backups/`, a drive the server has mounted
under /mnt or /media, seen here under /scan), so the backups can be carried away when the server breaks.
Not in it: work in progress (gitdirs/, tasks/), the Docker images, the system. By hand: `age -d -i key.txt file > x.zip`.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import time
import zipfile
from pathlib import Path

FORMAT = "agent-hub-backup"
VERSION = 2   # 2 (29.11.2026): two kinds, `config` in the manifest; older files are refused ("old")
PREFIX = "agent-hub-backup-"   # with the settings
DATA_PREFIX = "agent-hub-data-"   # only the data
SUFFIX = ".zip.age"
BACKUP_NAME = re.compile(r"agent-hub-(backup|data)-(\d{4}-\d{2}-\d{2})-\d{4}\.zip\.age")
SCAN = Path("/scan")              # the server's /mnt and /media (launcher.build_hubctl_command, backup and drives)
DRIVE_FOLDER = "agent-hub-backups"
_DRIVE = re.compile(r"/(mnt|media)(/[A-Za-z0-9._ -]+){0,4}")
# What moves with a backup from one server to another: what opens the saved logins and device secrets, mail and the
# public address. Never the runner's or broker's token (made new on each device), never paths or ports.
SECRET_KEYS = ("HUB_TOKEN_KEY", "HUB_VAULT_IDENTITY", "HUB_VAULT_PUBLIC", "RESEND_API_KEY", "MAIL_FROM", "HUB_BASE_URL",
               "TUNNEL_TOKEN")
# What the set-up assistant and the administration may write into .env (action "settings").
SETTING_KEYS = ("HUB_BASE_URL", "RESEND_API_KEY", "MAIL_FROM", "TUNNEL_TOKEN")
# A backup of the data only holds just what opens the data; the server it goes onto keeps what it
# set up itself (address, tunnel, mail).
DATA_KEYS = tuple(key for key in SECRET_KEYS if key not in SETTING_KEYS)
TOP = ("manifest.json", "database/", "files/", "repos/", "logins/", "secrets.env")
SERVICES = ("web", "runner", "egress", "broker", "devgate")   # restarted or stopped; the gate (maintenance page) and the tunnel stay
WEB_UID = 9000                                     # compose.yml: the web service owns the data folder
KEEP_DAILY, KEEP_WEEKLY = 7, 4                     # the newest 7 and 4 more from Sundays (both kinds together)
KEEP_BEFORE_DAYS = 7                               # the state before a put-back backup, for going back
_VALUE = re.compile(r"[\x20-\x7e]{0,500}")         # one printable line, nothing that could add a second line to .env
CHUNK = 1 << 20
# Files that are compressed already are only stored: packing them again costs the Pi minutes per gigabyte and saves
# almost nothing (27.11.2026: 1.3 GB of uploads, mostly pictures and documents, took over ten minutes).
PACKED = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".avif", ".mp4", ".mov", ".m4v", ".mkv", ".webm",
          ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".zip", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".7z",
          ".rar", ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".epub", ".jar", ".apk", ".dmg",
          ".thumb", ".preview"}   # the hub's own small pictures of a file (web/app/files.py)


class Failed(Exception):
    """The job can not be done; `str()` is a short reason the page turns into a text (hostjobs.py)."""


class Paths:
    """The folders of this server, the same paths as on the host (the daemon mounts host paths)."""

    def __init__(self, env=os.environ):
        self.base = Path(env["HUB_BASE_DIR"])
        self.app = Path(env["HUB_APP_DIR"])          # compose.yml and .env
        self.data = Path(env["HUB_DATA_DIR"])        # hub.db, files/
        self.claude = Path(env["HUB_CLAUDE_DIR"])    # logins of the AIs
        self.work = Path(env["HUB_WORK_DIR"])        # repos/, gitdirs/, tasks/
        self.backups = Path(env["HUB_BACKUP_DIR"])
        self.name = env.get("HUB_NAME", "agent-hub")
        self.jobs = self.work / ".hubctl"            # root only: payloads, staging, the unpacked backup
        self.results = self.data / "jobs"

    @property
    def staging(self) -> Path:
        return self.jobs / "restore"


def _walk(folder: Path):
    """Every regular file below `folder` (sorted, no links followed: a link could point anywhere on the server)."""
    if not folder.is_dir():
        return
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs.sort()
        for name in sorted(names):
            path = Path(root) / name
            if path.is_file() and not path.is_symlink():
                yield path


def read_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                values[key.strip()] = value.strip()
    return values


def merge_env(path: Path, changes: dict[str, str | None]) -> None:
    """Set (or with None remove) keys in an .env file and keep every other line as it is. Written to a new file and
    renamed, mode 600, owner kept."""
    for key, value in changes.items():
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", key) or (value is not None and not _VALUE.fullmatch(value)):
            raise Failed("bad_value")
    lines, seen = [], set()
    if path.exists():
        for line in path.read_text().splitlines():
            key = line.partition("=")[0].strip()
            if "=" in line and not line.lstrip().startswith("#") and key in changes:
                if key in seen or changes[key] is None:
                    continue
                lines.append(f"{key}={changes[key]}")
                seen.add(key)
            else:
                lines.append(line)
    lines += [f"{key}={value}" for key, value in changes.items() if key not in seen and value is not None]
    stat = path.stat() if path.exists() else None
    fresh = path.with_name(path.name + ".new")
    fresh.write_text("\n".join(lines) + "\n")
    os.chmod(fresh, 0o600)
    if stat is not None:
        os.chown(fresh, stat.st_uid, stat.st_gid)
    os.replace(fresh, path)


def _give_web(path: Path) -> None:
    """Hand a file or folder (recursively) to the web service. On a drive without owners (FAT) nothing happens."""
    try:
        os.chown(path, WEB_UID, WEB_UID)
        if path.is_dir():
            for root, dirs, names in os.walk(path):
                for name in dirs + names:
                    os.lchown(os.path.join(root, name), WEB_UID, WEB_UID)
    except (PermissionError, OSError):
        pass


def write_result(paths: Paths, name: str, result: dict) -> None:
    """The answer to the hub: `<data>/jobs/<name>.json`, readable by the web service only."""
    paths.results.mkdir(parents=True, exist_ok=True)
    _give_web(paths.results)
    target = paths.results / f"{name}.json"
    fresh = target.with_name(target.name + ".new")
    fresh.write_text(json.dumps(result))
    os.chmod(fresh, 0o600)
    _give_web(fresh)
    os.replace(fresh, target)


def compose(paths: Paths, *args: str) -> None:
    """`docker compose` for this hub (its folder, its .env, its name). Failed when it does not work."""
    done = subprocess.run(["docker", "compose", "--project-directory", str(paths.app), "-p", paths.name, *args],
                          capture_output=True, text=True, timeout=900)
    if done.returncode != 0:
        print(f"hubctl: compose {args[0]} failed: {(done.stderr or '')[-400:]}", file=sys.stderr, flush=True)
        raise Failed("compose")


def hub_version(paths: Paths) -> str:
    """The commit the hub runs (from its Git folder), or "" when it was installed without Git."""
    head = paths.app / ".git" / "HEAD"
    try:
        ref = head.read_text().strip()
        if ref.startswith("ref: "):
            target = paths.app / ".git" / ref[5:]
            if target.exists():
                return target.read_text().strip()[:40]
            packed = paths.app / ".git" / "packed-refs"
            for line in packed.read_text().splitlines():
                if line.endswith(" " + ref[5:]):
                    return line.split()[0][:40]
            return ""
        return ref[:40]
    except OSError:
        return ""


def _file_kinds(db_path: Path) -> dict[str, str]:
    """"<project>/<number>" of every stored file -> the ending of its real name (".jpg"), from the database."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return {f"{pid}/{fid}": os.path.splitext(name or "")[1] for fid, pid, name in
                conn.execute("SELECT id, project_id, name FROM files WHERE is_folder = 0")}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def describe(db_path: Path) -> dict:
    """What a database holds, for the page before it is put back: counts, the owner, and the schema (table: columns),
    so the hub can refuse a backup of a newer version (a table or column it does not know)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        schema = {t: sorted(row[1] for row in conn.execute(f'PRAGMA table_info("{t}")')) for t in tables}

        def count(sql: str) -> int:
            try:
                return int(conn.execute(sql).fetchone()[0])
            except sqlite3.Error:
                return 0
        owner = conn.execute("SELECT email FROM users WHERE role = 'owner'").fetchone() if "users" in schema else None
        return {"schema": schema, "owner": owner[0] if owner else "",
                "counts": {"users": count("SELECT COUNT(*) FROM users WHERE deleted_at IS NULL"),
                           "projects": count("SELECT COUNT(*) FROM projects"),
                           "files": count("SELECT COUNT(*) FROM files WHERE is_folder = 0")}}
    finally:
        conn.close()


# --- backup --------------------------------------------------------------------------------------------------------
def make_backup(paths: Paths, recipient: str, now: float | None = None, config: bool = True) -> dict:
    """Write one encrypted backup into the backup folder; {"name", "size"}. Nothing half-written stays: the ZIP is built
    in the root-only job folder, the encrypted file gets its name only when complete. `config`: with the settings
    (the regular one always), else only the data."""
    import pyrage
    try:
        public = pyrage.x25519.Recipient.from_str(recipient.strip())
    except Exception:
        raise Failed("no_key")
    if not (paths.data / "hub.db").exists():
        raise Failed("no_data")
    when = datetime.datetime.fromtimestamp(now if now is not None else time.time())
    name = f"{PREFIX if config else DATA_PREFIX}{when:%Y-%m-%d-%H%M}{SUFFIX}"
    paths.jobs.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.jobs, 0o700)
    stage, db_copy = paths.jobs / "backup.zip", paths.jobs / "backup.db"
    try:
        src = sqlite3.connect(f"file:{paths.data / 'hub.db'}?mode=ro", uri=True)
        dst = sqlite3.connect(db_copy)
        src.backup(dst)
        dst.close()
        src.close()
        listed = {}
        with zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            def add(path: Path, arcname: str, kind: str = "") -> None:
                digest, size = hashlib.sha256(), 0
                info = zipfile.ZipInfo(arcname, time.localtime(path.stat().st_mtime)[:6])
                info.compress_type = zipfile.ZIP_STORED if kind.lower() in PACKED else zipfile.ZIP_DEFLATED
                with open(path, "rb") as source, archive.open(info, "w", force_zip64=True) as target:
                    for block in iter(lambda: source.read(CHUNK), b""):
                        digest.update(block)
                        size += len(block)
                        target.write(block)
                listed[arcname] = {"size": size, "sha256": digest.hexdigest()}
            add(db_copy, "database/hub.db")
            kinds = _file_kinds(db_copy)   # stored files have only a number: their real name says what they are
            for folder, top in ((paths.data / "files", "files"), (paths.work / "repos", "repos"), (paths.claude, "logins")):
                for path in _walk(folder):
                    inner = path.relative_to(folder).as_posix()
                    add(path, f"{top}/{inner}", (kinds.get(inner) if top == "files" else "") or path.suffix)
            env = read_env(paths.app / ".env")
            secrets = "".join(f"{key}={env[key]}\n" for key in (SECRET_KEYS if config else DATA_KEYS) if env.get(key))
            archive.writestr("secrets.env", secrets)
            listed["secrets.env"] = {"size": len(secrets.encode()), "sha256": hashlib.sha256(secrets.encode()).hexdigest()}
            facts = describe(db_copy)
            manifest = {"format": FORMAT, "version": VERSION, "created": when.isoformat(timespec="seconds"),
                        "hub": hub_version(paths), "counts": facts["counts"], "owner": facts["owner"],
                        "schema": facts["schema"], "files": listed, "config": config}
            archive.writestr("manifest.json", json.dumps(manifest, indent=1))
        paths.backups.mkdir(parents=True, exist_ok=True)
        part = paths.backups / ("." + name + ".part")
        pyrage.encrypt_file(str(stage), str(part), [public])
        os.chmod(part, 0o600)
        _give_web(part)
        os.replace(part, paths.backups / name)
    finally:
        for leftover in (stage, db_copy):
            leftover.unlink(missing_ok=True)
    prune(paths.backups)
    prune_before(paths, time.time() if now is None else now)
    return {"name": name, "size": (paths.backups / name).stat().st_size}


def _stamp(name: str) -> str:
    """"YYYY-MM-DD-HHMM" of a backup's name (either kind), "" for any other file."""
    match = BACKUP_NAME.fullmatch(name)
    return name[len(f"agent-hub-{match.group(1)}-"):-len(SUFFIX)] if match else ""


def prune(folder: Path) -> list[str]:
    """Keep the newest KEEP_DAILY backups and, beyond those, the newest KEEP_WEEKLY made on a Sunday (both kinds
    together, by time); the names that went."""
    found = sorted((p for p in folder.glob("agent-hub-*" + SUFFIX) if _stamp(p.name)),
                   key=lambda p: _stamp(p.name), reverse=True)
    gone, weekly = [], 0
    for index, path in enumerate(found):
        if index < KEEP_DAILY:
            continue
        day = datetime.date.fromisoformat(_stamp(path.name)[:10])
        if day.isoweekday() == 7 and weekly < KEEP_WEEKLY:
            weekly += 1
            continue
        path.unlink()
        gone.append(path.name)
    return gone


def prune_before(paths: Paths, now: float) -> None:
    """The state before a put-back backup goes after KEEP_BEFORE_DAYS (it may hold data of deleted accounts)."""
    for folder in paths.base.glob("before-restore-*"):
        if folder.is_dir() and now - folder.stat().st_mtime > KEEP_BEFORE_DAYS * 86400:
            shutil.rmtree(folder, ignore_errors=True)


# --- the extra drive (29.11.2026) ----------------------------------------------------------------------------------
# A drive the server has mounted itself under /mnt or /media (a USB disk or stick, a second disk, a network share); the
# hub never mounts anything. Seen here under SCAN; a path that is not a drive of its own (unplugged: only the empty
# folder on the system disk is left) is never written to.
def drive_path(path: str) -> Path | None:
    """Where the server's `path` is seen here, or None for anything but a plain path under /mnt or /media."""
    if not isinstance(path, str) or not _DRIVE.fullmatch(path) or ".." in path.split("/"):
        return None
    return SCAN / path.lstrip("/")


def _mountinfo() -> str:
    with open("/proc/self/mountinfo", encoding="utf-8") as handle:
        return handle.read()


NOT_DRIVES = ("tmpfs", "proc", "sysfs", "overlay", "squashfs", "autofs", "devtmpfs")
SHARES = ("nfs", "nfs4", "cifs", "smb3")   # a NAS: mounted from the network, never a folder of the system disk


def _mounts(info: str) -> dict[str, str]:
    """The whole file systems mounted under SCAN: {path on the server: type}. A plain folder of the system disk (the
    bind of /mnt itself, or an unplugged drive's empty mount point) is no drive: only mounts of a file system's root
    count (field 4 is "/"), and network shares (a NAS), whose root may be a folder of the share."""
    found = {}
    for line in info.splitlines():
        fields = line.split()
        if " - " not in line or len(fields) < 5:
            continue
        point = fields[4].replace("\\040", " ")
        kind = line.split(" - ", 1)[1].split()[0]
        if fields[3] != "/" and kind not in SHARES:
            continue
        if point.startswith(str(SCAN) + "/") and kind not in NOT_DRIVES:
            found["/" + point[len(str(SCAN)) + 1:]] = kind
    return found


def _is_drive(paths: Paths, path: str, mounts: dict[str, str]) -> bool:
    """A drive of its own: a whole file system mounted at `path`, and not the disk the hub's data lies on."""
    seen = drive_path(path)
    if seen is None or path not in mounts:
        return False
    try:
        return seen.is_dir() and os.stat(seen).st_dev not in (os.stat(paths.base).st_dev, os.stat(paths.data).st_dev)
    except OSError:
        return False


def list_drives(paths: Paths, mountinfo: str | None = None) -> list[dict]:
    """The drives mounted under /mnt or /media: [{"path", "type", "size", "free"}] (bytes), by path."""
    mounts = _mounts(_mountinfo() if mountinfo is None else mountinfo)
    found = []
    for path in sorted(mounts):
        if not _is_drive(paths, path, mounts):
            continue
        try:
            room = os.statvfs(drive_path(path))
        except OSError:
            continue
        found.append({"path": path, "type": mounts[path], "size": room.f_blocks * room.f_frsize,
                      "free": room.f_bavail * room.f_frsize})
    return found


def test_drive(paths: Paths, path: str) -> str:
    """"ok" when backups can be written to the drive, else "missing" (no drive of its own there) or "not_writable"."""
    if not _is_drive(paths, path, _mounts(_mountinfo())):
        return "missing"
    probe = drive_path(path) / DRIVE_FOLDER / ".agent-hub-test"
    try:
        probe.parent.mkdir(exist_ok=True)
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError:
        return "not_writable"
    return "ok"


def copy_to_drive(paths: Paths, name: str, path: str) -> str:
    """Copy a finished backup to the drive (`<drive>/agent-hub-backups/`, kept like the server's own) and say how it
    went ("ok", "missing", "not_writable"); it never fails the backup. No owners or modes: FAT and exFAT have none."""
    state = test_drive(paths, path)
    if state != "ok":
        return state
    target = drive_path(path) / DRIVE_FOLDER
    part = target / ("." + name + ".part")
    try:
        with open(paths.backups / name, "rb") as source, open(part, "wb") as out:
            shutil.copyfileobj(source, out, CHUNK)
            out.flush()
            os.fsync(out.fileno())
        os.replace(part, target / name)
        prune(target)
    except OSError:
        part.unlink(missing_ok=True)
        return "not_writable"
    return "ok"


# --- put a backup back ---------------------------------------------------------------------------------------------
def _safe_name(name: str) -> bool:
    parts = name.split("/")
    return (bool(name) and not name.startswith("/") and "\\" not in name and "\x00" not in name
            and all(part not in ("", ".", "..") for part in parts[:-1]) and parts[-1] not in (".", "..")
            and any(name == top or (top.endswith("/") and name.startswith(top)) for top in TOP))


def check_restore(paths: Paths, identity: str, upload: Path, keep: bool = False) -> dict:
    """Open and check an uploaded backup; nothing of the running hub changes. Unpacked into the root-only job folder,
    a summary for the page goes to `<data>/restore/summary.json` (no secrets in it). `keep`: the file is one of the
    server's own backups (put back from the list, 27.11.2026) and stays where it is."""
    import pyrage
    key = next((line.strip() for line in identity.splitlines() if line.strip().startswith("AGE-SECRET-KEY-")), "")
    try:
        secret = pyrage.x25519.Identity.from_str(key)
    except Exception:
        raise Failed("bad_key")
    if not upload.is_file():
        raise Failed("no_upload")
    paths.jobs.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.jobs, 0o700)
    shutil.rmtree(paths.staging, ignore_errors=True)
    opened = paths.jobs / "restore.zip"
    try:
        try:
            pyrage.decrypt_file(str(upload), str(opened), [secret])
        except Exception:
            raise Failed("wrong_key")
        try:
            archive = zipfile.ZipFile(opened)
        except zipfile.BadZipFile:
            raise Failed("damaged")
        with archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or not all(_safe_name(n) for n in names if not n.endswith("/")):
                raise Failed("damaged")
            try:
                manifest = json.loads(archive.read("manifest.json"))
            except (KeyError, ValueError):
                raise Failed("damaged")
            if manifest.get("format") != FORMAT or not isinstance(manifest.get("version"), int):
                raise Failed("damaged")
            if manifest["version"] > VERSION:
                raise Failed("newer")
            if manifest["version"] < VERSION or not isinstance(manifest.get("config"), bool):
                raise Failed("old")
            listed = manifest.get("files") or {}
            files = [n for n in names if not n.endswith("/") and n != "manifest.json"]
            if set(files) != set(listed) or "database/hub.db" not in listed:
                raise Failed("damaged")
            for name in files:
                target = paths.staging / name
                target.parent.mkdir(parents=True, exist_ok=True)
                digest, size = hashlib.sha256(), 0
                with archive.open(name) as source, open(target, "wb") as out:
                    for block in iter(lambda: source.read(CHUNK), b""):
                        digest.update(block)
                        size += len(block)
                        out.write(block)
                if digest.hexdigest() != listed[name].get("sha256") or size != listed[name].get("size"):
                    raise Failed("damaged")
        facts = describe(paths.staging / "database" / "hub.db")
        size = sum(v.get("size", 0) for v in listed.values())
        config = manifest["config"]
        summary = {"created": manifest.get("created", ""), "hub": manifest.get("hub", ""), "owner": facts["owner"],
                   "counts": facts["counts"], "schema": facts["schema"], "size": size, "config": config,
                   "tunnel": config and bool(read_env(paths.staging / "secrets.env").get("TUNNEL_TOKEN"))}
        (paths.staging / ".checked").write_text(json.dumps({"at": time.time(), "config": config}))
    except BaseException as problem:
        shutil.rmtree(paths.staging, ignore_errors=True)
        if str(problem) != "wrong_key" and not keep:   # with the wrong key the same upload may be tried again
            upload.unlink(missing_ok=True)
        raise
    finally:
        opened.unlink(missing_ok=True)
    if not keep:
        upload.unlink(missing_ok=True)
    folder = paths.data / "restore"
    folder.mkdir(parents=True, exist_ok=True)
    _give_web(folder)
    (folder / "summary.json").write_text(json.dumps(summary))
    _give_web(folder / "summary.json")
    return {"summary": True}


def _children(folder: Path) -> list[Path]:
    return sorted(folder.iterdir()) if folder.is_dir() else []


def _keep_settings(old_db: Path, new_db: Path) -> None:
    """Data only: the administration's settings of this server (server_settings: backup key and time, limits, set-up)
    stay as they were; the rest of the database comes from the backup. A server still in its set-up goes on with it
    after the put-back (the owner of the backup logs in, the start page leads into the assistant: setup.started)."""
    old = sqlite3.connect(f"file:{old_db}?mode=ro", uri=True) if old_db.exists() else None
    try:
        rows = old.execute("SELECT key, value FROM server_settings").fetchall() if old else []
    except sqlite3.Error:
        rows = []
    finally:
        if old:
            old.close()
    keys = {key for key, _ in rows}
    if "setup.done" not in keys:
        rows.append(("setup.started", "1"))
    new = sqlite3.connect(new_db)
    try:
        new.execute("CREATE TABLE IF NOT EXISTS server_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        new.execute("DELETE FROM server_settings")
        new.executemany("INSERT OR REPLACE INTO server_settings (key, value) VALUES (?, ?)", rows)
        new.commit()
    finally:
        new.close()


_REPO_CONFIG = "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = true\n"


def _plain_repos(folder: Path) -> None:
    """The project repositories of a backup are data. The runner runs git in them as root, so their own settings, hooks
    and links to other repositories are replaced by the plain ones a repository of the hub has."""
    for repo in _children(folder):
        if not repo.is_dir():
            continue
        for name in ("hooks", "config.worktree", "commondir", "info/attributes", "objects/info/alternates"):
            target = repo / name
            shutil.rmtree(target) if target.is_dir() else target.unlink(missing_ok=True)
        (repo / "config").write_text(_REPO_CONFIG)


def apply_restore(paths: Paths, now: float | None = None) -> dict:
    """Put a checked backup in place of everything: services stop, the current state moves to
    `<base>/before-restore-<stamp>/` (back again if anything goes wrong), the backup moves in, owners are set, the
    keys from secrets.env go into .env, the services start. The result goes into the new data (`jobs/restore.json`).
    A backup of the data only leaves this server's address, tunnel, mail and administration settings as they are."""
    try:
        config = json.loads((paths.staging / ".checked").read_text())["config"] is True
    except (OSError, ValueError, KeyError):
        raise Failed("not_checked")
    now = now if now is not None else time.time()
    stamp = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d-%H%M%S")
    before = paths.base / f"before-restore-{stamp}"
    places = {"data": paths.data, "claude": paths.claude, "work": paths.work}
    moved: list[tuple[Path, Path]] = []   # (where it was, where it is now): moved back on a failure
    placed: list[Path] = []               # what came from the backup: removed again on a failure
    env_before = (paths.app / ".env").read_bytes() if (paths.app / ".env").exists() else None
    _plain_repos(paths.staging / "repos")
    compose(paths, "stop", *SERVICES)
    try:
        before.mkdir(mode=0o700)
        for label, folder in places.items():
            (before / label).mkdir()
            for child in _children(folder):
                if label == "work" and child.name not in ("repos", "gitdirs", "tasks"):
                    continue   # the job folder (.hubctl) holds the backup being put back
                os.rename(child, before / label / child.name)
                moved.append((child, before / label / child.name))
        incoming = [(paths.staging / "database" / "hub.db", paths.data / "hub.db"),
                    (paths.staging / "files", paths.data / "files"), (paths.staging / "repos", paths.work / "repos")]
        incoming += [(child, paths.claude / child.name) for child in _children(paths.staging / "logins")]
        for source, target in incoming:
            if source.exists():
                os.rename(source, target)
                placed.append(target)
        _give_web(paths.data)
        os.chmod(paths.data / "hub.db", 0o600)
        os.chmod(paths.claude, 0o700)
        for root, dirs, names in os.walk(paths.claude):
            for name in dirs:
                os.chmod(os.path.join(root, name), 0o700)
            for name in names:
                os.chmod(os.path.join(root, name), 0o600)
        if not config:
            _keep_settings(before / "data" / "hub.db", paths.data / "hub.db")
        secrets = read_env(paths.staging / "secrets.env")
        changes: dict[str, str | None] = {key: secrets.get(key) for key in (SECRET_KEYS if config else DATA_KEYS)}
        if config:
            changes["COMPOSE_PROFILES"] = "tunnel" if secrets.get("TUNNEL_TOKEN") else None
        merge_env(paths.app / ".env", changes)
    except BaseException as problem:
        for target in placed:
            shutil.rmtree(target, ignore_errors=True) if target.is_dir() else target.unlink(missing_ok=True)
        for source, target in reversed(moved):
            os.rename(target, source)
        if env_before is not None:
            (paths.app / ".env").write_bytes(env_before)
        compose(paths, "up", "-d", "--no-build")
        raise Failed("apply") from problem
    shutil.rmtree(paths.staging, ignore_errors=True)
    (paths.data / "restore").mkdir(exist_ok=True)
    (paths.data / "restore" / "summary.json").unlink(missing_ok=True)
    write_result(paths, "restore", {"ok": True, "before": before.name, "at": time.time(), "config": config})
    if config and not secrets.get("TUNNEL_TOKEN"):
        compose(paths, "rm", "-sf", "tunnel")
    compose(paths, "up", "-d", "--no-build")
    return {"before": before.name}


# --- HTTPS at the gate ----------------------------------------------------------------------------------------------
# A server with its own public IP behind Cloudflare's proxy (28.11.2026, gate/tls.conf): the owner pastes Cloudflare's
# origin certificate and key; they go to <base>/tls (outside the code folder, so an update keeps them), readable only
# by the gate's user. The gate's HTTPS door opens on the chosen port of the server.
GATE_UID = 101                       # nginx's user in the gate (compose.yml)
GATE_IMAGE = "nginx:1.27.5-alpine"   # also checks whether a port is free (it is on the server already)
_PEM_CERT = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----\s*")
_PEM_KEY = re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----[A-Za-z0-9+/=\s]+-----END (RSA |EC )?PRIVATE KEY-----\s*")
TLS_OFF = {"HUB_TLS_HOST_DIR": None, "HUB_TLS_BIND": None, "HUB_TLS_PORT": None}


def port_free(port: int) -> bool:
    """Can the server's port be taken? A container of the gate's image tries it and ends at once."""
    done = subprocess.run(["docker", "run", "--rm", "--pull=never", "-p", f"0.0.0.0:{port}:8443", "--entrypoint", "true",
                           GATE_IMAGE], capture_output=True, text=True, timeout=120)
    return done.returncode == 0


def apply_tls(paths: Paths, tls) -> dict:
    """Put the certificate in place (or with "off" remove it); the changes for .env. Failed("bad_cert") when certificate
    and key are not a pair, Failed("port_taken") when the port is in use on the server."""
    folder = paths.base / "tls"
    if tls == "off":
        shutil.rmtree(folder, ignore_errors=True)
        return dict(TLS_OFF)
    if not isinstance(tls, dict):
        raise Failed("bad_value")
    if tls.get("keep"):   # only the port changes: the saved pair stays (it is never sent back to the page)
        try:
            tls = {**tls, "cert": (folder / "cert.pem").read_text(), "key": (folder / "key.pem").read_text()}
        except OSError:
            raise Failed("bad_cert")
    cert, key = str(tls.get("cert", "")).replace("\r", ""), str(tls.get("key", "")).replace("\r", "")
    try:
        port = int(tls.get("port", 0))
    except (TypeError, ValueError):
        raise Failed("bad_value")
    if not 1 <= port <= 65535 or not _PEM_CERT.fullmatch(cert) or not _PEM_KEY.fullmatch(key):
        raise Failed("bad_cert" if 1 <= port <= 65535 else "bad_value")
    paths.jobs.mkdir(parents=True, exist_ok=True)
    trial = paths.jobs / "tls-check"
    shutil.rmtree(trial, ignore_errors=True)
    trial.mkdir(mode=0o700)
    try:
        (trial / "cert.pem").write_text(cert)
        (trial / "key.pem").write_text(key)
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(trial / "cert.pem", trial / "key.pem")
        except (ssl.SSLError, ValueError):
            raise Failed("bad_cert")
    finally:
        shutil.rmtree(trial, ignore_errors=True)
    env = read_env(paths.app / ".env")
    if env.get("HUB_TLS_PORT") != str(port) and not port_free(port):
        raise Failed("port_taken")
    folder.mkdir(mode=0o750, exist_ok=True)
    os.chown(folder, GATE_UID, GATE_UID)
    for name, text, mode in (("cert.pem", cert, 0o644), ("key.pem", key, 0o600),
                             ("enable.on", "include /etc/nginx/hub/tls.conf;\n", 0o644)):
        target = folder / name
        fresh = target.with_name(name + ".new")
        fresh.write_text(text)
        os.chmod(fresh, mode)
        os.chown(fresh, GATE_UID, GATE_UID)
        os.replace(fresh, target)
    return {"HUB_TLS_HOST_DIR": str(folder), "HUB_TLS_BIND": "0.0.0.0", "HUB_TLS_PORT": str(port)}


# --- settings in .env ----------------------------------------------------------------------------------------------
def apply_settings(paths: Paths, values: dict, saved=lambda: None, tls=None) -> dict:
    """Write the allowed keys into .env and restart what reads them. An empty value removes the key. The tunnel runs
    (profile "tunnel") exactly when a token is set. `tls`: a certificate for the gate's HTTPS door, "off", or None
    (unchanged). `saved` is called between writing and restarting: the restart also restarts the web service that waits
    for the answer."""
    if not isinstance(values, dict) or not (values or tls) or any(key not in SETTING_KEYS for key in values):
        raise Failed("bad_value")
    changes = {key: (str(value).strip() or None) for key, value in values.items()}
    if tls is not None:
        changes.update(apply_tls(paths, tls))
    merge_env(paths.app / ".env", changes)
    env = read_env(paths.app / ".env")
    profiles = [p for p in env.get("COMPOSE_PROFILES", "").split(",") if p and p != "tunnel"]
    if env.get("TUNNEL_TOKEN"):
        profiles.append("tunnel")
    merge_env(paths.app / ".env", {"COMPOSE_PROFILES": ",".join(profiles) or None})
    saved()
    if not env.get("TUNNEL_TOKEN"):
        compose(paths, "rm", "-sf", "tunnel")
    compose(paths, "up", "-d", "--no-build")
    if tls is not None:
        compose(paths, "up", "-d", "--no-build", "--force-recreate", "gate")   # a new certificate on the same port too
    return {"saved": sorted(values)}


# --- update --------------------------------------------------------------------------------------------------------
# Only from a public Git address over https (from .env, written by the installer; never from the page) and a plain
# branch name.
_SOURCE = re.compile(r"https://[A-Za-z0-9.-]+(:\d+)?/[A-Za-z0-9._~/-]+")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
LOG_LINES = 40   # the end of the steps' output goes back with a failure: the owner can pass it on


def installed_version(paths: Paths, app: Path | None = None) -> str:
    """The commit the installed code is at (deploy/steps/30-code.sh writes web/app/VERSION), or ""."""
    try:
        return (app or paths.app).joinpath("web", "app", "VERSION").read_text().split()[0][:40]
    except (OSError, IndexError):
        return ""


def _steps(paths: Paths, source: Path, log: Path, timeout: int) -> int:
    """Run the steps of the version in `source` as an update of this hub (deploy/steps/run.sh), output into `log`."""
    env = {**os.environ, "MODE": "update", "HUB_DIR": str(paths.base), "SRC": str(source)}
    with open(log, "a") as out:
        try:
            return subprocess.run(["bash", str(source / "deploy" / "steps" / "run.sh")], env=env, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            out.write("\nhubctl: Zeit abgelaufen\n")
            return 124


def _tail(log: Path) -> list[str]:
    try:
        return [line[:300] for line in log.read_text(errors="replace").splitlines()[-LOG_LINES:]]
    except OSError:
        return []


def update(paths: Paths, timeout: int = 6000) -> dict:
    """Fetch the newest state of the hub's source (HUB_SOURCE, HUB_BRANCH in .env) and run its own steps as an update,
    as `update.sh` would: save the database, swap the code (the old one stays as app.old), add new settings, build,
    start. The gate shows the maintenance page while the services restart. When a step fails after the code was
    swapped, the old code goes back in place and its own steps build and start it again. Only for a hub installed with
    install.sh (its data lies outside the code folder)."""
    env = read_env(paths.app / ".env")
    source, branch = env.get("HUB_SOURCE", ""), env.get("HUB_BRANCH", "") or "main"
    if not env.get("HUB_DATA_HOST_DIR") or not _SOURCE.fullmatch(source) or not _BRANCH.fullmatch(branch):
        raise Failed("no_source")
    paths.results.mkdir(parents=True, exist_ok=True)
    log = paths.results / "update.log"
    log.write_text("")
    _give_web(log)
    fresh = paths.base / "update-src"
    shutil.rmtree(fresh, ignore_errors=True)
    try:
        fetched = subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", branch, "--", source, str(fresh)],
                                 capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise Failed("download")
    if fetched.returncode != 0:
        log.write_text((fetched.stderr or "")[-2000:])
        raise Failed("download")
    commit = subprocess.run(["git", "-C", str(fresh), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    before = installed_version(paths)
    if commit and commit == before:
        shutil.rmtree(fresh, ignore_errors=True)
        return {"commit": commit, "same": True}
    old = paths.app.with_name(paths.app.name + ".old")
    code = _steps(paths, fresh, log, timeout)
    shutil.rmtree(fresh, ignore_errors=True)
    if code == 0:
        return {"commit": commit, "before": before}
    if installed_version(paths) == commit and commit and old.is_dir():
        # The new code is in place but did not come up: back to the old one, built and started by its own steps.
        failed = paths.app.with_name(paths.app.name + ".failed")
        shutil.rmtree(failed, ignore_errors=True)
        os.rename(paths.app, failed)
        os.rename(old, paths.app)
        with open(log, "a") as out:
            out.write("\n== Zurück zur vorigen Version\n")
        back = _steps(paths, paths.app, log, timeout)
        raise Failed("rolled_back" if back == 0 else "rollback_failed")
    raise Failed("steps")


# --- the server joins the owner's network ----------------------------------------------------------------------------
TAILNET_SCRIPT = Path(__file__).with_name("tailnet.sh")
_TS_KEY = re.compile(r"[A-Za-z0-9_-]{16,200}")
_TS_SERVER = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?")
_TS_ADDRESS = re.compile(r"ADDRESS=(100\.[0-9.]{3,11})")
TS_OTHER_SETTINGS = 3      # deploy/tailnet.sh: Tailscale runs on the server with settings of its own


def join_tailnet(paths: Paths, key: str, server: str = "", run=subprocess.run) -> dict:
    """Run deploy/tailnet.sh on the server itself (this container shares its process space, nsenter enters its
    namespaces): it installs Tailscale where it is missing and joins with the short key. The key goes in a root-only
    file under the base folder (the same path on the server) and is gone afterwards. {"address"} or Failed."""
    if not _TS_KEY.fullmatch(key or "") or (server and not _TS_SERVER.fullmatch(server)):
        raise Failed("tailnet_bad")
    script = TAILNET_SCRIPT.read_text()
    paths.jobs.mkdir(parents=True, exist_ok=True)
    keyfile = paths.jobs / "tailnet.key"
    with os.fdopen(os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
        out.write(key)
    command = ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", "bash", "-c", script,
               "tailnet.sh", "--auth-key-file", str(keyfile)]
    if server:
        command += ["--login-server", server]
    try:
        done = run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise Failed("tailnet_timeout")
    finally:
        keyfile.unlink(missing_ok=True)
    found = _TS_ADDRESS.search(done.stdout or "")
    if done.returncode == 0 and found:
        return {"address": found.group(1)}
    print(f"hubctl: tailnet: {((done.stderr or '') + (done.stdout or '')).strip()[-600:]}", file=sys.stderr, flush=True)
    raise Failed("tailnet_settings" if done.returncode == TS_OTHER_SETTINGS else "tailnet_failed")


# --- one job -------------------------------------------------------------------------------------------------------
def run(paths: Paths, job_id: int) -> int:
    """Do the job `<work>/.hubctl/<id>.json` (written by the runner, deleted here at once: it may hold a key) and leave
    the result for the hub. The exit code says how it went."""
    payload_file = paths.jobs / f"{int(job_id)}.json"
    try:
        job = json.loads(payload_file.read_text())
    except (OSError, ValueError):
        write_result(paths, str(job_id), {"ok": False, "reason": "no_job"})
        return 1
    finally:
        payload_file.unlink(missing_ok=True)
    action, data = job.get("action"), job.get("payload") or {}
    try:
        if action == "backup":
            result = make_backup(paths, str(data.get("recipient", "")), config=data.get("config") is not False)
            if data.get("drive"):
                result["drive"] = copy_to_drive(paths, result["name"], str(data["drive"]))
        elif action == "drives":
            result = {"drives": list_drives(paths)}
            if data.get("path"):
                result["test"] = test_drive(paths, str(data["path"]))
        elif action == "restore-check":
            source = str(data.get("source") or "")
            if source:   # one of the server's own backups, by its name only
                if not BACKUP_NAME.fullmatch(source):
                    raise Failed("no_upload")
                result = check_restore(paths, str(data.get("identity", "")), paths.backups / source, keep=True)
            else:
                result = check_restore(paths, str(data.get("identity", "")), paths.data / "restore" / "upload.age")
        elif action == "restore-apply":
            result = apply_restore(paths)
            return 0   # the result is in the new data (jobs/restore.json); this job's database moved aside
        elif action in ("restart", "stop"):
            # Only the hub's own services, never the server (on a shared server or a VM the
            # server keeps running); the gate shows the maintenance page meanwhile. The answer comes first: the web
            # service that waits for it goes down too. After "stop" the hub starts again only on the server itself.
            write_result(paths, str(job_id), {"ok": True})
            compose(paths, action, *SERVICES)
            return 0
        elif action == "update":
            try:
                result = update(paths)
            except Failed as problem:
                write_result(paths, str(job_id), {"ok": False, "reason": str(problem),
                                                  "log": _tail(paths.results / "update.log")})
                return 1
        elif action == "tailnet":
            result = join_tailnet(paths, str(data.get("key") or ""), str(data.get("server") or ""))
        elif action == "settings":
            values = data.get("values") or {}
            apply_settings(paths, values, lambda: write_result(paths, str(job_id), {"ok": True, "saved": sorted(values)}),
                           tls=data.get("tls"))
            return 0
        else:
            raise Failed("unknown")
    except Failed as problem:
        reason = str(problem)
        if action == "restore-apply":
            write_result(paths, "restore", {"ok": False, "reason": reason, "at": time.time()})
        else:
            write_result(paths, str(job_id), {"ok": False, "reason": reason})
        return 1
    except Exception as problem:   # never without an answer (CLAUDE.md: background work always reports its end)
        print(f"hubctl: {action} broke: {type(problem).__name__}: {problem}", file=sys.stderr, flush=True)
        write_result(paths, "restore" if action == "restore-apply" else str(job_id), {"ok": False, "reason": "broke"})
        return 1
    write_result(paths, str(job_id), {"ok": True, **result})
    return 0


if __name__ == "__main__":
    sys.exit(run(Paths(), int(sys.argv[1])))
