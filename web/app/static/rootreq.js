// "Root" in "For you" (rolepage.root_tile): what the AI asks to run as root on a device. An open request is allowed or refused
// with a click; per device the helper is set up once (the hub password and the sudo password of the device's user, sealed in
// the browser for the broker: AgentHub.seal) and the round switch lets requests run without asking (hub password). Everything
// is sent with fetch, afterwards only the parts are swapped. Needs core.js.
(function () {
  "use strict";
  var tile = document.getElementById("root");
  var dialog = document.getElementById("root-dialog");
  if (!tile || !dialog) return;
  var PARTS = ["root-list", "root-count", "me-badge"];
  var form = dialog.querySelector("form");
  var errorLine = form.querySelector("[data-error]");
  var sudoLabel = form.querySelector('[data-for="setup"]');
  var sudoInput = form.elements.sudo;
  var mode = "", deviceId = "";

  function refresh() { return AgentHub.swap(PARTS).catch(function () { AgentHub.reload(); }); }
  function say(text) {
    var line = document.getElementById("root-error");
    line.textContent = text || "";
    line.hidden = !text;
  }
  function words(data) {   // the text for what the hub answered: its own message, else the one of the error's code
    var key = "err" + String(data.error || "failed").replace(/(^|_)(\w)/g, function (m, a, c) { return c.toUpperCase(); });
    return data.message || dialog.dataset[key] || dialog.dataset.failed;
  }
  function post(url, fields) {
    var body = new FormData();
    Object.keys(fields).forEach(function (key) { body.append(key, fields[key]); });
    say("");
    return AgentHub.send(url, body).then(function (data) {
      if (!data.ok) say(words(data));
      return data;
    }, function () { say(dialog.dataset.failed); return { ok: false }; }).then(function (data) { return refresh().then(function () { return data; }); });
  }

  function ask(kind, id) {
    mode = kind;
    deviceId = id;
    var setup = kind === "setup";
    dialog.querySelector("#root-dialog-title").textContent = dialog.dataset[setup ? "titleSetup" : "titleAuto"];
    dialog.querySelector("#root-dialog-text").textContent = dialog.dataset[setup ? "textSetup" : "textAuto"];
    sudoLabel.hidden = !setup;
    sudoInput.disabled = !setup;   // a field that is off is not checked (core.js validate)
    dialog.showModal();
    (setup ? sudoInput : form.elements.password).focus();
  }
  dialog.addEventListener("close", function () { form.reset(); AgentHub.clear(form); errorLine.hidden = true; });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!AgentHub.validate(form)) return;
    errorLine.hidden = true;
    var password = form.elements.password.value;
    var show = function (data) {
      if (data.ok) { dialog.close(); return; }
      errorLine.textContent = words(data);
      errorLine.hidden = false;
    };
    var send = function (extra) {
      var body = new FormData();
      body.append("mode", mode);
      body.append("password", password);
      Object.keys(extra).forEach(function (key) { body.append(key, extra[key]); });
      return AgentHub.send("/devices/" + deviceId + "/ai-root", body).then(show, function () { show({ ok: false }); }).then(refresh);
    };
    if (mode !== "setup") { send({}); return; }
    AgentHub.seal("/devices/sealkey", sudoInput.value).then(function (sealed) {
      if (!sealed.ok) { show({ ok: false, error: sealed.error === "secret" ? "failed" : "off" }); return; }
      send({ wrapped: JSON.stringify(sealed.wrapped) });
    });
  });

  tile.addEventListener("click", function (event) {
    var button = event.target.closest("button");
    if (!button) return;
    var request = button.closest(".root-req"), row = button.closest(".root-dev-row");
    if (button.hasAttribute("data-root-decide") && request) {
      button.disabled = true;
      post("/root-requests/" + request.dataset.id + "/decide", { allow: button.dataset.rootDecide });
    } else if (row && button.hasAttribute("data-root-setup")) {
      ask("setup", row.dataset.device);
    } else if (row && button.hasAttribute("data-root-switch")) {
      if (button.getAttribute("aria-pressed") === "true") post("/devices/" + row.dataset.device + "/ai-root", { mode: "ask" });
      else ask("auto", row.dataset.device);
    } else if (row && button.hasAttribute("data-root-remove")) {
      post("/devices/" + row.dataset.device + "/ai-root", { mode: "remove" });
    }
  });
})();
