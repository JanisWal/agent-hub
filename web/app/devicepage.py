"""The devices of the Manager view (second round the same evening): the tile, the dialog for a new
device, the setup assistant and the device window.

- Tile: rows like the files (glass cards): a large pictogram (or the picture the user dropped on it), LED, name and
  kind; the three round glass buttons (shut down or switch on, restart, update) in the shared design of the small
  round controls (DESIGN.md 4). In a narrow tile they spread under the name.
- Setup assistant: one step at a time (back, next), opened after a new device and from the window, never by itself.
- Window: a sheet over the whole window like the file viewer. Left: the device (the three actions large, its state,
  the data as a quiet overview with a pencil to change it, access and connection in short, what the AI may ask for).
  Right: the segment slider of the file tile (shell, files, logs, log of the hub) and ONE "connect" with the
  password for shell, files and logs together.

Only markup with texts from i18n.py; behaviour in static/devices.js (tile), devwin.js (window), devsetup.js
(assistant). Nothing here holds a secret: the page only learns whether one is stored.
"""
from . import device_profiles, devices as devicestore, i18n, ui, vault
from .icons import icon
from .layout import esc, fill, static_url

FIELDS_NEW = """<label>%t.devices_name%<input name="name" required maxlength="%MAX_NAME%" autocomplete="off" placeholder="%t.devices_name_placeholder%"></label>
    <label class="setting has-select">
      <span class="setting-label">%t.devices_kind%</span>
      <select name="kind">%KINDS%</select>
      %CHEVRON%
    </label>
    <div class="dev-pair">
      <label>%t.devices_hostname%<input name="hostname" required maxlength="%MAX_HOSTNAME%" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="server.fritz.box"></label>
      <label>%t.devices_ip%<input name="ip" maxlength="%MAX_IP%" autocomplete="off" autocapitalize="off" spellcheck="false" inputmode="decimal" placeholder="192.168.178.20"></label>
    </div>
    <label>%t.devices_description%<textarea name="description" maxlength="%MAX_DESCRIPTION%" rows="3" autocomplete="off"></textarea></label>"""

DIALOGS = """<dialog class="dialog device-dialog" id="device-dialog" %ERRS%>
  <form method="post" action="" novalidate data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
    <h2>%t.devices_new%</h2>
    %FIELDS_NEW%
    <p class="error" role="alert" id="device-error" hidden></p>
    <div class="actions">
      <button type="button" data-close>%t.cancel%</button>
      <button class="primary" type="submit">%t.dev_create_setup%</button>
    </div>
  </form>
</dialog>
<dialog class="dialog danger" id="device-confirm" data-device="%t.devices_confirm_delete%" data-file="%t.dev_files_confirm%">
  <h2>%t.devices_confirm_delete%</h2>
  <div class="actions">
    <button type="button" data-close autofocus>%t.cancel%</button>
    <button class="danger-btn" type="button" id="device-confirm-yes">%t.yes%</button>
  </div>
</dialog>
<dialog class="dialog" id="device-pass">
  <form method="post" action="" novalidate data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
    <h2 id="device-pass-title">%t.dev_pass_title%</h2>
    <p class="muted" id="device-pass-text"></p>
    <label><span id="device-pass-label" data-own="%t.dev_pass_label%">%t.dev_pass_label%</span><input type="password" name="password" required autocomplete="current-password"></label>
    <p class="error" role="alert" id="device-pass-error" hidden></p>
    <div class="actions">
      <button type="button" data-close>%t.cancel%</button>
      <button class="primary" type="submit">%t.dev_pass_go%</button>
    </div>
  </form>
</dialog>

<dialog class="dialog device-wizard" id="device-wizard" aria-labelledby="wiz-title" %ERRS%
    data-step="%t.dev_wiz_step%" data-next="%t.dev_wiz_next%" data-finish="%t.dev_wiz_finish%"
    data-key-stored="%t.devices_key_stored%" data-connected="%t.dev_wiz_connected%" data-use-new="%t.dev_wiz_use_new%"
    data-comfort-running="%t.dev_comfort_running%" data-comfort-done="%t.dev_comfort_done%" data-comfort-failed="%t.dev_comfort_failed%" data-comfort-later="%t.dev_comfort_later%" data-comfort-nosudo="%t.dev_comfort_nosudo%" data-comfort-wrong="%t.dev_comfort_wrong%"
    data-host-auto="%t.dev_wiz_host_auto%" data-host-new="%t.dev_wiz_host_new%" data-host-changed="%t.dev_wiz_host_changed%"
    data-sudo-ok="%t.dev_sudo_ok%" data-sudo-no="%t.dev_sudo_no%"
    data-secure-note="%t.dev_secure_note%" data-plain-note="%t.dev_plain_note%" data-shell-closed="%t.dev_shell_closed%" data-pass-title="%t.dev_pass_title%"
    data-pass-text="%t.dev_wiz_shell_pass%" data-xterm="%XTERM%" data-xterm-fit="%XTERM_FIT%" data-xterm-unicode="%XTERM_UNICODE%" data-xterm-css="%XTERM_CSS%">
  <header class="wiz-head">
    <h2 id="wiz-title" tabindex="-1">%t.dev_setup%</h2>
    <button class="icon-button card-btn" type="button" data-close aria-label="%t.close%" data-tip="%t.close%">%CROSS%</button>
  </header>
  <div class="wiz-progress" aria-hidden="true"><ol class="wiz-dots" id="wiz-dots"></ol><span class="wiz-count" id="wiz-count"></span></div>
  <div class="wiz-body">
    <div class="wiz-main">
      <section class="wiz-step" data-step="system">
        <h3>%t.dev_wiz_system%</h3>
        <p class="wiz-text">%t.dev_wiz_system_text%</p>
        <label class="setting has-select">
          <span class="setting-label">%t.dev_system%</span>
          <select id="wiz-family">%FAMILIES%</select>
          %CHEVRON%
        </label>
      </section>
      <section class="wiz-step" data-step="guide" data-guide="ssh_on"></section>
      <section class="wiz-step" data-step="access">
        <h3>%t.dev_wiz_key_title%</h3>
        <p class="wiz-text">%t.dev_wiz_access_text%</p>
        <div class="dev-pair dev-pair-small">
          <label>%t.dev_user%<input id="wiz-user" maxlength="64" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="pi"></label>
          <label>%t.dev_port%<input id="wiz-port" inputmode="numeric" maxlength="5" autocomplete="off" value="22"></label>
        </div>
        <div class="wiz-host" id="wiz-host" hidden>
          <p class="wiz-text" id="wiz-host-text"></p>
          <code class="wiz-fp" id="wiz-fp"></code>
          <div id="wiz-fp-cmd"></div>
          <div class="wiz-actions"><button type="button" class="primary" id="wiz-trust">%t.dev_trust%</button></div>
        </div>
        <div class="file-tabs wiz-ways" role="tablist"><span class="file-thumb" aria-hidden="true"></span>
          <button class="file-tab" type="button" role="tab" data-way="password" aria-selected="true"><span class="file-tab-label">%t.dev_way_password%</span></button>
          <button class="file-tab" type="button" role="tab" data-way="make" aria-selected="false"><span class="file-tab-label">%t.dev_way_make%</span></button>
          <button class="file-tab" type="button" role="tab" data-way="own" aria-selected="false"><span class="file-tab-label">%t.dev_way_own%</span></button>
        </div>
        <div class="wiz-way" data-way="password">
          <p class="wiz-text">%t.dev_way_password_text%</p>
          <div class="wiz-inline"><input type="password" id="wiz-setup-pass" maxlength="256" autocomplete="off" aria-label="%t.dev_way_password_label%" placeholder="%t.dev_wiz_pass_placeholder%">
            <button type="button" class="primary" id="wiz-setup-key">%t.dev_way_password_go%</button></div>
        </div>
        <div class="wiz-way" data-way="make" hidden>
          <p class="wiz-text">%t.dev_way_make_text%</p>
          <div class="wiz-actions"><button type="button" class="primary" id="wiz-keygen">%t.dev_keygen%</button></div>
          <div id="wiz-key-cmd"></div>
        </div>
        <div class="wiz-way" data-way="own" hidden>
          <p class="wiz-text">%t.dev_way_own_text%</p>
          <textarea class="device-key" id="wiz-key" maxlength="%MAX_KEY%" autocomplete="off" autocapitalize="off" spellcheck="false" rows="4" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"></textarea>
          <div class="wiz-inline"><button type="button" class="primary" id="wiz-key-save">%t.save%</button></div>
        </div>
        <p class="wiz-state" id="wiz-key-state" role="status"></p>
        <div class="wiz-actions"><button type="button" id="wiz-check">%t.dev_check%</button></div>
        <p class="wiz-state" id="wiz-check-state" role="status"></p>
        <p class="wiz-state" id="wiz-comfort-state" role="status"></p>
        <div class="wiz-comfort-ask" id="wiz-comfort-ask" hidden>
          <p class="wiz-text">%t.dev_comfort_pass_text%</p>
          <div class="wiz-inline"><input type="password" id="wiz-comfort-pass" maxlength="256" autocomplete="off" aria-label="%t.dev_way_password_label%" placeholder="%t.dev_wiz_pass_placeholder%">
            <button type="button" id="wiz-comfort-go">%t.dev_comfort_go%</button></div>
        </div>
      </section>
      <section class="wiz-step" data-step="guide" data-guide="user" data-shell></section>
      <section class="wiz-step" data-step="guide" data-guide="sudoers" data-shell></section>
      <section class="wiz-step" data-step="guide" data-guide="modules" data-shell></section>
      <section class="wiz-step" data-step="test">
        <h3>%t.setup_title_test%</h3>
        <p class="wiz-text">%t.dev_wiz_test_text%</p>
        <div class="wiz-actions"><button type="button" class="primary" id="wiz-test">%t.dev_test%</button></div>
        <p class="wiz-state" id="wiz-test-state" role="status"></p>
      </section>
      <p class="error" role="alert" id="wiz-error" hidden></p>
      <div class="actions wiz-nav">
        <button type="button" id="wiz-back">%t.dev_wiz_back%</button>
        <button type="button" id="wiz-next">%t.dev_wiz_next%</button>
      </div>
    </div>
    <aside class="wiz-side" id="wiz-side" hidden aria-label="%t.dev_wiz_shell%">
      <div class="wiz-side-head"><h3>%t.dev_wiz_shell%</h3>%TIPS_BUTTON%</div>
      <div class="dw-term" id="wiz-term"></div>
      <div class="wiz-actions"><button type="button" id="wiz-shell-connect" hidden>%t.dev_connect%</button></div>
    </aside>
  </div>
  <template id="wiz-adopt-tpl">%ADOPT_BUTTON%</template>
</dialog>

<dialog class="dialog device-tips" id="device-tips" aria-labelledby="tips-title">
  <header class="wiz-head">
    <h2 id="tips-title" tabindex="-1">%t.tips_title%</h2>
    <button class="icon-button card-btn" type="button" data-close aria-label="%t.close%" data-tip="%t.close%">%CROSS%</button>
  </header>
  <p class="wiz-text">%t.tips_lead%</p>
  <div class="tips-body">%TIPS%</div>
</dialog>

<dialog class="dialog device-window" id="device-window" aria-labelledby="dw-name" %ERRS%
    data-saved="%t.dev_saved%" data-key-stored="%t.devices_key_stored%" data-key-own="%t.dev_key_own%" data-key-none="%t.dev_key_none%"
    data-pass-stored="%t.dev_pass_stored%" data-host-known="%t.dev_host_known_short%" data-host-none="%t.dev_host_none_short%"
    data-sudo-ok="%t.dev_sudo_ok_short%" data-sudo-no="%t.dev_sudo_no_short%" data-os-none="%t.dev_os_none_short%"
    data-led-on="%t.dev_led_on%" data-led-off="%t.dev_led_off%" data-led-busy="%t.dev_led_busy%" data-led-unknown="%t.dev_led_unknown%"
    data-updates="%t.dev_updates_waiting%" data-reboot-needed="%t.dev_reboot_needed%" data-found="%t.dev_updates_found%" data-none="%t.dev_updates_none%"
    data-secure-note="%t.dev_secure_note%" data-plain-note="%t.dev_plain_note%" data-shell-closed="%t.dev_shell_closed%"
    data-files-empty="%t.dev_files_empty%" data-files-folder="%t.dev_files_folder%" data-files-rename="%t.dev_files_rename%"
    data-root-ask="%t.dev_root_ask%" data-root-on="%t.dev_root_on%" data-root-off="%t.dev_root_off%" data-root-title="%t.dev_root%" data-root-sudo="%t.dev_root_sudo%" data-root-sudo-title="%t.dev_root_sudo_title%" data-root-sudo-label="%t.dev_root_sudo_label%" data-files-drop="%t.dev_files_drop%" data-files-move-to="%t.dev_files_move_to%" data-files-moved="%t.dev_files_moved%" data-files-copied="%t.dev_files_copied%" data-files-back="%t.dev_files_up%" data-files-up="%t.dev_files_uploading%" data-files-done="%t.dev_files_uploaded%"
    data-ai-shell-test="%t.dev_ai_shell_test%" data-ai-shell-root="%t.dev_ai_shell_root%" data-ai-shell-wide="%t.dev_ai_shell_wide%"
    data-ai-shell-on="%t.dev_ai_shell_on%" data-ai-shell-ask="%t.dev_ai_shell_ask%" data-ai-shell-wide-ask="%t.dev_ai_shell_wide_ask%"
    data-pass-title="%t.dev_pass_title%" data-history-empty="%t.dev_history_empty%" data-origin-ai="%t.dev_origin_ai%" data-picture-saved="%t.dev_picture_saved%"
    data-power-on="%t.dev_btn_wake%" data-power-off="%t.dev_btn_power%"
    data-xterm="%XTERM%" data-xterm-fit="%XTERM_FIT%" data-xterm-unicode="%XTERM_UNICODE%" data-xterm-css="%XTERM_CSS%" %NAMES%>
  <div class="dw-sheet">
    <header class="dw-head">
      <span class="file-tile device-tile dw-pic" id="dw-icon" aria-hidden="true"></span>
      <div class="dw-title-box">
        <h2 id="dw-name" tabindex="-1"></h2>
        <p class="dw-sub"><span class="dev-led" id="dw-led"></span><span id="dw-state"></span></p>
      </div>
      <button class="icon-button card-btn" type="button" data-close aria-label="%t.close%" data-tip="%t.close%">%CROSS%</button>
    </header>
    <div class="dw-body">
      <section class="dw-side" aria-label="%t.dev_settings%">
        <div class="dw-card dw-actions">
          <button type="button" class="icon-button dev-btn big" data-btn="power" aria-label="%t.dev_btn_power%" data-tip="%t.dev_btn_power%">%POWER%</button>
          <button type="button" class="icon-button dev-btn big" data-btn="reboot" aria-label="%t.dev_btn_reboot%" data-tip="%t.dev_btn_reboot%">%REFRESH%</button>
          <button type="button" class="icon-button dev-btn big" data-btn="update" aria-label="%t.dev_btn_update%" data-tip="%t.dev_btn_update%">%UPDATE%<span class="dev-dot" aria-hidden="true"></span></button>
          <span class="dev-cap" id="dw-cap-power" aria-hidden="true">%t.dev_btn_power%</span><span class="dev-cap" aria-hidden="true">%t.dev_btn_reboot%</span><span class="dev-cap" aria-hidden="true">%t.dev_btn_update%</span>
          <p class="dw-say" id="dw-say" role="status" aria-live="polite"></p>
        </div>

        <div class="dw-card dw-setup-card" id="dw-setup-card" hidden>
          <p>%t.dev_not_set_up_text%</p>
          <button type="button" class="primary" id="dw-setup">%t.dev_setup%</button>
        </div>

        <div class="dw-card">
          <header class="dw-card-head"><h3>%t.dev_overview%</h3>
            <button type="button" class="icon-button card-btn" id="dw-edit" aria-label="%t.dev_edit%" data-tip="%t.dev_edit%" aria-expanded="false">%PENCIL%</button></header>
          <dl class="dw-facts" id="dw-facts"></dl>
          <form id="dw-form" method="post" action="" novalidate hidden data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
            %FIELDS_NEW%
            <p class="dw-hint" id="dw-ip-line" hidden><span>%t.dev_ip_hint%:</span> <code id="dw-ip-hint"></code>
              <button type="button" class="link inline" id="dw-ip-take">%t.dev_ip_take%</button></p>
            <div class="dev-pair dev-pair-small">
              <label>%t.dev_user%<input name="ssh_user" maxlength="64" autocomplete="off" autocapitalize="off" spellcheck="false"></label>
              <label>%t.dev_port%<input name="ssh_port" inputmode="numeric" maxlength="5" autocomplete="off"></label>
            </div>
            <label>%t.dev_mac%<input name="mac" maxlength="17" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="aa:bb:cc:dd:ee:ff"></label>
            <p class="error" role="alert" id="dw-error" hidden></p>
            <div class="actions"><button type="button" id="dw-edit-cancel">%t.cancel%</button><button class="primary" type="submit">%t.save%</button></div>
          </form>
        </div>

        <div class="dw-card">
          <header class="dw-card-head"><h3>%t.dev_access%</h3>%ACCESS_INFO%</header>
          <dl class="dw-facts" id="dw-access"></dl>
          <div class="dw-links">
            <button type="button" class="link inline" id="dw-test">%t.dev_test%</button>
            <button type="button" class="link inline" id="dw-setup-again">%t.dev_setup_again%</button>
            <button type="button" class="link inline" id="dw-forget" hidden>%t.dev_forget%</button>
          </div>
          <p class="error" role="alert" id="dw-conn-error" hidden></p>
        </div>

        <div class="dw-card" id="dw-tailnet" hidden>
          <header class="dw-card-head"><h3>%t.dev_ts_title%</h3>%TS_INFO%</header>
          <p id="dw-ts-state" data-on="%t.dev_ts_on%" data-off="%t.dev_ts_off%" data-waiting="%t.dev_ts_waiting%"></p>
          <div id="dw-ts-new" hidden>
            <p class="muted">%t.dev_ts_run%</p>
            <div class="dw-public copy-box"><code id="dw-ts-command" data-copy-text></code>%COPY_BUTTON%</div>
          </div>
          <div class="actions">
            <button type="button" id="dw-ts-remove" hidden>%t.dev_ts_remove%</button>
            <button type="button" id="dw-ts-start" data-again="%t.dev_ts_again%" data-first="%t.dev_ts_connect%"></button>
            <button type="button" class="primary" id="dw-ts-check" hidden>%t.dev_ts_check%</button>
          </div>
          <p class="error" role="alert" id="dw-ts-error" hidden %TS_ERRS%></p>
        </div>

        <div class="dw-card">
          <header class="dw-card-head"><h3>%t.dev_ai%</h3>%AI_INFO%</header>
          <div class="dw-ai" id="dw-ai">%AI_CHOICES%</div>
          <label class="check-line"><input type="checkbox" id="dw-ai-direct"><span>%t.dev_ai_direct%</span></label>
          <label class="check-line" id="dw-ai-pass-box" hidden><input type="checkbox" id="dw-ai-pass"><span>%t.dev_ai_password%</span></label>
          <label class="check-line" id="dw-ai-shell-box"><input type="checkbox" id="dw-ai-shell"><span>%t.dev_ai_shell%</span></label>
          <p class="dw-hint" id="dw-ai-shell-note"></p>
        </div>

        <button type="button" class="link danger-link" id="dw-delete">%t.devices_delete%</button>
      </section>

      <section class="dw-work" aria-label="%t.dev_work%">
        <div class="dw-work-head">
          <div class="file-tabs dw-tabs" role="tablist"><span class="file-thumb" aria-hidden="true"></span>
            <button class="file-tab" type="button" role="tab" data-seg data-panel="shell" aria-selected="true">%TERMINAL%<span class="file-tab-label">%t.dev_shell%</span></button>
            <button class="file-tab" type="button" role="tab" data-seg data-panel="files" aria-selected="false">%FOLDER%<span class="file-tab-label">%t.dev_files%</span></button>
            <button class="file-tab" type="button" role="tab" data-seg data-panel="logs" aria-selected="false">%LIST%<span class="file-tab-label">%t.dev_logs%</span></button>
            <button class="file-tab" type="button" role="tab" data-seg data-panel="history" aria-selected="false">%NOTE%<span class="file-tab-label">%t.dev_history%</span></button>
          </div>
          %SHELL_INFO%
        </div>
        <div class="dw-connect" id="dw-connect" hidden>
          <p>%t.dev_connect_text%</p>
          <form id="dw-connect-form" novalidate data-msg-required="%t.msg_required%" data-msg-email="%t.msg_email%">
            <input type="password" name="password" required autocomplete="current-password" aria-label="%t.dev_pass_label%" placeholder="%t.dev_pass_label%">
            <button class="primary" type="submit">%t.dev_connect%</button>
          </form>
          <p class="error" role="alert" id="dw-connect-error" hidden></p>
        </div>
        <div class="dw-panel dw-panel-shell" data-panel="shell">
          %TIPS_BUTTON%
          <div class="dw-term" id="dw-term"></div>
        </div>
        <div class="dw-panel dw-explorer" data-panel="files" hidden>
          <div class="dw-files-head" id="dw-fhead">
            <nav class="file-crumbs" id="dw-crumbs" aria-label="%t.dev_files_path%"></nav>
            <button type="button" class="icon-button m-add dw-root" id="dw-root" aria-pressed="false" aria-label="%t.dev_root%" data-tip="%t.dev_root%" hidden>%ROOT%</button>
            <button type="button" class="icon-button m-add" id="dw-mkdir" aria-label="%t.dev_files_mkdir%" data-tip="%t.dev_files_mkdir%">%FOLDER_PLUS%</button>
            <label class="icon-button m-add dw-upload" aria-label="%t.dev_files_upload%" data-tip="%t.dev_files_upload%">%PLUS%<input type="file" id="dw-upload" multiple hidden></label>
          </div>
          <div class="file-body" id="dw-fbody">
            <nav class="file-tree" id="dw-tree" aria-label="%t.dev_files_path%"></nav>
            <div class="file-main">
              <div class="file-cols" aria-hidden="true"><span>%t.dev_col_name%</span><span class="col-place"></span><span>%t.dev_col_size%</span><span>%t.dev_col_changed%</span></div>
              <div class="file-scroll" id="dw-scroll"><ul class="file-list" id="dw-files"></ul></div>
            </div>
          </div>
          <div class="dw-editor" id="dw-editor" hidden>
            <div class="dw-files-head"><code class="dw-editor-path" id="dw-editor-path"></code>
              <button type="button" id="dw-editor-close">%t.close%</button><button type="button" class="primary" id="dw-editor-save">%t.save%</button></div>
            <textarea id="dw-editor-text" spellcheck="false"></textarea>
          </div>
        </div>
        <div class="dw-panel" data-panel="logs" hidden>
          <div class="dw-files-head">
            <div class="file-tabs dw-sources" role="tablist"><span class="file-thumb" aria-hidden="true"></span>
              <button class="file-tab" type="button" role="tab" data-seg data-source="journal" aria-selected="true"><span class="file-tab-label">%t.dev_logs_journal%</span></button>
              <button class="file-tab" type="button" role="tab" data-seg data-source="kernel" aria-selected="false"><span class="file-tab-label">%t.dev_logs_kernel%</span></button>
            </div>
            <button type="button" class="icon-button card-btn" id="dw-logs-again" aria-label="%t.dev_logs_again%" data-tip="%t.dev_logs_again%">%REFRESH%</button>
          </div>
          <pre class="dw-log" id="dw-log"></pre>
        </div>
        <div class="dw-panel" data-panel="history" hidden>
          <ul class="dw-history" id="dw-history"></ul>
        </div>
        <p class="file-status dw-status" id="dw-status" role="status" aria-live="polite"></p>
      </section>
    </div>
  </div>
  <span hidden id="dw-icons" data-folder="%FOLDER_E%" data-file="%FILE_E%" data-pencil="%PENCIL_E%" data-trash="%TRASH_E%" data-back="%BACK_E%" data-chevron="%CHEVRON_E%"></span>
</dialog>"""

ERROR_CODES = ("off", "target", "address_changed", "unreachable", "refused", "timeout", "auth", "host_key_unknown",
               "host_key_changed", "secret", "unsupported", "sudo", "busy", "not_allowed", "failed", "missing", "exists",
               "grant", "too_big", "picture", "too_many", "key_rejected", "sudo_password", "input_too_big")
TAILNET_ERRORS = ("off", "limit", "wait", "not_allowed", "missing", "exists", "tailnet_auth", "failed")
FIELD_ERRORS = ("name", "kind", "ip", "hostname", "description", "key", "duplicate", "limit", "vault", "user", "port",
                "mac", "auth", "other")
HISTORY = ("trust", "forget_host", "test", "keygen", "setup_key", "comfort", "ai_shell", "ai_exec", "ai_file", "secret", "shell", "file_get", "file_put", "file_rename",
           "file_delete", "file_mkdir", "file_write", "file_root", "wake")
FACTS = ("kind", "hostname", "ip", "system", "user", "mac", "description", "login", "password", "hostkey", "rights")


def _errs(lang: str) -> str:
    broker_errors = " ".join(f'data-e-{c.replace("_", "-")}="{esc(i18n.t(lang, "dev_e_" + c))}"' for c in ERROR_CODES)
    field_errors = " ".join(f'data-err-{c}="{esc(i18n.t(lang, "devices_err_" + c))}"' for c in FIELD_ERRORS)
    return broker_errors + " " + field_errors


def _names(lang: str) -> str:
    parts = []
    for a in device_profiles.ACTIONS:
        dash = a.replace("_", "-")
        parts += [f'data-a-{dash}="{esc(i18n.t(lang, "dev_action_" + a))}"',
                  f'data-busy-{dash}="{esc(i18n.t(lang, "dev_busy_" + a))}"',
                  f'data-h-{dash}="{esc(i18n.t(lang, "dev_action_" + a))}"']
    parts += [f'data-busy-wake="{esc(i18n.t(lang, "dev_busy_wake"))}"']
    parts += [f'data-h-{h.replace("_", "-")}="{esc(i18n.t(lang, "dev_h_" + h))}"' for h in HISTORY]
    parts += [f'data-kind-{k.replace("_", "-")}="{esc(i18n.t(lang, "device_kind_" + k))}"' for k in devicestore.KINDS]
    parts += [f'data-f-{k}="{esc(i18n.t(lang, "dev_f_" + k))}"' for k in FACTS]
    return " ".join(parts)


# The tips of the console (04.12.2026): a whole view like the assistant, not a hint. Rows are (kind, label, text): "keys" (the
# label has keys like "ctrl+R / alt+C", ctrl is "Strg" or "Ctrl"), "cmd" (a command, the same in every language) or "note"
# (the label is a text key). Sorted by what one does: type, edit, files, system, this console.
TIPS = (
    ("tips_s_write", (("keys", "Tab", "tips_tab"), ("keys", "→", "tips_right"), ("keys", "↑ / ↓", "tips_updown"),
                      ("keys", "ctrl+R", "tips_ctrl_r"), ("keys", "ctrl+T", "tips_ctrl_t"), ("keys", "alt+C", "tips_alt_c"))),
    ("tips_s_edit", (("keys", "ctrl+A / ctrl+E", "tips_home_end"), ("keys", "ctrl+← / ctrl+→", "tips_words"),
                     ("keys", "ctrl+W", "tips_ctrl_w"), ("keys", "ctrl+U / ctrl+K", "tips_ctrl_uk"),
                     ("keys", "ctrl+C", "tips_ctrl_c"), ("keys", "ctrl+L", "tips_ctrl_l"))),
    ("tips_s_files", (("cmd", "ll", "tips_ll"), ("cmd", "cd ..", "tips_cd_up"), ("cmd", "cd -", "tips_cd_back"),
                      ("cmd", "less NAME", "tips_less"), ("cmd", "nano NAME", "tips_nano"), ("cmd", "du -sh *", "tips_du"))),
    ("tips_s_system", (("cmd", "df -h", "tips_df"), ("cmd", "free -h", "tips_free"), ("cmd", "top", "tips_top"),
                       ("cmd", "systemctl status NAME", "tips_status"), ("cmd", "journalctl -f", "tips_journal"),
                       ("cmd", "sudo reboot", "tips_reboot"))),
    ("tips_s_console", (("note", "tips_stays_t", "tips_stays"), ("cmd", "exit", "tips_exit"),
                        ("keys", "ctrl+B, [", "tips_scroll"), ("keys", "ctrl+V", "tips_paste"))),
)


def tips_view(lang: str) -> str:
    """The sections of the tips, from TIPS and the texts of i18n.py."""
    ctrl = i18n.t(lang, "tips_ctrl")
    def keys(label: str) -> str:
        chords = []
        for chord in label.split(" / "):
            chords.append('<span class="chord">' + "+".join(f"<kbd>{esc(ctrl if k == 'ctrl' else k)}</kbd>" for k in chord.split("+")) + "</span>")
        return " / ".join(chords)
    html = []
    for title, rows in TIPS:
        items = []
        for kind, label, text in rows:
            head = keys(label) if kind == "keys" else f"<code>{esc(label)}</code>" if kind == "cmd" else f"<strong>{esc(i18n.t(lang, label))}</strong>"
            items.append(f"<div class=\"tips-row\"><dt>{head}</dt><dd>{esc(i18n.t(lang, text))}</dd></div>")
        html.append(f"<section class=\"tips-section\"><h3>{esc(i18n.t(lang, title))}</h3><dl>{''.join(items)}</dl></section>")
    return "".join(html)


def ui_tips_button(lang: str) -> str:
    """The small button that opens the tips (shown in the console of the window and of the assistant)."""
    label = esc(i18n.t(lang, "tips_button"))
    return (f'<button class="icon-button card-btn tips-btn" type="button" data-console-tips aria-label="{label}" '
            f'data-tip="{label}">{icon("keyboard")}</button>')


def _fields(lang: str) -> str:
    return fill(FIELDS_NEW, lang, MAX_NAME=str(devicestore.MAX_NAME), MAX_HOSTNAME=str(devicestore.MAX_HOSTNAME),
                MAX_DESCRIPTION=str(devicestore.MAX_DESCRIPTION), MAX_IP=str(devicestore.MAX_IP),
                CHEVRON=icon("chevron_down"),
                KINDS="".join(f'<option value="{k}">{esc(i18n.t(lang, "device_kind_" + k))}</option>'
                              for k in devicestore.KINDS))


def dialogs(lang: str) -> str:
    """The dialog for a new device, the assistant and the window; outside the hidden Manager view."""
    ai = "".join(f'<label class="check-line"><input type="checkbox" name="actions" value="{a}">'
                 f'<span>{esc(i18n.t(lang, "dev_action_" + a))}</span></label>' for a in devicestore.AI_CHOICES)
    return fill(
        DIALOGS, lang, FIELDS_NEW=_fields(lang), ERRS=_errs(lang), NAMES=_names(lang), AI_CHOICES=ai,
        CHEVRON=icon("chevron_down"), CROSS=icon("cross"), COPY_BUTTON=ui.copy_button(lang), ADOPT_BUTTON=ui.adopt_button(lang), PENCIL=icon("pencil"),
        TERMINAL=icon("terminal"), FOLDER=icon("folder"), LIST=icon("list"), NOTE=icon("note"), PLUS=icon("plus"),
        REFRESH=icon("refresh"), POWER=icon("power"), UPDATE=icon("update"),
        TIPS=tips_view(lang), TIPS_BUTTON=ui_tips_button(lang),
        FOLDER_E=esc(icon("folder")), FILE_E=esc(icon("file")), PENCIL_E=esc(icon("pencil")), TRASH_E=esc(icon("trash")),
        BACK_E=esc(icon("arrow_left")), CHEVRON_E=esc(icon("chevron_right")), FOLDER_PLUS=icon("folder_plus"), ROOT=icon("root"),
        MAX_KEY=str(devicestore.MAX_KEY),
        FAMILIES="".join(f'<option value="{f}">{esc(device_profiles.PROFILES[f]["name"])}</option>'
                         for f in device_profiles.FAMILIES),
        XTERM=static_url("xterm.js"), XTERM_FIT=static_url("xterm-fit.js"), XTERM_UNICODE=static_url("xterm-unicode11.js"), XTERM_CSS=static_url("xterm.css"),
        ACCESS_INFO=ui.info_dot(i18n.t(lang, "dev_access"), i18n.t(lang, "dev_login_info")),
        TS_INFO=ui.info_dot(i18n.t(lang, "dev_ts_title"), i18n.t(lang, "dev_ts_info")),
        TS_ERRS=" ".join(f'data-e-{c.replace("_", "-")}="{esc(i18n.t(lang, "dev_ts_e_" + c))}"' for c in TAILNET_ERRORS),
        AI_INFO=ui.info_dot(i18n.t(lang, "dev_ai"), i18n.t(lang, "dev_ai_info")),
        SHELL_INFO=ui.info_dot(i18n.t(lang, "dev_work"), i18n.t(lang, "dev_shell_info")))


def _button(lang: str, name: str, picture: str, enabled: bool) -> str:
    label = esc(i18n.t(lang, "dev_btn_" + name))
    return (f'<button class="icon-button dev-btn" type="button" data-btn="{name}" aria-label="{label}" '
            f'data-tip="{label}"{"" if enabled else " disabled"}>{icon(picture)}'
            + ('<span class="dev-dot" aria-hidden="true"></span>' if name == "update" else "") + '</button>')


def picture(device: devicestore.Device) -> str:
    """The picture of a device: the one the user dropped on it, else its pictogram."""
    if device.picture:
        return f'<img class="dev-picture" src="{esc(device.picture)}" alt="">'
    return icon(device.icon)


def row(lang: str, device: devicestore.Device) -> str:
    acts = device.actions
    pending = devicestore.updates_pending(device)
    return (
        f'<li class="file-row device-row{" has-updates" if pending else ""}" data-id="{device.id}" tabindex="0" '
        f'data-trusted="{1 if device.trusted else 0}" data-name="{esc(device.name)}">'
        f'<span class="file-tile device-tile" aria-hidden="true">{picture(device)}</span>'
        f'<span class="dev-text"><span class="dev-name"><span class="dev-led" role="img" '
        f'aria-label="{esc(i18n.t(lang, "dev_led_unknown"))}"></span><span class="dev-name-text">{esc(device.name)}</span></span>'
        f'<small>{esc(i18n.t(lang, "device_kind_" + device.kind))} · {esc(device.hostname)}</small></span>'
        f'<span class="dev-buttons">'
        + _button(lang, "power", "power", "poweroff" in acts or device.can_wake)
        + _button(lang, "reboot", "refresh", "reboot" in acts)
        + _button(lang, "update", "update", "updates_check" in acts)
        + '</span></li>'
    )


def tile(lang: str, items: list) -> str:
    """The devices of the project: rows like the files; a click opens the device window, a picture dropped on a row
    becomes its picture."""
    add = esc(i18n.t(lang, "devices_add"))
    body = (f'<ul class="file-list device-list">{"".join(row(lang, d) for d in items)}</ul>' if items
            else f'<p class="muted">{esc(i18n.t(lang, "manager_devices_hint"))}</p>')
    return (
        f'<section class="mtile glass m-devices m-grow" id="devices" data-vault="{1 if vault.available() else 0}" '
        f'data-led-on="{esc(i18n.t(lang, "dev_led_on"))}" data-led-off="{esc(i18n.t(lang, "dev_led_off"))}" '
        f'data-led-busy="{esc(i18n.t(lang, "dev_led_busy"))}" data-led-unknown="{esc(i18n.t(lang, "dev_led_unknown"))}" '
        f'data-found="{esc(i18n.t(lang, "dev_updates_found", n="{n}"))}" data-none="{esc(i18n.t(lang, "dev_updates_none"))}" '
        f'data-power-on="{esc(i18n.t(lang, "dev_btn_wake"))}" data-power-off="{esc(i18n.t(lang, "dev_btn_power"))}" '
        f'data-picture-saved="{esc(i18n.t(lang, "dev_picture_saved"))}" {_errs(lang)} {_names(lang)}>'
        f'<header><h2>{esc(i18n.t(lang, "manager_devices"))}</h2>'
        f'{ui.info_dot(i18n.t(lang, "manager_devices"), i18n.t(lang, "devices_info"))}'
        f'<span class="count">{len(items)}</span>'
        f'<button class="icon-button m-add" id="device-add" type="button" aria-label="{add}" data-tip="{add}">'
        f'{icon("plus")}</button></header>{body}'
        f'<p class="file-status dev-say" id="dev-say" role="status" aria-live="polite"></p></section>'
    )
