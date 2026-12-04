// The terminal of a device in the browser (xterm.js), one block for the device window and the setup assistant: it loads
// xterm once, opens the WebSocket of the shell (routes/devices.py) and passes keys and size. `type` puts text in
// without running it (the arrow "Übernehmen" of the assistant). Needs core.js.
var DeviceShell = (function () {
  "use strict";
  var loading = null;
  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = src; s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  function load(urls) {
    if (window.Terminal) return Promise.resolve();
    if (!loading) {
      var css = document.createElement("link");
      css.rel = "stylesheet"; css.href = urls.css;
      document.head.appendChild(css);
      loading = loadScript(urls.xterm).then(function () { return loadScript(urls.fit); });
    }
    return loading;
  }

  // options: box (the element for the terminal), urls {xterm, fit, css}, note and closedNote (texts), visible() (is the
  // terminal on screen, for resizing), denied() (the server wants the password again), failed(code) (an error to show).
  function create(options) {
    var term = null, fit = null, socket = null;
    function open() { return !!socket && socket.readyState === 1; }
    function close() {
      if (socket) { try { socket.close(); } catch (e) {} socket = null; }
    }
    function connect(shellUrl) {
      return load(options.urls).then(function () {
        if (!term) {
          var style = getComputedStyle(document.documentElement);
          term = new window.Terminal({ cursorBlink: true, fontSize: 13, scrollback: 4000,
            fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
            theme: { background: style.getPropertyValue("--term-bg").trim(), foreground: style.getPropertyValue("--term-fg").trim(),
                     cursor: style.getPropertyValue("--accent").trim() } });
          fit = new window.FitAddon.FitAddon();
          term.loadAddon(fit);
          term.open(options.box);
          term.onData(function (text) { if (open()) socket.send(JSON.stringify({ in: text })); });
          term.onResize(function (size) { if (open()) socket.send(JSON.stringify({ size: [size.cols, size.rows] })); });
          window.addEventListener("resize", function () { if (fit && (!options.visible || options.visible())) fit.fit(); });
        }
        fit.fit();
        term.writeln("\x1b[2m" + options.note + "\x1b[0m");
        var proto = location.protocol === "https:" ? "wss://" : "ws://";
        var mine = new WebSocket(proto + location.host + shellUrl + "?cols=" + term.cols + "&rows=" + term.rows);
        socket = mine;
        mine.binaryType = "arraybuffer";
        mine.onmessage = function (event) {
          if (typeof event.data === "string") {
            var m = {};
            try { m = JSON.parse(event.data); } catch (e) {}
            if (m.error && options.failed) options.failed(m.error);
            return;
          }
          term.write(new Uint8Array(event.data));
        };
        mine.onclose = function (event) {
          if (socket === mine) socket = null;
          if (event.code === 4403) { if (options.denied) options.denied(); return; }
          if (term) term.writeln("\r\n\x1b[2m" + options.closedNote + "\x1b[0m");
        };
        term.focus();
      }, function () { if (options.failed) options.failed("failed"); });
    }
    return {
      connect: connect, close: close, open: open,
      fit: function () { if (fit) fit.fit(); },
      focus: function () { if (term) term.focus(); },
      // Text into the shell without Enter: the user decides when it runs.
      type: function (text) {
        if (!open()) return false;
        socket.send(JSON.stringify({ in: text }));
        if (term) term.focus();
        return true;
      }
    };
  }
  return { create: create };
})();
