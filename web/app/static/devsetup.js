// The setup assistant of a device: one step at a time with "back" and "next", opened right after a new device and from
// the device window. Steps: system, switch on SSH, access (user, then one of three ways to give the server a key: a
// password used once, a key made here whose public line is put on the device, an own key; the host key is taken over
// here, see ensureHost), then the steps that need a connection (own user, rights for the buttons, the Windows module)
// beside the device's shell, and the test of what the device can do. Commands come from the server (routes/devices.py
// /setup, device_profiles.py) with the device's values put in; each has a copy button and, in the shell steps, an arrow
// that puts it into the shell without running it. Texts from data-* of the dialog (i18n.py). Needs core.js, devices.js
// (DeviceUI) and devshell.js.
(function () {
  "use strict";
  var wiz = document.getElementById("device-wizard");
  if (!wiz || !window.DeviceUI || !window.DeviceShell) return;
  var UI = window.DeviceUI;
  var steps = Array.prototype.slice.call(wiz.querySelectorAll(".wiz-step"));
  var COMFORT_LOOK = 2000;   // ms between two looks at the comfort job
  var device = null, guide = {}, index = 0, pendingFp = "", onDone = null, hostOk = false, granting = false, comfortDone = false;
  function $(id) { return document.getElementById(id); }
  function t(name) { return wiz.dataset[name] || ""; }
  function url(rest) { return "/devices/" + device.id + rest; }
  function fail(code) { var e = $("wiz-error"); e.textContent = code ? UI.errorText(code, wiz) : ""; e.hidden = !code; }
  function state(id, text) { $(id).textContent = text || ""; }

  var shellError = "";
  var shell = DeviceShell.create({
    box: $("wiz-term"),
    urls: { xterm: wiz.dataset.xterm, fit: wiz.dataset.xtermFit, unicode: wiz.dataset.xtermUnicode, css: wiz.dataset.xtermCss },
    family: function () { return DeviceShell.family($("wiz-family").value === "windows" ? "windows" : $("wiz-family").value === "macos" ? "macos" : "", device && device.kind); },
    notices: { secure: t("secureNote"), plain: t("plainNote") }, closedNote: t("shellClosed"),
    visible: function () { return wiz.open && !$("wiz-side").hidden; },
    failed: function (code) { shellError = code; fail(code); },
    // Only the shell's own error goes: one that a step showed after it stays.
    ready: function () { if (shellError && $("wiz-error").textContent === UI.errorText(shellError, wiz)) fail(""); shellError = ""; }
  });

  function visible() {   // the guide steps without a command or text for this system are left out
    return steps.filter(function (s) {
      if (s.dataset.step !== "guide") return true;
      var g = guide[s.dataset.guide];
      return !!g && !!(g.command || g.text);
    });
  }
  function fillGuide() {
    steps.forEach(function (s) {
      if (s.dataset.step !== "guide") return;
      var g = guide[s.dataset.guide];
      s.textContent = "";
      if (!g) return;
      var h = document.createElement("h3"); h.textContent = g.title; s.appendChild(h);
      var p = document.createElement("p"); p.className = "wiz-text"; p.textContent = g.text; s.appendChild(p);
      if (g.command) s.appendChild(commandBox(g.command, s.hasAttribute("data-shell")));
      if (s.dataset.guide === "user" && g.command) {   // with a new user the server signs in as that user from then on
        var again = document.createElement("button");
        again.type = "button"; again.className = "wiz-use-new"; again.textContent = t("useNew");
        again.addEventListener("click", function () { $("wiz-user").value = ""; show(indexOf("access")); $("wiz-user").focus(); });
        s.appendChild(again);
      }
    });
    var box = $("wiz-key-cmd");
    box.textContent = "";
    if (guide.key && guide.key.command) box.appendChild(commandBox(guide.key.command, false));
    var cmd = $("wiz-fp-cmd");
    cmd.textContent = "";
    if (guide.fingerprint && guide.fingerprint.command) cmd.appendChild(commandBox(guide.fingerprint.command, false));
  }
  function commandBox(command, adoptable) {
    var wrap = document.createElement("div");
    wrap.className = "setup-cmd copy-box";
    var code = document.createElement("code");
    code.textContent = command;
    code.dataset.copyText = "";
    wrap.appendChild(code);
    if (adoptable) { wrap.classList.add("has-adopt"); wrap.appendChild($("wiz-adopt-tpl").content.cloneNode(true)); }
    wrap.appendChild(window.AgentHub.copyButton());   // core.js copies on a click
    return wrap;
  }
  function indexOf(name) {
    var list = visible();
    for (var i = 0; i < list.length; i++) if (list[i].dataset.step === name) return i;
    return 0;
  }

  function loadGuide(family) {
    return AgentHub.send(url("/setup") + "?family=" + encodeURIComponent(family))
      .then(function (d) {
        guide = {};
        (d.steps || []).forEach(function (s) { guide[s.step] = s; });
        fillGuide();
      });
  }
  function loadDevice() {
    return AgentHub.send(url("/info")).then(function (d) { if (d.ok) device = d.device; return device; });
  }

  function show(i) {
    var list = visible();
    index = Math.max(0, Math.min(i, list.length - 1));
    steps.forEach(function (s) { s.hidden = s !== list[index]; });
    var dots = $("wiz-dots");
    dots.textContent = "";
    list.forEach(function (s, n) {
      var dot = document.createElement("li");
      if (n < index) dot.className = "done";
      if (n === index) dot.className = "now";
      dots.appendChild(dot);
    });
    if (waySeg) waySeg.place(true);
    $("wiz-count").textContent = t("step").replace("{n}", index + 1).replace("{total}", list.length);
    $("wiz-back").hidden = index === 0;
    var last = index === list.length - 1;
    var next = $("wiz-next");
    next.textContent = last ? t("finish") : t("next");
    next.classList.toggle("primary", last || !list[index].querySelector(".primary"));   // one main button per step
    var withShell = list[index].hasAttribute("data-shell");
    wiz.classList.toggle("wiz-split", withShell);
    $("wiz-side").hidden = !withShell;
    if (withShell) openShell();
    fail("");
    keyState();
  }
  function keyState() {
    if (device) state("wiz-key-state", device.has_key ? t("keyStored") : "");
  }

  function open(id, done) {
    onDone = done || null;
    device = { id: id };
    hostOk = false;
    comfortDone = false;
    return loadDevice().then(function (d) {
      if (!d) return;
      var family = d.os_family || { mac: "macos", windows_pc: "windows", windows_server: "windows" }[d.kind] || "debian";
      var select = $("wiz-family");
      select.value = family;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      $("wiz-user").value = d.ssh_user || "";
      $("wiz-port").value = d.ssh_port || 22;
      $("wiz-host").hidden = true;
      state("wiz-check-state", "");
      state("wiz-comfort-state", "");
      $("wiz-comfort-ask").hidden = true;
      state("wiz-test-state", "");
      pickWay("password");
      return loadGuide(family).then(function () {
        if (!wiz.open) wiz.showModal();
        show(0);
        $("wiz-title").focus();
      });
    });
  }
  window.DeviceSetup = { open: open };
  wiz.addEventListener("close", function () { shell.close(); });

  $("wiz-family").addEventListener("change", function () { if (device && wiz.open) loadGuide(this.value).then(function () { show(index); }); });

  // --- the shell beside the steps that need a connection: asks for the hub password once (the server's grant)
  function openShell() {
    $("wiz-shell-connect").hidden = true;
    if (shell.open()) { setTimeout(shell.fit, 50); return; }
    AgentHub.send(url("/grant")).then(function (answer) {   // the server refuses a shell without the password
      if (answer.granted) { shell.connect(url("/shell")); setTimeout(shell.fit, 50); } else askGrant();
    }, function () { fail("failed"); });
  }
  function askGrant() {
    if (granting) return;
    granting = true;
    UI.askPassword(t("passTitle"), t("passText"), function (password) {
      var body = new FormData();
      body.append("password", password);
      return UI.post(url("/grant"), body);
    }).then(function (answer) {
      granting = false;
      if (answer && answer.ok) shell.connect(url("/shell")); else $("wiz-shell-connect").hidden = false;
    });
  }
  $("wiz-shell-connect").addEventListener("click", function () { $("wiz-shell-connect").hidden = true; askGrant(); });
  wiz.addEventListener("click", function (event) {   // the arrow of a command: into the shell, not run
    var arrow = event.target.closest ? event.target.closest(".adopt-btn") : null;
    if (!arrow) return;
    var text = arrow.closest(".copy-box").querySelector("[data-copy-text]").textContent;
    if (!shell.type(text)) openShell();
  });

  // --- save the login (user and port), then go on
  function saveLogin() {
    var body = new FormData();
    body.append("ssh_user", $("wiz-user").value.trim());
    body.append("ssh_port", $("wiz-port").value.trim() || "22");
    return UI.post(url("/login"), body).then(function (answer) {
      if (!answer.ok) { fail(answer.error === "user" || answer.error === "port" ? answer.error : "failed"); return false; }
      return loadDevice().then(function () { return loadGuide($("wiz-family").value); }).then(function () { return true; });
    });
  }
  $("wiz-next").addEventListener("click", function () {
    var list = visible();
    var go = list[index].dataset.step === "access" ? saveLogin() : Promise.resolve(true);
    go.then(function (ok) {
      if (!ok) return;
      if (index === visible().length - 1) {
        wiz.close();
        UI.refresh();
        if (onDone) onDone(device.id);
        return;
      }
      show(index + 1);
    });
  });
  $("wiz-back").addEventListener("click", function () { show(index - 1); });

  // --- the host key: a device at home or in the tailnet is taken over at once (nobody could compare it, and the
  // attacker would have to sit in a network of the owner); one on the internet, or one that changed, waits for a yes
  // after comparing the fingerprint with what the device itself shows (the command below it).
  function decide(text, answer) {
    pendingFp = answer.fingerprint;
    $("wiz-host-text").textContent = text;
    $("wiz-fp").textContent = answer.fingerprint + "  ·  " + answer.address;
    $("wiz-host").hidden = false;
  }
  function ensureHost() {
    if (hostOk || device.host_fp) { hostOk = true; return Promise.resolve(true); }
    return UI.post(url("/hostkey")).then(function (answer) {
      if (!answer.ok) { fail(answer.error); return false; }
      if (answer.same) { hostOk = true; return true; }
      if (answer.known) { decide(t("hostChanged"), answer); return false; }
      if (answer.scope === "home" || answer.scope === "tailnet") {
        pendingFp = answer.fingerprint;
        return trust().then(function (ok) { if (ok) state("wiz-check-state", t("hostAuto") + " " + answer.fingerprint); return ok; });
      }
      decide(t("hostNew"), answer);
      return false;
    });
  }
  function trust() {
    var body = new FormData();
    body.append("fingerprint", pendingFp);
    return UI.post(url("/trust"), body).then(function (answer) {
      if (!answer.ok) { fail(answer.error); return false; }
      hostOk = true;
      $("wiz-host").hidden = true;
      return loadDevice().then(function () { return true; });
    });
  }
  $("wiz-trust").addEventListener("click", function () { trust(); });

  // --- access: three ways to get the key onto the device, one panel each (a segment slider chooses)
  var wayBox = wiz.querySelector(".wiz-ways");
  var ways = Array.prototype.slice.call(wayBox.querySelectorAll(".file-tab"));
  var waySeg = window.Segment ? Segment.attach(wayBox, {
    thumb: wayBox.querySelector(".file-thumb"),
    items: function () { return ways; },
    current: function () { return ways.filter(function (b) { return b.getAttribute("aria-selected") === "true"; })[0]; },
    pick: function (b) { pickWay(b.dataset.way); }
  }) : null;
  function pickWay(name) {
    ways.forEach(function (b) { b.setAttribute("aria-selected", b.dataset.way === name ? "true" : "false"); });
    Array.prototype.forEach.call(wiz.querySelectorAll(".wiz-way"), function (panel) { panel.hidden = panel.dataset.way !== name; });
    if (waySeg) waySeg.place();
  }
  ways.forEach(function (b) { b.addEventListener("click", function () { pickWay(b.dataset.way); }); });

  // Every way needs the user first; a connection also needs the host key.
  function withLogin(needsHost, work) {
    fail("");
    return saveLogin().then(function (ok) {
      if (!ok) return null;
      return needsHost ? ensureHost().then(function (trusted) { return trusted ? work() : null; }) : work();
    });
  }
  // `sealed` is the user's password for sudo (sealed for the broker), when the page has just had it.
  function check(sealed) {
    state("wiz-check-state", "");
    return withLogin(true, function () {
      return UI.post(url("/test")).then(function (answer) {
        if (!answer.ok) {
          if (answer.error === "host_key_changed") { hostOk = false; device.host_fp = ""; }
          fail(answer.error);
          return false;
        }
        state("wiz-check-state", t("connected").replace("{name}", answer.name || ""));
        if (answer.family === "debian" && !comfortDone) return comfort(sealed || "").then(function () { return true; });
        return true;
      });
    });
  }
  // The console made comfortable (zsh with suggestions, colours, a menu for Tab) without a question: root or a sudo rule
  // without a password is enough; if sudo wants the password the page asks once (sealed, used once, not stored).
  // It installs packages, which can take minutes: it runs as the device's job and the page follows it. `withPassword`:
  // sudo refusing means this user may not use sudo at all, so the page does not ask again.
  function comfortResult(answer, withPassword) {
    if (answer.ok) { comfortDone = true; $("wiz-comfort-ask").hidden = true; state("wiz-comfort-state", t("comfortDone")); return; }
    if (answer.error === "unsupported") { comfortDone = true; state("wiz-comfort-state", ""); return; }
    if (answer.error === "sudo" && !withPassword) { $("wiz-comfort-ask").hidden = false; state("wiz-comfort-state", ""); return; }
    if (answer.error === "sudo_password") {   // a typo: ask again, the field stays
      $("wiz-comfort-ask").hidden = false;
      state("wiz-comfort-state", t("comfortWrong"));
      $("wiz-comfort-pass").focus();
      return;
    }
    comfortDone = true;
    $("wiz-comfort-ask").hidden = true;
    state("wiz-comfort-state", answer.error === "sudo" ? t("comfortNosudo") : t("comfortFailed"));
  }
  function followComfort(withPassword) {
    return new Promise(function (resolve) {
      (function look() {
        AgentHub.send(url("/state")).then(function (answer) {
          var job = (answer && answer.job) || {};
          if (job.action === "comfort" && job.state === "running") { setTimeout(look, COMFORT_LOOK); return; }
          resolve(job.action === "comfort" && job.state === "done" ? { ok: true } : { ok: false, error: job.error || "failed" });
        }, function () { resolve({ ok: false, error: "failed" }); });
      })();
    }).then(function (answer) { comfortResult(answer, withPassword); });
  }
  function comfort(sealedPassword) {
    state("wiz-comfort-state", t("comfortRunning"));
    var body = new FormData();
    if (sealedPassword) body.append("wrapped", JSON.stringify(sealedPassword));
    return UI.post(url("/comfort"), body).then(function (answer) {
      if (!answer.ok) { comfortResult(answer, !!sealedPassword); return null; }
      return followComfort(!!sealedPassword);
    });
  }
  $("wiz-comfort-go").addEventListener("click", function () {
    var button = this, field = $("wiz-comfort-pass");
    if (!field.value) return;
    button.disabled = true;
    AgentHub.seal("/devices/sealkey", field.value).then(function (sealed) {
      field.value = "";
      if (!sealed.ok) { state("wiz-comfort-state", t("comfortFailed")); return null; }
      return comfort(sealed.wrapped);
    }).then(function () { button.disabled = false; });
  });
  // Enter in a password field of the wizard does what its button does (the fields are not in a form).
  function enterClicks(field, button) {
    $(field).addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); if (!$(button).disabled) $(button).click(); }
    });
  }
  enterClicks("wiz-comfort-pass", "wiz-comfort-go");
  enterClicks("wiz-setup-pass", "wiz-setup-key");
  $("wiz-check").addEventListener("click", function () {
    var button = this;
    button.disabled = true;
    check().then(function () { button.disabled = false; });
  });

  // Way 1: the password is sealed for the broker in this browser, used once there and never stored.
  $("wiz-setup-key").addEventListener("click", function () {
    var button = this, field = $("wiz-setup-pass"), wrapped = null;
    if (!field.value) return;
    button.disabled = true;
    withLogin(true, function () {
      return AgentHub.seal("/devices/sealkey", field.value).then(function (sealed) {
        field.value = "";
        if (!sealed.ok) return { ok: false, error: sealed.error === "secret" ? "secret" : "failed" };
        var body = new FormData();
        wrapped = sealed.wrapped;
        body.append("wrapped", JSON.stringify(wrapped));
        body.append("comfort", "1");
        state("wiz-comfort-state", t("comfortRunning"));
        return UI.post(url("/setup-key"), body);
      }).then(function (answer) {
        if (!answer.ok) { state("wiz-comfort-state", ""); fail(answer.error || "failed"); return null; }
        var comforting = answer.comfort === "running" ? followComfort(true) : null;   // the password went with it
        if (!comforting) state("wiz-comfort-state", "");
        if (comforting) comfortDone = true;   // the check below must not start a second one
        return loadDevice().then(function () { return loadGuide($("wiz-family").value); })
          .then(function () { keyState(); return comforting; }).then(function () { return check(comforting ? "" : wrapped); });   // no comfort run: the password goes on to it
      });
    }).then(function () { button.disabled = false; });
  });

  $("wiz-keygen").addEventListener("click", function () {
    var button = this;
    button.disabled = true;
    withLogin(false, function () {
      return UI.post(url("/keygen")).then(function (answer) {
        if (!answer.ok) { fail(answer.error); return; }
        return loadDevice().then(function () { return loadGuide($("wiz-family").value); }).then(keyState);
      });
    }).then(function () { button.disabled = false; });
  });
  $("wiz-key-save").addEventListener("click", function () {
    var field = $("wiz-key");
    if (!field.value) return;
    withLogin(false, function () {
      return UI.sealSecret(device.id, "key", field.value).then(function (answer) {
        if (!answer.ok) { fail(answer.error === "bad" ? "secret" : answer.error); return; }
        field.value = "";
        return loadDevice().then(keyState);
      });
    });
  });

  // --- the test of what the device can do
  $("wiz-test").addEventListener("click", function () {
    var button = this;
    button.disabled = true;
    fail("");
    UI.post(url("/test")).then(function (answer) {
      button.disabled = false;
      if (!answer.ok) { fail(answer.error); return; }
      state("wiz-test-state", (answer.name || "") + (answer.sudo === true ? " · " + t("sudoOk") : answer.sudo === false ? " · " + t("sudoNo") : ""));
    });
  });
})();
