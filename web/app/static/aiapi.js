// Loaded on every logged-in page: the right half of the dialogs of Claude and ChatGPT (ui.api_panel, 21.11.2026), the
// user's API key next to the plan. Saving sends the settings and, if typed, the key (the runner checks it); the key
// leaves the page once and is not kept here. All texts come from the server.
(function () {
  document.querySelectorAll("[data-api]").forEach(function (panel) {
    var provider = panel.dataset.api;
    var form = panel.querySelector("[data-api-form]");
    var state = panel.querySelector("[data-api-state]");
    if (!form) return;

    function say(text) { if (state) state.textContent = text; }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var body = new FormData(form);
      form.querySelector("[name=key]").value = "";   // the key does not stay in the page
      var typed = body.get("key");   // sealed for the runner (AgentHub.seal); without WebCrypto it goes as typed
      (typed ? AgentHub.seal("/ai/sealkey", typed) : Promise.resolve({ ok: false }))
        .then(function (sealed) {
          if (sealed.ok) { body.delete("key"); body.append("wrapped", JSON.stringify(sealed.wrapped)); }
          return AgentHub.send("/ai/" + provider + "/api", body);
        })
        .then(function (data) {
          if (!data.ok) { say(form.dataset.failed); return; }
          say(form.dataset.saved);
          setTimeout(function () { window.AgentHub.reload(); }, 900);
        })
        .catch(function () { say(form.dataset.failed); });
    });

    // Remove only the key: the field opens again in place for a new one; the page comes again
    // when the dialog closes (claude.js, ailink.js read dataset.apiChanged).
    var remove = panel.querySelector("[data-api-remove]");
    if (remove) remove.addEventListener("click", function () {
      remove.disabled = true;
      fetch("/ai/" + provider + "/api/remove", { method: "POST" }).then(function () {
        var key = form.querySelector("[name=key]");
        key.disabled = false;
        key.placeholder = form.dataset.new;
        key.closest(".setting").classList.remove("kept");
        say(form.dataset.none);
        remove.hidden = true;
        var dialog = panel.closest("dialog");
        if (dialog) dialog.dataset.apiChanged = "1";
      }, function () { remove.disabled = false; say(form.dataset.failed); });
    });
  });
})();
