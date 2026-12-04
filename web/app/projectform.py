"""The form of a project, one block for both windows that show it: "new project" on the start page and the name in the
top bar of a project. Fields (name, description) and the row of buttons (cancel, save, and the sign for the extra action:
import there, export here) are made here only, so the two windows can not drift apart."""
from . import i18n
from .icons import icon
from .layout import esc, fill
from .projects import MAX_DESCRIPTION, MAX_NAME

FIELDS = """<label>%t.project_name%<input name="name" required maxlength="%MAX_NAME%" autocomplete="off" value="%NAME%"></label>
<label>%t.project_description%<textarea name="description" maxlength="%MAX_DESCRIPTION%" rows="4"
  placeholder="%t.project_description_placeholder%">%DESCRIPTION%</textarea></label>"""

ACTIONS = """<div class="actions">
  <button type="button" data-close>%t.cancel%</button>
  <button class="primary" type="submit">%SAVE%</button>
  <button class="icon-btn" type="button" %SIGN_ATTRS% data-tip="%SIGN%" aria-label="%SIGN%">%SIGN_ICON%</button>
</div>"""


def fields(lang: str, name: str = "", description: str = "") -> str:
    return fill(FIELDS, lang, NAME=esc(name), DESCRIPTION=esc(description),
                MAX_NAME=str(MAX_NAME), MAX_DESCRIPTION=str(MAX_DESCRIPTION))


def actions(lang: str, save_key: str, sign_key: str, sign_icon: str, sign_attrs: str) -> str:
    """The button row: `save_key` and `sign_key` are texts of i18n.py, `sign_attrs` marks the sign for its script."""
    return fill(ACTIONS, lang, SAVE=esc(i18n.t(lang, save_key)), SIGN=esc(i18n.t(lang, sign_key)),
                SIGN_ICON=icon(sign_icon), SIGN_ATTRS=sign_attrs)
