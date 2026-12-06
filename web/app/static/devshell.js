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

  // The shell end to end (04.12.2026): the page makes a session key, seals it for the broker (AgentHub.seal, the same
  // block as for secrets) and from then on every frame is AES-GCM with a counter: the web service and Cloudflare carry
  // only ciphertext and can neither read the terminal nor type into it. Frame = iv (4 bytes direction, 8 bytes counter)
  // + data, base64 in the JSON {"e": frame} going out; coming in the same bytes as a binary frame. A page without
  // WebCrypto (plain http) falls back to the old plain way, and the terminal says so (transitional until the hub
  // answers on HTTPS only).
  var AAD = new TextEncoder().encode("hub-shell-v1"), TO_BROKER = 1, FROM_BROKER = 2;
  function ivFor(direction, counter) {
    var iv = new Uint8Array(12), view = new DataView(iv.buffer);
    view.setUint32(0, direction);
    view.setUint32(8, counter);
    return iv;
  }
  function b64(bytes) { var s = ""; bytes.forEach(function (x) { s += String.fromCharCode(x); }); return btoa(s); }
  // The frames of one session: counters and the key. `seal(object)` -> Promise of the base64 frame, `open(buffer)` ->
  // Promise of the bytes (rejects on a wrong counter or a frame that does not authenticate).
  function frames(key) {
    var out = 0, inn = 0;
    return {
      seal: function (data) {
        var iv = ivFor(TO_BROKER, out++);
        return crypto.subtle.encrypt({ name: "AES-GCM", iv: iv, additionalData: AAD }, key, data).then(function (c) {
          var frame = new Uint8Array(12 + c.byteLength);
          frame.set(iv); frame.set(new Uint8Array(c), 12);
          return b64(frame);
        });
      },
      open: function (buffer) {
        var frame = new Uint8Array(buffer), iv = ivFor(FROM_BROKER, inn++);
        for (var i = 0; i < 12; i++) if (frame[i] !== iv[i]) return Promise.reject(new Error("counter"));
        return crypto.subtle.decrypt({ name: "AES-GCM", iv: iv, additionalData: AAD }, key, frame.slice(12)).then(function (p) { return new Uint8Array(p); });
      }
    };
  }
  // A fresh session key sealed for the broker: Promise of {key, wrapped}, or {plain: true} without WebCrypto.
  function session() {
    if (!(window.crypto && window.crypto.subtle)) return Promise.resolve({ plain: true });
    return crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt", "decrypt"]).then(function (key) {
      return crypto.subtle.exportKey("raw", key).then(function (raw) {
        return AgentHub.seal("/devices/sealkey", b64(new Uint8Array(raw))).then(function (sealed) {
          if (!sealed.ok) return { error: sealed.error };
          return { key: key, wrapped: sealed.wrapped };
        });
      });
    });
  }

  // Characters per message: even where JSON escapes every one of them, the frame stays below the web service's limit.
  var PIECE = 8000;
  // A heartbeat in the clear (it carries nothing): proxies cut a connection that was quiet for about 100 seconds, and the
  // web service keeps the password's grant alive while the shell is open.
  var BEAT = 25000;
  var MAC = /Mac|iPhone|iPad/.test(navigator.platform);

  // options: box (the element for the terminal), urls {xterm, fit, unicode, css}, family() ("windows", "macos", "linux"),
  // notices {secure, plain} (one line, written once at the first connection of this terminal) and closedNote (texts),
  // visible() (is the terminal on screen, for resizing), denied() (the server wants the password again), lost(seconds)
  // (the connection ended after that many seconds; without it the terminal only says so), failed(code) (an error to show),
  // ready() (the device answers on a new connection, so an earlier error no longer holds).
  function create(options) {
    var term = null, fit = null, socket = null, noticed = false, pending = 0, settle = 0, channel = null, order = Promise.resolve();
    function open() { return !!socket && socket.readyState === 1; }
    var ended = null;                        // the connection the page closed itself: no note, no new password
    function close() {
      if (socket) { ended = socket; try { socket.close(); } catch (e) {} socket = null; }
    }
    // What the page sends: {in: text} or {size: [cols, rows]}. A long input (a paste) goes out in pieces, because the web
    // service and the broker take only frames and writes of a limited size. A piece never splits a surrogate pair.
    function send(object) {
      if (!open()) return false;
      var text = object.in;
      if (typeof text !== "string" || text.length <= PIECE) { post(object); return true; }
      for (var from = 0, to; from < text.length; from = to) {
        to = Math.min(from + PIECE, text.length);
        var last = text.charCodeAt(to - 1);
        if (to < text.length && last >= 0xD800 && last <= 0xDBFF) to -= 1;
        post({ in: text.slice(from, to) });
      }
      return true;
    }
    // One message. Encrypted frames go out in the order of their counters, whatever the browser's crypto takes for each.
    function post(object) {
      var mine = socket;
      if (!channel) { mine.send(JSON.stringify(object)); return true; }
      var sealed = channel.seal(new TextEncoder().encode(JSON.stringify(object)));
      order = order.then(function () { return sealed; }).then(function (frame) { if (socket === mine) mine.send(JSON.stringify({ e: frame })); },
                                                              function () { mine.close(); });
    }
    // The terminal follows its box (window, font, side by side or not): one place that fits it and tells the device its
    // new size, so long lines wrap where the shell on the device thinks they do.
    // Fit at the next frame and once more when the layout has settled: a window that is still moving (the dialog's own
    // transition) can report a size that is not its last.
    function refit() {
      if (!fit || (options.visible && !options.visible())) return;
      var now = function () { try { fit.fit(); } catch (e) {} };
      cancelAnimationFrame(pending);
      clearTimeout(settle);
      pending = requestAnimationFrame(now);
      settle = setTimeout(now, 300);
    }
    function connect(shellUrl) {
      return Promise.all([load(options.urls), session()]).then(function (parts) {
        var made = parts[1];
        if (made.error) { if (options.failed) options.failed(made.error); return; }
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
          // Ctrl+C (Cmd+C on a Mac) copies what is selected, else it stops the running command as always. Outside a Mac,
          // Ctrl+V is left to the browser, which then pastes (a Mac pastes with Cmd+V and keeps Ctrl+V for the shell).
          term.attachCustomKeyEventHandler(function (e) {
            if (!MAC && e.type === "keydown" && e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "v") return false;
            if (e.type === "keydown" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "c" && term.hasSelection()) {
              if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(term.getSelection()).catch(function () {});
              term.clearSelection();
              return false;
            }
            return true;
          });
          term.onData(function (text) { send({ in: text }); });
          term.onResize(function (size) { send({ size: [size.cols, size.rows] }); });
          // The wheel moves the terminal only, never the page behind it, also at the top and the bottom of its history.
          options.box.addEventListener("wheel", function (e) {
            var view = options.box.querySelector(".xterm-viewport");
            var room = view ? (e.deltaY < 0 ? view.scrollTop > 0 : view.scrollTop + view.clientHeight < view.scrollHeight - 1) : false;
            if (!room) e.preventDefault();
          }, { passive: false });
          if (window.ResizeObserver) new ResizeObserver(refit).observe(options.box);
          else window.addEventListener("resize", refit);
          if (document.fonts && document.fonts.ready) document.fonts.ready.then(refit);
        } else {
          term.options.theme = theme(kind);
        }
        fit.fit();
        if (!noticed && options.notices) { term.writeln("\x1b[2m" + (made.plain ? options.notices.plain : options.notices.secure) + "\x1b[0m"); noticed = true; }
        channel = made.plain ? null : frames(made.key);
        order = Promise.resolve();
        var proto = location.protocol === "https:" ? "wss://" : "ws://";
        var mine = new WebSocket(proto + location.host + shellUrl + "?cols=" + term.cols + "&rows=" + term.rows);
        socket = mine;
        var mineChannel = channel, reading = Promise.resolve();
        mine.binaryType = "arraybuffer";
        var beat = 0, since = Date.now();
        mine.onopen = function () {
          mine.send(JSON.stringify(made.plain ? { plain: true } : { seal: made.wrapped }));
          beat = setInterval(function () { if (mine.readyState === 1) mine.send(JSON.stringify({ ping: 1 })); }, BEAT);
        };
        var answered = false;
        mine.onmessage = function (event) {
          if (typeof event.data === "string") {
            var m = {};
            try { m = JSON.parse(event.data); } catch (e) {}
            if (m.error && options.failed) options.failed(m.error);
            return;
          }
          if (!answered) { answered = true; if (options.ready) options.ready(); }
          if (!mineChannel) { term.write(new Uint8Array(event.data)); return; }
          var opened = mineChannel.open(event.data);   // counters are taken in arrival order, the writes follow in it too
          reading = reading.then(function () { return opened; }).then(function (bytes) { term.write(bytes); },
                                                                      function () { if (socket === mine) mine.close(); });
        };
        mine.onclose = function (event) {
          clearInterval(beat);
          if (ended === mine || (socket && socket !== mine)) return;   // closed on purpose or replaced: nothing to say
          socket = null;
          if (event.code === 4403) { if (options.denied) options.denied(); return; }
          if (term) term.writeln("\r\n\x1b[2m" + options.closedNote + "\x1b[0m");
          if (options.lost) options.lost((Date.now() - since) / 1000);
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
        if (!send({ in: text })) return false;
        if (term) term.focus();
        return true;
      }
    };
  }
  // The small button of a console opens the tips: a whole view like the assistant, not a hint (devicepage.tips_view).
  document.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-console-tips]") : null;
    var view = document.getElementById("device-tips");
    if (button && view && !view.open) view.showModal();
  });

  return { create: create, family: family, frames: frames };
})();
