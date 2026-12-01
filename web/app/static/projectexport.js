// The whole project as one ZIP (web/app/projectzip.py): the runner packs the code (as for the code download), then the
// hub builds the ZIP while it is sent. Without the code if the runner can not. All texts come from the server.
(function () {
  var button = document.querySelector("[data-export-project]");
  var match = location.pathname.match(/\/projects\/(\d+)/);
  if (!button || !match) return;
  var base = "/projects/" + match[1];
  var note = document.querySelector("[data-export-project-note]");
  var WAIT_FOR = 190000;   // ms: the hub gives up a request after three minutes (exports.WAIT_SECONDS)

  function say(text) { note.textContent = text || ""; note.hidden = !text; }
  function download(query) {
    button.disabled = false;
    say(query ? "" : note.dataset.nocode);
    location.href = base + "/project.zip" + query;
  }

  button.addEventListener("click", function () {
    button.disabled = true;
    say(note.dataset.wait);
    var since = Date.now();
    AgentHub.send(base + "/export", new FormData()).then(function (data) {
      if (!data.ok) return download("");
      (function ask() {
        AgentHub.send(base + "/export/" + data.id).then(function (s) {
          if (s.state === "ready") download("?export=" + data.id);
          else if (s.state === "waiting" && Date.now() - since < WAIT_FOR) setTimeout(ask, 1500);
          else download("");
        }).catch(function () { download(""); });
      })();
    }).catch(function () { download(""); });
  });
})();
