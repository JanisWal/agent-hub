// The account page (accountpage.py). Name and language are saved as soon as they change (the page then comes back in
// the chosen language), so is the choice for requests from the chat. The second factor and deleting the account ask for
// the password in a dialog; after deleting, the login page opens.
// All texts come from the server.
(function () {
  var root = document.querySelector(".acc-wrap");
  if (!root) return;

  var profile = root.querySelector(".acc-profile");
  profile.addEventListener("change", function () {
    if (AgentHub.validate(profile)) profile.submit();
  });

  // Requests from the chat: start at once or confirm first. Saved with the choice; if that fails, the switch goes back.
  var chat = root.querySelector(".acc-chat");
  var box = chat.querySelector(".seg");
  var tabs = Array.prototype.slice.call(box.querySelectorAll("[role=tab]"));
  var chatError = chat.querySelector(".error");
  function chosen() { return tabs.filter(function (t) { return t.getAttribute("aria-selected") === "true"; })[0]; }
  var slider = Segment.attach(box, {
    thumb: box.querySelector(".seg-thumb"), items: function () { return tabs; }, current: chosen,
    pick: function (tab) { choose(tab); }
  });
  function select(tab) {
    tabs.forEach(function (t) { t.setAttribute("aria-selected", t === tab ? "true" : "false"); });
    slider.place();
  }
  function choose(tab) {
    var before = chosen();
    if (tab === before) return;
    select(tab);
    chatError.hidden = true;
    var data = new FormData();
    data.append("value", tab.dataset.value);
    fetch(chat.dataset.url, { method: "POST", body: data })
      .then(function (response) { if (!response.ok) throw new Error(); })
      .catch(function () { select(before); chatError.hidden = false; });
  }
  tabs.forEach(function (tab) { tab.addEventListener("click", function () { choose(tab); }); });
  slider.place(true);
  window.addEventListener("resize", function () { slider.place(true); });

  // The second factor (totp.py): one dialog, one step at a time. Switching on fetches a new key first, then takes the
  // first code of the app with the own password and shows the recovery codes once; switching off takes the password.
  var network = root.querySelector(".sys-wrap").dataset.network;
  var totpButton = root.querySelector("[data-totp]");
  var totpDialog = document.getElementById("totp-dialog");
  function totpStep(name) {
    Array.prototype.forEach.call(totpDialog.querySelectorAll("[data-step]"), function (part) { part.hidden = part.dataset.step !== name; });
  }
  function totpError(form, text) {
    var box = form.querySelector("[data-error]");
    box.textContent = text || network;
    box.hidden = false;
  }
  totpButton.addEventListener("click", function () {
    var step = totpButton.dataset.totp === "on" ? "off" : "on";
    var form = totpDialog.querySelector('[data-step="' + step + '"]');
    totpStep(step);
    if (step === "off") { totpDialog.showModal(); return; }
    AgentHub.send(form.dataset.start, null).then(function (data) {
      if (!data.ok) { window.location.reload(); return; }
      form.querySelector("[data-totp-key]").textContent = data.key;
      form.querySelector("[data-totp-link]").href = data.uri;
      form.querySelector("[data-totp-qr]").src = data.qr;
      totpDialog.showModal();
      form.querySelector('input[name="code"]').focus();
    }).catch(function () { totpError(form, ""); totpDialog.showModal(); });
  });
  Array.prototype.forEach.call(totpDialog.querySelectorAll("form"), function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!AgentHub.validate(form)) return;
      form.querySelector("[data-error]").hidden = true;
      AgentHub.send(form.dataset.url, new FormData(form)).then(function (data) {
        if (!data.ok) { totpError(form, data.message); return; }
        if (form.dataset.step === "off") { window.location.reload(); return; }
        totpDialog.querySelector("[data-totp-codes]").textContent = data.codes.join("\n");
        totpStep("codes");
      }).catch(function () { totpError(form, ""); });
    });
  });
  totpDialog.querySelector("[data-totp-done]").addEventListener("click", function () { window.location.reload(); });
  totpDialog.addEventListener("close", function () {
    Array.prototype.forEach.call(totpDialog.querySelectorAll("form"), function (form) {
      form.reset();
      AgentHub.clear(form);
      form.querySelector("[data-error]").hidden = true;
    });
    if (!totpDialog.querySelector('[data-step="codes"]').hidden) window.location.reload();
  });

  var open = root.querySelector("[data-account-delete]");
  if (!open) return;   // the owner hands the role on before he can delete the account
  var dialog = document.getElementById("account-delete-dialog");
  var form = dialog.querySelector("form");
  var error = dialog.querySelector("[data-error]");

  function show(text) {
    error.textContent = text || network;
    error.hidden = false;
  }

  open.addEventListener("click", function () { dialog.showModal(); });
  dialog.addEventListener("close", function () {
    form.reset();
    AgentHub.clear(form);
    error.hidden = true;
  });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!AgentHub.validate(form)) return;
    error.hidden = true;
    AgentHub.send(form.dataset.url, new FormData(form))
      .then(function (data) {
        if (data.ok) window.location.href = "/login";
        else show(data.message);
      })
      .catch(function () { show(""); });
  });
})();
