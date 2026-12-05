// The device window (second round): a sheet over the whole window like the file viewer.
// Left: the device. The three actions large with its state; the data as a quiet overview (the pencil opens the form,
// because the setup assistant usually set everything); access and connection in short; what the AI may ask for.
// Right: the segment slider of the file tile for shell, files, logs and the hub's log, and ONE "connect": the
// password once opens shell, files and logs together (routes/devices.py "grant"); the shell then connects by itself.
// Files work like an explorer: a path of folders to click, folders first, drag files in to upload (onto a folder
// row: into it), drag a row out to save it (Chrome, Edge), pencil to rename, trash after a question, small text
// files open in an editor. Messages stand in the quiet status line at the foot (a fixed place, nothing floats).
// The terminal (xterm.js, fixed version in /static) loads only when needed. No secret ever comes to this page.
(function () {
  "use strict";
  var win = document.getElementById("device-window");
  var confirmDialog = document.getElementById("device-confirm");
  if (!win || !window.DeviceUI) return;
  var UI = window.DeviceUI;
  var form = document.getElementById("dw-form");
  var current = null, panel = "shell", path = "", logSource = "journal";
  var granted = false, confirmAction = null;
  var stateTimer = null;
  var icons = document.getElementById("dw-icons").dataset;

  function $(id) { return document.getElementById(id); }
  function t(name) { return win.dataset[name] || ""; }
  function err(code) { return UI.errorText(code, win); }
  function show(el, on) { if (el) el.hidden = !on; }
  function url(rest) { return "/devices/" + current.id + rest; }
  function cap(s) { return s.replace(/(^|[_-])([a-z])/g, function (m, x, c) { return c.toUpperCase(); }); }
  function getJSON(u) {
    return AgentHub.send(u).catch(function (problem) {
      if (!problem.http) throw problem;
      return { ok: false, http: problem.http };
    });
  }
  function when(stamp) { return stamp ? new Date(stamp * 1000).toLocaleString(document.documentElement.lang || "de") : ""; }
  var status = UI.statusLine("dw-status");   // the quiet line at the foot of the work area
  function connError(code) { var e = $("dw-conn-error"); e.textContent = code ? err(code) : ""; e.hidden = !code; }

  // --- open and fill ------------------------------------------------------------------------------------------------
  function load(id) {
    return getJSON("/devices/" + id + "/info").then(function (d) {
      if (!d.ok) return null;
      current = d.device;
      fill();
      return current;
    });
  }
  function fact(list, key, value, muted) {
    if (!value && value !== 0) return;
    var dt = document.createElement("dt"); dt.textContent = t("f" + cap(key));
    var dd = document.createElement("dd"); dd.textContent = String(value).replace(/\.$/, "");
    if (muted) dd.className = "muted-value";
    list.appendChild(dt); list.appendChild(dd);
  }
  function fill() {
    var d = current;
    $("dw-name").textContent = d.name;
    $("dw-root").hidden = !d.root_read;
    var row = document.querySelector('.device-row[data-id="' + d.id + '"] .device-tile');
    $("dw-icon").innerHTML = row ? row.innerHTML : "";
    var facts = $("dw-facts");
    facts.textContent = "";
    fact(facts, "kind", t("kind" + cap(d.kind)));
    fact(facts, "hostname", d.hostname);
    if (d.ip) fact(facts, "ip", d.ip); else if (d.ip_hint) fact(facts, "ip", d.ip_hint, true);
    fact(facts, "system", d.os_name || t("osNone"));
    fact(facts, "user", d.ssh_user ? d.ssh_user + (d.ssh_port !== 22 ? " · Port " + d.ssh_port : "") : "");
    fact(facts, "mac", d.mac);
    fact(facts, "description", d.description);
    var access = $("dw-access");
    access.textContent = "";
    fact(access, "login", d.has_key ? (d.public_key ? t("keyStored") : t("keyOwn")) : t("keyNone"));
    if (d.has_password) fact(access, "password", t("passStored"));   // only devices set up the old way still have one
    fact(access, "hostkey", d.host_fp ? t("hostKnown") : t("hostNone"));
    if (d.sudo_ok !== null) fact(access, "rights", d.sudo_ok ? t("sudoOk") : t("sudoNo"));
    show($("dw-forget"), !!d.host_fp);
    show($("dw-setup-card"), !d.host_fp || !d.os_family);
    win.querySelectorAll('#dw-ai input[name="actions"]').forEach(function (box) { box.checked = d.ai_actions.indexOf(box.value) >= 0; });
    $("dw-ai-pass").checked = d.ai_password;
    $("dw-ai-direct").checked = d.ai_direct;
    show($("dw-ai-pass-box"), d.has_password);
    aiShellFill(d);
    tailnetFill();
    // the form (behind the pencil)
    ["name", "hostname", "ip", "description", "ssh_user", "ssh_port", "mac"].forEach(function (k) {
      if (form.elements[k]) form.elements[k].value = d[k] == null ? "" : d[k];
    });
    form.elements.kind.value = d.kind;
    form.elements.kind.dispatchEvent(new Event("change", { bubbles: true }));
    $("dw-ip-hint").textContent = d.ip_hint || "";
    show($("dw-ip-line"), !d.ip && !!d.ip_hint);
    connError("");
  }
  function editing(on) {
    form.hidden = !on;
    show($("dw-facts"), !on);
    $("dw-edit").setAttribute("aria-expanded", on ? "true" : "false");
    $("dw-error").hidden = true;
    if (on) form.elements.name.focus();
  }

  function open(id) {
    shell.close();
    $("dw-ts-command").textContent = "";
    show($("dw-ts-new"), false);
    granted = false;
    status("");
    load(id).then(function (d) {
      if (!d) return;
      path = ""; dirs = {}; subs = {}; opened = { "/": true };
      editorOpen(false);
      editing(false);
      if (!win.open) win.showModal();
      $("dw-name").focus();          // never the first "i": no ring on it
      select(panel, true);
      poll();
    });
  }
  window.DeviceWindow = { open: open };
  win.addEventListener("close", function () { if (asRoot) rootSend(false); setRoot(false); shell.close(); clearTimeout(stateTimer); current = null; granted = false; });

  // --- state and the three actions ----------------------------------------------------------------------------------
  function poll() {
    clearTimeout(stateTimer);
    if (!current || !win.open) return;
    getJSON(url("/state")).then(function (s) {
      if (!s.ok || !current) return;
      var job = s.job || {};
      var busy = job.state === "running";
      var led = busy && job.action !== "updates_check" ? "busy" : s.online === true ? "on" : s.online === false ? "off" : "";
      $("dw-led").className = "dev-led" + (led ? " led-" + led : "");
      var words = [t({ on: "ledOn", off: "ledOff", busy: "ledBusy" }[led] || "ledUnknown")];
      if (s.updates) words.push(t("updates").replace("{n}", s.updates));
      if (s.reboot_needed) words.push(t("rebootNeeded"));
      $("dw-state").textContent = words.join(" · ");
      win.querySelector(".dw-actions").classList.toggle("has-updates", s.updates > 0);
      win.querySelectorAll(".dw-actions .dev-btn").forEach(function (b) {
        var need = { power: "poweroff", reboot: "reboot", update: "updates_check" }[b.dataset.btn];
        var can = (s.actions || []).indexOf(need) >= 0;
        if (b.dataset.btn === "power" && s.online === false) {
          can = !!s.wake;
          b.dataset.tip = t("powerOn"); b.setAttribute("aria-label", t("powerOn")); $("dw-cap-power").textContent = t("powerOn");
        } else if (b.dataset.btn === "power") {
          b.dataset.tip = t("powerOff"); b.setAttribute("aria-label", t("powerOff")); $("dw-cap-power").textContent = t("powerOff");
        }
        b.disabled = busy || !can || (s.online === false && b.dataset.btn !== "power");
        b.classList.toggle("working", busy && job.action && job.action.indexOf(need.split("_")[0]) === 0);
      });
      if (job.state === "done" && job.action === "updates_check" && Date.now() / 1000 - job.finished < 15) {
        $("dw-say").textContent = (job.result || {}).count ? t("found").replace("{n}", job.result.count) : t("none");
      } else if (job.state === "failed" && Date.now() / 1000 - job.finished < 15) {
        $("dw-say").textContent = err(job.error);
      }
      stateTimer = setTimeout(poll, busy ? 3000 : 20000);
    });
  }
  win.querySelector(".dw-actions").addEventListener("click", function (event) {
    var b = event.target.closest(".dev-btn");
    if (!b || b.disabled || !current) return;
    var name = b.dataset.btn;
    if (name === "power" && b.dataset.tip === t("powerOn")) name = "wake";
    var body = new FormData();
    body.append("button", name);
    b.classList.add("working");
    UI.post(url("/action"), body).then(function (answer) {
      if (!answer.ok) { b.classList.remove("working"); $("dw-say").textContent = err(answer.error); return; }
      $("dw-say").textContent = t("busy" + cap(answer.action || "")) || "";
      setTimeout(poll, 1500);
      UI.refresh();
    });
  });

  // --- the overview and its form --------------------------------------------------------------------------------------
  $("dw-edit").addEventListener("click", function () { editing(form.hidden); });
  $("dw-edit-cancel").addEventListener("click", function () { fill(); editing(false); });
  $("dw-ip-take").addEventListener("click", function () { form.elements.ip.value = current.ip_hint; show($("dw-ip-line"), false); });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!AgentHub.validate(form)) return;
    var body = new FormData(form);
    var login = new FormData();
    ["ssh_user", "ssh_port", "mac"].forEach(function (k) { login.append(k, body.get(k) || ""); body.delete(k); });
    UI.post(url(""), body).then(function (answer) {
      if (!answer.ok) return answer;
      return UI.post(url("/login"), login);
    }).then(function (answer) {
      if (!answer.ok) {
        var e = $("dw-error");
        var key = "err" + cap(answer.error || "other");
        e.textContent = win.dataset[key] || win.dataset.errOther;
        e.hidden = false;
        return;
      }
      UI.refresh();
      load(current.id).then(function () { editing(false); status(t("saved")); });
    });
  });

  // --- access, connection, AI, delete -----------------------------------------------------------------------------------
  function setupNow() {
    if (window.DeviceSetup) window.DeviceSetup.open(current.id, function (id) { load(id); poll(); });
  }
  $("dw-setup").addEventListener("click", setupNow);

  // --- over the owner's Tailscale network: a button gives the command, a second one looks for the device ------------
  function tailnetFill() {
    var d = current, state = $("dw-ts-state"), start = $("dw-ts-start");
    show($("dw-tailnet"), !!(d.tailnet || d.ts_ip));
    state.textContent = d.ts_ip ? state.dataset.on.replace("{ip}", d.ts_ip) : d.ts_waiting ? state.dataset.waiting : state.dataset.off;
    start.textContent = d.ts_waiting ? start.dataset.again : start.dataset.first;
    show(start, !d.ts_ip);
    show($("dw-ts-check"), d.ts_waiting);
    show($("dw-ts-remove"), !!(d.ts_ip || d.ts_waiting));
    if (!d.ts_waiting) show($("dw-ts-new"), false);
    show($("dw-ts-error"), false);
  }
  function tailnetSend(step, button) {
    var id = current.id, error = $("dw-ts-error");
    button.disabled = true;
    show(error, false);
    AgentHub.send(url("/tailnet/" + step), null)
      .then(function (data) {
        button.disabled = false;
        if (!current || current.id !== id) return;
        if (!data.ok) throw data.error || "failed";
        if (data.command) {
          $("dw-ts-command").textContent = data.command;   // only now: the page never gets this key again
        } else {
          $("dw-ts-command").textContent = "";
        }
        return load(id).then(function () { show($("dw-ts-new"), !!data.command); });
      })
      .catch(function (code) {
        button.disabled = false;
        error.textContent = error.getAttribute("data-e-" + String(code).replace(/_/g, "-")) || error.getAttribute("data-e-failed");
        show(error, true);
      });
  }
  [["dw-ts-start", "start"], ["dw-ts-check", "check"], ["dw-ts-remove", "remove"]].forEach(function (pair) {
    $(pair[0]).addEventListener("click", function () { tailnetSend(pair[1], this); });
  });
  $("dw-setup-again").addEventListener("click", setupNow);
  $("dw-test").addEventListener("click", function () {
    var b = this;
    b.disabled = true;
    connError("");
    UI.post(url("/test")).then(function (answer) {
      b.disabled = false;
      if (!answer.ok) { connError(answer.error); return; }
      UI.refresh();
      load(current.id).then(poll);
    });
  });
  $("dw-forget").addEventListener("click", function () {
    UI.askPassword(this.textContent, current.name, function (password) {
      var body = new FormData();
      body.append("password", password);
      return UI.post(url("/forget-host"), body);
    }).then(function (answer) { if (answer && answer.ok) { UI.refresh(); load(current.id); } });
  });
  function sendAi() {
    var body = new FormData();
    win.querySelectorAll('#dw-ai input[name="actions"]:checked').forEach(function (box) { body.append("actions", box.value); });
    body.append("ai_password", $("dw-ai-pass").checked ? "1" : "");
    body.append("direct", $("dw-ai-direct").checked ? "1" : "");
    // without asking, the buttons' sudo rule no longer counts as wide rights for the AI (and the other way round)
    UI.post(url("/ai"), body).then(function (answer) { status(answer.ok ? t("saved") : err(answer.error)); load(current.id); });
  }
  // The AI at work on the device (commands and files in a programmer run, never as root). Switching on needs the password; what
  // the last test found about the user decides: unknown (test first), root (never), wide (Docker or sudo: a plainer yes).
  function aiShellFill(d) {
    var box = $("dw-ai-shell"), note = $("dw-ai-shell-note");
    box.checked = d.ai_shell > 0;
    box.disabled = d.ai_risk === "root" || (!d.ai_shell && !d.ai_risk);
    note.textContent = d.ai_risk === "root" ? t("aiShellRoot") : !d.ai_risk ? t("aiShellTest")
      : d.ai_shell ? t("aiShellOn") : d.ai_risk === "wide" ? t("aiShellWide") : "";
    note.hidden = !note.textContent;
  }
  $("dw-ai-shell").addEventListener("change", function () {
    var box = this, wide = current.ai_risk === "wide", on = box.checked;
    function send(password) {
      var body = new FormData();
      body.append("mode", on ? (wide ? "2" : "1") : "0");
      if (password !== undefined) body.append("password", password);
      return UI.post(url("/ai-shell"), body);
    }
    if (!on) { send().then(function (answer) { if (!answer.ok) box.checked = true; status(answer.ok ? t("saved") : err(answer.error)); load(current.id); }); return; }
    box.checked = false;
    UI.askPassword(t("passTitle"), t(wide ? "aiShellWideAsk" : "aiShellAsk"), send).then(function (answer) {
      if (answer && answer.ok) { status(t("saved")); }
      load(current.id);
    });
  });
  $("dw-ai").addEventListener("change", sendAi);
  $("dw-ai-pass").addEventListener("change", sendAi);
  $("dw-ai-direct").addEventListener("change", sendAi);
  function confirmThen(text, action) {
    confirmDialog.querySelector("h2").textContent = text;
    confirmAction = action;
    confirmDialog.showModal();
  }
  $("dw-delete").addEventListener("click", function () {
    confirmThen(confirmDialog.dataset.device, function () {
      UI.post(url("/delete")).then(function () { win.close(); UI.refresh(); });
    });
  });
  $("device-confirm-yes").addEventListener("click", function () {
    var act = confirmAction;
    confirmDialog.close();
    if (act) act();
  });
  confirmDialog.addEventListener("close", function () { confirmAction = null; });

  // --- tabs (the segment slider of the file tile) and the one "connect" -------------------------------------------------
  var tabs = Array.prototype.slice.call(win.querySelectorAll(".dw-tabs .file-tab"));
  var segment = window.Segment ? Segment.attach(win.querySelector(".dw-tabs"), {
    thumb: win.querySelector(".dw-tabs .file-thumb"),
    items: function () { return tabs; },
    current: function () { return tabs.filter(function (b) { return b.getAttribute("aria-selected") === "true"; })[0]; },
    pick: function (b) { select(b.dataset.panel); }
  }) : null;
  function needsGrant(name) { return name !== "history"; }
  function select(name, instant) {
    panel = name;
    tabs.forEach(function (b) { b.setAttribute("aria-selected", b.dataset.panel === name ? "true" : "false"); });
    if (segment) segment.place(instant);
    show(win.querySelector(".dw-work-head .tips-btn"), name === "shell");
    var locked = needsGrant(name) && !granted;
    show($("dw-connect"), locked);
    win.querySelectorAll(".dw-panel").forEach(function (p) { p.hidden = locked || p.dataset.panel !== name; });
    if (locked) { $("dw-connect-form").elements.password.focus(); return; }
    if (name === "shell" && !shell.open()) shell.connect(url("/shell"));
    if (name === "files") listFiles(path || "");
    if (name === "logs") loadLogs();
    if (name === "history") loadHistory();
    if (name === "shell") setTimeout(shell.fit, 30);
  }
  tabs.forEach(function (b) { b.addEventListener("click", function () { select(b.dataset.panel); }); });
  $("dw-connect-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var f = this;
    if (!AgentHub.validate(f)) return;
    var body = new FormData();
    body.append("password", f.elements.password.value);
    UI.post(url("/grant"), body).then(function (answer) {
      var e = $("dw-connect-error");
      if (!answer.ok) { e.textContent = answer.message || err(answer.error); e.hidden = false; return; }
      e.hidden = true;
      f.reset();
      granted = true;
      select(panel);
    });
  });
  function guarded(answer) {
    if (answer.http === 403 && answer.error === "grant") { setRoot(false); granted = false; select(panel); return false; }
    if (answer.http === 403 && answer.error === "not_allowed") setRoot(false);
    if (!answer.ok) { status(err(answer.error)); return false; }
    return true;
  }

  // --- shell ------------------------------------------------------------------------------------------------------------
  var shellError = "";                       // what the status line says about the shell until it connects again
  var shell = DeviceShell.create({
    box: $("dw-term"),
    urls: { xterm: win.dataset.xterm, fit: win.dataset.xtermFit, unicode: win.dataset.xtermUnicode, css: win.dataset.xtermCss },
    family: function () { return DeviceShell.family(current && current.os_family, current && current.kind); },
    notices: { secure: t("secureNote"), plain: t("plainNote") }, closedNote: t("shellClosed"),
    visible: function () { return win.open && panel === "shell"; },
    denied: function () { granted = false; select(panel); },
    // A lost line: without the grant the password comes back, with it a line that ran for a while connects again.
    lost: function (seconds) {
      if (!win.open || panel !== "shell") return;
      getJSON(url("/grant")).then(function (d) {
        if (!d || !d.ok || !d.granted) { granted = false; select(panel); return; }
        if (seconds > 10 && !shell.open()) shell.connect(url("/shell"));
      });
    },
    failed: function (code) { shellError = err(code); status(shellError, true); },
    // Only the shell's own line goes: a message that came after it stays.
    ready: function () { if (shellError && $("dw-status").textContent === shellError) status(""); shellError = ""; }
  });

  // --- files: an explorer ---------------------------------------------------------------------------------------------
  // The look and the building blocks of the file tile's explorer (path line, tree, columns, glass rows), on the device's
  // own folders: no labels and no automatic sorting, the folders stay as they are on the device.
  function size(n) {
    if (n < 1024) return n + " B";
    if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
    if (n < 1073741824) return (n / 1048576).toFixed(1) + " MB";
    return (n / 1073741824).toFixed(1) + " GB";
  }
  function join(dir, name) { return (dir === "/" ? "" : dir) + "/" + name; }
  function parent(dir) { return dir.replace(/\/[^/]+\/?$/, "") || "/"; }
  function place(cls, text, where, svg) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = cls;
    b.dataset.path = where;
    if (svg) b.innerHTML = svg;
    if (text) { var label = document.createElement("span"); label.textContent = text; b.appendChild(label); }
    return b;
  }
  function crumbs() {
    var nav = $("dw-crumbs");
    nav.textContent = "";
    var parts = path.split("/").filter(Boolean);
    if (parts.length) {                 // back to the folder above
      var back = place("file-up-level", "", parent(path), icons.back);
      back.setAttribute("aria-label", t("filesBack"));
      back.dataset.tip = t("filesBack");
      nav.appendChild(back);
    }
    var root = place("", "/", "/", "");
    if (!parts.length) root.setAttribute("aria-current", "location");
    nav.appendChild(root);
    var acc = "";
    parts.forEach(function (part, i) {
      acc += "/" + part;
      var b = place("", part, acc, "");
      if (i === parts.length - 1) b.setAttribute("aria-current", "location");
      nav.appendChild(b);
    });
    nav.scrollLeft = nav.scrollWidth;
  }
  // The tree: folders known from the listings seen so far; a closed folder loads its folders when it is opened.
  var dirs = {}, subs = {}, opened = { "/": true };
  // Reading as root (owner only): one switch. On, listing, opening and downloading go through sudo on the device,
  // writing stays with the device's user. It ends with the window.
  var asRoot = false, rootButton = $("dw-root");
  function rootArg() { return asRoot ? "&root=1" : ""; }
  function fileUrl(full) { return url("/files/get") + "?path=" + encodeURIComponent(full) + rootArg(); }
  function setRoot(on) {
    asRoot = on;
    rootButton.setAttribute("aria-pressed", on ? "true" : "false");
  }
  function rootSend(on, password, wrapped) {
    var body = new FormData();
    if (on) { body.append("on", "1"); body.append("password", password); }
    if (wrapped) body.append("wrapped", wrapped);
    return UI.post(url("/root"), body);
  }
  function rootShow(on) {
    setRoot(on);
    dirs = {}; subs = {};
    editorOpen(false);
    status(t(on ? "rootOn" : "rootOff"));
    listFiles(path);
  }
  rootButton.addEventListener("click", function () {
    if (asRoot) { rootSend(false).then(function () { rootShow(false); }); return; }
    var password = "";
    UI.askPassword(t("rootTitle"), t("rootAsk"), function (typed) { password = typed; return rootSend(true, typed); }).then(function (answer) {
      if (!answer) return;
      if (answer.ok) { rootShow(true); return; }
      if (answer.error !== "sudo") { guarded(answer); return; }
      // sudo wants the password of the device's user: sealed here for the broker, kept nowhere else
      UI.askPassword(t("rootSudoTitle"), t("rootSudo").replace("{user}", current.ssh_user), function (typed) {
        return AgentHub.seal("/devices/sealkey", typed).then(function (sealed) {
          return sealed.ok ? rootSend(true, password, JSON.stringify(sealed.wrapped)) : sealed;
        });
      }, t("rootSudoLabel").replace("{user}", current.ssh_user)).then(function (second) {
        password = "";
        if (!second) return;
        if (second.ok) rootShow(true); else guarded(second);
      });
    });
  });
  function remember(d) {
    dirs[d.path] = d.entries.filter(function (e) { return e.kind === "dir"; }).map(function (e) { return e.name; });
    d.entries.forEach(function (e) { if (typeof e.sub === "boolean") subs[join(d.path, e.name)] = e.sub; });   // folders in it?
  }
  function tree() {
    var box = $("dw-tree"), keep = box.scrollTop;
    var top = document.createElement("ul");
    (function add(where, name, depth, into) {
      if (depth > 32) return;
      var item = document.createElement("li");
      var line = document.createElement("div");
      line.className = "tree-line";
      line.style.setProperty("--depth", depth);
      var known = dirs[where], next = path.indexOf(join(where, "")) === 0 && path !== where
        ? path.slice(join(where, "").length).split("/")[0] : "";
      if (!known && next) known = [next];   // not loaded yet: at least the way to the open folder
      var has = dirs[where] ? dirs[where].length > 0 : subs[where] !== false, open = has && opened[where] && known;
      var toggle = place("tree-toggle" + (open ? " open" : ""), "", where, has ? icons.chevron : "");
      toggle.disabled = !has;
      toggle.setAttribute("aria-label", name);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      line.appendChild(toggle);
      var b = place("tree-place tree-folder", name, where, icons.folder);
      if (where === path) b.setAttribute("aria-current", "location");
      line.appendChild(b);
      item.appendChild(line);
      into.appendChild(item);
      if (open) {
        var sub = document.createElement("ul");
        item.appendChild(sub);
        known.slice().sort(function (a, b) { return a.localeCompare(b); }).forEach(function (n) { add(join(where, n), n, depth + 1, sub); });
      }
    })("/", "/", 0, top);
    box.textContent = "";
    box.appendChild(top);
    box.scrollTop = keep;
  }
  $("dw-tree").addEventListener("click", function (event) {
    var toggle = event.target.closest(".tree-toggle");
    if (toggle) {
      var where = toggle.dataset.path;
      if (toggle.classList.contains("open")) { delete opened[where]; tree(); return; }
      opened[where] = true;
      if (dirs[where]) { tree(); return; }
      getJSON(url("/files") + "?path=" + encodeURIComponent(where) + rootArg()).then(function (d) {
        if (!guarded(d)) return;
        remember(d);
        tree();
      });
      return;
    }
    var entry = event.target.closest(".tree-place");
    if (entry) listFiles(entry.dataset.path);
  });
  // A folder in the path line opens it. A click on the open folder or beside the folders shows the whole path as text:
  // it is copied at once, and a path typed there opens with Enter.
  $("dw-crumbs").addEventListener("click", function (event) {
    var b = event.target.closest("[data-path]");
    if (b && !b.hasAttribute("aria-current")) { listFiles(b.dataset.path); return; }
    if (!event.target.closest("input")) pathField();
  });
  function pathField() {
    var nav = $("dw-crumbs"), input = document.createElement("input"), done = false;
    input.className = "dw-path";
    input.value = path;
    input.spellcheck = false;
    input.setAttribute("aria-label", nav.getAttribute("aria-label"));
    nav.textContent = "";
    nav.appendChild(input);
    input.focus();
    input.select();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(path).then(function () { status(t("filesCopied")); }, function () {});
    }
    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { done = true; crumbs(); }
      if (event.key === "Enter" && input.value.trim()) { event.preventDefault(); done = true; crumbs(); listFiles(input.value.trim()); }
    });
    input.addEventListener("blur", function () { if (!done) crumbs(); });
  }
  function row(e) {
    var li = document.createElement("li");
    li.className = "file-row" + (e.kind === "dir" ? " folder" : "");
    li.dataset.name = e.name;
    li.dataset.kind = e.kind;
    li.dataset.size = e.size;
    li.draggable = true;
    var tile = document.createElement("span");
    tile.className = "file-tile";
    tile.innerHTML = e.kind === "dir" ? icons.folder : icons.file;
    var text = document.createElement("a");
    text.className = "file-text";
    text.draggable = false;
    text.href = e.kind === "dir" ? "#" : fileUrl(join(path, e.name));
    var title = document.createElement("span");
    title.className = "check-title";
    title.textContent = e.name;
    var sub = document.createElement("small");
    sub.textContent = e.kind === "dir" ? "" : size(e.size);
    text.appendChild(title); text.appendChild(sub);
    var sz = document.createElement("span");
    sz.className = "file-size";
    sz.textContent = e.kind === "dir" ? "" : size(e.size);
    var mt = document.createElement("span");
    mt.className = "file-time";
    mt.textContent = e.mtime ? new Date(e.mtime * 1000).toLocaleDateString(document.documentElement.lang || "de") : "";
    li.appendChild(tile); li.appendChild(text); li.appendChild(sz); li.appendChild(mt);
    [["rename", icons.pencil, t("filesRename")], ["delete", icons.trash, ""]].forEach(function (spec) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "icon-button card-btn" + (spec[0] === "delete" ? " no" : "");
      b.dataset.op = spec[0];
      b.innerHTML = spec[1];
      if (spec[2]) { b.setAttribute("aria-label", spec[2]); b.dataset.tip = spec[2]; }
      li.appendChild(b);
    });
    return li;
  }
  function listFiles(where) {
    getJSON(url("/files") + "?path=" + encodeURIComponent(where || ".") + rootArg()).then(function (d) {
      if (!guarded(d)) return;
      path = d.path;
      remember(d);
      var acc = "";                     // a folder opened elsewhere opens its way in the tree
      path.split("/").filter(Boolean).forEach(function (part) { acc += "/" + part; opened[parent(acc)] = true; });
      crumbs();
      tree();
      var list = $("dw-files");
      list.textContent = "";
      if (!d.entries.length) {
        var empty = document.createElement("li");
        empty.className = "folder-empty muted";
        empty.textContent = t("filesEmpty");
        list.appendChild(empty);
      }
      d.entries.forEach(function (e) { list.appendChild(row(e)); });
    });
  }
  function fileOp(op, values) {
    var body = new FormData();
    Object.keys(values).forEach(function (k) { body.append(k, values[k]); });
    return UI.post(url("/files/" + op), body).then(function (answer) { return guarded(answer) ? answer : null; });
  }
  function inlineName(li, placeholder, done) {
    var host = li;
    if (!host) { host = document.createElement("li"); host.className = "file-row"; $("dw-files").insertBefore(host, $("dw-files").firstChild); }
    var old = host.dataset.name || "";
    host.textContent = "";
    var input = document.createElement("input");
    input.className = "dw-inline";
    input.placeholder = placeholder;
    input.value = old;
    host.appendChild(input);
    input.focus();
    input.select();
    var finished = false;
    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { finished = true; listFiles(path); }
      if (event.key === "Enter" && input.value.trim()) { event.preventDefault(); finished = true; done(input.value.trim()); }
    });
    input.addEventListener("blur", function () { if (!finished) listFiles(path); });
  }
  // A folder opens, a small file opens in the editor, a big one downloads (the link's own address).
  $("dw-files").addEventListener("click", function (event) {
    var li = event.target.closest(".file-row");
    if (!li || !li.dataset.name) return;
    var full = join(path, li.dataset.name);
    var op = event.target.closest("[data-op]");
    if (op && op.dataset.op === "rename") {
      inlineName(li, t("filesRename"), function (name) { fileOp("rename", { path: full, to: join(path, name) }).then(function () { listFiles(path); }); });
      return;
    }
    if (op && op.dataset.op === "delete") {
      confirmThen(confirmDialog.dataset.file, function () { fileOp("delete", { path: full }).then(function () { listFiles(path); }); });
      return;
    }
    if (!event.target.closest(".file-text, .file-tile")) return;
    if (li.dataset.kind !== "file") { event.preventDefault(); listFiles(full); return; }
    if (Number(li.dataset.size) <= 512 * 1024) { event.preventDefault(); openEditor(full); return; }
    if (!event.target.closest(".file-text")) location.href = fileUrl(full);
  });
  // Dragging. A row moves onto a folder (a folder row, the tree or the path line). Files from the computer, also whole
  // folders, are uploaded: onto a folder into it, elsewhere into the open folder. A file dragged out of the window goes
  // to the desktop ("DownloadURL", Chrome and Edge, like the file tile).
  var MOVE = "application/x-hub-path", moving = "";
  var TARGETS = ".file-row.folder, .tree-place, .file-crumbs button[data-path]", SPRING_MS = 800;
  $("dw-files").addEventListener("dragstart", function (event) {
    var li = event.target.closest(".file-row");
    if (!li || !li.dataset.name) return;
    moving = join(path, li.dataset.name);
    event.dataTransfer.effectAllowed = "copyMove";
    event.dataTransfer.setData(MOVE, moving);
    if (li.dataset.kind === "file") event.dataTransfer.setData("DownloadURL", "application/octet-stream:" + li.dataset.name + ":" +
      location.origin + fileUrl(moving));
  });
  $("dw-files").addEventListener("dragend", function () { moving = ""; calm(); springTo(""); });
  var dropZone = win.querySelector(".dw-explorer");
  function has(event, type) { return !!event.dataTransfer && Array.prototype.indexOf.call(event.dataTransfer.types, type) >= 0; }
  function targetOf(event) {
    var node = event.target.closest(TARGETS);
    return node ? { node: node, path: node.dataset.path || join(path, node.dataset.name) } : null;
  }
  function movable(into) {   // never into itself, below itself, or where it already is
    return !!moving && !!into && into !== moving && into.indexOf(moving + "/") !== 0 && into !== parent(moving);
  }
  function calm() {
    dropZone.classList.remove("dropping");
    dropZone.querySelectorAll(".hot").forEach(function (x) { x.classList.remove("hot"); });
  }
  // Held over a folder for a moment while dragging, the folder opens (the tree unfolds to it), so a deeper folder can
  // be reached without letting go.
  var spring = { path: "", timer: 0 };
  function springTo(where) {
    if (spring.path === where) return;
    clearTimeout(spring.timer);
    spring.path = where;
    if (where && where !== path) spring.timer = setTimeout(function () { opened[where] = true; listFiles(where); }, SPRING_MS);
  }
  dropZone.addEventListener("dragover", function (event) {
    var target = targetOf(event), files = has(event, "Files");
    if (!files && !(has(event, MOVE) && target && movable(target.path))) { calm(); springTo(""); return; }
    event.preventDefault();
    event.dataTransfer.dropEffect = files ? "copy" : "move";
    calm();
    if (files) dropZone.classList.add("dropping");
    if (target) target.node.classList.add("hot");
    springTo(target ? target.path : "");
    status(t(files ? "filesDrop" : "filesMoveTo").replace("{path}", target ? target.path : path), true);
  });
  dropZone.addEventListener("dragleave", function (event) {
    if (!dropZone.contains(event.relatedTarget)) { calm(); springTo(""); status(""); }
  });
  dropZone.addEventListener("drop", function (event) {
    var target = targetOf(event);
    calm();
    springTo("");
    if (has(event, "Files")) {
      event.preventDefault();
      gather(event.dataTransfer).then(function (list) { upload(list, target ? target.path : path); });
      return;
    }
    if (!target || !movable(target.path)) return;
    event.preventDefault();
    var from = moving, name = from.slice(from.lastIndexOf("/") + 1);
    fileOp("rename", { path: from, to: join(target.path, name) }).then(function (answer) {
      if (!answer) return;
      delete dirs[parent(from)]; delete dirs[target.path]; delete dirs[from];
      status(t("filesMoved").replace("{name}", name));
      listFiles(path);
    });
  });
  // What was dropped from the computer: [{file, dir}] and [{folder}], folders first (each before what is in it). A folder
  // is read with the browser's file system entries; without them only the files count.
  function gather(transfer) {
    var roots = [];
    Array.prototype.forEach.call(transfer.items || [], function (item) {
      var entry = item.kind === "file" && item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
      if (entry) roots.push(entry);
    });
    if (!roots.length) return Promise.resolve(Array.prototype.map.call(transfer.files, function (f) { return { file: f, dir: "" }; }));
    var out = [];
    function walk(entry, dir) {
      if (entry.isFile) return new Promise(function (ok) { entry.file(function (f) { out.push({ file: f, dir: dir }); ok(); }, ok); });
      var inside = dir ? dir + "/" + entry.name : entry.name, reader = entry.createReader(), found = [];
      out.push({ folder: inside });
      return new Promise(function (ok) {
        (function more() {   // the browser hands a folder out in parts
          reader.readEntries(function (part) {
            if (part.length) { found = found.concat(Array.prototype.slice.call(part)); more(); return; }
            Promise.all(found.map(function (e) { return walk(e, inside); })).then(ok);
          }, ok);
        })();
      });
    }
    return Promise.all(roots.map(function (e) { return walk(e, ""); })).then(function () {
      var depth = function (x) { return x.folder ? x.folder.split("/").length : 1000; };
      return out.sort(function (x, y) { return depth(x) - depth(y); });
    });
  }
  $("dw-upload").addEventListener("change", function () {
    var input = this;
    upload(Array.prototype.map.call(input.files, function (f) { return { file: f, dir: "" }; }), path).then(function () { input.value = ""; });
  });
  function upload(list, into) {
    if (!list.length) return Promise.resolve();
    AgentHub.hold(true);
    var done = 0;
    return list.reduce(function (chain, item) {
      return chain.then(function () {
        var body = new FormData();
        if (item.folder) {   // a folder that is there already is fine
          body.append("path", join(into, item.folder));
          return UI.post(url("/files/mkdir"), body);
        }
        status(t("filesUp").replace("{name}", item.file.name), true);
        body.append("path", item.dir ? join(into, item.dir) : into);
        body.append("file", item.file);
        return UI.post(url("/upload"), body).then(function (answer) { if (guarded(answer)) done += 1; });
      });
    }, Promise.resolve()).then(function () {
      AgentHub.hold(false);
      status(t("filesDone").replace("{n}", done));
      delete dirs[into];
      listFiles(path);
    });
  }
  $("dw-mkdir").addEventListener("click", function () {
    inlineName(null, t("filesFolder"), function (name) { fileOp("mkdir", { path: join(path, name) }).then(function () { listFiles(path); }); });
  });
  function editorOpen(on) { show($("dw-editor"), on); show($("dw-fhead"), !on); show($("dw-fbody"), !on); }
  function openEditor(full) {
    fileOp("read", asRoot ? { path: full, root: "1" } : { path: full }).then(function (answer) {
      if (!answer) return;
      if (/\u0000/.test(answer.text)) { location.href = fileUrl(full); return; }
      $("dw-editor-path").textContent = full;
      $("dw-editor-text").value = answer.text;
      editorOpen(true);
    });
  }
  $("dw-editor-close").addEventListener("click", function () { editorOpen(false); });
  $("dw-editor-save").addEventListener("click", function () {
    fileOp("write", { path: $("dw-editor-path").textContent, text: $("dw-editor-text").value }).then(function (answer) {
      if (!answer) return;
      editorOpen(false);
      status(t("saved"));
      listFiles(path);
    });
  });

  // --- logs and the hub's log -------------------------------------------------------------------------------------------
  var sources = Array.prototype.slice.call(win.querySelectorAll(".dw-sources .file-tab"));
  var sourceSeg = window.Segment ? Segment.attach(win.querySelector(".dw-sources"), {
    thumb: win.querySelector(".dw-sources .file-thumb"),
    items: function () { return sources; },
    current: function () { return sources.filter(function (b) { return b.getAttribute("aria-selected") === "true"; })[0]; },
    pick: function (b) { pickSource(b.dataset.source); }
  }) : null;
  function pickSource(name) {
    logSource = name;
    sources.forEach(function (b) { b.setAttribute("aria-selected", b.dataset.source === name ? "true" : "false"); });
    if (sourceSeg) sourceSeg.place();
    loadLogs();
  }
  sources.forEach(function (b) { b.addEventListener("click", function () { pickSource(b.dataset.source); }); });
  function loadLogs() {
    if (sourceSeg) sourceSeg.place(true);
    getJSON(url("/logs") + "?source=" + logSource).then(function (d) {
      if (!guarded(d)) return;
      var pre = $("dw-log");
      pre.textContent = d.text;
      pre.scrollTop = pre.scrollHeight;
    });
  }
  $("dw-logs-again").addEventListener("click", loadLogs);
  function loadHistory() {
    getJSON(url("/history")).then(function (d) {
      var list = $("dw-history");
      list.textContent = "";
      if (!d.ok) return;
      if (!d.entries.length) {
        var empty = document.createElement("li");
        empty.className = "muted";
        empty.textContent = t("historyEmpty");
        list.appendChild(empty);
      }
      d.entries.forEach(function (e) {
        var li = document.createElement("li");
        var strong = document.createElement("strong");
        strong.textContent = win.dataset["h" + cap(e.action)] || e.action;
        var small = document.createElement("small");
        small.textContent = [when(e.created_at), e.result, e.seconds ? e.seconds + " s" : "", e.origin === "ai" ? t("originAi") : "", e.detail]
          .filter(Boolean).join(" · ");
        li.appendChild(strong);
        li.appendChild(small);
        list.appendChild(li);
      });
    });
  }

  // --- a picture dropped on the device's picture in the window ----------------------------------------------------------
  $("dw-icon").addEventListener("dragover", function (event) { if (event.dataTransfer.types.indexOf("Files") >= 0) event.preventDefault(); });
  $("dw-icon").addEventListener("drop", function (event) {
    event.preventDefault();
    var file = event.dataTransfer.files[0];
    if (file && UI.setPicture) UI.setPicture(current.id, file).then(function () { load(current.id); status(t("pictureSaved")); });
  });
})();
