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
      loading = loadScript(urls.xterm).then(function () { return loadScript(urls.fit); })
        .then(function () { return loadScript(urls.unicode); });
    }
    return loading;
  }

  // The system of a device decides the look of its terminal: "windows", "macos" or "linux" (everything else). The palettes
  // are variables (project.css), so a skin can bring its own.
  function family(osFamily, kind) {
    if (osFamily === "windows" || /^windows/.test(kind || "")) return "windows";
    if (osFamily === "macos" || kind === "mac") return "macos";
    return "linux";
  }
  var ANSI = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white", "brightBlack", "brightRed", "brightGreen",
              "brightYellow", "brightBlue", "brightMagenta", "brightCyan", "brightWhite"];
  function theme(kind) {
    var style = getComputedStyle(document.documentElement);
    function v(name) { return style.getPropertyValue("--term-" + kind + "-" + name).trim(); }
    var t = { background: v("bg"), foreground: v("fg"), cursor: v("cursor"), cursorAccent: v("bg"), selectionBackground: v("select") };
    ANSI.forEach(function (name, i) { t[name] = v(String(i)); });
    return t;
  }

  // options: box (the element for the terminal), urls {xterm, fit, unicode, css}, family() ("windows", "macos", "linux"),
  // notice (a line written once, at the first connection of this terminal) and closedNote (texts), visible() (is the
  // terminal on screen, for resizing), denied() (the server wants the password again), failed(code) (an error to show).
  function create(options) {
    var term = null, fit = null, socket = null, noticed = false, pending = 0;
    function open() { return !!socket && socket.readyState === 1; }
    function close() {
      if (socket) { try { socket.close(); } catch (e) {} socket = null; }
    }
    // The terminal follows its box (window, font, side by side or not): one place that fits it and tells the device its
    // new size, so long lines wrap where the shell on the device thinks they do.
    function refit() {
      if (!fit || (options.visible && !options.visible())) return;
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(function () { try { fit.fit(); } catch (e) {} });
    }
    function connect(shellUrl) {
      return load(options.urls).then(function () {
        var kind = options.family ? options.family() : "linux";
        options.box.dataset.term = kind;
        if (!term) {
          var style = getComputedStyle(document.documentElement);
          term = new window.Terminal({ cursorBlink: true, fontSize: 14, lineHeight: 1.15, scrollback: 10000, allowProposedApi: true,
            fontFamily: style.getPropertyValue("--font-term").trim() || "monospace", theme: theme(kind),
            windowsPty: kind === "windows" ? { backend: "conpty" } : undefined });
          fit = new window.FitAddon.FitAddon();
          term.loadAddon(fit);
          if (window.Unicode11Addon) {
            term.loadAddon(new window.Unicode11Addon.Unicode11Addon());
            term.unicode.activeVersion = "11";
          }
          term.open(options.box);
          term.onData(function (text) { if (open()) socket.send(JSON.stringify({ in: text })); });
          term.onResize(function (size) { if (open()) socket.send(JSON.stringify({ size: [size.cols, size.rows] })); });
          if (window.ResizeObserver) new ResizeObserver(refit).observe(options.box);
          else window.addEventListener("resize", refit);
          if (document.fonts && document.fonts.ready) document.fonts.ready.then(refit);
        } else {
          term.options.theme = theme(kind);
        }
        fit.fit();
        if (!noticed && options.notice) { term.writeln("\x1b[2m" + options.notice + "\x1b[0m"); noticed = true; }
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
      fit: refit,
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
  return { create: create, family: family };
})();
