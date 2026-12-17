/* medic-center Dashboard – rein lesende Oberfläche, ohne Framework und ohne Build-Schritt.
 *
 * Sicherheitsregel: Alles aus der API ist nicht vertrauenswürdig (Fallinhalt kann HTML oder
 * Skripte enthalten). Inhalte kommen ausschließlich als Textknoten ins DOM (createElement,
 * textContent, createTextNode). Es gibt keine HTML-Zeichenketten, die geparst werden, und nur
 * GET-Anfragen an /api/*.
 */
(function () {
  "use strict";

  // ---------------------------------------------------------------- Konstanten
  var REQUEST_TIMEOUT_MS = 8000;
  var POLL_MS = 5000;
  var SSE_SILENCE_MS = 10000; // Vertrag: alle 2 s ein update; länger still heißt ausgefallen
  var SSE_RETRY_MS = 15000;
  var LIMITS = ["50", "100", "200", "500"];
  var FAILURE_TTL_MS = 15000; // so lange gilt ein gescheiterter Teilbereich ohne neuen Versuch als gestört
  var ALERT_WINDOW_S = 600; // Übersicht zählt Meldungen der letzten 10 Minuten (Echtzeit)

  var GROUPS = ["fallstrom", "eingang", "ueberweisung", "arztbrief", "abrechnung", "kritiker", "betrieb", "datenschutz"];
  var GROUP_LABEL = {
    fallstrom: "Fallstrom",
    eingang: "Eingang",
    ueberweisung: "Überweisung",
    arztbrief: "Arztbrief",
    abrechnung: "Abrechnung",
    kritiker: "Kritiker",
    betrieb: "Betrieb",
    datenschutz: "Datenschutz",
  };

  // kind: ok | info | warn | bad | idle. Jede Farbe hat zusätzlich Symbol und Text.
  var AGENT_STATUS = {
    bereit: { kind: "ok", sym: "●", label: "bereit" },
    arbeitet: { kind: "info", sym: "▶", label: "arbeitet" },
    startet: { kind: "info", sym: "…", label: "startet" },
    gedrosselt: { kind: "warn", sym: "◐", label: "gedrosselt" },
    wiederholt: { kind: "warn", sym: "↻", label: "wiederholt" },
    gestoppt: { kind: "idle", sym: "■", label: "gestoppt (sauber beendet)" },
    ausgefallen: { kind: "bad", sym: "✕", label: "ausgefallen" },
    "kein Lebenszeichen": { kind: "bad", sym: "▲", label: "kein Lebenszeichen" },
  };
  var CASE_STATUS_ORDER = [
    "angelegt",
    "laeuft",
    "wartet_auf_freigabe",
    "wartet_auf_rueckfrage",
    "eskaliert",
    "blockiert",
    "ohne_playbook",
    "abgeschlossen",
    "abgebrochen",
  ];
  var CASE_STATUS = {
    angelegt: { kind: "info", sym: "○", label: "angelegt" },
    laeuft: { kind: "info", sym: "▶", label: "läuft" },
    wartet_auf_freigabe: { kind: "warn", sym: "‖", label: "wartet auf Freigabe" },
    wartet_auf_rueckfrage: { kind: "warn", sym: "‖", label: "wartet auf Rückfrage" },
    eskaliert: { kind: "bad", sym: "▲", label: "eskaliert" },
    blockiert: { kind: "bad", sym: "■", label: "blockiert" },
    ohne_playbook: { kind: "warn", sym: "?", label: "ohne Playbook" },
    abgeschlossen: { kind: "ok", sym: "✓", label: "abgeschlossen" },
    abgebrochen: { kind: "idle", sym: "✕", label: "abgebrochen" },
  };
  var OUTCOME = {
    ok: { kind: "ok", sym: "✓", label: "ok" },
    fail: { kind: "warn", sym: "✕", label: "fail (fachlich nicht erfüllt)" },
    reject: { kind: "bad", sym: "⊘", label: "reject (abgelehnt)" },
    timeout: { kind: "warn", sym: "◷", label: "timeout" },
  };
  var REVIEW_STATUS = {
    offen: { kind: "warn", sym: "‖", label: "offen" },
    freigegeben: { kind: "ok", sym: "✓", label: "freigegeben" },
    abgelehnt: { kind: "bad", sym: "✕", label: "abgelehnt" },
  };
  var BUDGET_LEVEL = {
    normal: { kind: "ok", sym: "●", label: "normal" },
    drossel: { kind: "warn", sym: "◐", label: "Drossel" },
    stopp: { kind: "bad", sym: "■", label: "Stopp" },
  };
  var ALERT_KIND = {
    "budget-normal": "ok",
    "budget-drossel": "warn",
    "budget-stopp": "bad",
    "rate-backoff": "warn",
    "backpressure-an": "warn",
    "backpressure-aus": "ok",
  };
  var CASE_TYPES = ["termin", "ueberweisung", "arztbrief", "abrechnung"];

  // ---------------------------------------------------------------- DOM-Helfer
  function byId(id) {
    return document.getElementById(id);
  }

  /* Baut ein Element. Texte werden immer als Textknoten angehängt. */
  function h(tag, props) {
    var el = document.createElement(tag);
    var key;
    if (props) {
      for (key in props) {
        if (!Object.prototype.hasOwnProperty.call(props, key)) continue;
        var val = props[key];
        if (val === null || val === undefined || val === false) continue;
        if (key === "class") el.className = val;
        else if (key === "text") el.textContent = String(val);
        else if (key.slice(0, 2) === "on" && typeof val === "function") el.addEventListener(key.slice(2), val);
        else el.setAttribute(key, val === true ? "" : String(val));
      }
    }
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }

  function append(parent, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (c) {
        append(parent, c);
      });
    } else if (child instanceof Node) {
      parent.appendChild(child);
    } else {
      parent.appendChild(document.createTextNode(String(child)));
    }
  }

  function asList(x) {
    return Array.isArray(x) ? x : [];
  }
  function asObj(x) {
    return x && typeof x === "object" && !Array.isArray(x) ? x : {};
  }
  function num(x) {
    var n = typeof x === "number" ? x : parseFloat(x);
    return isFinite(n) ? n : null;
  }
  function str(x) {
    if (x === null || x === undefined) return "";
    return typeof x === "string" ? x : typeof x === "object" ? JSON.stringify(x) : String(x);
  }
  function pretty(x) {
    if (typeof x === "string") {
      try {
        return JSON.stringify(JSON.parse(x), null, 2);
      } catch (e) {
        return x;
      }
    }
    try {
      return JSON.stringify(x, null, 2);
    } catch (e2) {
      return String(x);
    }
  }

  // ---------------------------------------------------------------- Formatierung
  var nfInt = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
  var nf1 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  var nfUsd = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
  var dfLocal = new Intl.DateTimeFormat("de-DE", { dateStyle: "medium", timeStyle: "medium" });
  var dfSim = new Intl.DateTimeFormat("de-DE", {
    timeZone: "UTC",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  var dfClock = new Intl.DateTimeFormat("de-DE", { timeStyle: "medium" });

  function fmtInt(x) {
    var n = num(x);
    return n === null ? "–" : nfInt.format(n);
  }
  function fmtUsd(x) {
    var n = num(x);
    return n === null ? "–" : nfUsd.format(n) + "\u00a0$";
  }
  function fmtPct(share) {
    var n = num(share);
    return n === null ? "–" : nf1.format(n * 100) + " %";
  }
  function fmtSpan(seconds) {
    var s = Math.abs(seconds);
    if (s < 90) return nfInt.format(Math.round(s)) + " s";
    if (s < 5400) return nfInt.format(Math.round(s / 60)) + " min";
    if (s < 172800) return nfInt.format(Math.round(s / 3600)) + " h";
    return nfInt.format(Math.round(s / 86400)) + " d";
  }
  function fmtDur(ms) {
    var n = num(ms);
    if (n === null) return "–";
    if (n < 1000) return nfInt.format(n) + " ms";
    if (n < 60000) return nf1.format(n / 1000) + " s";
    return fmtSpan(n / 1000);
  }
  function relText(deltaMs, future) {
    var s = deltaMs / 1000;
    if (Math.abs(s) < 5 || (s < 0 && !future)) return "gerade eben";
    return s > 0 ? "vor " + fmtSpan(s) : "in " + fmtSpan(s);
  }
  function parseSim(v) {
    if (v === null || v === undefined || v === "") return null;
    if (typeof v === "number") return isFinite(v) ? v * 1000 : null;
    var asNum = Number(v);
    if (isFinite(asNum)) return asNum * 1000;
    var ms = Date.parse(v);
    return isFinite(ms) ? ms : null;
  }

  /* Echtzeit (Unix-Sekunden): relative Angabe, exakter Wert im Tooltip. */
  function timeReal(ts) {
    var n = num(ts);
    if (n === null || n <= 0) return h("span", { class: "muted", text: "–" });
    var el = h("time", { "data-real": n, title: dfLocal.format(new Date(n * 1000)) + " (Echtzeit)" });
    el.textContent = relText(Date.now() - n * 1000);
    return el;
  }
  /* Simulierte Zeit (ISO-Text): relativ zur aktuellen Sim-Zeit, exakter Wert im Tooltip. */
  function timeSim(v, future) {
    var ms = parseSim(v);
    if (ms === null) return h("span", { class: "muted", text: v ? str(v) : "–" });
    var el = h("time", { "data-sim": ms, "data-future": future ? "1" : null, title: dfSim.format(new Date(ms)) + " UTC (simulierte Zeit)" });
    el.textContent = simText(ms, future);
    return el;
  }
  function simText(ms, future) {
    if (state.simNow === null) return dfSim.format(new Date(ms));
    return relText(state.simNow - ms, future) + " (sim)";
  }
  function tickTimes() {
    var now = Date.now();
    document.querySelectorAll("time[data-real]").forEach(function (el) {
      el.textContent = relText(now - Number(el.getAttribute("data-real")) * 1000);
    });
    document.querySelectorAll("time[data-sim]").forEach(function (el) {
      el.textContent = simText(Number(el.getAttribute("data-sim")), el.hasAttribute("data-future"));
    });
    if (state.lastOk) byId("last-ok").textContent = "Letzte Antwort der API: " + dfClock.format(state.lastOk) + ".";
  }

  // ---------------------------------------------------------------- Bausteine
  function badge(def, raw) {
    var d = def || { kind: "idle", sym: "?", label: raw ? str(raw) : "unbekannt" };
    return h("span", { class: "badge k-" + d.kind }, h("span", { class: "sym", "aria-hidden": "true", text: d.sym }), d.label);
  }
  function tag(text, cls) {
    return h("span", { class: "tag" + (cls ? " " + cls : ""), text: text });
  }
  function mono(text) {
    return h("span", { class: "mono", text: str(text) });
  }
  function empty(text) {
    return h("p", { class: "empty", text: text });
  }
  function notice(kind, text) {
    return h("div", { class: "notice k-" + kind, role: kind === "bad" ? "alert" : "status", text: text });
  }
  function section(title, hint) {
    var head = h("div", { class: "sec-head" }, h("h2", { text: title }), hint ? h("span", { class: "sec-hint" }, hint) : null);
    var sec = h("section", { class: "sec" }, head);
    for (var i = 2; i < arguments.length; i++) append(sec, arguments[i]);
    return sec;
  }
  function bar(share, kind, label) {
    var n = num(share);
    var pct = n === null ? 0 : Math.max(0, Math.min(1, n)) * 100;
    var fill = h("span", { class: "bar-fill k-" + (kind || "info") });
    fill.style.setProperty("width", pct.toFixed(1) + "%"); // CSSOM, kein style-Attribut
    return h("span", { class: "bar", role: "img", "aria-label": label || fmtPct(n) }, fill);
  }
  function caseLink(id) {
    if (!id) return h("span", { class: "muted", text: "–" });
    return h("a", { class: "mono", href: "#/spur/" + encodeURIComponent(str(id)), title: "Fallspur öffnen", text: str(id) });
  }
  function kv(pairs) {
    var dl = h("dl", { class: "kv" });
    pairs.forEach(function (p) {
      if (!p) return;
      dl.appendChild(h("dt", { text: p[0] }));
      dl.appendChild(h("dd", null, p[1] === "" || p[1] === null || p[1] === undefined ? h("span", { class: "muted", text: "–" }) : p[1]));
    });
    return dl;
  }
  function tile(label, value, sub, kind) {
    return h(
      "div",
      { class: "tile" + (kind ? " k-" + kind : "") },
      h("div", { class: "tile-label", text: label }),
      h("div", { class: "tile-value" }, value),
      sub ? h("div", { class: "tile-sub" }, sub) : null
    );
  }
  function untrusted(key, label, value) {
    return h(
      "details",
      { class: "raw", "data-key": key },
      h("summary", { text: label }),
      h("pre", { class: "pre", tabindex: "0", text: pretty(value) })
    );
  }

  /* cols: [{label, num, cls, title, cell(row, index) -> Knoten oder Text}] */
  function table(caption, cols, rows, opts) {
    opts = opts || {};
    if (!rows.length) return empty(opts.empty || "Keine Einträge.");
    var thead = h("tr");
    cols.forEach(function (c) {
      thead.appendChild(h("th", { scope: "col", class: c.num ? "num" : null, title: c.title || null, text: c.label }));
    });
    var tbody = h("tbody");
    rows.forEach(function (row, i) {
      var tr = h("tr", { class: opts.rowClass ? opts.rowClass(row) : null });
      cols.forEach(function (c) {
        var cls = (c.num ? "num " : "") + (c.cls || "");
        var content = c.cell(row, i);
        tr.appendChild(h("td", { class: cls.trim() || null }, content === "" || content === null || content === undefined ? h("span", { class: "muted", text: "–" }) : content));
      });
      tbody.appendChild(tr);
    });
    var wrap = h(
      "div",
      { class: "table-wrap", role: "region", "aria-label": caption, tabindex: "0" },
      h("table", null, h("caption", { class: "sr", text: caption }), h("thead", null, thead), tbody)
    );
    var total = num(opts.total);
    if (total !== null) {
      return [wrap, h("p", { class: "table-note", text: total > rows.length ? "Angezeigt: die neuesten " + fmtInt(rows.length) + " von " + fmtInt(total) + "." : fmtInt(total) + " Einträge, alle angezeigt." })];
    }
    if (opts.limit && rows.length >= Number(opts.limit)) {
      return [wrap, h("p", { class: "table-note", text: "Angezeigt sind die neuesten " + fmtInt(opts.limit) + " Einträge (Obergrenze der Abfrage; die API nennt keine Gesamtzahl)." })];
    }
    return wrap;
  }

  function select(label, value, options, onChange) {
    var sel = h("select", {
      onchange: function () {
        onChange(sel.value);
      },
    });
    setOptions(sel, options, value);
    return { el: h("label", { class: "field" }, h("span", { text: label }), sel), sel: sel };
  }
  function setOptions(sel, options, value) {
    var want = value || "";
    var seen = false;
    var nodes = options.map(function (o) {
      var val = Array.isArray(o) ? o[0] : o;
      var text = Array.isArray(o) ? o[1] : o;
      if (val === want) seen = true;
      return h("option", { value: val, text: text });
    });
    if (!seen) nodes.push(h("option", { value: want, text: want }));
    sel.replaceChildren.apply(sel, nodes);
    sel.value = want;
  }

  // ---------------------------------------------------------------- Zustand
  var state = {
    overview: null,
    simNow: null, // ms, aus dem letzten /api/overview
    conn: "verbinde", // Transport: verbinde | live | poll | down | fehler
    shown: "verbinde", // was der Chip zeigt (zusätzlich: gestoert)
    sseFehler: null, // Kurztext aus dem SSE-Ereignis "fehler"
    lastOk: null,
  };
  var failing = {}; // Pfad ohne Query -> { text, at }: Teilbereiche, die mit HTTP 5xx scheitern

  function pathKey(path) {
    var i = path.indexOf("?");
    return i < 0 ? path : path.slice(0, i);
  }
  function noteFailure(path, text) {
    failing[pathKey(path)] = { text: text, at: Date.now() };
    syncConn();
  }
  function clearFailure(path) {
    if (failing[pathKey(path)]) {
      delete failing[pathKey(path)];
      syncConn();
    }
  }
  function activeFailures() {
    var now = Date.now();
    return Object.keys(failing)
      .filter(function (k) {
        if (now - failing[k].at < FAILURE_TTL_MS) return true;
        delete failing[k];
        return false;
      })
      .map(function (k) {
        return failing[k].text;
      });
  }
  var cur = null; // aktuelle Ansicht

  // ---------------------------------------------------------------- Anfragen
  function HttpError(status, path) {
    this.name = "HttpError";
    this.status = status;
    this.path = path;
  }
  function errText(e, path) {
    if (e && e.name === "HttpError") {
      var what = e.status === 503 ? "Datenquelle (Redis oder Datenbank) nicht lesbar – " : e.status === 422 ? "ungültige Anfrage, z. B. Anzahl außerhalb 1–500 – " : e.status === 404 ? "nicht gefunden – " : "";
      return what + "HTTP " + e.status + " bei " + e.path;
    }
    if (e && e.name === "TimeoutError") return "Zeitüberschreitung bei " + path;
    if (e && e.name === "SyntaxError") return "Antwort von " + path + " ist kein gültiges JSON";
    return "API nicht erreichbar (" + path + ")";
  }

  /* Nur GET. Bricht nach REQUEST_TIMEOUT_MS ab oder wenn die Ansicht verlassen wird. */
  function getJson(path, signal, withTotal) {
    var total = null;
    var ctl = new AbortController();
    var timedOut = false;
    var timer = setTimeout(function () {
      timedOut = true;
      ctl.abort();
    }, REQUEST_TIMEOUT_MS);
    var onAbort = function () {
      ctl.abort();
    };
    if (signal) {
      if (signal.aborted) ctl.abort();
      else signal.addEventListener("abort", onAbort, { once: true });
    }
    return fetch(path, { method: "GET", headers: { Accept: "application/json" }, cache: "no-store", signal: ctl.signal })
      .then(function (res) {
        if (!res.ok) throw new HttpError(res.status, path);
        total = num(res.headers.get("X-Total-Count"));
        return res.json();
      })
      .then(
        function (data) {
          state.lastOk = new Date();
          clearFailure(path);
          return withTotal ? { rows: data, total: total } : data;
        },
        function (e) {
          var err = e;
          if (timedOut) {
            err = new Error("timeout");
            err.name = "TimeoutError";
          }
          if (!(signal && signal.aborted)) {
            err.text = errText(err, path);
            if (err.name === "HttpError" && err.status >= 500) noteFailure(path, err.text);
          }
          throw err;
        }
      )
      .finally(function () {
        clearTimeout(timer);
        if (signal) signal.removeEventListener("abort", onAbort);
      });
  }

  /* Teil einer Ansicht: Ein Fehler betrifft nur diesen Teil, nicht die ganze Ansicht. */
  function part(path, signal, withTotal) {
    return getJson(path, signal, withTotal).then(
      function (data) {
        return { ok: true, data: data };
      },
      function (e) {
        if (signal && signal.aborted) throw e;
        return { ok: false, error: e.text || errText(e, path) };
      }
    );
  }
  function partError(p, what) {
    return notice("bad", what + " konnte nicht geladen werden: " + p.error + ".");
  }
  function query(path, params) {
    var q = new URLSearchParams();
    Object.keys(params).forEach(function (k) {
      if (params[k] !== "" && params[k] !== null && params[k] !== undefined) q.set(k, params[k]);
    });
    var s = q.toString();
    return s ? path + "?" + s : path;
  }

  // ---------------------------------------------------------------- Kopfzeile
  function setChip(el, def, prefix) {
    el.className = "chip k-" + def.kind;
    el.replaceChildren(h("span", { class: "sym", "aria-hidden": "true", text: def.sym }), prefix + def.label);
  }
  function setCount(id, n, kind) {
    var el = byId(id);
    var v = num(n);
    if (v === null || v <= 0) {
      el.hidden = true;
      return;
    }
    el.hidden = false;
    el.className = "count k-" + kind;
    el.textContent = fmtInt(v);
  }
  function onOverview(data) {
    var ov = asObj(data);
    state.overview = ov;
    var sim = parseSim(ov.sim_time);
    state.simNow = sim;
    byId("sim-time").textContent = sim === null ? "–" : dfSim.format(new Date(sim)) + " UTC";

    var mode = str(ov.llm_mode).toLowerCase();
    var chip = byId("chip-mode");
    if (mode === "live") {
      chip.className = "chip chip-mode mode-live";
      chip.textContent = "Modus: LIVE";
    } else if (mode === "mock") {
      chip.className = "chip chip-mode mode-mock";
      chip.textContent = "Modus: MOCK";
    } else {
      chip.className = "chip chip-mode";
      chip.textContent = "Modus: " + (mode || "–");
    }

    var level = str(asObj(ov.kosten).level);
    setChip(byId("chip-budget"), BUDGET_LEVEL[level] || { kind: "idle", sym: "?", label: level || "–" }, "Budget: ");

    setCount("nav-count-agenten", asObj(ov.agents).ausgefallen, "bad");
    setCount("nav-count-dlq", ov.dlq, "warn");
    setCount("nav-count-freigaben", ov.offene_freigaben, "warn");
  }

  var CONN = {
    verbinde: { kind: "info", sym: "…", label: "verbinde" },
    live: { kind: "ok", sym: "●", label: "live (SSE)" },
    poll: { kind: "warn", sym: "◐", label: "SSE aus – Abfrage alle 5 s" },
    down: { kind: "bad", sym: "✕", label: "API nicht erreichbar" },
    fehler: { kind: "bad", sym: "✕", label: "API meldet Fehler" },
    gestoert: { kind: "bad", sym: "✕", label: "verbunden, Datenquelle gestört" },
  };
  /* Solange die API eine Störung meldet (SSE-Ereignis "fehler" oder ein Teilbereich mit HTTP 5xx),
     sagt der Chip nicht "live", auch wenn die Verbindung selbst steht. */
  function shownConn() {
    if ((state.conn === "live" || state.conn === "poll") && (state.sseFehler || activeFailures().length)) return "gestoert";
    return state.conn;
  }
  function setConn(name) {
    state.conn = name;
    syncConn();
  }
  function syncConn() {
    var name = shownConn();
    if (state.shown === name) return;
    state.shown = name;
    var def = CONN[name];
    var chip = byId("chip-conn");
    chip.className = "chip k-" + def.kind;
    chip.firstElementChild.textContent = def.sym;
    byId("conn-text").textContent = def.label;
    if (cur && cur.name === "uebersicht") refresh();
  }

  // ---------------------------------------------------------------- Ansichten
  var views = {};

  // -- Übersicht
  views.uebersicht = {
    title: "Übersicht",
    sub: "Ist das Netz gesund? Kennzahlen aus /api/overview, auffällige Agenten und letzte Meldungen.",
    load: function (v, signal) {
      return Promise.all([part("/api/agents", signal), part(query("/api/alerts", { limit: 50 }), signal, true)]).then(function (r) {
        var alerts = r[1].ok ? { ok: true, data: r[1].data.rows, total: r[1].data.total } : r[1];
        var recent = { n: 0, laut: 0 };
        if (alerts.ok) {
          var now = Date.now() / 1000;
          asList(alerts.data).forEach(function (a) {
            var ts = num(a.ts_real);
            if (ts === null || now - ts > ALERT_WINDOW_S) return;
            recent.n++;
            var k = alertDef(a).kind;
            if (k === "warn" || k === "bad") recent.laut++;
          });
        }
        return { ov: state.overview, conn: shownConn(), sseFehler: state.sseFehler, failures: activeFailures(), agents: r[0], alerts: alerts, recent: recent };
      });
    },
    /* Was sich nur durch Zeitablauf ändert (Sim-Zeit, Alter der Lebenszeichen), löst keinen Neuaufbau aus. */
    stable: function (d) {
      var ov = d.ov ? Object.assign({}, d.ov, { sim_time: null }) : null;
      if (ov && ov.engine && typeof ov.engine === "object") ov.engine = Object.assign({}, ov.engine, { alter_s: null });
      return Object.assign({}, d, { ov: ov, agents: d.agents.ok ? { ok: true, data: stripAges(d.agents.data) } : d.agents });
    },
    patch: function (content, d) {
      var el = content.querySelector("[data-engine-age]");
      if (el && d.ov) el.textContent = engineAgeText(asObj(d.ov.engine));
    },
    render: function (root, d) {
      if (!d.ov) {
        if (d.conn !== "live" && d.conn !== "verbinde" && d.conn !== "poll") root.appendChild(notice("bad", "Störung: " + CONN[d.conn].label + "."));
        root.appendChild(empty("Noch keine Kennzahlen empfangen (/api/overview)."));
      } else {
        renderOverview(root, d);
      }
      var cols = h("div", { class: "cols" });
      var bad = [];
      if (d.agents.ok) {
        bad = asList(d.agents.data).filter(function (a) {
          var k = (AGENT_STATUS[a.status] || { kind: "idle" }).kind;
          return k === "bad" || k === "warn";
        });
      }
      cols.appendChild(
        section(
          "Auffällige Agenten",
          d.agents.ok ? fmtInt(bad.length) + " von " + fmtInt(asList(d.agents.data).length) : null,
          !d.agents.ok
            ? partError(d.agents, "Die Agentenliste")
            : !asList(d.agents.data).length
              ? empty("Die API liefert noch keine Agenten.")
              : bad.length
                ? h(
                    "ul",
                    { class: "plain" },
                    bad.map(function (a) {
                      return h(
                        "li",
                        { class: "line" },
                        badge(AGENT_STATUS[a.status], a.status),
                        mono(a.agent),
                        h("span", { class: "muted", text: GROUP_LABEL[a.group] || str(a.group) }),
                        h("span", { class: "grow clip", title: str(a.detail), text: str(a.detail) })
                      );
                    })
                  )
                : empty("Kein Agent ist auffällig: niemand ausgefallen, gedrosselt oder ohne Lebenszeichen.")
        )
      );
      cols.appendChild(
        section(
          "Letzte Meldungen",
          d.alerts.ok ? [fmtInt(d.recent.n) + (d.recent.n >= 50 ? " oder mehr" : "") + " in den letzten 10 min · ", h("a", { href: "#/meldungen", text: "alle anzeigen" })] : null,
          !d.alerts.ok
            ? partError(d.alerts, "Die Meldungen")
            : asList(d.alerts.data).length
              ? h(
                  "ul",
                  { class: "plain" },
                  asList(d.alerts.data)
                    .slice(0, 8)
                    .map(function (a) {
                    var data = asObj(a.data);
                    return h(
                      "li",
                      { class: "line" },
                      alertBadge(a),
                      mono(a.agent),
                      h("span", { class: "grow clip", title: alertText(data), text: alertText(data) }),
                      timeReal(a.ts_real)
                    );
                  })
                )
              : empty("Noch keine Meldungen (Betriebsmeldungen, Neustarts, ausbleibende Lebenszeichen).")
        )
      );
      root.appendChild(cols);
    },
  };

  /* Meldung aus dem Audit: art = ops.alert | agent.restarted | agent.stale; bei ops.alert steht die
     eigentliche Art in data.art. Ältere API ohne art: wie ops.alert behandeln. */
  function alertDef(a) {
    var art = str(a && a.art);
    var sub = str(asObj(a && a.data).art);
    if (art === "agent.restarted") return { kind: "warn", sym: "↻", label: "Neustart" };
    if (art === "agent.stale") return { kind: "bad", sym: "▲", label: "kein Lebenszeichen" };
    if (art && art !== "ops.alert") return { kind: "info", sym: "!", label: art };
    return { kind: ALERT_KIND[sub] || "info", sym: "!", label: sub || "Meldung" };
  }
  function alertBadge(a) {
    return badge(alertDef(a));
  }
  function stripAges(list) {
    return asList(list).map(function (a) {
      return Object.assign({}, a, { age_s: null, last_seen_real: null });
    });
  }
  function engineAgeText(eng) {
    var age = num(eng.alter_s);
    if (eng.aktiv === true) return age === null ? "Lebenszeichen frisch" : "Lebenszeichen vor " + fmtSpan(age);
    if (eng.aktiv === false) return age === null ? "noch nie ein Lebenszeichen" : "kein Lebenszeichen seit " + fmtSpan(age);
    return "die API liefert dieses Feld nicht";
  }
  function alertText(data) {
    // data hat die Form des Audit-Eintrags; nichts davon ist garantiert. Leere Felder und die
    // Strom-Kennung bleiben weg, der Rest erscheint als "schlüssel: wert".
    return Object.keys(data)
      .filter(function (k) {
        return k !== "art" && k !== "stream_id" && data[k] !== null && data[k] !== "" && data[k] !== undefined;
      })
      .map(function (k) {
        return k + ": " + str(data[k]);
      })
      .join(" · ");
  }

  function renderOverview(root, d) {
    var ov = d.ov;
    var ag = asObj(ov.agents);
    var cases = asObj(ov.cases);
    var kosten = asObj(ov.kosten);
    var bp = asObj(ov.backpressure);
    var level = BUDGET_LEVEL[kosten.level];

    // Befund in einer Zeile. Reine Anzeige der gelieferten Werte, keine eigene Bewertung.
    var issues = [];
    var eng = ov.engine && typeof ov.engine === "object" ? ov.engine : null;
    var proc = ov.prozesse && typeof ov.prozesse === "object" ? ov.prozesse : null;
    var procOut = proc ? asList(proc.ausgefallen) : [];
    var ohne = num(cases.ohne_zustand);
    if (d.conn === "down") issues.push(["bad", "API nicht erreichbar – Stand kann veraltet sein"]);
    if (d.conn === "fehler") issues.push(["bad", "API meldet einen Fehler – Stand kann veraltet sein"]);
    if (d.sseFehler) issues.push(["bad", "API kann ihre Datenquelle nicht lesen (" + d.sseFehler + ") – Stand kann veraltet sein"]);
    asList(d.failures).forEach(function (text) {
      issues.push(["bad", "Teilbereich nicht lesbar: " + text]);
    });
    if (!d.agents.ok && !asList(d.failures).length && d.conn !== "down") issues.push(["bad", "Agentenliste nicht lesbar"]);
    if (!d.alerts.ok && !asList(d.failures).length && d.conn !== "down") issues.push(["bad", "Meldungen nicht lesbar"]);
    if (eng && eng.aktiv === false) issues.push(["bad", "Engine: " + engineAgeText(eng)]);
    if (procOut.length)
      issues.push([
        "bad",
        "Prozess ohne Lebenszeichen: " +
          procOut
            .map(function (g) {
              return GROUP_LABEL[g] || str(g);
            })
            .join(", "),
      ]);
    var agentList = d.agents.ok ? asList(d.agents.data) : [];
    if (agentList.length) {
      // Aus der Liste: sauber gestoppte Agenten sind kein Ausfall.
      var badN = agentList.filter(function (a) {
        return (AGENT_STATUS[a.status] || {}).kind === "bad";
      }).length;
      var stopped = agentList.filter(function (a) {
        return a.status === "gestoppt";
      }).length;
      if (badN) issues.push(["bad", fmtInt(badN) + " Agent(en) ausgefallen oder ohne Lebenszeichen", "#/agenten"]);
      if (stopped) issues.push(["info", fmtInt(stopped) + " Agent(en) gestoppt", "#/agenten"]);
    } else if (num(ag.ausgefallen) > 0) {
      issues.push(["bad", fmtInt(ag.ausgefallen) + " Agent(en) nicht aktiv (ausgefallen, gestoppt oder ohne Lebenszeichen)", "#/agenten"]);
    }
    if (ohne > 0) issues.push(["warn", fmtInt(ohne) + " Fall/Fälle ohne Zustand (von der Engine noch nicht übernommen)"]);
    if (d.recent.laut > 0) issues.push(["warn", fmtInt(d.recent.laut) + " Warn- oder Ausfallmeldung(en) in den letzten 10 min", "#/meldungen"]);
    else if (d.recent.n > 0) issues.push(["info", fmtInt(d.recent.n) + " Meldung(en) in den letzten 10 min", "#/meldungen"]);
    if (kosten.level === "stopp" && num(kosten.spent_usd) === null) issues.push(["bad", "Budgetzähler nicht lesbar"]);
    if (kosten.level === "stopp") issues.push(["bad", "Budget-Stopp: keine Modellaufrufe mehr"]);
    if (kosten.level === "drossel") issues.push(["warn", "Budget-Drossel aktiv"]);
    if (bp.aktiv) issues.push(["warn", "Backpressure aktiv"]);
    if (num(ov.dlq) > 0) issues.push(["warn", fmtInt(ov.dlq) + " Dead Letter"]);
    if (num(ov.offene_freigaben) > 0) issues.push(["info", fmtInt(ov.offene_freigaben) + " offene Freigabe(n)"]);
    var worst = issues.some(function (i) {
      return i[0] === "bad";
    })
      ? "bad"
      : issues.some(function (i) {
            return i[0] === "warn";
          })
        ? "warn"
        : "ok";
    var verdict = h(
      "div",
      { class: "verdict k-" + worst, role: "status" },
      h("span", { class: "verdict-sym", "aria-hidden": "true", text: worst === "bad" ? "✕" : worst === "warn" ? "▲" : "✓" }),
      h("strong", { text: worst === "bad" ? "Störung" : worst === "warn" ? "Auffällig" : "Keine Auffälligkeiten" }),
      issues.length
        ? h(
            "ul",
            { class: "verdict-list" },
            issues.map(function (i) {
              return h("li", { class: "k-" + i[0] }, i[2] ? h("a", { href: i[2], text: i[1] }) : i[1]);
            })
          )
        : h("span", {
            text:
              "Kein Ausfall, Budget normal, keine Backpressure, Dead Letter leer, keine Meldung in den letzten 10 min." +
              (eng && proc ? "" : " Engine und Prozesse: unbekannt (die API liefert die Felder nicht)."),
          })
    );
    root.appendChild(verdict);

    var mode = str(ov.llm_mode).toLowerCase();
    var tiles = h("div", { class: "tiles" });
    tiles.appendChild(
      tile(
        "Agenten aktiv (mit Stubs)",
        [fmtInt(ag.aktiv), h("small", { text: " / " + fmtInt(ag.gesamt) })],
        [tag("davon Stub " + fmtInt(ag.stub)), " ", num(ag.ausgefallen) > 0 ? badge({ kind: "bad", sym: "✕", label: fmtInt(ag.ausgefallen) + " nicht aktiv" }) : "alle aktiv"],
        num(ag.ausgefallen) > 0 ? "bad" : null
      )
    );
    tiles.appendChild(
      tile(
        "Engine",
        eng ? badge(eng.aktiv ? { kind: "ok", sym: "●", label: "aktiv" } : { kind: "bad", sym: "▲", label: "kein Lebenszeichen" }) : tag("unbekannt"),
        h("span", { "data-engine-age": "1", text: engineAgeText(eng || {}) }),
        eng && eng.aktiv === false ? "bad" : null
      )
    );
    tiles.appendChild(
      tile(
        "Prozesse der Gruppen",
        proc ? [fmtInt(proc.aktiv), h("small", { text: " / " + fmtInt(proc.gesamt) })] : tag("unbekannt"),
        !proc
          ? "die API liefert dieses Feld nicht"
          : procOut.length
            ? "ohne Lebenszeichen: " +
              procOut
                .map(function (g) {
                  return GROUP_LABEL[g] || str(g);
                })
                .join(", ")
            : "alle aktiv",
        procOut.length ? "bad" : null
      )
    );
    tiles.appendChild(
      tile(
        "Fälle gesamt",
        fmtInt(cases.gesamt),
        [fmtInt(ov.cases_per_hour), " Fälle/h · Zeitfaktor ×", fmtInt(ov.time_factor), h("span", { class: "tile-row", text: "ohne Zustand: " + (ohne === null ? "unbekannt" : fmtInt(ohne)) })],
        ohne > 0 ? "warn" : null
      )
    );
    tiles.appendChild(
      tile(
        "Modus",
        mode === "live" ? "LIVE" : mode === "mock" ? "MOCK" : mode || "–",
        mode === "live" ? "echte Modellaufrufe" : mode === "mock" ? "Mock-Handler, keine Modellaufrufe" : "unbekannter Modus"
      )
    );
    tiles.appendChild(tile("Dead Letter", fmtInt(ov.dlq), num(ov.dlq) > 0 ? "endgültig gescheiterte Aufträge" : "leer", num(ov.dlq) > 0 ? "warn" : null));
    tiles.appendChild(
      tile("Offene Freigaben", fmtInt(ov.offene_freigaben), num(ov.offene_freigaben) > 0 ? "warten auf einen Menschen" : "keine", num(ov.offene_freigaben) > 0 ? "warn" : null)
    );
    tiles.appendChild(
      tile(
        "Tagesbudget (heute, UTC)",
        [fmtUsd(kosten.spent_usd), h("small", { text: " von " + fmtUsd(kosten.budget_usd) })],
        [bar(kosten.share, level ? level.kind : "idle", "Budget verbraucht: " + fmtPct(kosten.share)), h("span", { class: "tile-row" }, num(kosten.spent_usd) === null ? "Zähler nicht lesbar " : fmtPct(kosten.share) + " ", badge(level, kosten.level))],
        level && level.kind !== "ok" ? level.kind : null
      )
    );
    var bpShare = num(bp.schwelle) > 0 ? num(bp.max_backlog) / num(bp.schwelle) : null;
    tiles.appendChild(
      tile(
        "Backpressure",
        badge(bp.aktiv ? { kind: "warn", sym: "◐", label: "aktiv" } : { kind: "ok", sym: "●", label: "inaktiv" }),
        [
          bar(bpShare, bp.aktiv ? "warn" : "info", "Größter Rückstau im Verhältnis zur Schwelle"),
          h("span", { class: "tile-row", text: "größter Rückstau " + fmtInt(bp.max_backlog) + " / Schwelle " + fmtInt(bp.schwelle) }),
        ],
        bp.aktiv ? "warn" : null
      )
    );
    root.appendChild(tiles);

    var je = asObj(cases.je_status);
    var keys = orderStatuses(Object.keys(je));
    var total = keys.reduce(function (s, k) {
      return s + (num(je[k]) || 0);
    }, 0);
    root.appendChild(
      section(
        "Fälle je Zustand",
        fmtInt(cases.gesamt) + " gesamt",
        keys.length
          ? h(
              "ul",
              { class: "dist" },
              keys.map(function (k) {
                var def = CASE_STATUS[k];
                return h(
                  "li",
                  null,
                  h("a", { class: "dist-label", href: "#/faelle?status=" + encodeURIComponent(k) }, badge(def, k)),
                  bar(total ? (num(je[k]) || 0) / total : 0, def ? def.kind : "idle", fmtInt(je[k]) + " Fälle"),
                  h("span", { class: "num", text: fmtInt(je[k]) })
                );
              })
            )
          : empty("Noch keine Fälle im Netz.")
      )
    );
  }

  function orderStatuses(keys) {
    return keys.slice().sort(function (a, b) {
      var ia = CASE_STATUS_ORDER.indexOf(a);
      var ib = CASE_STATUS_ORDER.indexOf(b);
      if (ia < 0) ia = 99;
      if (ib < 0) ib = 99;
      return ia - ib || (a < b ? -1 : 1);
    });
  }

  // -- Agenten
  views.agenten = {
    title: "Agenten",
    sub: "40 Laufzeit-Agenten in 8 Gruppen. Stub heißt: noch nicht gebaut, läuft als Platzhalter – kein Fehler.",
    toolbar: function (bar_, v) {
      v.local.onlyBad = false;
      var btn = h("button", {
        type: "button",
        class: "toggle",
        "aria-pressed": "false",
        text: "Nur Auffällige zeigen",
        onclick: function () {
          v.local.onlyBad = !v.local.onlyBad;
          btn.setAttribute("aria-pressed", String(v.local.onlyBad));
          rerender(v);
        },
      });
      bar_.appendChild(btn);
    },
    load: function (v, signal) {
      return getJson("/api/agents", signal);
    },
    stable: function (data) {
      return Array.isArray(data) ? stripAges(data) : data;
    },
    patch: function (content, data) {
      var byName = {};
      asList(data).forEach(function (a) {
        byName[str(a.agent)] = a;
      });
      content.querySelectorAll("td[data-age-of]").forEach(function (td) {
        var a = byName[td.getAttribute("data-age-of")];
        if (a) td.replaceChildren(ageCell(a));
      });
    },
    render: function (root, data, v) {
      var agents = asList(data);
      if (!agents.length) {
        root.appendChild(empty("Die API liefert noch keine Agenten."));
        return;
      }
      var counts = {};
      var stubs = 0;
      agents.forEach(function (a) {
        counts[a.status] = (counts[a.status] || 0) + 1;
        if (a.stub) stubs++;
      });
      var summary = h("div", { class: "summary" }, h("strong", { text: fmtInt(agents.length) + " Agenten" }));
      Object.keys(AGENT_STATUS)
        .concat(
          Object.keys(counts).filter(function (k) {
            return !AGENT_STATUS[k];
          })
        )
        .forEach(function (k) {
          if (!counts[k]) return;
          summary.appendChild(h("span", { class: "summary-item" }, badge(AGENT_STATUS[k], k), h("span", { class: "num", text: " " + fmtInt(counts[k]) })));
        });
      summary.appendChild(h("span", { class: "summary-item" }, tag("Stub"), h("span", { class: "num", text: " " + fmtInt(stubs) })));
      root.appendChild(summary);

      var groups = GROUPS.slice();
      agents.forEach(function (a) {
        if (groups.indexOf(a.group) < 0) groups.push(a.group);
      });
      var cols = ["Status", "Agent", "Art", "Neustarts", "Bearbeitet", "Fehler", "Lebenszeichen", "Rückstau", "Detail"];
      var numCols = { Neustarts: 1, Bearbeitet: 1, Fehler: 1, Lebenszeichen: 1, Rückstau: 1 };
      var tbl = h(
        "table",
        { class: "agents" },
        h("caption", { class: "sr", text: "Agenten nach Gruppe" }),
        h(
          "thead",
          null,
          h(
            "tr",
            null,
            cols.map(function (c) {
              return h("th", { scope: "col", class: numCols[c] ? "num" : null, text: c });
            })
          )
        )
      );
      var shown = 0;
      groups.forEach(function (g) {
        var all = agents.filter(function (a) {
          return a.group === g;
        });
        var list = all.filter(function (a) {
          return !v.local.onlyBad || isConspicuous(a);
        });
        if (!list.length) return;
        shown += list.length;
        var badN = all.filter(function (a) {
          return (AGENT_STATUS[a.status] || {}).kind === "bad";
        }).length;
        var body = h("tbody");
        body.appendChild(
          h(
            "tr",
            { class: "group-row" },
            h(
              "th",
              { colspan: String(cols.length), scope: "rowgroup" },
              GROUP_LABEL[g] || str(g),
              h("span", { class: "group-meta", text: fmtInt(all.length) + " Agenten" }),
              badN ? badge({ kind: "bad", sym: "✕", label: fmtInt(badN) + " gestört" }) : null
            )
          )
        );
        list.forEach(function (a) {
          body.appendChild(agentRow(a));
        });
        tbl.appendChild(body);
      });
      if (!shown) {
        root.appendChild(empty("Kein Agent ist auffällig."));
        return;
      }
      root.appendChild(h("div", { class: "table-wrap", role: "region", "aria-label": "Agenten nach Gruppe", tabindex: "0" }, tbl));
    },
  };

  function isConspicuous(a) {
    var k = (AGENT_STATUS[a.status] || { kind: "warn" }).kind;
    return k === "bad" || k === "warn" || num(a.errors) > 0;
  }
  function ageCell(a) {
    var age = num(a.age_s);
    var seen = num(a.last_seen_real);
    if (age === null && !(seen > 0)) return h("span", { class: "muted", text: "nie" });
    return h("span", {
      title: seen > 0 ? "Letztes Lebenszeichen: " + dfLocal.format(new Date(seen * 1000)) + " (Echtzeit)" : "Zeitpunkt unbekannt",
      text: age === null ? relText(Date.now() - seen * 1000) : "vor " + fmtSpan(age),
    });
  }
  function agentRow(a) {
    var def = AGENT_STATUS[a.status];
    var kind = def ? def.kind : "idle";
    var detail = str(a.detail).replace(/^\[Stub\]\s*/, "");
    return h(
      "tr",
      { class: kind === "bad" ? "row-bad" : kind === "warn" ? "row-warn" : a.status === "gestoppt" ? "row-idle" : null },
      h("td", null, badge(def, a.status)),
      h(
        "td",
        null,
        h("div", { class: "agent-name" }, mono(a.agent), a.stub ? tag("Stub", "tag-stub") : null),
        h("div", { class: "agent-desc", text: str(a.description) })
      ),
      h("td", null, a.kind === "llm" ? "LLM" + (a.tier ? " · " + str(a.tier) : "") : a.kind === "rule" ? "Regel" : str(a.kind)),
      h("td", { class: "num" + (num(a.restarts) > 0 ? " hl-warn" : ""), text: fmtInt(a.restarts) }),
      h("td", { class: "num", text: fmtInt(a.processed) }),
      h("td", { class: "num" + (num(a.errors) > 0 ? " hl-bad" : ""), text: fmtInt(a.errors) }),
      h("td", { class: "num", "data-age-of": str(a.agent) }, ageCell(a)),
      h("td", { class: "num" + (num(a.backlog) > 0 ? "" : " muted"), text: fmtInt(a.backlog) }),
      h("td", { class: "clip-cell", title: detail }, detail || h("span", { class: "muted", text: "–" }))
    );
  }

  // -- Fälle
  views.faelle = {
    title: "Fälle",
    sub: "Zusammenfassung je Playbook und Zustand; ein Klick auf eine Zahl filtert die Liste, ein Klick auf einen Fall öffnet die Fallspur.",
    toolbar: function (bar_, v) {
      function set(key) {
        return function (val) {
          var p = Object.assign({}, v.args.params);
          p[key] = val;
          go("faelle", "", p);
        };
      }
      var l = v.local;
      l.status = select(
        "Zustand",
        "",
        [["", "alle"]].concat(
          CASE_STATUS_ORDER.map(function (s) {
            return [s, CASE_STATUS[s].label];
          })
        ),
        set("status")
      );
      l.playbook = select("Playbook", "", [["", "alle"]], set("playbook"));
      l.type = select("Typ", "", [["", "alle"]].concat(CASE_TYPES), set("type"));
      l.limit = select("Anzahl", "50", LIMITS, set("limit"));
      l.playbooks = [];
      var reset = h("button", {
        type: "button",
        text: "Filter zurücksetzen",
        onclick: function () {
          go("faelle", "", {});
        },
      });
      [l.status.el, l.playbook.el, l.type.el, l.limit.el, reset].forEach(function (el) {
        bar_.appendChild(el);
      });
    },
    sync: function (v) {
      var p = v.args.params;
      var l = v.local;
      setOptions(l.status.sel, optionList(l.status.sel), p.status);
      setOptions(l.playbook.sel, [["", "alle"]].concat(l.playbooks), p.playbook);
      setOptions(l.type.sel, [["", "alle"]].concat(CASE_TYPES), p.type);
      setOptions(l.limit.sel, LIMITS, p.limit || "50");
    },
    load: function (v, signal) {
      var p = v.args.params;
      return Promise.all([
        part("/api/cases/summary", signal),
        part(query("/api/cases", { status: p.status, playbook: p.playbook, type: p.type, limit: p.limit || "50" }), signal, true),
      ]).then(function (r) {
        var cases = r[1].ok ? { ok: true, data: r[1].data.rows, total: r[1].data.total } : r[1];
        return { summary: r[0], cases: cases, limit: p.limit || "50" };
      });
    },
    render: function (root, d, v) {
      var p = v.args.params;
      if (!d.summary.ok) {
        root.appendChild(section("Je Playbook und Zustand", null, partError(d.summary, "Die Zusammenfassung")));
      } else {
        var rows = asList(d.summary.data);
        var playbooks = [];
        var statuses = [];
        var cell = {};
        rows.forEach(function (r) {
          var pb = str(r.playbook);
          var st = str(r.status);
          if (playbooks.indexOf(pb) < 0) playbooks.push(pb);
          if (statuses.indexOf(st) < 0) statuses.push(st);
          cell[pb + "\u0000" + st] = (cell[pb + "\u0000" + st] || 0) + (num(r.n) || 0);
        });
        playbooks.sort();
        statuses = orderStatuses(statuses);
        var named = playbooks.filter(function (x) {
          return x !== "";
        });
        if (named.join("\u0000") !== v.local.playbooks.join("\u0000")) {
          // Auswahl nur anfassen, wenn sich die Liste wirklich geändert hat (sonst klappt sie zu)
          v.local.playbooks = named;
          setOptions(v.local.playbook.sel, [["", "alle"]].concat(named), p.playbook);
        }
        root.appendChild(section("Je Playbook und Zustand", null, rows.length ? pivot(playbooks, statuses, cell) : empty("Noch keine Fälle im Netz.")));
      }
      var active = ["status", "playbook", "type"]
        .filter(function (k) {
          return p[k];
        })
        .map(function (k) {
          return k + " = " + p[k];
        });
      root.appendChild(
        section(
          "Fallliste",
          active.length ? "Filter: " + active.join(", ") : "neueste zuerst",
          !d.cases.ok
            ? partError(d.cases, "Die Fallliste")
            : table(
                "Fallliste",
                [
                  { label: "Fall", cell: function (c) { return caseLink(c.case_id); } },
                  { label: "Typ", cell: function (c) { return str(c.type); } },
                  { label: "Playbook", cell: function (c) { return str(c.playbook); } },
                  { label: "Zustand", cell: function (c) { return c.status ? badge(CASE_STATUS[c.status], c.status) : h("span", { class: "muted", text: "noch ohne Zustand" }); } },
                  { label: "Schritt", cell: function (c) { return c.step_id ? mono(c.step_id) : ""; } },
                  { label: "Detail", cls: "clip-cell", cell: function (c) { return c.detail ? h("span", { title: str(c.detail), text: str(c.detail) }) : ""; } },
                  { label: "Erstellt", num: true, cell: function (c) { return timeSim(c.created_sim); } },
                  { label: "Geändert", num: true, cell: function (c) { return timeReal(c.updated_real); } },
                ],
                asList(d.cases.data),
                { empty: active.length ? "Kein Fall passt zu diesem Filter." : "Noch keine Fälle im Netz.", limit: d.limit, total: d.cases.total }
              )
        )
      );
    },
  };

  function optionList(sel) {
    return Array.prototype.map.call(sel.options, function (o) {
      return [o.value, o.textContent];
    });
  }

  function pivot(playbooks, statuses, cell) {
    var head = h("tr", null, h("th", { scope: "col", text: "Playbook" }));
    statuses.forEach(function (s) {
      head.appendChild(h("th", { scope: "col", class: "num" }, badge(CASE_STATUS[s], s)));
    });
    head.appendChild(h("th", { scope: "col", class: "num", text: "Summe" }));
    var body = h("tbody");
    var colSum = {};
    var grand = 0;
    playbooks.forEach(function (pb) {
      var tr = h("tr", null, h("th", { scope: "row" }, pb === "" ? h("span", { class: "muted", text: "(ohne Playbook)" }) : pb));
      var sum = 0;
      statuses.forEach(function (s) {
        var n = cell[pb + "\u0000" + s] || 0;
        sum += n;
        colSum[s] = (colSum[s] || 0) + n;
        var params = pb === "" ? { status: s } : { playbook: pb, status: s };
        tr.appendChild(
          h("td", { class: "num" }, n ? h("a", { href: hashFor("faelle", "", params), title: "Liste filtern", text: fmtInt(n) }) : h("span", { class: "muted", text: "·" }))
        );
      });
      grand += sum;
      tr.appendChild(h("td", { class: "num strong", text: fmtInt(sum) }));
      body.appendChild(tr);
    });
    var foot = h("tr", null, h("th", { scope: "row", text: "Summe" }));
    statuses.forEach(function (s) {
      foot.appendChild(h("td", { class: "num strong" }, h("a", { href: hashFor("faelle", "", { status: s }), text: fmtInt(colSum[s]) })));
    });
    foot.appendChild(h("td", { class: "num strong", text: fmtInt(grand) }));
    return h(
      "div",
      { class: "table-wrap", role: "region", "aria-label": "Fälle je Playbook und Zustand", tabindex: "0" },
      h("table", { class: "pivot" }, h("caption", { class: "sr", text: "Fälle je Playbook und Zustand" }), h("thead", null, head), body, h("tfoot", null, foot))
    );
  }

  // -- Fallspur
  views.spur = {
    title: "Fallspur",
    sub: "Was ist mit einem Fall passiert? Suche nach trace_id oder case_id.",
    toolbar: function (bar_, v) {
      var input = h("input", {
        type: "search",
        id: "trace-input",
        class: "wide",
        placeholder: "trace_id oder case_id",
        autocomplete: "off",
        spellcheck: "false",
        onkeydown: function (ev) {
          if (ev.key === "Enter") submit();
        },
      });
      function submit() {
        var id = input.value.trim();
        if (id) go("spur", id, {});
      }
      v.local.input = input;
      bar_.appendChild(h("label", { class: "field" }, h("span", { text: "Kennung" }), input));
      bar_.appendChild(h("button", { type: "button", class: "primary", text: "Anzeigen", onclick: submit }));
    },
    sync: function (v) {
      if (document.activeElement !== v.local.input) v.local.input.value = v.args.rest || "";
    },
    load: function (v, signal) {
      var id = v.args.rest;
      if (!id) return Promise.resolve({ none: true });
      return getJson("/api/trace/" + encodeURIComponent(id), signal).then(
        function (data) {
          return { trace: data, id: id };
        },
        function (e) {
          if (e && e.name === "HttpError" && e.status === 404) return { notFound: true, id: id };
          throw e;
        }
      );
    },
    render: function (root, d) {
      if (d.none) {
        root.appendChild(empty("Kennung eingeben oder in der Fallliste einen Fall anklicken."));
        return;
      }
      if (d.notFound) {
        root.appendChild(notice("warn", "Kein Fall mit der Kennung „" + d.id + "“ gefunden (weder als trace_id noch als case_id)."));
        return;
      }
      renderTrace(root, asObj(d.trace));
    },
  };

  function renderTrace(root, t) {
    var c = asObj(t.case);
    var s = asObj(t.state);
    var steps = asList(t.steps);
    var calls = asList(t.llm_calls);
    var audit = asList(t.audit);
    var hasState = Object.keys(s).length > 0;

    root.appendChild(
      section(
        "Fall",
        null,
        kv([
          ["Fall", mono(c.case_id)],
          ["Trace", mono(c.trace_id)],
          ["Typ", str(c.type)],
          ["Quelle", str(c.source)],
          ["Playbook", s.playbook ? str(s.playbook) + (s.playbook_version ? " (Version " + str(s.playbook_version) + ")" : "") : ""],
          ["Zustand", hasState ? badge(CASE_STATUS[s.status], s.status) : h("span", { class: "muted", text: "noch nicht von der Engine übernommen" })],
          ["Schritt", s.step_id ? mono(s.step_id) : ""],
          ["Agent", s.agent ? mono(s.agent) : ""],
          ["Detail", str(s.detail)],
          ["Erstellt", timeSim(c.created_sim)],
          ["Geändert", s.updated_real ? timeReal(s.updated_real) : ""],
          s.deadline_sim ? ["Frist", timeSim(s.deadline_sim, true)] : null,
        ]),
        untrusted("payload", "Fallinhalt (payload) – nicht vertrauenswürdige Daten, als Text dargestellt", c.payload)
      )
    );

    var list = h("ol", { class: "timeline" });
    steps.forEach(function (st, i) {
      var def = OUTCOME[st.outcome];
      var attempts = num(st.attempts);
      list.appendChild(
        h(
          "li",
          { class: "step k-" + (def ? def.kind : "idle") },
          h("span", { class: "step-dot", "aria-hidden": "true", text: def ? def.sym : "?" }),
          h(
            "div",
            { class: "step-body" },
            h(
              "div",
              { class: "step-head" },
              mono(st.step),
              h("strong", { text: str(st.agent) }),
              badge(def, st.outcome),
              h("span", { class: attempts > 1 ? "meta hl-warn" : "meta", text: fmtInt(attempts) + (attempts === 1 ? " Versuch" : " Versuche") }),
              h("span", { class: "meta", title: "Dauer des Schritts", text: fmtDur(st.duration_ms) }),
              h("span", { class: "meta" }, timeSim(st.finished_sim))
            ),
            st.note ? h("p", { class: "step-note", text: str(st.note) }) : null,
            untrusted("step-" + i + "-" + str(st.step), "Ergebnis", st.result)
          )
        )
      );
    });
    if (hasState && ["abgeschlossen", "abgebrochen"].indexOf(s.status) < 0 && s.step_id) {
      list.appendChild(
        h(
          "li",
          { class: "step step-open" },
          h("span", { class: "step-dot", "aria-hidden": "true", text: "…" }),
          h(
            "div",
            { class: "step-body" },
            h("div", { class: "step-head" }, mono(s.step_id), h("strong", { text: str(s.agent) }), badge(CASE_STATUS[s.status], s.status), h("span", { class: "meta", text: "aktueller Stand, noch kein Ergebnis" }))
          )
        )
      );
    }
    root.appendChild(section("Schritte", fmtInt(steps.length) + " abgeschlossen", list.children.length ? list : empty("Noch kein Schritt abgeschlossen.")));

    var cost = calls.reduce(function (sum, x) {
      return sum + (num(x.cost_usd) || 0);
    }, 0);
    root.appendChild(
      section(
        "Modellaufrufe",
        calls.length ? fmtInt(calls.length) + " Aufrufe · " + fmtUsd(cost) : null,
        table(
          "Modellaufrufe des Falls",
          [
            { label: "Zeit", cell: function (x) { return timeReal(x.ts_real); } },
            { label: "Agent", cell: function (x) { return mono(x.agent); } },
            { label: "Modell", cell: function (x) { return mono(x.model); } },
            { label: "Stufe", cell: function (x) { return str(x.tier); } },
            { label: "Modus", cell: function (x) { return str(x.mode); } },
            { label: "Prompt", cell: function (x) { return str(x.prompt_version); } },
            { label: "Eingabe", num: true, title: "Eingabe-Token", cell: function (x) { return fmtInt(x.input_tokens); } },
            { label: "Ausgabe", num: true, title: "Ausgabe-Token", cell: function (x) { return fmtInt(x.output_tokens); } },
            { label: "Cache", num: true, title: "aus dem Cache gelesene Token", cell: function (x) { return fmtInt(x.cache_read_tokens); } },
            { label: "Kosten", num: true, cell: function (x) { return fmtUsd(x.cost_usd); } },
            { label: "Dauer", num: true, cell: function (x) { return fmtDur(x.duration_ms); } },
            { label: "Status", cell: function (x) { return badge(x.status === "ok" ? { kind: "ok", sym: "✓", label: "ok" } : { kind: "bad", sym: "✕", label: str(x.status) }); } },
            { label: "Fehler", cls: "clip-cell", cell: function (x) { return x.error ? h("span", { title: str(x.error), text: str(x.error) }) : ""; } },
          ],
          calls,
          { empty: "Keine Modellaufrufe zu diesem Fall." }
        )
      )
    );

    root.appendChild(
      section(
        "Audit",
        audit.length ? fmtInt(audit.length) + " Einträge" : null,
        table(
          "Audit-Einträge des Falls",
          [
            { label: "Zeit", cell: function (x) { return x.ts_sim !== undefined ? timeSim(x.ts_sim) : timeReal(x.ts_real); } },
            { label: "Akteur", cell: function (x) { return mono(x.actor); } },
            { label: "Aktion", cell: function (x) { return str(x.action); } },
            { label: "Detail", cls: "wrap-cell", cell: function (x) { return str(x.detail); } },
          ],
          audit,
          { empty: "Keine Audit-Einträge zu diesem Fall." }
        )
      )
    );

    // reviews kommt aufsteigend (älteste zuerst); gezeigt wird der neueste zuerst. Ältere API liefert nur review.
    var revs = Array.isArray(t.reviews) ? t.reviews.slice().reverse() : t.review && typeof t.review === "object" ? [t.review] : [];
    root.appendChild(
      section(
        "Freigabe",
        revs.length > 1 ? fmtInt(revs.length) + " Einträge, neuester zuerst" : null,
        revs.length
          ? revs.map(function (r, i) {
              r = asObj(r);
              return h(
                "div",
                { class: "review" },
                kv([
                  ["Status", [badge(REVIEW_STATUS[r.status], r.status), revs.length > 1 && i === 0 ? h("span", { class: "muted", text: " neuester Eintrag" }) : null]],
                  ["Grund", str(r.reason)],
                  ["Zusammenfassung", str(r.summary)],
                  ["Entschieden von", str(r.decided_by)],
                  ["Notiz", str(r.decision_note)],
                  ["Angelegt", timeSim(r.created_sim)],
                  ["Entschieden", r.decided_real ? timeReal(r.decided_real) : ""],
                ])
              );
            })
          : empty("Für diesen Fall gibt es keine Freigabe.")
      )
    );
  }

  // -- Queues
  views.queues = {
    title: "Queues",
    sub: "Länge der Auftragsströme je Agent. Rückstau = noch nicht abgeholte plus offene Aufträge.",
    load: function (v, signal) {
      return getJson("/api/queues", signal);
    },
    render: function (root, data) {
      var q = asObj(data);
      var rows = asList(q.agents).slice().sort(function (a, b) {
        return (num(b.backlog) || 0) - (num(a.backlog) || 0) || (str(a.agent) < str(b.agent) ? -1 : 1);
      });
      var max = rows.reduce(function (m, r) {
        return Math.max(m, num(r.backlog) || 0);
      }, 0);
      var tiles = h("div", { class: "tiles" });
      tiles.appendChild(tile("Ereignisstrom", fmtInt(q.events_length), "Einträge in stream:events"));
      tiles.appendChild(tile("Zurückgestellt", fmtInt(q.delayed), "Aufträge, die auf simulierte Zeit warten"));
      tiles.appendChild(tile("Größter Rückstau", fmtInt(max), rows.length && max > 0 ? str(rows[0].agent) : "kein Rückstau"));
      root.appendChild(tiles);
      root.appendChild(
        section(
          "Je Agent",
          "sortiert nach Rückstau",
          table(
            "Queues je Agent",
            [
              { label: "Agent", cell: function (r) { return mono(r.agent); } },
              { label: "Länge", num: true, title: "Einträge im Strom des Agenten", cell: function (r) { return fmtInt(r.length); } },
              { label: "Offen", num: true, title: "zugestellt, noch nicht bestätigt (pending)", cell: function (r) { return fmtInt(r.pending); } },
              { label: "Rückstau", num: true, cell: function (r) { return fmtInt(r.backlog); } },
              { label: "", cls: "bar-cell", cell: function (r) { return bar(max ? (num(r.backlog) || 0) / max : 0, "info", "Rückstau " + fmtInt(r.backlog)); } },
            ],
            rows,
            { empty: "Noch keine Queues vorhanden." }
          )
        )
      );
    },
  };

  // -- Kosten
  views.kosten = {
    title: "Kosten",
    sub: "Stand des Tagesbudgets (heute, UTC) und die Aufschlüsselung der Modellaufrufe je Agent und Modell über alle Tage.",
    load: function (v, signal) {
      return getJson("/api/costs", signal);
    },
    render: function (root, data) {
      var k = asObj(data);
      var level = BUDGET_LEVEL[k.level];
      var tiles = h("div", { class: "tiles" });
      tiles.appendChild(
        tile(
          "Tagesbudget (heute, UTC)",
          [fmtUsd(k.spent_usd), h("small", { text: " von " + fmtUsd(k.budget_usd) })],
          [bar(k.share, level ? level.kind : "idle", "Budget verbraucht: " + fmtPct(k.share)), h("span", { class: "tile-row", text: num(k.spent_usd) === null ? "Zähler nicht lesbar – deshalb Stopp" : fmtPct(k.share) + " verbraucht" })],
          level && level.kind !== "ok" ? level.kind : null
        )
      );
      tiles.appendChild(tile("Stufe", badge(level, k.level), "normal · Drossel ab 80 % · Stopp ab 100 %"));
      tiles.appendChild(tile("Modus", str(k.mode).toUpperCase() || "–", str(k.mode) === "mock" ? "Mock-Handler, keine Modellaufrufe" : null));
      root.appendChild(tiles);

      var agents = asList(k.je_agent).slice().sort(function (a, b) {
        return (num(b.cost_usd) || 0) - (num(a.cost_usd) || 0) || (num(b.calls) || 0) - (num(a.calls) || 0);
      });
      var max = agents.reduce(function (m, r) {
        return Math.max(m, num(r.cost_usd) || 0);
      }, 0);
      root.appendChild(
        section(
          "Je Agent",
          "alle Tage, sortiert nach Kosten",
          table(
            "Kosten je Agent",
            [
              { label: "Agent", cell: function (r) { return mono(r.agent); } },
              { label: "Aufrufe", num: true, cell: function (r) { return fmtInt(r.calls); } },
              { label: "Eingabe", num: true, title: "Eingabe-Token", cell: function (r) { return fmtInt(r.input_tokens); } },
              { label: "Ausgabe", num: true, title: "Ausgabe-Token", cell: function (r) { return fmtInt(r.output_tokens); } },
              { label: "Cache", num: true, title: "aus dem Cache gelesene Token", cell: function (r) { return fmtInt(r.cache_read_tokens); } },
              { label: "Kosten", num: true, cell: function (r) { return fmtUsd(r.cost_usd); } },
              { label: "", cls: "bar-cell", cell: function (r) { return bar(max ? (num(r.cost_usd) || 0) / max : 0, "info", "Kostenanteil"); } },
            ],
            agents,
            { empty: "Noch keine Modellaufrufe protokolliert." }
          )
        )
      );
      var cols = h("div", { class: "cols" });
      cols.appendChild(
        section(
          "Je Modell",
          "alle Tage",
          table(
            "Kosten je Modell",
            [
              { label: "Modell", cell: function (r) { return mono(r.model); } },
              { label: "Aufrufe", num: true, cell: function (r) { return fmtInt(r.calls); } },
              { label: "Kosten", num: true, cell: function (r) { return fmtUsd(r.cost_usd); } },
            ],
            asList(k.je_modell),
            { empty: "Noch keine Modellaufrufe protokolliert." }
          )
        )
      );
      cols.appendChild(
        section(
          "Aufrufe je Status",
          "alle Tage",
          table(
            "Aufrufe je Status",
            [
              { label: "Status", cell: function (r) { return badge(r.status === "ok" ? { kind: "ok", sym: "✓", label: "ok" } : { kind: "warn", sym: "!", label: str(r.status) }); } },
              { label: "Aufrufe", num: true, cell: function (r) { return fmtInt(r.n); } },
            ],
            asList(k.je_status),
            { empty: "Noch keine Modellaufrufe protokolliert." }
          )
        )
      );
      root.appendChild(cols);
    },
  };

  // -- Listenansichten mit Anzahl-Auswahl
  function limitToolbar(name) {
    return function (bar_, v) {
      v.local.limit = select("Anzahl", "50", LIMITS, function (val) {
        var p = Object.assign({}, v.args.params);
        p.limit = val;
        go(name, "", p);
      });
      bar_.appendChild(v.local.limit.el);
    };
  }
  function limitSync(v) {
    setOptions(v.local.limit.sel, LIMITS, v.args.params.limit || "50");
  }

  views.dlq = {
    title: "Dead Letter",
    sub: "Aufträge, die nach allen Wiederholungen endgültig gescheitert sind.",
    toolbar: limitToolbar("dlq"),
    sync: limitSync,
    load: function (v, signal) {
      var limit = v.args.params.limit || "50";
      return getJson(query("/api/dlq", { limit: limit }), signal, true).then(function (r) {
        return { rows: r.rows, total: r.total, limit: limit };
      });
    },
    render: function (root, d) {
      append(
        root,
        table(
          "Dead Letter",
          [
            { label: "Zeit", cell: function (r) { return timeReal(r.ts_real); } },
            { label: "Agent", cell: function (r) { return mono(r.agent); } },
            { label: "Fall", cell: function (r) { return caseLink(r.case_id); } },
            { label: "Schritt", cell: function (r) { return r.step ? mono(r.step) : ""; } },
            { label: "Grund", cls: "wrap-cell", cell: function (r) { return str(r.reason); } },
            { label: "Strom", cell: function (r) { return mono(r.stream); } },
            { label: "Nachricht", cell: function (r) { return mono(r.msg_id); } },
          ],
          asList(d.rows),
          { empty: "Dead Letter ist leer – kein Auftrag ist endgültig gescheitert.", limit: d.limit, total: d.total }
        )
      );
    },
  };

  views.freigaben = {
    title: "Freigaben",
    sub: "Fälle, die auf die Entscheidung eines Menschen warten oder gewartet haben. Diese Seite entscheidet nichts.",
    toolbar: function (bar_, v) {
      v.local.status = select(
        "Status",
        "",
        [["", "alle"], ["offen", "offen"], ["freigegeben", "freigegeben"], ["abgelehnt", "abgelehnt"]],
        function (val) {
          var p = Object.assign({}, v.args.params);
          p.status = val;
          go("freigaben", "", p);
        }
      );
      bar_.appendChild(v.local.status.el);
      limitToolbar("freigaben")(bar_, v);
    },
    sync: function (v) {
      setOptions(v.local.status.sel, optionList(v.local.status.sel), v.args.params.status);
      limitSync(v);
    },
    load: function (v, signal) {
      var p = v.args.params;
      var limit = p.limit || "50";
      return getJson(query("/api/reviews", { status: p.status, limit: limit }), signal, true).then(function (r) {
        return { rows: r.rows, total: r.total, limit: limit, filtered: !!p.status };
      });
    },
    render: function (root, d) {
      append(
        root,
        table(
          "Freigaben",
          [
            { label: "Status", cell: function (r) { return badge(REVIEW_STATUS[r.status], r.status); } },
            { label: "Fall", cell: function (r) { return caseLink(r.case_id); } },
            { label: "Playbook", cell: function (r) { return str(r.playbook); } },
            { label: "Grund", cls: "wrap-cell", cell: function (r) { return str(r.reason); } },
            { label: "Zusammenfassung", cls: "wrap-cell", cell: function (r) { return str(r.summary); } },
            { label: "Entschieden von", cell: function (r) { return str(r.decided_by); } },
            { label: "Notiz", cls: "wrap-cell", cell: function (r) { return str(r.decision_note); } },
            { label: "Angelegt", num: true, cell: function (r) { return timeSim(r.created_sim); } },
            { label: "Entschieden", num: true, cell: function (r) { return r.decided_real ? timeReal(r.decided_real) : ""; } },
          ],
          asList(d.rows),
          { empty: d.filtered ? "Keine Freigabe mit diesem Status." : "Noch keine Freigaben – bisher musste kein Mensch entscheiden.", limit: d.limit, total: d.total }
        )
      );
    },
  };

  views.entscheidungen = {
    title: "Orchestrator-Entscheidungen",
    sub: "Der Orchestrator greift nur bei Ausnahmen nach Runbook ein und begründet jede Entscheidung.",
    toolbar: limitToolbar("entscheidungen"),
    sync: limitSync,
    load: function (v, signal) {
      var limit = v.args.params.limit || "50";
      return getJson(query("/api/decisions", { limit: limit }), signal, true).then(function (r) {
        return { rows: r.rows, total: r.total, limit: limit };
      });
    },
    render: function (root, d) {
      var rows = asList(d.rows);
      if (!rows.length) {
        root.appendChild(empty("Noch keine Orchestrator-Entscheidungen – bisher gab es keine Ausnahme, die ein Eingreifen ausgelöst hat."));
        return;
      }
      var list = h("ul", { class: "cards" });
      rows.forEach(function (r) {
        var actions = r.actions;
        if (typeof actions === "string") {
          try {
            actions = JSON.parse(actions);
          } catch (e) {
            actions = [actions];
          }
        }
        actions = asList(actions);
        list.appendChild(
          h(
            "li",
            { class: "card" },
            h(
              "div",
              { class: "card-head" },
              h("strong", { text: str(r.decision) }),
              r.human_informed ? badge({ kind: "info", sym: "✓", label: "Mensch informiert" }) : tag("Mensch nicht informiert"),
              h("span", { class: "grow" }),
              timeReal(r.ts_real)
            ),
            kv([
              ["Auslöser", str(r.trigger)],
              ["Runbook", r.runbook ? mono(r.runbook) : ""],
              ["Fall", r.case_id ? caseLink(r.case_id) : ""],
              ["Sim-Zeit", timeSim(r.ts_sim)],
              ["Begründung", h("span", { class: "prose", text: str(r.reasoning) })],
              [
                "Aktionen",
                actions.length
                  ? h(
                      "ul",
                      { class: "plain" },
                      actions.map(function (a) {
                        return h("li", { class: "mono", text: str(a) });
                      })
                    )
                  : h("span", { class: "muted", text: "keine" }),
              ],
            ])
          )
        );
      });
      root.appendChild(list);
      if (num(d.total) !== null) root.appendChild(h("p", { class: "table-note", text: num(d.total) > rows.length ? "Angezeigt: die neuesten " + fmtInt(rows.length) + " von " + fmtInt(d.total) + "." : fmtInt(d.total) + " Einträge, alle angezeigt." }));
      else if (rows.length >= Number(d.limit)) root.appendChild(h("p", { class: "table-note", text: "Angezeigt sind die neuesten " + fmtInt(d.limit) + " Einträge." }));
    },
  };

  views.meldungen = {
    title: "Meldungen",
    sub: "Aus dem Audit: Betriebsmeldungen (ops.alert), Neustarts (agent.restarted) und ausbleibende Lebenszeichen (agent.stale). Sie bleiben stehen.",
    toolbar: limitToolbar("meldungen"),
    sync: limitSync,
    load: function (v, signal) {
      var limit = v.args.params.limit || "50";
      return getJson(query("/api/alerts", { limit: limit }), signal, true).then(function (r) {
        return { rows: r.rows, total: r.total, limit: limit };
      });
    },
    render: function (root, d) {
      append(
        root,
        table(
          "Meldungen",
          [
            { label: "Zeit", cell: function (r) { return timeReal(r.ts_real); } },
            { label: "Art", cell: function (r) { return alertBadge(r); } },
            { label: "Quelle", cell: function (r) { return r.art ? mono(r.art) : ""; } },
            { label: "Agent", cell: function (r) { return mono(r.agent); } },
            { label: "Inhalt", cls: "wrap-cell", cell: function (r) { return alertText(asObj(r.data)); } },
          ],
          asList(d.rows),
          { empty: "Noch keine Meldungen (Betriebsmeldungen, Neustarts, ausbleibende Lebenszeichen).", limit: d.limit, total: d.total }
        )
      );
    },
  };

  // ---------------------------------------------------------------- Laden und Darstellen
  function showError(text) {
    var el = byId("view-error");
    if (!text) {
      el.hidden = true;
      el.textContent = "";
      byId("view-content").classList.remove("stale");
      return;
    }
    el.hidden = false;
    el.textContent = text;
    byId("view-content").classList.add("stale");
  }

  function focusKey(el, root) {
    if (!el || !root.contains(el)) return null;
    if (el.tagName === "SUMMARY" && el.parentNode.dataset.key) return { sel: "details[data-key]", key: el.parentNode.dataset.key, sub: "summary" };
    if (el.tagName === "A") {
      var href = el.getAttribute("href");
      var same = Array.prototype.filter.call(root.querySelectorAll("a"), function (a) {
        return a.getAttribute("href") === href;
      });
      return { href: href, index: same.indexOf(el) };
    }
    if (el.getAttribute("aria-label")) return { label: el.getAttribute("aria-label"), tag: el.tagName };
    return null;
  }
  function restoreFocus(fk, root) {
    if (!fk) return;
    var target = null;
    if (fk.sel) {
      Array.prototype.forEach.call(root.querySelectorAll(fk.sel), function (d) {
        if (d.dataset.key === fk.key) target = d.querySelector(fk.sub);
      });
    } else if (fk.href !== undefined) {
      target = Array.prototype.filter.call(root.querySelectorAll("a"), function (a) {
        return a.getAttribute("href") === fk.href;
      })[fk.index];
    } else {
      Array.prototype.forEach.call(root.querySelectorAll(fk.tag), function (el) {
        if (!target && el.getAttribute("aria-label") === fk.label) target = el;
      });
    }
    if (target) target.focus({ preventScroll: true });
  }

  function paint(v) {
    var content = byId("view-content");
    var open = {};
    var scroll = {};
    content.querySelectorAll("details[data-key]").forEach(function (d) {
      if (d.open) open[d.dataset.key] = true;
    });
    content.querySelectorAll(".table-wrap[aria-label]").forEach(function (w) {
      if (w.scrollLeft) scroll[w.getAttribute("aria-label")] = w.scrollLeft;
    });
    var fk = focusKey(document.activeElement, content);
    var frag = document.createDocumentFragment();
    try {
      v.def.render(frag, v.data, v);
    } catch (e) {
      showError("Die Antwort der API hat eine unerwartete Form und konnte nicht dargestellt werden (" + (e && e.message ? e.message : "unbekannter Fehler") + ").");
      return;
    }
    frag.querySelectorAll("details[data-key]").forEach(function (d) {
      if (open[d.dataset.key]) d.open = true;
    });
    content.replaceChildren(frag);
    content.querySelectorAll(".table-wrap[aria-label]").forEach(function (w) {
      var x = scroll[w.getAttribute("aria-label")];
      if (x) w.scrollLeft = x;
    });
    restoreFocus(fk, content);
  }
  function rerender(v) {
    if (v === cur && v.data !== undefined) paint(v);
  }

  /* Lädt die sichtbare Ansicht. Nie zwei Anfragen derselben Ansicht gleichzeitig: Läuft noch
     eine, wird höchstens ein weiterer Durchlauf vorgemerkt. */
  function refresh() {
    var v = cur;
    if (!v) return;
    if (v.busy) {
      v.again = true;
      return;
    }
    v.busy = true;
    v.again = false;
    var gen = v.gen;
    var ac = new AbortController();
    v.ac = ac;
    var done = function () {
      v.busy = false;
      v.ac = null;
      if (cur === v && v.again) refresh();
    };
    var p;
    try {
      p = v.def.load(v, ac.signal);
    } catch (e) {
      p = Promise.reject(e);
    }
    p.then(
      function (data) {
        if (cur !== v || gen !== v.gen) return;
        var sig = JSON.stringify(v.def.stable ? v.def.stable(data) : data);
        showError(null);
        if (sig !== v.sig) {
          v.sig = sig;
          v.data = data;
          paint(v);
        } else if (v.def.patch) {
          v.data = data;
          v.def.patch(byId("view-content"), data, v);
        }
      },
      function (e) {
        if (cur !== v || gen !== v.gen || ac.signal.aborted) return;
        showError(
          "Daten konnten nicht geladen werden: " +
            (e.text || errText(e, "der API")) +
            "." +
            (v.data !== undefined ? " Angezeigt wird der letzte bekannte Stand." : "") +
            " Der nächste Versuch folgt automatisch."
        );
        if (v.data === undefined) byId("view-content").replaceChildren();
      }
    ).then(done, done);
  }

  // ---------------------------------------------------------------- Navigation
  function hashFor(name, rest, params) {
    var q = new URLSearchParams();
    Object.keys(params || {}).forEach(function (k) {
      if (params[k]) q.set(k, params[k]);
    });
    var s = q.toString();
    return "#/" + name + (rest ? "/" + encodeURIComponent(rest) : "") + (s ? "?" + s : "");
  }
  function go(name, rest, params) {
    var target = hashFor(name, rest, params);
    if (location.hash === target) route();
    else location.hash = target;
  }
  function parseHash() {
    var raw = location.hash.replace(/^#\/?/, "");
    var cut = raw.indexOf("?");
    var path = cut < 0 ? raw : raw.slice(0, cut);
    var segs = path.split("/");
    var rest = segs.slice(1).join("/");
    try {
      rest = decodeURIComponent(rest);
    } catch (e) {
      /* unverändert lassen */
    }
    var params = {};
    new URLSearchParams(cut < 0 ? "" : raw.slice(cut + 1)).forEach(function (val, key) {
      params[key] = val;
    });
    return { name: views[segs[0]] ? segs[0] : "uebersicht", rest: rest, params: params };
  }

  function route(ev) {
    var args = parseHash();
    var def = views[args.name];
    var toolbar = byId("view-toolbar");
    if (!cur || cur.name !== args.name) {
      if (cur && cur.ac) cur.ac.abort();
      cur = { name: args.name, def: def, args: args, gen: 0, busy: false, again: false, sig: null, data: undefined, ac: null, local: {} };
      byId("view-title").textContent = def.title;
      byId("view-sub").textContent = def.sub || "";
      document.title = def.title + " · medic-center";
      toolbar.replaceChildren();
      if (def.toolbar) def.toolbar(toolbar, cur);
      toolbar.hidden = !def.toolbar;
      byId("view-content").replaceChildren(empty("Daten werden geladen …"));
      showError(null);
      document.querySelectorAll("#nav a").forEach(function (a) {
        if (a.getAttribute("data-view") === args.name) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      if (ev) byId("view-title").focus({ preventScroll: true });
      window.scrollTo(0, 0);
    } else {
      // gleiche Ansicht, andere Filter: laufende Anfrage verwerfen, Bedienelemente behalten
      cur.args = args;
      cur.gen++;
      cur.sig = null;
      if (cur.ac) cur.ac.abort();
    }
    if (def.sync) def.sync(cur);
    refresh();
  }

  var KEY_VIEWS = { 1: "uebersicht", 2: "agenten", 3: "faelle", 4: "spur", 5: "queues", 6: "kosten", 7: "dlq", 8: "freigaben", 9: "entscheidungen", 0: "meldungen" };
  function onKey(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var t = ev.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
    if (ev.key === "/") {
      ev.preventDefault();
      if (!cur || cur.name !== "spur") go("spur", "", {});
      setTimeout(function () {
        var input = byId("trace-input");
        if (input) {
          input.focus();
          input.select();
        }
      }, 0);
      return;
    }
    if (Object.prototype.hasOwnProperty.call(KEY_VIEWS, ev.key)) go(KEY_VIEWS[ev.key], "", {});
  }

  // ---------------------------------------------------------------- Verbindung
  var es = null;
  var lastSse = 0;
  var pollTimer = null;
  var pollBusy = false;
  var retryTimer = null;

  function refreshVisible() {
    if (!document.hidden) refresh();
  }

  function pollOnce() {
    if (pollBusy) return;
    pollBusy = true;
    getJson("/api/overview")
      .then(
        function (data) {
          onOverview(data);
          if (state.conn !== "live") setConn("poll");
        },
        function (e) {
          if (state.conn !== "live") setConn(e && e.name === "HttpError" ? "fehler" : "down");
        }
      )
      .then(function () {
        pollBusy = false;
        refreshVisible();
      });
  }
  function startPolling() {
    if (pollTimer === null) pollTimer = setInterval(pollOnce, POLL_MS);
    if (retryTimer === null) retryTimer = setInterval(connectStream, SSE_RETRY_MS);
  }
  function stopPolling() {
    if (pollTimer !== null) clearInterval(pollTimer);
    if (retryTimer !== null) clearInterval(retryTimer);
    pollTimer = null;
    retryTimer = null;
  }
  function dropStream() {
    if (es) es.close();
    es = null;
    if (state.conn === "live" || state.conn === "verbinde") setConn("poll");
    startPolling();
  }
  function connectStream() {
    if (es) es.close();
    if (typeof EventSource !== "function") {
      dropStream();
      return;
    }
    var source = new EventSource("/api/stream");
    es = source;
    source.addEventListener("update", function (ev) {
      if (es !== source) return;
      var data;
      try {
        data = JSON.parse(ev.data);
      } catch (e) {
        return; // unlesbares Ereignis überspringen; die Stille-Prüfung greift, falls nichts Gültiges kommt
      }
      lastSse = Date.now();
      state.lastOk = new Date();
      state.sseFehler = null;
      stopPolling();
      onOverview(data);
      setConn("live");
      refreshVisible();
    });
    // Die API lebt, kann aber ihre Quellen nicht lesen: sofort als Störung zeigen, nicht als "live".
    source.addEventListener("fehler", function (ev) {
      if (es !== source) return;
      var text = "Quelle nicht lesbar";
      try {
        text = str(asObj(JSON.parse(ev.data)).fehler) || text;
      } catch (e) {
        /* Kurztext bleibt beim Standard */
      }
      lastSse = Date.now();
      state.sseFehler = text.slice(0, 120);
      stopPolling();
      setConn("live");
      syncConn();
      refreshVisible();
    });
    source.addEventListener("error", function () {
      if (es !== source) return;
      dropStream();
    });
  }
  function watchStream() {
    syncConn(); // abgelaufene Störungen einzelner Teilbereiche fallen hier wieder heraus
    if (es && state.conn === "live" && Date.now() - lastSse > SSE_SILENCE_MS) dropStream();
  }

  // ---------------------------------------------------------------- Start
  window.addEventListener("hashchange", route);
  document.addEventListener("keydown", onKey);
  document.addEventListener("visibilitychange", refreshVisible);
  setInterval(tickTimes, 1000);
  setInterval(watchStream, 2000);
  route();
  pollOnce();
  startPolling(); // läuft, bis das erste SSE-Ereignis eintrifft
  connectStream();
})();
