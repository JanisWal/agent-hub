"""A whole project as one ZIP, and back: to move to another server, and to hand a project to a friend
as a file. Not encrypted: the user makes it at his own risk. Standard library only.

The ZIP (format "agent-hub-project", version 1):

    project.json     name, description, review focus
    files.json       the files, folders and links: kind, folder path, label, address, `n`, size, sha256
    files/<n>        the bytes of a file (n counts in the export, never the number on the server)
    board.json       open, proposed and finished items with their context (not the trash)
    todos.json, checks.json
    chat.json        the archive of all questions and answers
    code/...         the main state of the code as plain files (no history)
    manifest.json    format, version, hub, counts, sha256 of every entry (written last)

Never in it: sign-ins, tokens, API keys, devices and their secrets, usage, sessions. Devices stay on their server.

Export (`export_stream`): built while it is sent, nothing whole in memory or on the disk. The code comes from the ZIP the
runner packed (exports.py), the only part that can read the repository.

Import (`receive`, `begin`, `run`): the ZIP comes from somebody else, so everything in it is hostile. A NEW project of
the importing user is made (new numbers; nothing in the ZIP names an owner, a number or a place on the disk). Every
name is checked, no links, no `..`, limits on the number and size of everything, the size and sha256 of each file must
match, every value is checked as when it is typed. The board arrives as it was (open stays open, a suggestion stays a
suggestion, finished stays finished; an item a task was working on is open again), and the chat is the manager chat
again, with its archive: a project moved from one hub to another is the same project. The code
goes to the runner (`pending_code`, `code_done`), which makes it the first commit of the project (runner/workspace.py).
What a foreign project's text says (RULES.md, the board) reaches the packages of the user's own AI: he trusts it like the
code of a repository somebody gave him.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import time
import unicodedata
import zipfile
from collections.abc import Iterator
from pathlib import Path

from . import agents, checks, db, files, projects, todos

FORMAT = "agent-hub-project"
VERSION = 1
MAX_ENTRIES = 200_000          # entries of the ZIP
MAX_JSON = 32 * 1024 ** 2      # one JSON entry, unpacked
MAX_DEPTH = 12                 # folders deep
MAX_CODE = 500 * 1024 ** 2     # the code, unpacked
MAX_CODE_FILES = 100_000
MAX_BOARD, MAX_CHAT = 2000, 50_000
CHUNK = 1024 ** 2
PACKED = set("zip gz tgz bz2 xz 7z rar jpg jpeg png gif webp avif heic heif mp3 m4a aac ogg opus flac mp4 m4v mov mkv webm"
             " avi pdf".split())


class ImportError_(Exception):
    """Why an import failed: `code` is bad_zip, bad_format, newer, unsafe, too_big, disk, busy, no_upload or failed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- export ----------------------------------------------------------------------------------------------------------
def _path_of(row: sqlite3.Row, folders: dict[int, sqlite3.Row]) -> str:
    names, seen, parent = [row["name"]], set(), row["parent_id"]
    while parent in folders and parent not in seen:
        seen.add(parent)
        names.append(folders[parent]["name"])
        parent = folders[parent]["parent_id"]
    return "/".join(names[::-1])


def _snapshot(user_id: int, project_id: int) -> dict | None:
    """Everything the ZIP says about the project, read at once; None if the project is not the user's."""
    with db.connect() as conn:
        project = conn.execute("SELECT name, description, review_focus FROM projects WHERE id = ? AND user_id = ?",
                               (project_id, user_id)).fetchone()
        if project is None:
            return None
        rows = conn.execute("SELECT * FROM files WHERE project_id = ? AND status = 'ready' ORDER BY id",
                            (project_id,)).fetchall()
        folders = {r["id"]: r for r in rows if r["is_folder"]}
        listed, stored = [], []
        for row in rows:
            path = _path_of(row, folders)
            if row["is_folder"]:
                listed.append({"kind": "folder", "path": path})
            elif row["url"] is not None:
                listed.append({"kind": "link", "path": path, "url": row["url"]})
            else:
                n = len(stored) + 1
                stored.append((n, row["id"]))
                listed.append({"kind": "file", "path": path, "label": row["category"], "n": n})
        return {
            "project": {"name": project["name"], "description": project["description"],
                        "review_focus": project["review_focus"]},
            "files": listed, "stored": stored,
            "board": [{"kind": r["kind"], "title": r["title"], "details": r["details"], "status": r["status"],
                       "source": r["source"], "created_at": r["created_at"]} for r in conn.execute(
                "SELECT * FROM board_items WHERE project_id = ? AND status != 'trash' ORDER BY kind, position, id",
                (project_id,))],
            "todos": [{"text": r["text"], "note": r["note"], "done": r["done_at"] is not None,
                       "created_at": r["created_at"]} for r in conn.execute(
                "SELECT * FROM todos WHERE project_id = ? ORDER BY id", (project_id,))],
            "checks": [{"text": r["text"], "cycle": r["cycle"], "days": r["days"], "last_done": r["last_done"]}
                       for r in conn.execute("SELECT * FROM checks WHERE project_id = ? ORDER BY id", (project_id,))],
            # the chat as it stands (answered questions of the manager chat) and its archive, in the order they were asked
            "chat": sorted([{"prompt": r["prompt"], "answer": r["answer"], "status": r["status"], "model": r["model"],
                             "effort": r["effort"], "created_at": r["created_at"], "answered_at": r["created_at"],
                             "archived": False}
                            for r in conn.execute("SELECT * FROM chat_messages WHERE project_id = ? AND user_id = ?"
                                                  " AND kind = 'chat' AND status IN ('done', 'failed') ORDER BY id",
                                                  (project_id, user_id))]
                           + [{"prompt": r["prompt"], "answer": r["answer"], "status": r["status"], "model": r["model"],
                               "effort": r["effort"], "created_at": r["created_at"], "answered_at": r["answered_at"],
                               "archived": True}
                              for r in conn.execute("SELECT * FROM chat_archive WHERE project_id = ? AND user_id = ?"
                                                    " ORDER BY id", (project_id, user_id))],
                           key=lambda entry: entry["created_at"]),
        }


# The file a person downloads: `<brand>-<project name>.hubproject`. A ZIP inside, but not called .zip: Safari on a Mac
# opens a .zip by itself and leaves a folder; the import takes either. Letters of other languages are written in plain
# ASCII (ä as ae, é as e) so no program, upload form or file system has a problem with the name.
FILE_PREFIX = "Hub"
FILE_EXTENSION = ".hubproject"
_SPELLED = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "æ": "ae", "Æ": "Ae", "œ": "oe",
            "Œ": "Oe", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ł": "l", "Ł": "L",
            "ı": "i", "ħ": "h"}


def file_slug(text: str, limit: int = 40, fallback: str = "Projekt") -> str:
    """A name made of letters and digits only, words joined by hyphens: "Küche & Bäder" gives "Kueche-Baeder"."""
    spelled = unicodedata.normalize("NFKD", "".join(_SPELLED.get(ch, ch) for ch in text))
    plain = "".join(ch for ch in spelled if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")[:limit].strip("-") or fallback


def download_name(user_id: int, project_id: int) -> str | None:
    """The file name of the project's export, None if the project is not the user's."""
    with db.connect() as conn:
        row = conn.execute("SELECT name FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
    return None if row is None else f"{FILE_PREFIX}-{file_slug(row['name'])}{FILE_EXTENSION}"


def export_stream(user_id: int, project_id: int, code_zip: Path | None = None) -> Iterator[bytes] | None:
    """The project's ZIP, made while it is sent. `code_zip`: the ZIP of the code from the runner (exports.py), or None.
    None if the project is not the user's."""
    data = _snapshot(user_id, project_id)
    if data is None:
        return None
    return _build(user_id, project_id, data, code_zip)


def _build(user_id: int, project_id: int, data: dict, code_zip: Path | None) -> Iterator[bytes]:
    sink = files._Sink()
    listed: dict[str, dict] = {}
    now = time.localtime()[:6]

    def put_json(archive, name: str, value) -> None:
        raw = json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8")
        archive.writestr(zipfile.ZipInfo(name, now), raw, compress_type=zipfile.ZIP_DEFLATED)
        listed[name] = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    def copy(archive, name: str, source, kind: str, mtime=None) -> Iterator[bytes]:
        digest, size = hashlib.sha256(), 0
        info = zipfile.ZipInfo(name, time.localtime(mtime)[:6] if mtime and mtime > 315532800 else now)
        info.compress_type = zipfile.ZIP_STORED if kind.lower() in PACKED else zipfile.ZIP_DEFLATED
        with archive.open(info, "w", force_zip64=True) as target:
            while block := source.read(CHUNK):
                digest.update(block)
                size += len(block)
                target.write(block)
                yield sink.take()
        listed[name] = {"size": size, "sha256": digest.hexdigest()}
        yield sink.take()

    skipped, code_files = 0, 0
    by_n = {e["n"]: e for e in data["files"] if e.get("n")}
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        put_json(archive, "project.json", data["project"])
        for n, file_id in data["stored"]:
            path = files.path_of(project_id, file_id)
            entry = by_n[n]
            if not path.is_file():                              # a row whose file is gone: left out, said so
                entry["n"], entry["missing"] = None, True
                skipped += 1
                continue
            with open(path, "rb") as source:
                yield from copy(archive, f"files/{n}", source, files.extension(entry["path"]), path.stat().st_mtime)
            entry["size"] = listed[f"files/{n}"]["size"]
            entry["sha256"] = listed[f"files/{n}"]["sha256"]
        put_json(archive, "files.json", data["files"])
        for name in ("board", "todos", "checks", "chat"):
            put_json(archive, f"{name}.json", data[name])
        yield sink.take()
        if code_zip is not None and code_zip.is_file():
            with zipfile.ZipFile(code_zip) as code:
                for info in code.infolist():
                    mode = info.external_attr >> 16
                    if info.is_dir() or not _safe(info.filename) or stat.S_ISLNK(mode) or _has_git(info.filename):
                        skipped += 0 if info.is_dir() else 1
                        continue
                    with code.open(info) as source:
                        yield from copy(archive, "code/" + info.filename, source, files.extension(info.filename))
                    code_files += 1
        manifest = {"format": FORMAT, "version": VERSION, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "counts": {"files": len(data["stored"]), "code_files": code_files, "board": len(data["board"]),
                               "chat": len(data["chat"]), "left_out": skipped},
                    "entries": listed}
        archive.writestr(zipfile.ZipInfo("manifest.json", now), json.dumps(manifest, indent=1).encode("utf-8"),
                         compress_type=zipfile.ZIP_DEFLATED)
    yield sink.take()


# --- import ----------------------------------------------------------------------------------------------------------
def _safe(name: str) -> bool:
    """A name inside the ZIP that stays inside it: relative, no `..`, no backslash, no control characters, no drive."""
    if not name or len(name) > 400 or name.startswith("/") or "\\" in name or any(ord(c) < 32 for c in name):
        return False
    if len(name) > 1 and name[1] == ":":
        return False
    return all(part not in ("", ".", "..") for part in name.rstrip("/").split("/"))


def _has_git(name: str) -> bool:
    return any(part.lower() == ".git" for part in name.split("/"))


def imports_dir() -> Path:
    """Next to the stored files (so the runner, which sees them read-only, can read the ZIP of an import); the name starts
    with a dot, files.remove_orphans touches only folders named by a project number."""
    return files.files_dir() / ".imports"


def _part(user_id: int) -> Path:
    return imports_dir() / f"u{int(user_id)}.part"


def receive(user_id: int, offset: int, piece: bytes, total: int) -> str:
    """The next piece of the ZIP a user uploads: "more", "done", or ValueError "offset" (start again), "size" (no room),
    "big" (more than said), "limit" (the owner's upload limit, files.MAX_REQUEST times 1000)."""
    folder = imports_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    part = _part(user_id)
    if offset == 0:
        part.unlink(missing_ok=True)
        for old in folder.glob(f"u{int(user_id)}.zip"):
            old.unlink(missing_ok=True)
        if total <= 0 or total > files.MAX_REQUEST * 1000:
            raise ValueError("limit")
        if shutil.disk_usage(folder).free < 3 * total + files.MIN_FREE:        # the ZIP, what it holds, room to spare
            raise ValueError("size")
    have = part.stat().st_size if part.exists() else 0
    if offset != have:
        raise ValueError("offset")
    if have + len(piece) > total:
        raise ValueError("big")
    with open(part, "ab") as out:
        out.write(piece)
    if have + len(piece) == total:
        os.replace(part, folder / f"u{int(user_id)}.zip")
        return "done"
    return "more"


def begin(user_id: int, now: int | None = None) -> int:
    """The uploaded ZIP becomes an import that `run` carries out. ImportError_ "no_upload" or "busy" (one at a time)."""
    now = int(now if now is not None else time.time())
    uploaded = imports_dir() / f"u{int(user_id)}.zip"
    if not uploaded.is_file():
        raise ImportError_("no_upload")
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM project_imports WHERE user_id = ? AND status IN ('queued', 'working', 'code')",
                        (user_id,)).fetchone():
            raise ImportError_("busy")
        import_id = conn.execute("INSERT INTO project_imports (user_id, status, created_at) VALUES (?, 'queued', ?)",
                                 (user_id, now)).lastrowid
    os.replace(uploaded, imports_dir() / f"{import_id}.zip")
    return import_id


def _set(import_id: int, status: str, reason: str = "", project_id: int | None = None) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE project_imports SET status = ?, reason = ?, project_id = COALESCE(?, project_id) WHERE id = ?",
                     (status, reason, project_id, import_id))


def run(import_id: int) -> None:
    """Carry out a queued import (in the background): the project with everything but its code, then the code is the
    runner's (status "code"), or the import is "ok". Whatever goes wrong: "failed" with a reason, nothing left behind."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM project_imports WHERE id = ? AND status = 'queued'", (import_id,)).fetchone()
        if row is None:
            return
        conn.execute("UPDATE project_imports SET status = 'working' WHERE id = ?", (import_id,))
    path = imports_dir() / f"{import_id}.zip"
    try:
        project_id, has_code = _import(row["user_id"], path, import_id)
    except ImportError_ as problem:
        _set(import_id, "failed", problem.code)
        path.unlink(missing_ok=True)
        return
    except Exception:                                                      # never without an end (CLAUDE.md)
        _set(import_id, "failed", "failed")
        path.unlink(missing_ok=True)
        return
    _set(import_id, "code" if has_code else "ok", "", project_id)
    if not has_code:
        path.unlink(missing_ok=True)


def state(user_id: int, import_id: int) -> dict | None:
    """{"state": queued|working|code|ok|failed, "reason", "project"} of the user's own import, else None."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM project_imports WHERE id = ? AND user_id = ?", (import_id, user_id)).fetchone()
    return None if row is None else {"state": row["status"], "reason": row["reason"], "project": row["project_id"]}


def _json(archive: zipfile.ZipFile, name: str, default=None):
    try:
        info = archive.getinfo(name)
    except KeyError:
        if default is None:
            raise ImportError_("bad_format")
        return default
    if info.file_size > MAX_JSON:
        raise ImportError_("too_big")
    try:
        return json.loads(archive.read(info).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, zipfile.BadZipFile):
        raise ImportError_("bad_format")


def _text(value, limit: int, default: str = "") -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else default


def _block(value, limit: int) -> str:
    return "".join(c for c in value if c >= " " or c in "\n\t")[:limit].strip() if isinstance(value, str) else ""


def _int(value, default: int | None = None) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2 ** 40 else default


def _check_names(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ImportError_("too_big")
    seen = set()
    for info in infos:
        if not _safe(info.filename) or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 0x1:
            raise ImportError_("unsafe")                                  # a path out, a link, an encrypted entry
        key = info.filename.lower()
        if key in seen:
            raise ImportError_("unsafe")
        seen.add(key)
    return infos


def code_entries(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The files of `code/` (checked by `_check_names` already): plain files, none under a `.git`, within the limits."""
    found = [i for i in archive.infolist() if i.filename.startswith("code/") and not i.is_dir()]
    if (len(found) > MAX_CODE_FILES or sum(i.file_size for i in found) > MAX_CODE
            or any(_has_git(i.filename) for i in found)):
        raise ImportError_("too_big" if len(found) > MAX_CODE_FILES or sum(i.file_size for i in found) > MAX_CODE
                           else "unsafe")
    return found


def _import(user_id: int, path: Path, import_id: int) -> tuple[int, bool]:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise ImportError_("bad_zip")
    with archive:
        _check_names(archive)
        manifest = _json(archive, "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or not isinstance(manifest.get("version"), int):
            raise ImportError_("bad_format")
        if manifest["version"] > VERSION:
            raise ImportError_("newer")
        listed = manifest.get("entries") if isinstance(manifest.get("entries"), dict) else {}
        meta = _json(archive, "project.json")
        entries = _json(archive, "files.json", [])
        board, todo_list, check_list, chat_list = (_json(archive, f"{n}.json", []) for n in ("board", "todos", "checks", "chat"))
        if not (isinstance(meta, dict) and all(isinstance(x, list) for x in (entries, board, todo_list, check_list, chat_list))):
            raise ImportError_("bad_format")
        stored = [e for e in entries if isinstance(e, dict) and e.get("kind") == "file" and e.get("n")]
        size = sum(_int(e.get("size"), 0) for e in stored)
        code = code_entries(archive)
        if files.free_bytes() - size - sum(i.file_size for i in code) < files.MIN_FREE:
            raise ImportError_("disk")
        name = _text(meta.get("name"), projects.MAX_NAME) or "Import"
        project = projects.create_project(user_id, name)
        try:
            _fill(user_id, project.id, archive, meta, entries, board, todo_list, check_list, chat_list, listed)
        except BaseException:
            projects.delete_project(user_id, project.id)                  # nothing of it stays
            raise
        return project.id, bool(code)


def _fill(user_id, project_id, archive, meta, entries, board, todo_list, check_list, chat_list, listed) -> None:
    """Everything but the code. Short transactions, one for each file: a big one must not hold up the whole hub."""
    now = int(time.time())
    with db.connect() as conn:
        conn.execute("UPDATE projects SET description = ?, review_focus = ? WHERE id = ?",
                     (_block(meta.get("description"), projects.MAX_DESCRIPTION),
                      agents.clean_focus(meta.get("review_focus") or "") if isinstance(meta.get("review_focus"), str) else "",
                      project_id))
    made: dict[tuple, int | None] = {(): None}

    def folder(parts: tuple) -> int | None:                                # the folder path, made as needed
        if parts in made:
            return made[parts]
        if len(parts) > MAX_DEPTH:
            raise ImportError_("unsafe")
        parent = folder(parts[:-1])
        with db.connect() as conn:
            made[parts] = files.make_folder(conn, project_id, parts[-1], parent, reuse=True).id
        return made[parts]

    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        parts = tuple(entry["path"].split("/"))
        if not parts or not all(p.strip() for p in parts):
            raise ImportError_("unsafe")
        kind = entry.get("kind")
        try:
            if kind == "folder":
                folder(parts)
            elif kind == "link":
                parent = folder(parts[:-1])
                name, url = files._clean_name(parts[-1]), files._clean_url(str(entry.get("url") or ""))
                with db.connect() as conn:
                    taken = files._names_in(conn, project_id, parent)
                    conn.execute("INSERT INTO files (project_id, name, category, size, url, status, created_at, parent_id)"
                                 " VALUES (?, ?, 'links', 0, ?, 'ready', ?, ?)",
                                 (project_id, files._free_name(name, taken) if name.lower() in taken else name, url,
                                  now, parent))
            elif kind == "file" and entry.get("n"):
                _file(project_id, archive, entry, parts, folder(parts[:-1]), listed, now)
        except files.FileError:
            raise ImportError_("unsafe")
    with db.connect() as conn:
        for kind in ("bug", "minor", "major"):                              # the board, as it was
            for position, item in enumerate(i for i in board[:MAX_BOARD] if isinstance(i, dict) and i.get("kind") == kind):
                title = _text(item.get("title"), 200)
                status = {"open": "open", "working": "open", "proposed": "proposed", "archived": "archived"}.get(item.get("status"), "open")
                source = item.get("source") if item.get("source") in ("user", "agent", "manager") else "user"
                if title:
                    conn.execute("INSERT INTO board_items (project_id, kind, title, source, status, position, created_at,"
                                 " details, held) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
                                 (project_id, kind, title, source, status, position, _int(item.get("created_at"), now) or now,
                                  _block(item.get("details"), 4000)))
        for entry in todo_list[:todos.MAX_PER_PROJECT]:
            text = _text(entry.get("text"), todos.MAX_TEXT) if isinstance(entry, dict) else ""
            if text:
                stamp = _int(entry.get("created_at"), now) or now
                conn.execute("INSERT INTO todos (project_id, text, note, source, created_at, done_at) VALUES (?, ?, ?, 'user', ?, ?)",
                             (project_id, text, _block(entry.get("note"), todos.MAX_NOTE), stamp,
                              stamp if entry.get("done") is True else None))
        for entry in check_list[:checks.MAX_PER_PROJECT]:
            try:
                text, cycle, days = checks._clean(str(entry.get("text") or ""), str(entry.get("cycle") or ""),
                                                  str(entry.get("days") or checks.ALL_DAYS))
            except (ValueError, AttributeError):
                continue
            conn.execute("INSERT INTO checks (project_id, text, cycle, days, last_done, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (project_id, text, cycle, days, _int(entry.get("last_done")), now))
        for entry in chat_list[:MAX_CHAT]:
            if not isinstance(entry, dict) or not isinstance(entry.get("prompt"), str):
                continue
            stamp = _int(entry.get("created_at"), now) or now
            values = (user_id, project_id, _block(entry["prompt"], 8000), _block(entry.get("answer"), 20000),
                      "failed" if entry.get("status") == "failed" else "done", _text(entry.get("model"), 100),
                      _text(entry.get("effort"), 20), stamp)
            if entry.get("archived") is False:                               # a visible answer of the manager chat
                conn.execute("INSERT INTO chat_messages (user_id, project_id, prompt, answer, status, model, effort,"
                             " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)
            else:                                                            # an older file, or an archived one
                conn.execute("INSERT INTO chat_archive (user_id, project_id, prompt, answer, status, model, effort,"
                             " created_at, answered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             values + (_int(entry.get("answered_at"), stamp) or stamp,))


def _file(project_id, archive, entry, parts, parent, listed, now) -> None:
    n = entry["n"]
    if not isinstance(n, int) or isinstance(n, bool):
        raise ImportError_("bad_format")
    member = f"files/{n}"
    try:
        info = archive.getinfo(member)
    except KeyError:
        raise ImportError_("bad_zip")
    want = listed.get(member) if isinstance(listed.get(member), dict) else {}
    if _int(entry.get("size")) is not None and info.file_size != entry["size"]:
        raise ImportError_("bad_zip")
    digest, size = hashlib.sha256(), 0

    def pieces():
        nonlocal size
        with archive.open(info) as source:
            while block := source.read(CHUNK):
                digest.update(block)
                size += len(block)
                if size > info.file_size:                                    # more than the header said: a bomb
                    raise ImportError_("bad_zip")
                yield block

    files.add_stored(project_id, parts[-1], str(entry.get("label") or ""), parent, pieces(), now)
    expected = entry.get("sha256") or want.get("sha256")
    if size != info.file_size or (isinstance(expected, str) and expected != digest.hexdigest()):
        raise ImportError_("bad_zip")


# --- the code: the runner's part -------------------------------------------------------------------------------------
def pending_code() -> list[dict]:
    """Runner: imports whose ZIP has code to commit, as {id, project_id}."""
    with db.connect() as conn:
        return [{"id": r["id"], "project_id": r["project_id"]} for r in conn.execute(
            "SELECT id, project_id FROM project_imports WHERE status = 'code' ORDER BY id")]


def code_done(import_id: int, ok: bool) -> bool:
    """Runner: the code is the first commit of the project (or could not be made). False if it is not waiting."""
    with db.connect() as conn:
        found = conn.execute("UPDATE project_imports SET status = ?, reason = ? WHERE id = ? AND status = 'code'",
                             ("ok" if ok else "failed", "" if ok else "code", import_id)).rowcount == 1
    if found:
        (imports_dir() / f"{int(import_id)}.zip").unlink(missing_ok=True)
    return found


def sweep(now: int | None = None) -> None:
    """An import that stands still for an hour ends (the server restarted, the runner is away); its ZIP goes. Old
    results go after a day."""
    now = int(now if now is not None else time.time())
    with db.connect() as conn:
        conn.execute("UPDATE project_imports SET status = 'failed', reason = CASE status WHEN 'code' THEN 'code' ELSE 'failed' END"
                     " WHERE status IN ('queued', 'working', 'code') AND created_at < ?", (now - 3600,))
        conn.execute("DELETE FROM project_imports WHERE created_at < ?", (now - 86400,))
        keep = {str(r[0]) for r in conn.execute("SELECT id FROM project_imports WHERE status IN ('queued', 'working', 'code')")}
        users_waiting = {f"u{r[0]}" for r in conn.execute("SELECT id FROM users")}
    folder = imports_dir()
    if folder.is_dir():
        for item in folder.iterdir():
            if item.suffix == ".zip" and item.stem.isdigit() and item.stem not in keep:
                item.unlink(missing_ok=True)
            elif item.suffix in (".zip", ".part") and item.stem not in users_waiting and not item.stem.isdigit():
                item.unlink(missing_ok=True)                              # of an account that is gone
