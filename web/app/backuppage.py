"""HTML of the backup (27.11.2026, new window 29.11.2026): schedule, extra drive, "back up now", the list, the recovery
key, and putting a backup back.

The window of the administration (Janis, 29.11.2026): one column, what is used most at the top. A group of rows (the
regular backup as one capsule of hour, minute and weekdays; the extra drive; back up now with its content), the backups
with their two buttons, the recovery key folded away at the bottom. Putting a backup back is a second view of the same
window. One kind of control throughout: capsules for choices, the hub's glass buttons for actions, no links, no ticks.
The set-up assistant (setuppage.py) uses the key, the schedule, "back up now" and the restore part on its own pages.
static/backup.js drives them; every text comes from here.
"""
import datetime
from html import escape as esc

from . import backups, hostjobs, i18n
from .icons import icon
from .layout import fill
from .serversettings import CHOICES
from .ui import copy_button, fold, info_dot


def size_text(lang: str, size: int) -> str:
    """Bytes as the page shows them: "820 KB", "3,4 MB", "1,2 GB"."""
    for unit, step in (("GB", 1e9), ("MB", 1e6)):
        if size >= step:
            text = f"{size / step:.1f}"
            return (text.replace(".", ",") if lang == "de" else text) + " " + unit
    return f"{max(1, round(size / 1000))} KB"


def _date(lang: str, stamp: int) -> str:
    when = datetime.datetime.fromtimestamp(stamp)
    return when.strftime("%d.%m.%Y" if lang == "de" else "%Y-%m-%d")


def _day(lang: str, iso: str) -> str:
    return ".".join(reversed(iso.split("-"))) if lang == "de" else iso


def _row(label: str, control: str, info: str = "", css: str = "") -> str:
    """One row of a group: the name on the left (with its "i"), the control on the right; below each other when narrow."""
    return (f'<div class="bk-row{" " + css if css else ""}"><span class="bk-label">{esc(label)}{info}</span>'
            f'<div class="bk-control">{control}</div></div>')


def _select(name: str, label: str, options: list[tuple[str, str]], chosen: str, attrs: str = "") -> str:
    """One choice in a capsule: our own drop-down (core.js `.has-select`)."""
    items = "".join(f'<option value="{esc(value)}"{" selected" if value == chosen else ""}>{esc(text)}</option>'
                    for value, text in options)
    return (f'<label class="has-select"><select name="{name}" aria-label="{esc(label)}"{attrs}>{items}</select>'
            f'{icon("chevron_down")}</label>')


def days_text(lang: str, days: int) -> str:
    """The weekdays as the capsule shows them: "Täglich", "Nie", "Mo–Fr" (three or more in a row) or "Mo, Mi, Fr".
    backup.js has the same rule."""
    if days == backups.EVERY_DAY:
        return i18n.t(lang, "bk_days_all")
    if not days:
        return i18n.t(lang, "bk_days_none")
    parts, n = [], 0
    while n < 7:
        if days >> n & 1:
            end = n
            while end + 1 < 7 and days >> end + 1 & 1:
                end += 1
            short = lambda k: i18n.t(lang, f"bk_dshort_{k}")   # noqa: E731
            parts += [f"{short(n)}–{short(end)}"] if end - n >= 2 else [short(k) for k in range(n, end + 1)]
            n = end + 1
        else:
            n += 1
    return ", ".join(parts)


# --- the regular backup: one capsule of hour, minute and weekdays -------------------------------------------------
def plan_part(lang: str) -> str:
    """The schedule, saved as soon as a part of it changes (backup.js): hour, minute (quarter hours) and the weekdays
    as a menu of ticks in the look of the drop-downs (all ticked: every day). Three short lists instead of one long
    one; the minutes without a colon (Janis, 29.11.2026)."""
    hour, minute, days = backups.schedule()
    t = lambda key: i18n.t(lang, key)   # noqa: E731
    hours = _select("hour", t("bk_hour"), [(str(h), f"{h:02d}") for h in CHOICES["backup_hour"]], str(hour))
    minutes = _select("minute", t("bk_minute"), [(str(m), f"{m:02d}") for m in CHOICES["backup_minute"]], str(minute))
    items = "".join(f'<li class="select-option" role="menuitemcheckbox" data-day="{n}" '
                    f'aria-checked="{"true" if days >> n & 1 else "false"}">{esc(t(f"bk_day_{n}"))}</li>' for n in range(7))
    shorts = ",".join(t(f"bk_dshort_{n}") for n in range(7))
    weekdays = (f'<div class="bk-days" data-days="{days}" data-all="{esc(t("bk_days_all"))}" '
                f'data-none="{esc(t("bk_days_none"))}" data-short="{esc(shorts)}">'
                f'<button type="button" class="capsule-btn" aria-haspopup="true" aria-expanded="false" '
                f'aria-label="{esc(t("bk_days"))}"><span data-days-text>{esc(days_text(lang, days))}</span>'
                f'{icon("chevron_down")}</button><ul class="select-menu" role="menu">{items}</ul></div>')
    return f'<div class="capsule" data-backup-plan data-url="/backup/plan">{hours}{minutes}{weekdays}</div>'


# --- back up now ---------------------------------------------------------------------------------------------------
NOW = """<div class="bk-now" data-backup-now data-url="/backup/now" data-state="/backup/state" data-active="%ACTIVE%"
     data-running="%t.bk_running%" data-failed="%t.bk_failed%">
  <div class="capsule">%KIND%</div>
  <button type="button" data-backup-start>%t.bk_now_do%</button>
</div>"""


def now_part(lang: str) -> str:
    """ "Back up now" with its content; a backup that runs already (also the regular one) shows at once and is
    followed (backup.js)."""
    kind = _select("kind", i18n.t(lang, "bk_kind"), [("all", i18n.t(lang, "bk_kind_all")),
                                                     ("data", i18n.t(lang, "bk_kind_data"))], "all", " data-backup-kind")
    return fill(NOW, lang, KIND=kind,
                ACTIVE="1" if hostjobs.state(action="backup")["state"] in ("waiting", "running") else "")


def note() -> str:
    """The line under the rows where a backup or the drive says how it went."""
    return '<p class="bk-note" role="status" data-backup-note hidden></p>'


def job_text(lang: str) -> dict:
    """The newest backup job for the page: {"state", "text"}."""
    job = hostjobs.state(action="backup")
    if job["state"] in ("waiting", "running"):
        return {"state": "running", "text": i18n.t(lang, "bk_running")}
    if job["state"] == "ok":
        size = size_text(lang, int(job["detail"].get("size", 0)))
        key = {"ok": "bk_ok_drive", None: "bk_ok"}.get(job["detail"].get("drive"), "bk_ok_no_drive")
        return {"state": "ok", "text": i18n.t(lang, key, size=size)}
    if job["state"] == "failed":
        reason = job["detail"].get("reason")
        return {"state": "failed", "text": i18n.t(lang, "bk_failed_no_key" if reason == "no_key" else "bk_failed")}
    return {"state": "none", "text": ""}


# --- the extra drive ----------------------------------------------------------------------------------------------
# The commands of the guide (fixed, never from a request); one copy box each (CLAUDE.md: a command is copied with a
# click). The texts say what each does.
GUIDE = (("bk_guide_1", ()), ("bk_guide_2", ("lsblk -f",)), ("bk_guide_3", ("sudo mkdir -p /mnt/backup",)),
         ("bk_guide_4", ("echo 'UUID=<UUID> /mnt/backup exfat defaults,nofail 0 0' | sudo tee -a /etc/fstab",)),
         ("bk_guide_5", ("sudo mount -a",)),
         ("bk_guide_6", ("sudo apt-get install -y cifs-utils && sudo mkdir -p /mnt/nas",
                         "printf 'username=<USER>\\npassword=<PASSWORD>\\n' | sudo tee /etc/nas-login > /dev/null && sudo chmod 600 /etc/nas-login",
                         "echo '//<NAS>/<SHARE> /mnt/nas cifs credentials=/etc/nas-login,nofail,_netdev 0 0' | sudo tee -a /etc/fstab && sudo mount -a")),
         ("bk_guide_7", ("sudo apt-get install -y nfs-common && sudo mkdir -p /mnt/nas",
                         "echo '<NAS>:/<PATH> /mnt/nas nfs defaults,nofail,_netdev 0 0' | sudo tee -a /etc/fstab && sudo mount -a")),
         ("bk_guide_8", ("sudo umount /mnt/backup",)))


def drive_options(lang: str, drives: list[dict] | None = None) -> list[tuple[str, str]]:
    """The choices of the drive: none, the drives the server has mounted, and the chosen one when it is not among them.
    `drives` None: not asked yet (the window asks when it opens, backup.js), the chosen one shows its path only."""
    chosen = backups.drive()
    options = [("", i18n.t(lang, "bk_drive_none"))]
    for drive in drives or []:
        options.append((drive["path"], i18n.t(lang, "bk_drive_option", path=drive["path"],
                                               free=size_text(lang, int(drive.get("free", 0))))))
    if chosen and all(value != chosen for value, _ in options):
        options.append((chosen, chosen if drives is None else i18n.t(lang, "bk_drive_absent", path=chosen)))
    return options


def guide(lang: str) -> str:
    items = []
    for key, commands in GUIDE:
        boxes = "".join(f'<div class="copy-box bk-command"><code data-copy-text>{esc(command)}</code>'
                        f'{copy_button(lang)}</div>' for command in commands)
        items.append(f"<li>{esc(i18n.t(lang, key))}{boxes}</li>")
    return fold(i18n.t(lang, "bk_guide"), f'<ol>{"".join(items)}</ol>', "bk-fold")


# --- the backups there are ----------------------------------------------------------------------------------------
def list_rows(lang: str, owner: bool = False) -> str:
    """The backups: the newest one, the others folded into the same card below it (Janis, 29.11.2026). Each with when,
    content and size, "download" and, for the owner, "restore" (put it back without downloading)."""
    found = backups.listing()
    if not found:
        return f'<ul class="bk-group"><li class="bk-empty">{esc(i18n.t(lang, "bk_list_empty"))}</li></ul>'
    rows = _items(lang, found[:12], owner)
    if len(rows) == 1:
        return f'<ul class="bk-group">{rows[0]}</ul>'
    # The card of the newest grows: its last row folds the others open in the same card (Janis, 29.11.2026).
    more = fold(i18n.t(lang, "bk_more", n=len(rows) - 1), f'<ul class="bk-more">{"".join(rows[1:])}</ul>', "bk-more-fold")
    return f'<ul class="bk-group">{rows[0]}<li class="bk-more-row">{more}</li></ul>'


def _items(lang: str, found: list[dict], owner: bool) -> list[str]:
    rows = []
    for item in found:
        kind = i18n.t(lang, "bk_kind_all" if item["config"] else "bk_kind_data")
        name = esc(item["name"])
        restore = (f'<button type="button" data-backup-restore="{name}">{esc(i18n.t(lang, "bk_restore"))}</button>'
                   if owner else "")
        rows.append(f'<li class="bk-item"><div class="bk-item-text"><span class="bk-when">'
                    f'{esc(_day(lang, item["date"]))} {esc(item["time"])}</span><span class="bk-meta">'
                    f'{esc(kind)} · {esc(size_text(lang, item["size"]))}</span></div><div class="bk-item-actions">'
                    f'<button type="button" data-backup-get="{name}">{esc(i18n.t(lang, "bk_download"))}</button>'
                    f'{restore}</div></li>')
    return rows


DOWNLOAD = """<div class="bk-download" data-download hidden data-url="/backup/download" data-failed="%t.setup_failed%">
  <p class="muted">%t.bk_download_text%</p>
  <label>%t.your_password%<input type="password" name="confirm" autocomplete="current-password" data-download-password></label>
  <p class="error" role="alert" data-download-error hidden></p>
  <div class="actions">
    <button type="button" data-download-cancel>%t.cancel%</button>
    <button class="primary" type="button" data-download-go>%t.bk_download%</button>
  </div>
</div>"""


# --- the recovery key ---------------------------------------------------------------------------------------------
KEY = """<div class="bk-key" data-backup-key data-url="/backup/key" data-failed="%t.setup_failed%">
  <div data-step="ask">
    <p class="muted" data-key-state>%STATE%</p>
    %PASSWORD%
    <p class="error" role="alert" data-error hidden></p>
    <button class="%BUTTON_CLASS%" type="button" data-key-make>%BUTTON%</button>
  </div>
  <div data-step="show" hidden>
    <p class="muted">%t.bk_key_show%</p>
    <div class="copy-box bk-key-box"><code data-copy-text data-key-text></code>%COPY%</div>
    <button type="button" data-key-file>%t.bk_key_file%</button>
    %SAVED%
  </div>
</div>"""


def key_part(lang: str, setup: bool = False) -> str:
    """The recovery key: its state and a button to make one. Replacing a key needs the owner's password (older
    backups then need the old key); the first one in the set-up does not. In the set-up "go on" waits for the tick
    "I have put the key away"; the window of the administration has no such step."""
    made = backups.key_made_at()
    t = lambda key, **kw: i18n.t(lang, key, **kw)   # noqa: E731
    state = f'{t("bk_key_made", date=_date(lang, made))} {t("bk_key_replace_hint")}' if made else t("bk_key_none")
    password = "" if not made else (   # shown only after the first click on "new key" (backup.js)
        f'<label hidden data-key-ask>{esc(t("your_password"))}<input type="password" name="confirm" '
        f'autocomplete="current-password" data-key-password></label>')
    saved = (f'<label class="bk-check"><input type="checkbox" data-key-saved> <span>{esc(t("bk_key_saved"))}</span></label>'
             if setup else "")
    return fill(KEY, lang, STATE=esc(state), PASSWORD=password, COPY=copy_button(lang), SAVED=saved,
                BUTTON=esc(t("bk_key_replace" if made else "bk_key_create")),
                BUTTON_CLASS="primary" if setup or not made else "")


# --- putting a backup back ----------------------------------------------------------------------------------------
RESTORE = """<div class="restore" data-restore data-owner="%OWNER%" data-base="/restore"
     data-uploading="%t.rs_uploading%" data-failed="%t.setup_failed%" data-err-wrong_key="%t.rs_err_wrong_key%"
     data-err-bad_key="%t.rs_err_bad_key%" data-err-damaged="%t.rs_err_damaged%" data-err-old="%t.rs_err_old%"
     data-err-size="%t.rs_err_size%" data-err-apply="%t.rs_err_apply%" data-err-newer="%t.rs_newer%"
     data-err-busy="%t.bk_busy%" data-de="%DE%" data-replace-all="%t.rs_replace_all%" data-replace-data="%t.rs_replace_data%">
  <div data-step="pick">
    <p class="muted">%t.rs_text%</p>
    <input type="file" accept=".age" hidden data-restore-file>
    <button class="primary" type="button" data-restore-pick>%t.rs_pick%</button>
    <div class="rs-progress" hidden data-restore-progress><div class="rs-bar"><i></i></div><p class="muted" data-restore-count></p></div>
  </div>
  <div data-step="key" hidden>
    <p class="muted">%t.rs_key_text%</p>
    <textarea class="field-text rs-key" name="key" rows="3" spellcheck="false" autocomplete="off"
              placeholder="AGE-SECRET-KEY-1…" data-restore-key></textarea>
    <input type="file" accept=".txt,text/plain" hidden data-restore-keyfile>
    <p class="error" role="alert" data-error hidden></p>
    <div class="actions">
      <button type="button" data-restore-keypick>%t.rs_key_file%</button>
      <button type="button" data-restore-cancel>%t.cancel%</button>
      <button class="primary" type="button" data-restore-check>%t.rs_check%</button>
    </div>
  </div>
  <div data-step="checking" hidden>
    <p class="muted" role="status">%t.rs_checking%<span class="loading-dots" aria-hidden="true"><i></i><i></i><i></i></span></p>
  </div>
  <div data-step="summary" hidden>
    <h3 class="rs-head">%t.rs_found%</h3>
    <dl class="rs-facts">
      <dt>%t.rs_kind%</dt><dd data-fact="kind"></dd>
      <dt>%t.rs_created%</dt><dd data-fact="created"></dd>
      <dt>%t.rs_owner%</dt><dd data-fact="owner"></dd>
      <dt>%t.rs_accounts%</dt><dd data-fact="users"></dd>
      <dt>%t.rs_projects%</dt><dd data-fact="projects"></dd>
      <dt>%t.rs_files%</dt><dd data-fact="files"></dd>
      <dt>%t.rs_size%</dt><dd data-fact="size"></dd>
    </dl>
    <p class="muted rs-warn" data-restore-replace></p>
    <p class="muted rs-warn" data-restore-tunnel hidden>%t.rs_tunnel_warn%</p>
    %PASSWORD%
    <p class="error" role="alert" data-error hidden></p>
    <div class="actions">
      <button type="button" data-restore-cancel>%t.cancel%</button>
      <button class="danger-btn" type="button" data-restore-apply>%t.rs_apply%</button>
    </div>
  </div>
  <div data-step="applying" hidden>
    <p class="muted" role="status">%t.rs_applying%<span class="loading-dots" aria-hidden="true"><i></i><i></i><i></i></span></p>
  </div>
  <div data-step="done" hidden>
    <p class="muted">%t.rs_done%</p>
    <a class="primary" href="/login">%t.rs_login%</a>
  </div>
  <div data-step="failed" hidden>
    <p class="error" role="alert" data-restore-why></p>
    <button class="primary" type="button" data-restore-again>%t.rs_again%</button>
  </div>
</div>"""


def restore_part(lang: str, owner: bool) -> str:
    """Putting a backup back. In the administration the owner confirms with his password; in the set-up there is no
    account yet. What it replaces depends on the content the check found (backup.js shows the fitting text)."""
    password = "" if not owner else (
        f'<label>{esc(i18n.t(lang, "your_password"))}<input type="password" name="confirm" '
        f'autocomplete="current-password" data-restore-password></label>')
    return fill(RESTORE, lang, OWNER="1" if owner else "0", PASSWORD=password, DE="1" if lang == "de" else "0")


# --- the window of the administration -----------------------------------------------------------------------------
# The window keeps its head and foot; only the body between them scrolls (as the usage window: the glass edge and the
# scroll bar stay where they belong). The window itself takes the focus when it opens (system.js), never the first "i".
DIALOG = """<dialog class="dialog bk-dialog" id="backup-dialog" tabindex="-1">
  <div class="bk-view" data-bk-view="main">
    <h2>%t.bk_title%</h2>
    <div class="bk-body">
      <section class="bk-group">%ROWS%%NOTE%</section>
      %GUIDE%
      <div class="bk-head"><h3>%t.bk_list%</h3>%UPLOAD%</div>
      <div class="bk-list" id="backup-list" data-url="/backup/state">%LIST%</div>
      %DOWNLOAD%
      %KEY%
    </div>
    <div class="actions"><button type="button" data-close>%t.close%</button></div>
  </div>
  <div class="bk-view" data-bk-view="restore" hidden>
    <button type="button" class="bk-back" data-bk-back>%BACK_ICON%<span>%t.rs_back%</span></button>
    <h2>%t.rs_title%</h2>
    <div class="bk-body">%RESTORE%</div>
  </div>
</dialog>"""


def dialog(lang: str, owner: bool) -> str:
    """The whole backup in one window of the administration. The drive, the key and putting a backup back are the
    owner's; a superadmin sees the schedule, "back up now" and the list."""
    t = lambda key: i18n.t(lang, key)   # noqa: E731
    rows = _row(t("bk_plan"), plan_part(lang), info_dot(t("bk_plan"), t("bk_plan_info")))
    if owner:
        drive = (f'<div class="capsule" data-backup-drives data-url="/backup/drives" '
                 f'data-searching="{esc(t("bk_drive_searching"))}">'
                 f'{_select("drive", t("bk_drive"), drive_options(lang), backups.drive())}</div>')
        rows += _row(t("bk_drive"), drive, info_dot(t("bk_drive"), t("bk_drive_info")))
    rows += _row(t("bk_now"), now_part(lang), info_dot(t("bk_kind"), t("bk_kind_info")))
    key = fold(t("bk_key"), key_part(lang), "bk-fold") if owner else ""
    upload = f'<button type="button" data-backup-upload>{esc(t("bk_upload"))}</button>' if owner else ""
    return fill(DIALOG, lang, ROWS=rows, NOTE=note(), GUIDE=guide(lang) if owner else "", UPLOAD=upload,
                LIST=list_rows(lang, owner), DOWNLOAD=fill(DOWNLOAD, lang), KEY=key, BACK_ICON=icon("arrow_left"),
                RESTORE=restore_part(lang, True) if owner else "")


def setup_part(lang: str) -> str:
    """The backup step of the set-up: the key (first), the schedule and "back up now"."""
    t = lambda key: i18n.t(lang, key)   # noqa: E731
    rows = (_row(t("bk_plan"), plan_part(lang), info_dot(t("bk_plan"), t("bk_plan_info")))
            + _row(t("bk_now"), now_part(lang), info_dot(t("bk_kind"), t("bk_kind_info"))))
    return key_part(lang, setup=True) + f'<section class="bk-group">{rows}{note()}</section>'
