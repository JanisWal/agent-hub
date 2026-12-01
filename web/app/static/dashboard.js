// Dashboard: greeting, "new project" dialog and the two-step delete dialog.
// Needs core.js. The page of tiles is pages.js.
(function () {
  function $(selector, root) { return (root || document).querySelector(selector); }

  // Greeting by the visitor's local time: 6-12 morning, 12-17 midday, 17-23 evening, 23-6 night.
  var greeting = $("#greeting");
  if (greeting) {
    var hour = new Date().getHours();
    var part = hour >= 6 && hour < 12 ? "morning" : hour >= 12 && hour < 17 ? "noon"
      : hour >= 17 && hour < 23 ? "evening" : "night";
    greeting.textContent = greeting.dataset[part] + ", " + greeting.dataset.name;
  }

  var createDialog = $("#create-dialog");
  var newProject = $("#new-project");
  if (createDialog && newProject) {
    newProject.addEventListener("click", function () {
      createDialog.showModal();
      $("input", createDialog).focus();
    });
    createDialog.addEventListener("close", function () {
      var form = $("form", createDialog);
      form.reset();
      AgentHub.clear(form);
    });
  }

  // Bringing in a project from a ZIP (web/app/projectzip.py): upload in pieces, then the server sets it up (and the runner
  // commits the code); the new project opens when it is there. All texts come from the server.
  var importOpen = $("#import-open");
  var importFile = $("#import-file");
  var importNote = $("#import-note");
  if (importOpen && importFile && importNote) {
    var PIECE = 8 * 1024 * 1024;
    var say = function (text) { importNote.textContent = text || ""; importNote.hidden = !text; };
    var fail = function (reason) {
      importOpen.disabled = false;
      say(importNote.dataset["failed" + (reason ? "-" + reason : "")] || importNote.dataset.failed);
    };
    importOpen.addEventListener("click", function () { importFile.click(); });
    importFile.addEventListener("change", function () {
      var file = importFile.files[0];
      importFile.value = "";
      if (!file) return;
      importOpen.disabled = true;
      var send = function (offset) {
        say(importNote.dataset.uploading + " " + Math.floor(offset * 100 / file.size) + " %");
        return AgentHub.send("/import/upload?offset=" + offset + "&total=" + file.size,
                             file.slice(offset, Math.min(offset + PIECE, file.size)));
      };
      var upload = function (offset) {
        return send(offset).then(function (data) {
          if (!data.ok) throw data;
          return data.state === "done" ? true : upload(Math.min(offset + PIECE, file.size));
        });
      };
      var follow = function (id) {
        AgentHub.send("/import/" + id).then(function (data) {
          if (data.state === "ok") { location.href = "/projects/" + data.project; }
          else if (data.state === "failed") { fail(data.reason); }
          else { say(importNote.dataset[data.state === "code" ? "code" : "building"]); setTimeout(function () { follow(id); }, 1500); }
        }).catch(function () { setTimeout(function () { follow(id); }, 3000); });
      };
      upload(0).then(function () { return AgentHub.send("/import/start", null); }).then(function (data) {
        if (!data.ok) throw data;
        say(importNote.dataset.building);
        follow(data.id);
      }).catch(function (problem) { fail(problem && problem.reason); });
    });
    createDialog.addEventListener("close", function () { say(""); importOpen.disabled = false; });
  }

  // Deleting: step 1 asks "sure?", step 2 asks for the password, both can be cancelled.
  var deleteDialog = $("#delete-dialog");
  if (deleteDialog) {
    var step1 = $('[data-step="1"]', deleteDialog);
    var step2 = $('[data-step="2"]', deleteDialog);
    var wrong = $("#delete-error");
    var wrongText = wrong.textContent; // the lock message replaces it for a while
    var password = $('input[name="password"]', deleteDialog);
    var projectId = null;

    deleteDialog.addEventListener("close", function () {
      step1.hidden = false;
      step2.hidden = true;
      wrong.hidden = true;
      password.value = "";
      AgentHub.clear(step2);
    });

    document.addEventListener("click", function (event) {
      var button = event.target.closest(".tile-delete");
      if (!button) return;
      projectId = button.dataset.id;
      $("#delete-name").textContent = $(".tile-name", button.closest(".tile")).textContent;
      deleteDialog.showModal();
    });

    $("[data-yes]", deleteDialog).addEventListener("click", function () {
      step1.hidden = true;
      step2.hidden = false;
      password.focus();
    });

    step2.addEventListener("submit", function (event) {
      event.preventDefault();
      if (!AgentHub.validate(step2)) return;
      wrong.hidden = true;
      wrong.textContent = wrongText;
      function answered(code, message) {   // 403: wrong password; 429: locked for a while; anything else: done
        if (code === 403) {
          wrong.hidden = false;
          password.select();
        } else if (code === 429) {
          wrong.textContent = message;
          wrong.hidden = false;
        } else {
          AgentHub.reload();
        }
      }
      AgentHub.send("/projects/" + projectId + "/delete", new FormData(step2))
        .then(function (data) { answered(data.http, data.message); }, function (problem) {
          if (problem.http) answered(problem.http, "");
          else wrong.hidden = false;
        });
    });
  }

  // The lamp, headline and text of every project follow the server through the page's one timer (core.js, Janis
  // 22.11.2026: "the test is still running" stood there until the page was opened again); not while a tile is dragged.
  if (window.AgentHub && AgentHub.live) {
    AgentHub.live({
      every: 30000,
      parts: function () {
        return Array.prototype.map.call(document.querySelectorAll(".tile-live[id]"), function (el) { return el.id; });
      },
    });
  }
})();
