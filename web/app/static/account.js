// The account page (accountpage.py). Name and language are saved as soon as they change (the page then comes back in
// the chosen language), so is the choice for requests from the chat. Deleting the account asks for the password in a dialog; afterwards the login page opens.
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
  var chatError = chat.querySelector(".acc-chat-error");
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

  var open = root.querySelector("[data-account-delete]");
  if (!open) return;   // the owner hands the role on before he can delete the account
  var dialog = document.getElementById("account-delete-dialog");
  var form = dialog.querySelector("form");
  var error = dialog.querySelector("[data-error]");
  var network = root.querySelector(".sys-wrap").dataset.network;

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
    fetch(form.dataset.url, { method: "POST", body: new FormData(form) })
      .then(function (response) {
        if (response.ok) { window.location.href = "/login"; return; }
        return response.json().then(function (data) { show(data.message); }, function () { show(""); });
      })
      .catch(function () { show(""); });
  });
})();
