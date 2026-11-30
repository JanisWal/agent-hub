"""HTML of the account page (Janis, 18.11.2026): everything about one's own account in one place, for every user.
Name and language, whether requests from the manager chat start at once, the password, the colour mode for red-green
weakness (a placeholder) and deleting the account.
It uses the rows of the system block (system.css), so it looks like the administration page; no "i" (all of it is
plain). How the page is laid out is to be talked over again (Janis, 18.11.2026)."""
from html import escape as esc

from . import i18n
from .icons import icon
from .layout import fill
from .users import User

ACCOUNT = """<div class="admin-wrap one acc-wrap">
  <a class="link back" href="/" data-back-last>%t.back%</a>
  <h1 class="admin-title">%t.account_title%</h1>
  <section class="sys-wrap" data-network="%t.err_network%">
    <div class="sys-list glass">
      <form class="sys-row acc-profile" method="post" action="/settings" novalidate
            data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
        <div class="sys-fields">
          <label class="setting sys-field">
            <span class="setting-label">%t.display_name%</span>
            <input name="display_name" maxlength="40" value="%NAME_VALUE%" placeholder="%NAME_SHOWN%" autocomplete="nickname">
          </label>
          <label class="setting has-select sys-field">
            <span class="setting-label">%t.language%</span>
            <select name="language">
              <option value="de" %DE%>Deutsch</option>
              <option value="en" %EN%>English</option>
            </select>%CHEVRON%
          </label>
        </div>
      </form>
      <div class="sys-row acc-chat" data-url="/account/chat-start">
        <span class="acc-chat-label">%t.account_chat_start%</span>
        <div class="seg acc-seg" role="tablist" aria-label="%t.account_chat_start%" style="--seg-n:2">
          <span class="seg-thumb" aria-hidden="true"></span>
          <button type="button" role="tab" data-seg data-value="1" aria-selected="%CHAT_NOW%">%t.account_chat_now%</button>
          <button type="button" role="tab" data-seg data-value="0" aria-selected="%CHAT_ASK%">%t.account_chat_ask%</button>
        </div>
        <p class="error acc-chat-error" role="alert" hidden>%t.err_network%</p>
      </div>
      <form class="sys-row sys-action" method="get" action="/password">
        <button type="submit" class="sys-btn">%t.change_password%</button>
      </form>
      <div class="sys-row sys-action">
        <button type="button" class="sys-btn" disabled>%t.account_colors%</button>
      </div>
      %DELETE%
    </div>
  </section>
</div>
<dialog class="dialog danger" id="account-delete-dialog">
  <form novalidate data-url="/account/delete" data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
    <h2>%t.account_delete_title%</h2>
    <p class="muted">%t.account_delete_text%</p>
    <label>%t.your_password%<input type="password" name="confirm" required autocomplete="current-password"></label>
    <p class="error" role="alert" data-error hidden></p>
    <div class="actions">
      <button type="button" data-close autofocus>%t.cancel%</button>
      <button class="danger-btn" type="submit">%t.account_delete%</button>
    </div>
  </form>
</dialog>"""


# The owner can not delete the account until he hands the role on (users.delete_self): he does not get the row at all
# (Janis, 18.11.2026: no "i" on this page, so no greyed-out button that would need one).
DELETE_ROW = """<div class="sys-row sys-action">
        <button type="button" class="sys-btn danger-btn" data-account-delete>%LABEL%</button>
      </div>"""


def render(user: User) -> str:
    """Body of /account."""
    lang = user.language
    t = lambda key: i18n.t(lang, key)   # noqa: E731
    owner = user.role == "owner"
    return fill(
        ACCOUNT, lang,
        NAME_VALUE=esc(user.display_name or ""), NAME_SHOWN=esc(user.name),
        DE="selected" if lang == "de" else "", EN="selected" if lang == "en" else "",
        CHEVRON=icon("chevron_down"),
        CHAT_NOW="true" if user.chat_autostart else "false", CHAT_ASK="false" if user.chat_autostart else "true",
        DELETE="" if owner else DELETE_ROW.replace("%LABEL%", esc(t("account_delete"))),
    )
