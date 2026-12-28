/* Spectra bridge — her sayfanın en başında (document-start, yalnız top frame) enjekte edilir.
 * Önüne `window.__FW_CONFIG__ = {...}` eklenir. Tüm platformlarda aynı Promise tabanlı RPC'yi sağlar. */
(function () {
  "use strict";
  if (window.__spectra__) return;
  var C = window.__FW_CONFIG__ || {};
  var pending = new Map(), listeners = new Map(), seq = 0;

  function SpectraError(m) { var e = new Error(m.message); e.name = "SpectraError"; e.code = m.code; e.data = m.data; return e; }

  function nativePost(s) {
    if (window.chrome && window.chrome.webview) return window.chrome.webview.postMessage(s);
    var h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.fw;
    if (h) return h.postMessage(s);
    if (window.__SPECTRA_MOBILE__) {
      var mb = window.__SPECTRA_MOBILE__;
      fetch(mb.base + "/_fw/rpc", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-FW-Token": mb.token },
        body: s
      }).catch(function (e) { console.error("[spectra] mobile rpc error:", e); });
      return;
    }
    throw new Error("[spectra] native bridge not available");
  }
  if (window.__SPECTRA_MOBILE__ && typeof EventSource !== "undefined") {
    var _mb = window.__SPECTRA_MOBILE__;
    var _es = new EventSource(_mb.base + "/_fw/events?token=" + encodeURIComponent(_mb.token));
    _es.addEventListener("msg", function (ev) { try { recv(ev.data); } catch (e) { console.error(e); } });
    _es.addEventListener("eval", function (ev) { try { (0, eval)(JSON.parse(ev.data)); } catch (e) { console.error(e); } });
  }
  function send(obj) { obj._fw = C.token; nativePost(JSON.stringify(obj)); }

  function invoke(method, params, opts) {
    return new Promise(function (resolve, reject) {
      var id = ++seq, t;
      pending.set(id, { resolve: resolve, reject: reject, method: method });
      var ms = opts && opts.timeout;
      if (ms) t = setTimeout(function () { if (pending.delete(id)) reject(new Error("[spectra] '" + method + "' timed out after " + ms + "ms")); }, ms);
      if (t) { var p = pending.get(id); p.t = t; }
      try { send({ jsonrpc: "2.0", id: id, method: method, params: params === undefined ? {} : params }); }
      catch (e) { pending.delete(id); reject(e); }
    });
  }
  function notify(method, params) { try { send({ jsonrpc: "2.0", method: method, params: params || {} }); } catch (e) { console.error(e); } }

  function listen(name, cb) {
    var s = listeners.get(name); if (!s) listeners.set(name, s = new Set());
    s.add(cb); return function () { s.delete(cb); };
  }
  function emit(name, payload) { notify("spectra.emit", { name: name, payload: payload === undefined ? null : payload }); }
  function dispatchEvent(name, payload) {
    (listeners.get(name) || []).forEach(function (cb) { try { cb(payload); } catch (e) { console.error(e); } });
    (listeners.get("*") || []).forEach(function (cb) { try { cb({ name: name, payload: payload }); } catch (e) { console.error(e); } });
  }

  function recv(str) {
    var m = typeof str === "string" ? JSON.parse(str) : str;
    if (Array.isArray(m)) return m.forEach(recv);
    if (m.id !== undefined && m.id !== null && pending.has(m.id)) {
      var p = pending.get(m.id); pending.delete(m.id); if (p.t) clearTimeout(p.t);
      if (m.error) { var err = SpectraError(m.error); if (C.dev) showError("RPC · " + p.method, err.message, m.error.data && (m.error.data.path ? "path: " + m.error.data.path + "\nexpected: " + m.error.data.expected : String(m.error.data))); p.reject(err); }
      else p.resolve(m.result);
    } else if (m.method === "event") {
      var n = m.params.name, pl = m.params.payload;
      if (n === "spectra:reload") return location.reload();
      if (n === "spectra:dev-error") return C.dev && showError(pl.title, pl.message, pl.detail);
      dispatchEvent(n, pl);
    }
  }

  // ---- Yakalanmamış UI (JS) hatalarını backend / Prism'e bildir -------------------------
  function reportUiError(kind, message, source, line, col, stack) {
    try {
      notify("spectra.uiError", {
        kind: String(kind || "error"),
        message: String(message || "Unknown UI error"),
        source: String(source || location.href || ""),
        line: Number(line || 0),
        col: Number(col || 0),
        stack: String(stack || "").slice(0, 4000)
      });
    } catch (e) {}
  }
  window.addEventListener("error", function (ev) {
    var err = ev && ev.error;
    var msg = (ev && ev.message) || (err && err.message) || "Script error";
    reportUiError("error", msg, ev && ev.filename, ev && ev.lineno, ev && ev.colno, err && err.stack);
  });
  window.addEventListener("unhandledrejection", function (ev) {
    var r = ev && ev.reason;
    var msg = (r && r.message) ? r.message : String(r || "Unhandled promise rejection");
    reportUiError("unhandledrejection", msg, location.href, 0, 0, r && r.stack);
  });

  // ---- Dev error overlay (yalnızca dev) -------------------------------------------------
  var overlay, errors = [];
  function showError(title, message, detail) {
    if (!C.dev) return;
    errors.push({ title: title, message: message, detail: detail });
    if (!overlay) {
      var host = document.createElement("div"); host.id = "__fw_overlay";
      host.style.cssText = "position:fixed;inset:0;z-index:2147483647;";
      overlay = host.attachShadow({ mode: "open" });
      (document.documentElement || document).appendChild(host);
      overlay.host.addEventListener("keydown", function () {});
      window.addEventListener("keydown", function (e) { if (e.key === "Escape") clear(); });
    }
    render();
  }
  function clear() { errors = []; if (overlay) { overlay.host.remove(); overlay = null; } }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]; }); }
  function render() {
    overlay.innerHTML = '<style>.b{position:fixed;inset:0;background:rgba(0,0,0,.72);display:flex;align-items:center;justify-content:center;font:13px/1.5 ui-monospace,Menlo,Consolas,monospace}' +
      '.m{background:#1b1011;color:#ffd7d7;border:1px solid #ff4d4f;border-radius:10px;max-width:min(860px,92vw);max-height:84vh;overflow:auto;padding:18px 22px;box-shadow:0 10px 50px #000}' +
      'h1{margin:0 0 10px;font-size:15px;color:#ff7875}h2{margin:14px 0 4px;font-size:13px;color:#ff9c9e}pre{white-space:pre-wrap;margin:4px 0;color:#ffc9c9}' +
      'button{float:right;background:#ff4d4f;color:#fff;border:0;border-radius:6px;padding:5px 12px;cursor:pointer}small{opacity:.6}</style>' +
      '<div class="b"><div class="m"><button id="x">Kapat (Esc)</button><h1>⚠ Spectra Dev Error · ' + errors.length + '</h1>' +
      errors.slice(-6).map(function (e) { return "<h2>" + esc(e.title) + "</h2><pre>" + esc(e.message) + "</pre>" + (e.detail ? "<pre><small>" + esc(e.detail) + "</small></pre>" : ""); }).join("") + "</div></div>";
    overlay.getElementById("x").onclick = clear;
  }
  if (C.dev) {
    window.addEventListener("error", function (e) { showError("Uncaught error", e.message, (e.filename || "") + ":" + e.lineno); });
    window.addEventListener("unhandledrejection", function (e) { var r = e.reason; showError("Unhandled promise rejection", r && r.message || String(r), r && r.stack); });
  }

  // ---- Pencere kontrolleri: sürükleme / boyutlandırma ----------------------------------
  var NO_DRAG = "[data-py-no-drag],button,a,input,select,textarea,label,[contenteditable='true']";
  document.addEventListener("mousedown", function (e) {
    if (e.button !== 0) return;
    var t = e.target.closest && e.target.closest("[data-py-resize]");
    if (t) { e.preventDefault(); return notify("window.startResize", { edge: t.getAttribute("data-py-resize") }); }
    var r = e.target.closest && e.target.closest("[data-py-drag-region]");
    if (!r) return;
    var inter = e.target.closest(NO_DRAG); if (inter && r.contains(inter)) return;
    if (e.detail === 2) return notify("window.toggleMaximize");
    e.preventDefault(); notify("window.startDrag", { screenX: e.screenX, screenY: e.screenY });
  }, true);

  function installEdges() {
    if (C.decorations !== false || C.resizable === false || C.platform === "darwin" || C.autoResizeEdges === false) return;
    if (document.querySelector("[data-py-resize]")) return;
    var T = 5, K = 10, defs = {
      n: "top:0;left:" + K + "px;right:" + K + "px;height:" + T + "px;cursor:ns-resize",
      s: "bottom:0;left:" + K + "px;right:" + K + "px;height:" + T + "px;cursor:ns-resize",
      w: "left:0;top:" + K + "px;bottom:" + K + "px;width:" + T + "px;cursor:ew-resize",
      e: "right:0;top:" + K + "px;bottom:" + K + "px;width:" + T + "px;cursor:ew-resize",
      nw: "top:0;left:0;width:" + K + "px;height:" + K + "px;cursor:nwse-resize",
      se: "bottom:0;right:0;width:" + K + "px;height:" + K + "px;cursor:nwse-resize",
      ne: "top:0;right:0;width:" + K + "px;height:" + K + "px;cursor:nesw-resize",
      sw: "bottom:0;left:0;width:" + K + "px;height:" + K + "px;cursor:nesw-resize" };
    Object.keys(defs).forEach(function (k) {
      var d = document.createElement("div"); d.setAttribute("data-py-resize", k); d.setAttribute("data-fw-auto", "");
      d.style.cssText = "position:fixed;z-index:2147483646;" + defs[k]; document.body.appendChild(d);
    });
  }

  // ---- res:// / app:// yeniden yazımı (Windows: https://res.localhost) -------------------
  var MAP = C.schemeMap || null;   // {"res://":"https://res.localhost/","app://localhost/":"https://app.localhost/"}
  function resolve(u) {
    if (!MAP || typeof u !== "string") return u;
    for (var k in MAP) if (u.indexOf(k) === 0) return MAP[k] + u.slice(k.length);
    return u;
  }
  if (MAP) {
    var ATTRS = { src: 1, href: 1, poster: 1, srcset: 1 };
    var _set = Element.prototype.setAttribute;
    Element.prototype.setAttribute = function (n, v) { return _set.call(this, n, ATTRS[n] ? resolve(v) : v); };
    var _fetch = window.fetch;
    window.fetch = function (i, o) { return _fetch.call(this, i instanceof Request ? i : resolve(String(i)), o); };
    var _open = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (m, u) { arguments[1] = resolve(String(u)); return _open.apply(this, arguments); };
    [["HTMLImageElement", "src"], ["HTMLMediaElement", "src"], ["HTMLSourceElement", "src"], ["HTMLScriptElement", "src"], ["HTMLLinkElement", "href"]].forEach(function (p) {
      var proto = window[p[0]] && window[p[0]].prototype, d = proto && Object.getOwnPropertyDescriptor(proto, p[1]);
      if (d && d.set) Object.defineProperty(proto, p[1], { get: d.get, set: function (v) { d.set.call(this, resolve(v)); }, configurable: true, enumerable: true });
    });
    var fixCss = function (t) { return typeof t === "string" ? t.replace(/(res:\/\/|app:\/\/localhost\/)/g, function (m) { return MAP[m] || m; }) : t; };
    var fix = function (el) { if (el.tagName === "STYLE" && el.textContent) { var c = fixCss(el.textContent); if (c !== el.textContent) el.textContent = c; }
      var st = el.getAttribute && el.getAttribute("style"); if (st && fixCss(st) !== st) _set.call(el, "style", fixCss(st));
      if (el.getAttribute) ["src", "href", "poster"].forEach(function (a) { var v = el.getAttribute(a); if (v && resolve(v) !== v) _set.call(el, a, resolve(v)); }); };
    new MutationObserver(function (ms) { ms.forEach(function (m) {
      if (m.type === "attributes") fix(m.target);
      m.addedNodes && m.addedNodes.forEach(function (n) { if (n.nodeType === 1) { fix(n); n.querySelectorAll && n.querySelectorAll("[src],[href],[poster]").forEach(fix); } });
    }); }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["src", "href", "poster", "style"] });
  }

  if (window.chrome && window.chrome.webview) window.chrome.webview.addEventListener("message", function (e) { recv(e.data); });

  // ---- Web Notification API → yerel (OS) bildirim. WebKitGTK/WKWebView'da yoktur; WebView2'de tutarlılık için de ezilir.
  if (C.notificationPolyfill !== false) {
    var live = new Map(), nseq = 0;
    var FWN = function (title, opts) {
      opts = opts || {}; var self = this;
      this.title = String(title); this.body = opts.body || ""; this.tag = opts.tag || ("fw-" + (++nseq)); this.data = opts.data;
      this.onclick = this.onclose = this.onerror = null; live.set(this.tag, this);
      invoke("app.notify", { title: this.title, body: String(this.body), tag: this.tag, silent: !!opts.silent, urgency: opts.requireInteraction ? "critical" : "normal" })
        .catch(function (e) { if (typeof self.onerror === "function") self.onerror(e); });
    };
    FWN.permission = "granted"; FWN.maxActions = 0;
    FWN.requestPermission = function (cb) { if (cb) cb("granted"); return Promise.resolve("granted"); };
    FWN.prototype.close = function () {};
    FWN.prototype.addEventListener = function (t, f) { if (t === "click") this.onclick = f; };
    try { Object.defineProperty(window, "Notification", { value: FWN, configurable: true, writable: true }); } catch (e) { window.Notification = FWN; }
    listen("notification-click", function (p) { var n = p && live.get(p.tag); if (n && typeof n.onclick === "function") n.onclick({ type: "click", target: n }); });
  }

  var __bridge__ = { invoke: invoke, notify: notify, listen: listen, emit: emit, _recv: recv, resolve: resolve,
                     showError: showError, config: C, version: C.version };
  window.__spectra__ = __bridge__;
  // CSS kancaları: <html data-fw-transparent> (RGBA pencere aktifse), <html data-fw-maximized>
  if (C.transparent) document.documentElement.setAttribute("data-fw-transparent", "");
  function maxState() { var m = window.outerWidth >= screen.availWidth - 2 && window.outerHeight >= screen.availHeight - 2;
    document.documentElement.toggleAttribute("data-fw-maximized", m); }
  window.addEventListener("resize", maxState); window.addEventListener("DOMContentLoaded", maxState);
  window.addEventListener("DOMContentLoaded", installEdges);
  if (C.dev) {
    window.addEventListener("keydown", function (e) {
      if (e.key === "F12" || ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "D" || e.key === "d"))) {
        invoke("prism.open_ui", {}).catch(function () {});
      }
    });
  }
  window.addEventListener("load", function () { notify("spectra.ready", { url: location.href }); });
})();
