/* WorkPortal – algemene scripts */
(function () {
  "use strict";
  var CSRF = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  window.WP = window.WP || {};
  WP.csrf = CSRF;

  WP.api = function (url, data, method) {
    return fetch(url, {
      method: method || "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF },
      body: data === undefined ? undefined : JSON.stringify(data)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (js) {
        if (!r.ok) { throw new Error(js.error || ("Fout " + r.status)); }
        return js;
      });
    });
  };

  WP.fmt = function (v, dec) {
    dec = dec === undefined ? 2 : dec;
    var n = Number(v || 0);
    return n.toLocaleString("nl-NL", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  };
  WP.eur = function (v, dec) {
    var n = Number(v || 0);
    return (n < 0 ? "− " : "") + "€ " + WP.fmt(Math.abs(n), dec === undefined ? 2 : dec);
  };
  WP.num = function (s) {
    if (typeof s === "number") return s;
    s = String(s || "").trim().replace(/\s/g, "").replace("€", "");
    if (!s) return 0;
    if (s.indexOf(",") >= 0) s = s.replace(/\./g, "").replace(",", ".");
    var n = parseFloat(s);
    return isNaN(n) ? 0 : n;
  };

  // Klikbare tabelregels
  document.addEventListener("click", function (e) {
    var tr = e.target.closest("tr[data-href]");
    if (tr && !e.target.closest("a,button,input,select,label,td.chk")) { window.location = tr.getAttribute("data-href"); }
  });

  // Bevestigen
  document.addEventListener("submit", function (e) {
    var msg = (e.submitter && e.submitter.getAttribute("data-confirm")) || e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    var btn = e.target.querySelector("button[type=submit],button:not([type])");
    if (btn && !e.target.hasAttribute("data-no-disable")) { setTimeout(function () { btn.disabled = true; }, 0); }
  });

  // Foto-invoer: direct versturen of voorbeeld tonen
  document.querySelectorAll("input[type=file][data-autosubmit]").forEach(function (inp) {
    inp.addEventListener("change", function () { if (inp.files.length) inp.form.submit(); });
  });
  document.querySelectorAll("input[type=file][data-preview]").forEach(function (inp) {
    var box = document.getElementById(inp.getAttribute("data-preview"));
    var tag = "p" + Math.random().toString(36).slice(2);
    inp.addEventListener("change", function () {
      if (!box) return;
      box.querySelectorAll('[data-from="' + tag + '"]').forEach(function (x) { x.remove(); });
      Array.prototype.forEach.call(inp.files, function (f) {
        var d = document.createElement("div"); d.className = "photo"; d.setAttribute("data-from", tag);
        if (f.type.indexOf("image/") === 0) {
          var img = document.createElement("img"); img.src = URL.createObjectURL(f); d.appendChild(img);
        } else { d.textContent = f.name; d.style.padding = "8px"; d.style.fontSize = "12px"; }
        box.appendChild(d);
      });
    });
  });

  // Handtekeningveld
  document.querySelectorAll("canvas.sigpad").forEach(function (cv) {
    var target = document.getElementById(cv.getAttribute("data-target"));
    var ctx = cv.getContext("2d"), drawing = false, dirty = false;
    function size() {
      var r = cv.getBoundingClientRect(), ratio = window.devicePixelRatio || 1;
      cv.width = r.width * ratio; cv.height = r.height * ratio;
      ctx.scale(ratio, ratio); ctx.lineWidth = 2.4; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.strokeStyle = "#0A0A96";
    }
    size();
    function pos(e) { var r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
    cv.addEventListener("pointerdown", function (e) { drawing = true; cv.setPointerCapture(e.pointerId); var p = pos(e); ctx.beginPath(); ctx.moveTo(p.x, p.y); });
    cv.addEventListener("pointermove", function (e) { if (!drawing) return; var p = pos(e); ctx.lineTo(p.x, p.y); ctx.stroke(); dirty = true; });
    function end() { if (!drawing) return; drawing = false; if (target && dirty) target.value = cv.toDataURL("image/png"); }
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end); cv.addEventListener("pointerleave", end);
    var clr = document.querySelector('[data-clear="' + cv.id + '"]');
    if (clr) clr.addEventListener("click", function () { ctx.clearRect(0, 0, cv.width, cv.height); dirty = false; if (target) target.value = ""; });
  });

  // Aftellende timers
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function tick() {
    document.querySelectorAll("[data-countdown]").forEach(function (el) {
      var due = new Date(el.getAttribute("data-countdown")).getTime();
      var start = el.getAttribute("data-start") ? new Date(el.getAttribute("data-start")).getTime() : null;
      var diff = Math.round((due - Date.now()) / 1000);
      var box = el.closest(".timer");
      if (diff <= 0) {
        el.textContent = el.getAttribute("data-due-text") || "Nu controleren";
        if (box) box.classList.add("due");
        if (!el.dataset.alerted && el.hasAttribute("data-alert")) {
          el.dataset.alerted = "1";
          try { if (navigator.vibrate) navigator.vibrate([300, 150, 300]); } catch (x) {}
          if ("Notification" in window && Notification.permission === "granted") {
            try { new Notification("Druktest: tijd voor controle", { body: el.getAttribute("data-alert"), icon: "/static/img/wp-round-192.png" }); } catch (x) {}
          }
        }
      } else {
        var h = Math.floor(diff / 3600), m = Math.floor((diff % 3600) / 60), s = diff % 60;
        el.textContent = (h ? h + ":" : "") + pad(m) + ":" + pad(s);
        if (box) box.classList.remove("due");
      }
      var bar = box ? box.querySelector(".bar div") : null;
      if (bar && start) {
        var pct = Math.min(100, Math.max(0, (Date.now() - start) / (due - start) * 100));
        bar.style.width = pct + "%";
      }
    });
  }
  if (document.querySelector("[data-countdown]")) { tick(); setInterval(tick, 1000); }

  // Service worker (PWA + pushmeldingen)
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
  }

  // Getal op het app-icoon: openstaande acties (instelbaar bij Mijn account)
  WP.updateBadge = function () {
    if (!("setAppBadge" in navigator) || (document.body.getAttribute("data-uid") || "0") === "0") return;
    fetch("/api/badge", { credentials: "same-origin", cache: "no-store" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (js) {
      if (!js) return;
      var n = js.count || 0;
      (n > 0 ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(function () {});
      var st = document.getElementById("badgestat");
      if (st) st.textContent = "Nu op het icoon (badge): " + (n || "niets");
    }).catch(function () {});
  };
  WP.updateBadge();
  document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") WP.updateBadge(); });
  setInterval(function () { if (document.visibilityState === "visible") WP.updateBadge(); }, 5 * 60 * 1000);
  // Telefoon: vragen of meldingen aan mogen (nodig voor pushmeldingen en het getal op het app-icoon)
  (function () {
    if ((document.body.getAttribute("data-uid") || "0") === "0") return;
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return;
    if (!window.matchMedia("(max-width: 900px)").matches) return;   // alleen de telefoonversie
    if (/\/(login|inloggen|account)/.test(location.pathname)) return;
    var KEY = "wp_pushask_later", later = 0;
    try { later = parseInt(localStorage.getItem(KEY) || "0", 10) || 0; } catch (x) {}
    if (Date.now() < later) return;
    function ask(text) {
      var box = document.createElement("div");
      box.className = "pushask"; box.setAttribute("role", "dialog");
      box.innerHTML = '<b>Meldingen aanzetten?</b><p>' + text + '</p><div class="actions">' +
        '<button type="button" class="btn primary sm" data-a="on">Aanzetten</button>' +
        '<button type="button" class="btn ghost sm" data-a="later">Niet nu</button></div><p class="small" data-s style="margin:8px 0 0"></p>';
      document.body.appendChild(box);
      box.addEventListener("click", function (e) {
        var a = e.target.getAttribute && e.target.getAttribute("data-a");
        if (a === "later") {
          try { localStorage.setItem(KEY, String(Date.now() + 7 * 864e5)); } catch (x) {}
          box.remove();
        } else if (a === "on") {
          WP.enablePush(box.querySelector("[data-s]"));
          setTimeout(function () { if (Notification.permission !== "default") { WP.updateBadge(); setTimeout(function () { box.remove(); }, 2500); } }, 1500);
        }
      });
    }
    var text = "Dan krijg je een melding bij nieuwe taken, vragen en facturen, en staat het aantal openstaande acties als bureaubladmelding (badge) op het WorkPortal-icoon.";
    if (Notification.permission === "default") { ask(text); return; }
    if (Notification.permission === "granted") {
      // wel toestemming, maar dit apparaat staat (nog) niet aangemeld voor pushmeldingen
      navigator.serviceWorker.ready.then(function (reg) { return reg.pushManager.getSubscription(); })
        .then(function (sub) { if (!sub) ask(text); }).catch(function () {});
    }
  })();
  (function () {
    var st = document.getElementById("badgestat");
    if (st && !("setAppBadge" in navigator)) st.textContent = "Deze browser ondersteunt geen getal op het icoon. Op iPhone: open WorkPortal vanaf het beginscherm.";
  })();

  function urlB64ToUint8Array(base64String) {
    var padding = "=".repeat((4 - base64String.length % 4) % 4);
    var base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    var raw = window.atob(base64), out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; ++i) out[i] = raw.charCodeAt(i);
    return out;
  }

  WP.enablePush = function (statusEl) {
    function say(t) { if (statusEl) statusEl.textContent = t; }
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
      say("Dit apparaat of deze browser ondersteunt geen pushmeldingen. Op iPhone: zet WorkPortal eerst op je beginscherm (Deel → Zet op beginscherm) en open hem daarvandaan.");
      return;
    }
    Notification.requestPermission().then(function (perm) {
      if (perm !== "granted") { say("Meldingen zijn geweigerd. Zet ze aan in de instellingen van je browser."); return; }
      return fetch("/api/push/key", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (js) {
        return navigator.serviceWorker.ready.then(function (reg) {
          return reg.pushManager.getSubscription().then(function (sub) {
            return sub || reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(js.key) });
          });
        });
      }).then(function (sub) {
        return WP.api("/api/push/subscribe", sub.toJSON());
      }).then(function () { say("Meldingen staan aan op dit apparaat."); });
    }).catch(function (err) { say("Aanzetten mislukt: " + err.message); });
  };
  WP.testPush = function (statusEl) {
    WP.api("/api/push/test", {}).then(function (js) {
      if (statusEl) statusEl.textContent = js.sent ? "Testmelding verstuurd." : "Geen actief apparaat gevonden. Zet eerst meldingen aan.";
    }).catch(function (e) { if (statusEl) statusEl.textContent = e.message; });
  };
})();

/* Afhankelijke keuzelijsten: <select data-filter-by="customer_id"> met <option data-c="..."> */
(function () {
  document.querySelectorAll("select[data-filter-by]").forEach(function (sel) {
    var src = document.querySelector('[name="' + sel.getAttribute("data-filter-by") + '"]');
    if (!src) return;
    function apply(initial) {
      var v = src.value;
      Array.prototype.forEach.call(sel.options, function (o) {
        var c = o.getAttribute("data-c");
        var show = !c || !v || c === v;
        o.hidden = !show; o.disabled = !show;
      });
      if (!initial && sel.selectedOptions.length && sel.selectedOptions[0].disabled) sel.value = "";
    }
    src.addEventListener("change", function () { apply(false); });
    apply(true);
  });
})();

/* Meldingvenster bij machine/relatie (meenemen / let op) */
(function () {
  var dlg = document.getElementById("alertdlg");
  if (!dlg || typeof dlg.showModal !== "function") return;
  var key = "wp-alert-" + dlg.getAttribute("data-key");
  var seen = false;
  try { seen = sessionStorage.getItem(key) === "1"; } catch (e) {}
  function open() { dlg.showModal(); }
  function close() { try { sessionStorage.setItem(key, "1"); } catch (e) {} dlg.close(); }
  if (dlg.getAttribute("data-auto") === "1" && !seen) open();
  document.querySelectorAll("[data-open-alert]").forEach(function (b) { b.addEventListener("click", open); });
  dlg.querySelectorAll("[data-close]").forEach(function (b) { b.addEventListener("click", close); });
  var go = dlg.querySelector("[data-go]"), boxes = dlg.querySelectorAll("input[name=item]");
  function check() { if (!go) return; var all = true; boxes.forEach(function (b) { if (!b.checked) all = false; }); go.disabled = !all; }
  boxes.forEach(function (b) { b.addEventListener("change", check); });
  check();
  dlg.querySelector("form").addEventListener("submit", function () { try { sessionStorage.setItem(key, "1"); } catch (e) {} });
})();

/* Projectmap (SharePoint) laden op de projectpagina */
(function () {
  var box = document.getElementById("spfolder");
  if (!box) return;
  fetch(box.getAttribute("data-src"), { credentials: "same-origin" })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
    .then(function (html) { box.innerHTML = html; })
    .catch(function () { box.innerHTML = '<div class="empty">SharePoint is op dit moment niet bereikbaar.</div>'; });
})();

/* Bulk omzetten projecten <-> orders */
(function () {
  var form = document.getElementById("bulkform"), bar = document.getElementById("bulkbar");
  if (!form || !bar) return;
  var boxes = function () { return form.querySelectorAll('input[name="ids"]'); };
  function update() {
    var n = form.querySelectorAll('input[name="ids"]:checked').length;
    document.getElementById("bulkn").textContent = n;
    bar.classList.toggle("hidden", n === 0);
  }
  form.addEventListener("change", function (e) {
    if (e.target.hasAttribute("data-bulk-all")) boxes().forEach(function (b) { b.checked = e.target.checked; });
    update();
  });
  form.addEventListener("click", function (e) {
    var td = e.target.closest("td.chk");
    if (td && e.target.tagName !== "INPUT") { var b = td.querySelector("input"); b.checked = !b.checked; update(); }
    if (e.target.closest("[data-bulk-clear]")) {
      boxes().forEach(function (b) { b.checked = false; });
      var all = form.querySelector("[data-bulk-all]"); if (all) all.checked = false;
      update();
    }
  });
})();

/* Blokken die hun inhoud los laden (bijv. 3D-modellen uit SharePoint) */
(function () {
  document.querySelectorAll("[data-partial]").forEach(function (box) {
    fetch(box.getAttribute("data-partial"), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { box.innerHTML = html; })
      .catch(function () { box.innerHTML = '<div class="empty">Kon de lijst niet laden.</div>'; });
  });
  /* 3D-upload: te groot bestand meteen melden */
  document.querySelectorAll("form.m3dform").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      var max = (parseInt(f.getAttribute("data-maxmb"), 10) || 60) * 1024 * 1024, msg = f.querySelector(".m3dmsg");
      var files = f.querySelector('input[type=file]').files, total = 0, big = [];
      for (var i = 0; i < files.length; i++) { total += files[i].size; if (files[i].size > max) big.push(files[i].name); }
      if (big.length || total > max) {
        e.preventDefault();
        msg.hidden = false; msg.style.color = "var(--bad)";
        msg.textContent = big.length ? big.join(", ") + " is groter dan 60 MB. Exporteer de STEP opnieuw met minder detail, of zet hem direct in de map 1 Tekeningen in SharePoint."
          : "Samen groter dan 60 MB. Upload de bestanden één voor één.";
        return;
      }
      var btn = f.querySelector("button"); btn.disabled = true; btn.textContent = "Bezig met uploaden…";
    });
  });

  // Bestandskiezer altijd in het Nederlands (de standaardknop volgt de taal van de browser)
  document.querySelectorAll('input[type="file"]').forEach(function (inp) {
    if (inp.hidden || inp.closest(".addphoto") || inp.closest("[data-tdrop]")) return;
    var wrapEl = document.createElement("span"); wrapEl.className = "filepick";
    var b = document.createElement("span"); b.className = "btn sm"; b.textContent = inp.multiple ? "Bestanden kiezen" : "Bestand kiezen";
    var n = document.createElement("span"); n.className = "fp-name muted small"; n.textContent = "Geen bestand gekozen";
    inp.parentNode.insertBefore(wrapEl, inp); wrapEl.appendChild(inp); wrapEl.appendChild(b); wrapEl.appendChild(n);
    inp.classList.add("fp-native");
    inp.addEventListener("invalid", function () { inp.setCustomValidity(inp.multiple ? "Kies één of meer bestanden." : "Kies een bestand."); });
    inp.addEventListener("change", function () {
      inp.setCustomValidity("");
      var c = inp.files ? inp.files.length : 0;
      n.textContent = c === 0 ? "Geen bestand gekozen" : c === 1 ? inp.files[0].name : c + " bestanden gekozen";
    });
    if (inp.closest("form")) inp.closest("form").addEventListener("reset", function () { setTimeout(function () { n.textContent = "Geen bestand gekozen"; }); });
  });

  // Excel/CSV en Word openen in de WorkPortal-viewer (links met data-xls / data-doc, of een bestandslink die op .xlsx/.csv/.docx eindigt)
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1 || a.hasAttribute("data-full")) return;
    var href = a.getAttribute("href") || "";
    if (href.charAt(0) !== "/" || /[?&]download=1/.test(href) || /^\/(excel|word|mail)\?/.test(href)) return;
    var name = a.getAttribute("data-xls"), view = "excel";
    if (name === null && a.getAttribute("data-doc") !== null) { name = a.getAttribute("data-doc"); view = "word"; }
    if (name === null) {
      var m = href.match(/\/bestand\?pad=([^&#]+)/);
      var path = href.split(/[?#]/)[0];
      var p = m ? decodeURIComponent(m[1].replace(/\+/g, " ")) : (/^\/bestanden\/\d+\//.test(path) ? decodeURIComponent(path) : "");
      if (/\.(xlsx|xlsm|xltx|xltm|csv)$/i.test(p)) view = "excel";
      else if (/\.(docx|docm|dotx|dotm)$/i.test(p)) view = "word";
      else if (/\.eml$/i.test(p)) view = "mail";
      else return;
      name = p.split("/").pop();
    }
    e.preventDefault();
    location.href = "/" + view + "?src=" + encodeURIComponent(href) + "&terug=" + encodeURIComponent(location.pathname + location.search + location.hash) +
      "&titel=" + encodeURIComponent(name || a.textContent.trim() || (view === "word" ? "Word" : view === "mail" ? "E-mail" : "Excel"));
  });

  // PDF's openen in de WorkPortal-viewer met terug-knop (links met data-pdf)
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-pdf]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;
    var href = a.getAttribute("href") || "";
    if (href.charAt(0) !== "/" || /[?&]download=1/.test(href)) return;
    e.preventDefault();
    var title = a.getAttribute("data-pdf") || a.textContent.trim() || "PDF";
    location.href = "/pdf?src=" + encodeURIComponent(href) + "&terug=" + encodeURIComponent(location.pathname + location.search + location.hash) +
      "&titel=" + encodeURIComponent(title);
  });
})();

/* Zoekbare keuzelijst: <select data-combo [data-filter-by="customer_id"] [data-add="machine"]>
   - typen om te zoeken; alleen opties van de gekozen klant (data-c) als data-filter-by gezet is
   - "+ nieuw toevoegen" opent een klein venster en maakt het item direct aan (data-add) */
(function () {
  var ADD = {
    leverancier: { title: "Nieuwe leverancier", label: "leverancier", fields: [["name", "Naam *", "text", true], ["city", "Plaats", "text"], ["email", "E-mail (facturen)", "email"], ["website", "Website", "text"]] },
    klant: { title: "Nieuwe klant", label: "klant", fields: [["name", "Naam *", "text", true], ["city", "Plaats", "text"], ["email", "E-mail", "email"], ["phone", "Telefoon", "tel"]] },
    locatie: { title: "Nieuwe locatie", label: "locatie", fields: [["name", "Naam *", "text", true], ["address", "Adres", "text"], ["postcode", "Postcode", "text"], ["city", "Plaats", "text"]] },
    machine: { title: "Nieuwe machine / installatie", label: "machine", fields: [["name", "Naam *", "text", true], ["serial", "Serienummer", "text"], ["year", "Bouwjaar", "text"]] },
    contact: { title: "Nieuwe contactpersoon", label: "contactpersoon", fields: [["name", "Naam *", "text", true], ["function", "Functie", "text"], ["phone", "Telefoon", "tel"], ["email", "E-mail", "email"]] }
  };
  function norm(s) { return (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

  function openAdd(kind, text, sel, parentVal, done) {
    var cfg = ADD[kind]; if (!cfg) return;
    var dlg = document.createElement("dialog");
    dlg.className = "combo-dlg";
    var html = '<form method="dialog" class="form"><h2>' + esc(cfg.title) + '</h2><div class="fgrid">';
    cfg.fields.forEach(function (f) {
      html += '<label class="f' + (f[0] === "name" ? " full" : "") + '">' + esc(f[1]) + '<input type="' + f[2] + '" name="' + f[0] + '"' + (f[3] ? " required" : "") + '></label>';
    });
    html += '</div>' + (kind === "locatie" ? '<div data-addr-search></div>' : '') + '<p class="hint err" hidden></p><div class="actions"><button class="btn primary" value="ok">Toevoegen</button><button class="btn ghost" value="cancel" formnovalidate>Annuleren</button></div></form>';
    dlg.innerHTML = html;
    document.body.appendChild(dlg);
    var form = dlg.querySelector("form");
    form.elements.name.value = text || "";
    var ab = dlg.querySelector("[data-addr-search]"); if (ab && WP.addrSearch) WP.addrSearch(ab);
    form.addEventListener("submit", function (ev) {
      if (ev.submitter && ev.submitter.value === "cancel") return;
      ev.preventDefault();
      var data = { customer_id: parentVal || null };
      var loc = document.querySelector('[name="location_id"]');
      if (kind === "machine" && loc && loc.value) data.location_id = loc.value;
      cfg.fields.forEach(function (f) { data[f[0]] = form.elements[f[0]].value; });
      var btn = form.querySelector('button[value="ok"]'); btn.disabled = true;
      WP.api("/klanten/api/snel/" + kind, data).then(function (js) {
        dlg.close(); dlg.remove(); done(js);
      }).catch(function (e) {
        btn.disabled = false; var p = form.querySelector(".err"); p.hidden = false; p.textContent = e.message;
      });
    });
    dlg.addEventListener("close", function () { setTimeout(function () { if (dlg.parentNode) dlg.remove(); }, 0); });
    dlg.showModal();
    setTimeout(function () { form.elements.name.focus(); }, 30);
  }

  function enhance(sel) {
    if (sel.dataset.comboReady) return; sel.dataset.comboReady = "1";
    var parentName = sel.getAttribute("data-filter-by");
    var src = parentName ? document.querySelector('[name="' + parentName + '"]') : null;
    var kind = sel.getAttribute("data-add");
    var wrap = document.createElement("div"); wrap.className = "combo";
    var inp = document.createElement("input"); inp.type = "text"; inp.autocomplete = "off"; inp.className = "combo-input";
    inp.setAttribute("role", "combobox"); inp.setAttribute("aria-expanded", "false");
    var clear = document.createElement("button"); clear.type = "button"; clear.className = "combo-clear"; clear.setAttribute("aria-label", "Leegmaken"); clear.innerHTML = "&times;";
    var list = document.createElement("ul"); list.className = "combo-list"; list.setAttribute("role", "listbox"); list.hidden = true;
    sel.parentNode.insertBefore(wrap, sel); wrap.appendChild(sel); wrap.appendChild(inp); wrap.appendChild(clear); wrap.appendChild(list);
    sel.classList.add("combo-native"); sel.tabIndex = -1;
    var active = -1, items = [];

    function parentVal() { return src ? src.value : ""; }
    function selectable() {
      var pv = parentVal();
      return Array.prototype.filter.call(sel.options, function (o) {
        if (!o.value) return false;
        var c = o.getAttribute("data-c");
        if (!src) return true;
        if (!pv) return !sel.hasAttribute("data-need");
        return !c || c === pv;
      });
    }
    function syncText() {
      var o = sel.selectedOptions[0];
      inp.value = o && o.value ? o.textContent.trim() : "";
      clear.hidden = !inp.value;
      var need = src && sel.hasAttribute("data-need") && !parentVal();
      inp.disabled = !!need || sel.disabled;
      inp.placeholder = need ? "Kies eerst een klant" : (sel.getAttribute("data-placeholder") || "Typ om te zoeken…");
    }
    function render(q) {
      var words = norm(q).split(/\s+/).filter(Boolean);
      items = selectable().filter(function (o) {
        var t = norm(o.textContent + " " + (o.getAttribute("data-s") || ""));
        return words.every(function (w) { return t.indexOf(w) >= 0; });
      }).slice(0, 60);
      var html = items.map(function (o, i) {
        return '<li role="option" data-i="' + i + '" class="' + (o.selected ? "sel" : "") + '">' + esc(o.textContent.trim()) + "</li>";
      }).join("");
      if (!items.length) html = '<li class="combo-empty">Niets gevonden</li>';
      if (kind && ADD[kind]) html += '<li class="combo-add" data-add="1">+ ' + (q ? "“" + esc(q) + "” toevoegen als nieuwe " : "Nieuwe ") + esc(ADD[kind].label) + (q ? "" : " toevoegen") + "</li>";
      list.innerHTML = html; active = -1; list.hidden = false; inp.setAttribute("aria-expanded", "true");
    }
    function close() { list.hidden = true; inp.setAttribute("aria-expanded", "false"); syncText(); }
    function choose(o) {
      sel.value = o ? o.value : "";
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      close();
    }
    function add(q) {
      list.hidden = true;
      openAdd(kind, q, sel, parentVal(), function (js) {
        var o = document.createElement("option");
        o.value = js.id; o.textContent = js.label;
        if (src && js.customer_id) o.setAttribute("data-c", js.customer_id);
        sel.appendChild(o);
        choose(o);
      });
    }
    inp.addEventListener("focus", function () { inp.select(); render(""); });
    inp.addEventListener("input", function () { render(inp.value); });
    inp.addEventListener("keydown", function (e) {
      var lis = list.querySelectorAll("li[data-i], li.combo-add");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); if (list.hidden) render(inp.value);
        active = Math.max(0, Math.min(lis.length - 1, active + (e.key === "ArrowDown" ? 1 : -1)));
        lis.forEach(function (li, i) { li.classList.toggle("act", i === active); });
        if (lis[active]) lis[active].scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        if (!list.hidden) { e.preventDefault(); var li = lis[active] || (items.length && inp.value.trim() ? lis[0] : null); if (li) li.dispatchEvent(new Event("mousedown", { bubbles: true })); }
      } else if (e.key === "Escape") { close(); }
    });
    inp.addEventListener("blur", function () { setTimeout(close, 150); });
    list.addEventListener("mousedown", function (e) {
      var li = e.target.closest("li"); if (!li) return; e.preventDefault();
      if (li.getAttribute("data-add")) { add(inp.value.trim() && !items.some(function (o) { return norm(o.textContent.trim()) === norm(inp.value.trim()); }) ? inp.value.trim() : ""); return; }
      if (li.hasAttribute("data-i")) choose(items[+li.getAttribute("data-i")]);
    });
    clear.addEventListener("click", function () { choose(null); inp.focus(); });
    sel.addEventListener("change", syncText);
    if (src) src.addEventListener("change", function () {
      var o = sel.selectedOptions[0], c = o && o.getAttribute("data-c");
      if (o && o.value && c && c !== src.value) { sel.value = ""; sel.dispatchEvent(new Event("change", { bubbles: true })); }
      syncText();
    });
    syncText();
  }
  document.querySelectorAll("select[data-combo]").forEach(enhance);
})();

/* Adres zoeken: <div data-addr-search></div> in een formulier met velden address, postcode en city.
   Nederland: PDOK Locatieserver (vanuit de browser). Buitenland: via WorkPortal (/klanten/api/adres, OpenStreetMap).
   Vindt Nederland niets, dan wordt automatisch ook in het buitenland gezocht. */
(function () {
  var BASE = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/";
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  WP.addrSearch = function (box) {
    if (!box || box.dataset.ready) return; box.dataset.ready = "1";
    var form = box.closest("form");
    box.classList.add("addr-search");
    box.innerHTML = '<label class="f">Adres zoeken<span class="addr-row"><select class="addr-land" aria-label="Land"><option value="nl">Nederland</option><option value="int">Buitenland</option></select>' +
      '<input type="search" placeholder="Postcode + huisnummer, of straat en plaats" autocomplete="off">' +
      '<button type="button" class="btn sm">Zoek</button></span></label><ul class="combo-list" hidden></ul><p class="hint" hidden></p>';
    var inp = box.querySelector("input"), btn = box.querySelector("button"), list = box.querySelector("ul"), hint = box.querySelector(".hint");
    var land = box.querySelector(".addr-land");
    var f = function (n) { return form && form.querySelector('[name="' + n + '"]'); };
    var found = [];
    inp.value = [f("address") && f("address").value, f("postcode") && f("postcode").value, f("city") && f("city").value].filter(Boolean).join(" ");
    land.addEventListener("change", function () { inp.placeholder = land.value === "nl" ? "Postcode + huisnummer, of straat en plaats" : "Straat, huisnummer, plaats en land (bijv. Rue de Lyon 5, Paris)"; list.hidden = true; say(""); });
    function say(t) { hint.hidden = !t; hint.textContent = t || ""; }
    function show(items) {
      found = items; say("");
      list.innerHTML = items.map(function (d, i) { return '<li data-i="' + i + '">' + esc(d.label) + "</li>"; }).join("");
      list.hidden = false;
    }
    function searchInt(q, auto) {
      say(auto ? "Niet gevonden in Nederland, zoeken in het buitenland…" : "Zoeken…");
      fetch("/klanten/api/adres?q=" + encodeURIComponent(q), { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (js) {
        if (js.error) { say(js.error); return; }
        var docs = (js.results || []).map(function (d) { d.kind = "int"; return d; });
        if (!docs.length) { say("Geen adres gevonden. Typ straat, huisnummer en plaats, eventueel met het land erbij."); return; }
        if (auto) land.value = "int";
        show(docs);
      }).catch(function () { say("Adres zoeken lukt nu niet."); });
    }
    function search() {
      var q = inp.value.trim(); if (!q) { say("Typ eerst een adres om te zoeken."); return; }
      list.hidden = true;
      if (land.value === "int") { searchInt(q); return; }
      say("Zoeken…");
      fetch(BASE + "suggest?rows=8&fq=type:adres&q=" + encodeURIComponent(q)).then(function (r) { return r.json(); }).then(function (js) {
        var docs = (js.response && js.response.docs) || [];
        if (!docs.length) { searchInt(q, true); return; }
        show(docs.map(function (d) { return { kind: "nl", id: d.id, label: d.weergavenaam }; }));
      }).catch(function () { searchInt(q, true); });
    }
    function fill(a, label) {
      if (f("address")) f("address").value = a.address || "";
      if (f("postcode")) f("postcode").value = a.postcode || "";
      if (f("city")) f("city").value = a.city || "";
      inp.value = label; list.hidden = true; say("Adres ingevuld.");
    }
    btn.addEventListener("click", search);
    inp.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); search(); } });
    list.addEventListener("mousedown", function (e) {
      var li = e.target.closest("li[data-i]"); if (!li) return; e.preventDefault();
      var d = found[+li.getAttribute("data-i")]; if (!d) return;
      if (d.kind === "int") { fill(d, d.label); return; }
      fetch(BASE + "lookup?fl=straatnaam,huisnummer,huisletter,huisnummertoevoeging,postcode,woonplaatsnaam&id=" + encodeURIComponent(d.id))
        .then(function (r) { return r.json(); }).then(function (js) {
          var x = (js.response && js.response.docs && js.response.docs[0]) || {};
          var nr = [x.huisnummer, x.huisletter].filter(Boolean).join("") + (x.huisnummertoevoeging ? "-" + x.huisnummertoevoeging : "");
          fill({ address: [x.straatnaam, nr].filter(Boolean).join(" "), postcode: x.postcode, city: x.woonplaatsnaam }, d.label);
        }).catch(function () { say("Adres ophalen mislukt."); });
    });
    document.addEventListener("mousedown", function (e) { if (!box.contains(e.target)) list.hidden = true; });
  };
  document.querySelectorAll("[data-addr-search]").forEach(WP.addrSearch);
})();

/* Slepen en neerzetten in een SharePoint-map (projectmap/ordermap) */
(function () {
  var zone = document.getElementById("dropzone");
  if (!zone) return;
  var CSRF = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  var url = zone.getAttribute("data-url"), pad = zone.getAttribute("data-pad") || "", listUrl = zone.getAttribute("data-list");
  var queue = document.getElementById("dropqueue"), where = document.getElementById("dropwhere"), depth = 0;
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function target(el) { var r = el && el.closest && el.closest("[data-droppath]"); return r; }
  function hasFiles(e) { return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") >= 0; }
  function clearRows() { zone.querySelectorAll(".droptarget").forEach(function (r) { r.classList.remove("droptarget"); }); }
  zone.addEventListener("dragenter", function (e) { if (!hasFiles(e)) return; e.preventDefault(); depth++; zone.classList.add("over"); });
  zone.addEventListener("dragleave", function (e) { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) { zone.classList.remove("over"); clearRows(); } });
  zone.addEventListener("dragover", function (e) {
    if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = "copy";
    var r = target(e.target); clearRows();
    if (r) { r.classList.add("droptarget"); where.textContent = "in map " + r.getAttribute("data-dropname"); }
    else where.textContent = "in deze map";
  });
  zone.addEventListener("drop", function (e) {
    if (!hasFiles(e)) return; e.preventDefault(); depth = 0; zone.classList.remove("over");
    var r = target(e.target); clearRows();
    send(Array.prototype.slice.call(e.dataTransfer.files), r ? r.getAttribute("data-droppath") : pad, r ? r.getAttribute("data-dropname") : null);
  });
  function stamp() { var d = new Date(), z = function (n) { return (n < 10 ? "0" : "") + n; };
    return d.getFullYear() + "-" + z(d.getMonth() + 1) + "-" + z(d.getDate()) + " " + z(d.getHours()) + "." + z(d.getMinutes()) + "." + z(d.getSeconds()); }
  document.querySelectorAll("[data-dropinput]").forEach(function (inp) {
    inp.addEventListener("change", function () {
      var files = Array.prototype.slice.call(inp.files);
      // camera: telefoon noemt elke foto 'image.jpg'; geef hem datum en tijd als naam
      if (inp.hasAttribute("data-camera")) files = files.map(function (f, n) {
        var ext = (f.name.match(/\.[a-z0-9]+$/i) || [".jpg"])[0];
        try { return new File([f], "Foto " + stamp() + (n ? " " + (n + 1) : "") + ext, { type: f.type || "image/jpeg" }); } catch (x) { return f; }
      });
      send(files, pad, null); inp.value = "";
    });
  });
  // voorkom dat de browser een losgelaten bestand buiten het vak opent
  window.addEventListener("dragover", function (e) { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener("drop", function (e) { if (hasFiles(e) && !zone.contains(e.target)) e.preventDefault(); });

  function send(files, dest, destName) {
    files = files.filter(function (f) { return f.size > 0 || f.type; });
    if (!files.length) { queue.hidden = false; queue.innerHTML = '<div class="dq-done">Mappen kun je niet slepen, alleen bestanden.</div>'; return; }
    queue.hidden = false;
    var i = 0, ok = 0, failed = 0;
    function next() {
      if (i >= files.length) {
        var msg = ok + " bestand" + (ok === 1 ? "" : "en") + " toegevoegd" + (destName ? " aan " + destName : "") + (failed ? ", " + failed + " mislukt" : "") + ".";
        queue.insertAdjacentHTML("beforeend", '<div class="dq-done">' + esc(msg) + "</div>");
        refresh(); setTimeout(function () { if (!failed) { queue.hidden = true; queue.innerHTML = ""; } }, 4000);
        return;
      }
      var f = files[i++];
      var row = document.createElement("div"); row.className = "dq-row";
      row.innerHTML = '<span class="dq-name">' + esc(f.name) + '</span><span class="dq-bar"><i></i></span><span class="dq-st">0%</span>';
      queue.appendChild(row);
      var fd = new FormData(); fd.append("files", f, f.name); fd.append("pad", dest || ""); fd.append("csrf_token", CSRF);
      var xhr = new XMLHttpRequest(); xhr.open("POST", url); xhr.setRequestHeader("X-CSRF-Token", CSRF);
      xhr.upload.onprogress = function (ev) { if (ev.lengthComputable) { var p = Math.round(ev.loaded / ev.total * 95); row.querySelector("i").style.width = p + "%"; row.querySelector(".dq-st").textContent = p + "%"; } };
      xhr.onload = function () {
        var js = {}; try { js = JSON.parse(xhr.responseText); } catch (e) {}
        if (xhr.status === 200 && js.ok) { ok++; row.classList.add("ok"); row.querySelector("i").style.width = "100%"; row.querySelector(".dq-st").textContent = js.saved && js.saved[0] !== f.name ? "opgeslagen als " + js.saved[0] : "klaar"; }
        else { failed++; row.classList.add("err"); row.querySelector(".dq-st").textContent = xhr.status === 413 ? "te groot" : (js.error || "mislukt"); }
        next();
      };
      xhr.onerror = function () { failed++; row.classList.add("err"); row.querySelector(".dq-st").textContent = "geen verbinding"; next(); };
      xhr.send(fd);
    }
    next();
  }
  function refresh() {
    fetch(listUrl, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (h) {
      document.getElementById("droplist").innerHTML = h;
    }).catch(function () {});
  }
})();

/* Groot beeld voor foto's (fotomappen, aantekening): <div data-gallery [data-delete-url]> met <a data-full data-orig data-dl data-name data-path>.
   Vorige/volgende met vegen of pijltjes, tikken om in te zoomen, verwijderen als data-delete-url er is. */
(function () {
  var CSRF = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  var lb = document.createElement("div"); lb.className = "lightbox"; lb.hidden = true;
  lb.innerHTML = '<div class="lb-top"><div class="grow"><b class="lb-name"></b><span class="lb-info"></span></div>' +
    '<button type="button" class="lb-close" aria-label="Sluiten">✕</button></div>' +
    '<div class="lb-img"><span class="lb-wait">Laden…</span><img alt=""><button type="button" class="lb-nav prev" aria-label="Vorige">‹</button><button type="button" class="lb-nav next" aria-label="Volgende">›</button></div>' +
    '<div class="lb-bar"><span class="lb-pos"></span><button type="button" class="lb-dl">' + (navigator.canShare ? "Opslaan / delen" : "Downloaden") + '</button><button type="button" class="lb-del" hidden>Verwijderen</button></div>';
  document.body.appendChild(lb);
  var img = lb.querySelector("img"), box = lb.querySelector(".lb-img"), wait = lb.querySelector(".lb-wait");
  var gal = null, list = [], idx = 0, x0 = null;
  function q(c) { return lb.querySelector(c); }
  function items() { return gal ? Array.prototype.slice.call(gal.querySelectorAll("a[data-full]")) : []; }
  function show(i) {
    list = items(); if (!list.length) return close();
    idx = (i + list.length) % list.length;
    var a = list[idx];
    box.classList.remove("zoom");
    img.style.opacity = ".25"; wait.hidden = false;
    img.onload = function () { img.style.opacity = "1"; wait.hidden = true; };
    img.onerror = function () { var o = a.getAttribute("data-orig"); if (o && img.getAttribute("src") !== o) img.src = o; else wait.textContent = "Kan deze foto niet tonen"; };
    wait.textContent = "Laden…";
    img.src = a.getAttribute("data-full");
    q(".lb-name").textContent = a.getAttribute("data-name") || "";
    q(".lb-info").textContent = a.getAttribute("data-info") || "";
    q(".lb-pos").textContent = list.length > 1 ? (idx + 1) + " / " + list.length : "";
    q(".lb-del").hidden = !gal.getAttribute("data-delete-url");
    q(".lb-nav.prev").hidden = q(".lb-nav.next").hidden = list.length < 2;
    lb.hidden = false; document.body.style.overflow = "hidden";
  }
  function close() { lb.hidden = true; img.removeAttribute("src"); document.body.style.overflow = ""; }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("[data-gallery] a[data-full]");
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault(); gal = a.closest("[data-gallery]"); show(items().indexOf(a));
  });
  q(".lb-close").addEventListener("click", close);
  q(".lb-nav.prev").addEventListener("click", function (e) { e.stopPropagation(); show(idx - 1); });
  q(".lb-nav.next").addEventListener("click", function (e) { e.stopPropagation(); show(idx + 1); });
  img.addEventListener("click", function (e) {
    e.stopPropagation();
    var zoomed = box.classList.toggle("zoom");
    if (zoomed) { var r = img.getBoundingClientRect(); box.scrollLeft = (img.scrollWidth - box.clientWidth) / 2; box.scrollTop = (img.scrollHeight - box.clientHeight) / 2; }
  });
  box.addEventListener("click", function (e) { if (e.target === box) close(); });
  document.addEventListener("keydown", function (e) {
    if (lb.hidden) return;
    if (e.key === "Escape") close(); else if (e.key === "ArrowLeft") show(idx - 1); else if (e.key === "ArrowRight") show(idx + 1);
  });
  lb.addEventListener("touchstart", function (e) { x0 = e.touches.length === 1 && !box.classList.contains("zoom") ? e.touches[0].clientX : null; }, { passive: true });
  lb.addEventListener("touchend", function (e) {
    if (x0 === null) return; var dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 60 && list.length > 1) show(idx + (dx < 0 ? 1 : -1));
  });
  // Opslaan zonder de app te verlassen: telefoon -> deelmenu (Bewaar afbeelding), computer -> downloaden
  q(".lb-dl").addEventListener("click", function () {
    var a = list[idx], url = a.getAttribute("data-dl") || a.getAttribute("data-orig"), name = a.getAttribute("data-name") || "foto.jpg", btn = this, label = btn.textContent;
    btn.disabled = true; btn.textContent = "Bezig…";
    fetch(url, { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw new Error(); return r.blob(); }).then(function (blob) {
      if (!/\.[a-z0-9]{2,5}$/i.test(name)) name += (blob.type === "image/png" ? ".png" : ".jpg");
      var file = null;
      try { file = new File([blob], name.replace(/[\\/:*?"<>|]+/g, "_"), { type: blob.type || "image/jpeg" }); } catch (x) {}
      if (file && navigator.canShare && navigator.canShare({ files: [file] })) return navigator.share({ files: [file] }).catch(function () {});
      var u = URL.createObjectURL(blob), l = document.createElement("a"); l.href = u; l.download = file ? file.name : name;
      document.body.appendChild(l); l.click(); l.remove(); setTimeout(function () { URL.revokeObjectURL(u); }, 4000);
    }).catch(function () { alert("Opslaan lukte niet."); }).then(function () { btn.disabled = false; btn.textContent = label; });
  });
  q(".lb-del").addEventListener("click", function () {
    var a = list[idx], url = gal.getAttribute("data-delete-url"), name = a.getAttribute("data-name");
    if (!url || !confirm("‘" + name + "’ verwijderen?\nHij gaat naar de prullenbak van SharePoint.")) return;
    var fd = new FormData(); fd.append("pad", a.getAttribute("data-path") || ""); fd.append("csrf_token", CSRF);
    fetch(url, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRF-Token": CSRF } })
      .then(function (r) { return r.json().then(function (js) { return { ok: r.ok, js: js }; }); })
      .then(function (res) {
        if (!res.ok || !res.js.ok) { alert(res.js.error || "Verwijderen is mislukt."); return; }
        a.remove();
        if (items().length) show(idx); else { close(); location.reload(); }
      }).catch(function () { alert("Geen verbinding; de foto is niet verwijderd."); });
  });
})();

/* Terugknop: terug naar het vorige scherm; kwam je van een formulier of van dezelfde pagina, dan één niveau omhoog */
(function () {
  function parent() {
    var c = document.querySelectorAll(".crumbs a");
    return c.length ? c[c.length - 1].href : null;
  }
  document.querySelectorAll("[data-back]").forEach(function (b) {
    var up = parent(); if (up) b.href = up;
    b.addEventListener("click", function (e) {
      var ref = document.referrer, u = null;
      try { u = ref ? new URL(ref) : null; } catch (x) {}
      if (!u || u.origin !== location.origin || history.length < 2) return; // gewoon de link volgen
      if (u.pathname === location.pathname || /\/(nieuw|bewerken|login|pin)(\/|$)/.test(u.pathname)) return;
      e.preventDefault(); history.back();
    });
  });
})();

/* Delen-knop: <button data-share-title data-share-text data-share-url> – deelmenu van de telefoon, anders kopiëren */
(function () {
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-share-text]"); if (!b) return;
    e.preventDefault();
    var title = b.getAttribute("data-share-title") || "", text = b.getAttribute("data-share-text") || "", url = b.getAttribute("data-share-url") || "";
    var label = b.lastChild && b.lastChild.nodeType === 3 ? b.lastChild : null, orig = label ? label.nodeValue : "";
    function done(msg) { if (label) { label.nodeValue = msg; setTimeout(function () { label.nodeValue = orig; }, 2000); } }
    if (navigator.share) {
      navigator.share({ title: title, text: text, url: url }).catch(function () {});
      return;
    }
    var all = text + (url ? "\n" + url : "");
    (navigator.clipboard ? navigator.clipboard.writeText(all) : Promise.reject()).then(function () { done("Gekopieerd"); }).catch(function () {
      var ta = document.createElement("textarea"); ta.value = all; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done("Gekopieerd"); } catch (x) { window.prompt("Kopieer het adres:", all); }
      ta.remove();
    });
  });
})();


/* Verplichte foto: met camera óf uit de galerij (data-req-photo op beide invoervelden) */
(function () {
  document.querySelectorAll("form").forEach(function (form) {
    var reqs = form.querySelectorAll("input[data-req-photo]");
    if (!reqs.length) return;
    form.addEventListener("submit", function (e) {
      var any = Array.prototype.some.call(reqs, function (i) { return i.files && i.files.length; });
      if (!any) { e.preventDefault(); e.stopImmediatePropagation(); alert("Maak eerst een foto of kies er een uit de galerij."); }
    }, true);
  });
})();


/* Automatisch vergrendelen na x minuten zonder activiteit (Beheer > Instellingen). Ook als de app op de achtergrond stond. */
(function () {
  var min = parseInt(document.body.getAttribute("data-idle") || "0", 10);
  if (!min) return;
  var KEY = "wp_last_active", limit = min * 60000;
  function now() { return Date.now(); }
  function mark() { try { localStorage.setItem(KEY, String(now())); } catch (e) {} last = now(); }
  function lastActive() { var v = last; try { v = Math.max(v, parseInt(localStorage.getItem(KEY) || "0", 10) || 0); } catch (e) {} return v; }
  var last = now(); mark();
  var throttle = 0;
  ["pointerdown", "keydown", "touchstart", "wheel", "scroll", "mousemove"].forEach(function (ev) {
    window.addEventListener(ev, function () { if (now() - throttle > 5000) { throttle = now(); mark(); } }, { passive: true, capture: true });
  });
  var locking = false;
  function check() {
    if (!locking && now() - lastActive() > limit && (locking = true)) location.replace("/vergrendel?reden=inactief&next=" + encodeURIComponent(location.pathname + location.search));
  }
  setInterval(check, 15000);
  // zolang er gewerkt wordt (typen, tikken) de sessie op de server openhouden
  var lastPing = now();
  setInterval(function () {
    if (now() - last < 120000 && now() - lastPing > 240000) {
      lastPing = now();
      var CSRF = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
      fetch("/api/ping", { method: "POST", credentials: "same-origin", headers: { "X-CSRF-Token": CSRF } }).catch(function () {});
    }
  }, 30000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) check(); });
  window.addEventListener("pageshow", function (e) { if (e.persisted) check(); });
})();


/* Gespreksnotities: afvinkpunten aan/uit in de notitie, en een editor met echte vinkvakjes per regel */
(function () {
  var CSRF = (document.querySelector('meta[name="csrf-token"]') || {}).content || "";
  document.addEventListener("change", function (e) {
    var cb = e.target.closest && e.target.closest("input[data-notecheck]");
    if (!cb) return;
    var fd = new FormData();
    fd.append("idx", cb.getAttribute("data-idx")); fd.append("csrf_token", CSRF);
    cb.disabled = true;
    fetch(cb.getAttribute("data-notecheck"), { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRF-Token": CSRF, "X-Requested-With": "fetch" } })
      .then(function (r) { return r.json().then(function (js) {
        if (!r.ok || !js.ok) throw new Error(js.error || "mislukt");
        cb.checked = js.done;
        // bewerkformulier van deze notitie bijwerken, zodat opslaan het vinkje niet terugzet
        var ed = cb.closest("article") && cb.closest("article").querySelector(".noteedit [data-cleditor]");
        if (ed && ed._setCheck) ed._setCheck(parseInt(cb.getAttribute("data-idx"), 10), js.done);
      }); })
      .catch(function () { cb.checked = !cb.checked; alert("Afvinken is niet opgeslagen. Probeer het opnieuw."); })
      .then(function () { cb.disabled = false; });
  });

  var RE = /^(\s*)\[( |x|X)\]\s?(.*)$/;
  function grow(t) { if (!t.offsetParent) return; t.style.height = "auto"; t.style.height = t.scrollHeight + "px"; }
  function initEditor(ed) {
    var src = ed.parentNode.querySelector("textarea.cl-source"), form = ed.closest("form"), last = null;
    function rows() { return Array.prototype.slice.call(ed.querySelectorAll(".clrow")); }
    function sync() {
      src.value = rows().map(function (r) {
        var cb = r.querySelector("input[type=checkbox]"), t = r.querySelector("textarea").value;
        return cb ? "[" + (cb.checked ? "x" : " ") + "] " + t : t;
      }).join("\n").replace(/\s+$/, "");
      ed.classList.toggle("empty", !src.value);
    }
    function setCheck(row, on, checked) {
      var cb = row.querySelector("input[type=checkbox]");
      if (on && !cb) { cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = !!checked; cb.addEventListener("change", sync); row.insertBefore(cb, row.firstChild); }
      if (!on && cb) cb.remove();
      row.classList.toggle("is-check", !!on);
    }
    function makeRow(text, check, checked, after) {
      var row = document.createElement("div"); row.className = "clrow";
      var t = document.createElement("textarea"); t.rows = 1; t.value = text || ""; t.setAttribute("aria-label", "Regel");
      row.appendChild(t);
      if (check) setCheck(row, true, checked);
      if (after) after.after(row); else ed.appendChild(row);
      t.addEventListener("input", function () { grow(t); sync(); });
      t.addEventListener("focus", function () { last = row; });
      t.addEventListener("keydown", function (e) { key(e, row, t); });
      t.addEventListener("paste", function (e) {
        var txt = (e.clipboardData || window.clipboardData).getData("text");
        if (txt.indexOf("\n") < 0) return;
        e.preventDefault();
        var a = t.value.slice(0, t.selectionStart), b = t.value.slice(t.selectionEnd), lines = txt.replace(/\r/g, "").split("\n"), cur = row;
        t.value = a + lines[0]; grow(t);
        for (var i = 1; i < lines.length; i++) { var m = lines[i].match(RE); cur = makeRow(m ? m[3] : lines[i], !!m, m && m[2] !== " ", cur); }
        var lt = cur.querySelector("textarea"), pos = lt.value.length; lt.value += b; grow(lt); lt.focus(); lt.setSelectionRange(pos, pos); sync();
      });
      setTimeout(function () { if (t.offsetParent) grow(t); });
      return row;
    }
    function focusAt(row, pos) { var t = row.querySelector("textarea"); t.focus(); pos = pos === "end" ? t.value.length : pos; t.setSelectionRange(pos, pos); }
    function key(e, row, t) {
      var isCheck = !!row.querySelector("input[type=checkbox]");
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (isCheck && !t.value.trim()) { setCheck(row, false); sync(); return; }  // leeg vinkje + Enter = lijst stoppen
        var rest = t.value.slice(t.selectionEnd); t.value = t.value.slice(0, t.selectionStart); grow(t);
        var nr = makeRow(rest, isCheck, false, row); focusAt(nr, 0); sync();
      } else if (e.key === "Backspace" && t.selectionStart === 0 && t.selectionEnd === 0) {
        if (isCheck) { e.preventDefault(); setCheck(row, false); sync(); return; }
        var prev = row.previousElementSibling;
        if (prev) { e.preventDefault(); var pt = prev.querySelector("textarea"), pos = pt.value.length; pt.value += t.value; grow(pt); row.remove(); focusAt(prev, pos); sync(); }
      } else if (e.key === "ArrowUp" && t.selectionStart === 0 && row.previousElementSibling) { e.preventDefault(); focusAt(row.previousElementSibling, "end"); }
      else if (e.key === "ArrowDown" && t.selectionEnd === t.value.length && row.nextElementSibling) { e.preventDefault(); focusAt(row.nextElementSibling, 0); }
    }
    ed._setCheck = function (idx, done) {
      var cbs = ed.querySelectorAll(".clrow input[type=checkbox]");
      if (cbs[idx]) { cbs[idx].checked = done; sync(); src.defaultValue = src.value; }
    };
    ed._grow = function () { ed.querySelectorAll(".clrow textarea").forEach(grow); };
    var det = ed.closest("details");
    if (det) det.addEventListener("toggle", function () { if (det.open) ed._grow(); });
    var lines = (src.value || "").replace(/\r/g, "").split("\n");
    lines.forEach(function (l) { var m = l.match(RE); makeRow(m ? m[3] : l, !!m, m && m[2] !== " "); });
    ed.setAttribute("data-ph", ed.getAttribute("data-placeholder") || "");
    sync();
    ed.addEventListener("click", function (e) { if (e.target === ed) focusAt(rows()[rows().length - 1], "end"); });
    var btn = ed.parentNode.querySelector("[data-checkline]");
    if (btn) {
      btn.addEventListener("mousedown", function (e) { e.preventDefault(); });  // focus in het tekstvak houden
      btn.addEventListener("click", function (e) {
        e.preventDefault();
        var row = last && ed.contains(last) ? last : rows()[rows().length - 1];
        var t = row.querySelector("textarea");
        if (row.querySelector("input[type=checkbox]")) setCheck(row, false);
        else if (t.value.trim() && row === rows()[rows().length - 1] && document.activeElement !== t) { row = makeRow("", true, false, row); }
        else setCheck(row, true, false);
        focusAt(row, "end"); sync();
      });
    }
    if (form) {
      form.addEventListener("submit", function (e) {
        sync();
        if (!src.value.trim() && !(e.submitter && e.submitter.hasAttribute("formnovalidate"))) { e.preventDefault(); alert("Schrijf eerst wat er besproken is."); focusAt(rows()[0], 0); }
      });
      form.addEventListener("reset", function () { setTimeout(function () { ed.innerHTML = ""; var l2 = (src.defaultValue || "").split("\n"); l2.forEach(function (l) { var m = l.match(RE); makeRow(m ? m[3] : l, !!m, m && m[2] !== " "); }); sync(); }); });
      src.addEventListener("wp:set", function () { ed.innerHTML = ""; (src.value || "").split("\n").forEach(function (l) { var m = l.match(RE); makeRow(m ? m[3] : l, !!m, m && m[2] !== " "); }); sync(); });
    }
  }
  document.querySelectorAll("[data-cleditor]").forEach(initEditor);
  window.addEventListener("resize", function () { document.querySelectorAll("[data-cleditor]").forEach(function (ed) { if (ed.offsetParent && ed._grow) ed._grow(); }); });
  document.addEventListener("click", function (e) {  // nieuw-formulier wordt zichtbaar via de knop "Notitie"
    if (e.target.closest && e.target.closest("#notities .card-head button")) setTimeout(function () { var ed = document.querySelector("#noteform [data-cleditor]"); if (ed && ed._grow) ed._grow(); });
  });
})();


/* Telefoon: bij typen de onderste menubalk verbergen (anders springt hij mee met het toetsenbord) */
(function () {
  function isField(el) { return el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && !/^(checkbox|radio|file|submit|button|range|color)$/.test(el.type)) || el.isContentEditable); }
  document.addEventListener("focusin", function (e) { if (isField(e.target)) document.body.classList.add("kb-open"); });
  document.addEventListener("focusout", function () { setTimeout(function () { if (!isField(document.activeElement)) document.body.classList.remove("kb-open"); }, 100); });
})();

/* Bestand naar buiten slepen (Komdex, Verkenner, bureaublad, Outlook): <el draggable="true" data-dragfile="url" data-dragname="naam.pdf">.
   Chrome/Edge maken van "DownloadURL" een echt bestand op de plek waar je het loslaat. */
(function () {
  document.addEventListener("dragstart", function (e) {
    var el = e.target.closest && e.target.closest("[data-dragfile]");
    if (!el || !e.dataTransfer) return;
    var url = new URL(el.getAttribute("data-dragfile"), location.href).href;
    var name = (el.getAttribute("data-dragname") || "bestand.pdf").replace(/[:]/g, "-");
    var mime = el.getAttribute("data-dragmime") || "application/octet-stream";
    // alleen het bestand meegeven: geen link of <img> (anders plakt Outlook een kapotte afbeelding/link in de mail)
    try { e.dataTransfer.clearData(); } catch (x) {}
    try { e.dataTransfer.setData("DownloadURL", mime + ":" + name + ":" + url); } catch (x) {}
    var pic = el.querySelector("img");
    if (pic && e.dataTransfer.setDragImage) { try { e.dataTransfer.setDragImage(pic, 20, 20); } catch (x) {} }
    // Komdex (en andere programma's) pakken het bestand via de link op: die alleen bij bestanden zonder foto meegeven
    // (bij een foto plakt Outlook anders een kapotte afbeelding in de mail)
    if (!pic) { try { e.dataTransfer.setData("text/uri-list", url); } catch (x) {} }
    e.dataTransfer.effectAllowed = "copy";
    el.classList.add("dragging");
  });
  document.addEventListener("dragend", function (e) {
    var el = e.target.closest && e.target.closest("[data-dragfile]");
    if (el) el.classList.remove("dragging");
  });
})();

/* Annuleren in een formulier: <button type="button" data-cancel [data-cancel-href="…"]>
   leegt het formulier (ook het bewaarde concept) en klapt het uitklapblok dicht. */
(function () {
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-cancel]");
    if (!b) return;
    e.preventDefault();
    var f = b.closest("form");
    if (f) {
      f.reset();
      f.querySelectorAll("textarea, input").forEach(function (el) { el.dispatchEvent(new Event("input", { bubbles: true })); });
      try { var k = f.getAttribute("data-draft"); if (k) localStorage.removeItem("wp_draft:" + k); } catch (x) {}
    }
    var href = b.getAttribute("data-cancel-href");
    if (href) { location.href = href; return; }
    var d = b.closest("details"); if (d) d.open = false;
  });
})();

/* Sleepvak bij een ticket (foto's, bestanden, mails): bestanden verzamelen in het invoerveld, met lijstje en verwijderknop.
   Een .eml vult het onderwerp in als de korte omschrijving nog leeg is. */
(function () {
  document.querySelectorAll("[data-tdrop]").forEach(function (zone) {
    var inp = zone.querySelector("input[type=file]"), list = zone.parentNode.querySelector(".tdrop-list");
    var canDT = (function () { try { return !!new DataTransfer(); } catch (e) { return false; } })();
    var files = [];
    function sync() {
      if (canDT) { var dt = new DataTransfer(); files.forEach(function (f) { dt.items.add(f); }); inp.files = dt.files; }
      list.innerHTML = ""; list.hidden = !files.length;
      files.forEach(function (f, i) {
        var li = document.createElement("li");
        var isImg = /^image\//.test(f.type);
        if (isImg) { var im = document.createElement("img"); im.src = URL.createObjectURL(f); im.alt = ""; li.appendChild(im); }
        else { var ic = document.createElement("span"); ic.className = "tdrop-ext"; ic.textContent = (f.name.split(".").pop() || "").toUpperCase().slice(0, 4); li.appendChild(ic); }
        var nm = document.createElement("span"); nm.className = "tdrop-name"; nm.textContent = f.name; li.appendChild(nm);
        var x = document.createElement("button"); x.type = "button"; x.className = "linkbtn"; x.setAttribute("aria-label", "Weghalen"); x.textContent = "×";
        x.addEventListener("click", function () { files.splice(i, 1); sync(); });
        li.appendChild(x); list.appendChild(li);
      });
      var title = zone.form && zone.form.elements.title;
      var mail = files.filter(function (f) { return /\.eml$/i.test(f.name); })[0];
      if (title) {
        if (mail) title.removeAttribute("required"); else title.setAttribute("required", "");
        if (mail && !title.value && mail.text) {
          mail.text().then(function (t) {
            var m = t.slice(0, 20000).match(/^Subject:\s*(.*(?:\r?\n[ \t].*)*)/mi);
            if (m && !title.value && !/=\?/.test(m[1])) title.value = m[1].replace(/\r?\n[ \t]+/g, " ").replace(/^\s*((re|fw|fwd|wg|aw)\s*:\s*)+/i, "").trim().slice(0, 200);
          }).catch(function () {});
        }
      }
    }
    function add(list2) { for (var i = 0; i < list2.length; i++) files.push(list2[i]); sync(); }
    inp.addEventListener("change", function () { var picked = Array.prototype.slice.call(inp.files); if (canDT) add(picked); else { files = picked; sync(); } });
    ["dragenter", "dragover"].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add("over"); }); });
    ["dragleave", "drop"].forEach(function (ev) { zone.addEventListener(ev, function () { zone.classList.remove("over"); }); });
    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      var dt = e.dataTransfer;
      if (dt && dt.files && dt.files.length) { add(dt.files); return; }
      alert("Dit kon niet worden toegevoegd. Een mail uit Outlook: sleep hem eerst naar het bureaublad (of 'Opslaan als') en sleep dat bestand hierheen.");
    });
  });
})();

/* Knop die een (verborgen) formulier opent/sluit: data-toggle-form="id" */
document.addEventListener("click", function (e) {
  var b = e.target.closest("[data-toggle-form]"); if (!b) return;
  var f = document.getElementById(b.getAttribute("data-toggle-form")); if (!f) return;
  f.classList.toggle("hidden");
  if (!f.classList.contains("hidden")) { var i = f.querySelector("input:not([type=hidden]),select,textarea"); if (i) i.focus(); f.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
});

/* Bezoek plannen: interne of externe monteur */
document.addEventListener("change", function (e) {
  if (!e.target.matches("[data-kind]")) return;
  var form = e.target.form, ext = e.target.value === "extern";
  form.querySelectorAll(".kind-intern").forEach(function (x) { x.hidden = ext; });
  form.querySelectorAll(".kind-extern").forEach(function (x) { x.hidden = !ext; });
});

/* Statuskeuze (en andere kleine uitklapmenu's) sluiten bij klikken ernaast */
document.addEventListener("click", function (e) {
  document.querySelectorAll("details.stpick[open]").forEach(function (d) { if (!d.contains(e.target)) d.open = false; });
});

/* Mail aan klant vertalen (DeepL via WorkPortal): Nederlands -> taal van de klant */
document.addEventListener("click", function (e) {
  var b = e.target.closest("[data-tr-go]"); if (!b) return;
  var box = b.closest("[data-translate]"), msg = box.querySelector("[data-tr-msg]");
  var src = box.querySelector('[name="body_nl"]'), dst = box.querySelector('[name="body"]'), lang = box.querySelector('[name="tr_lang"]').value;
  if (!src.value.trim()) { msg.textContent = "Typ eerst je tekst in het Nederlands."; return; }
  if (dst.value.trim() && dst.dataset.auto !== dst.value && !confirm("De vertaalde tekst is aangepast. Opnieuw vertalen en vervangen?")) return;
  b.disabled = true; msg.textContent = "Vertalen…";
  WP.api(box.getAttribute("data-translate"), { text: src.value, lang: lang }).then(function (js) {
    dst.value = js.text; dst.dataset.auto = js.text; msg.textContent = "Vertaald. Controleer de tekst en pas hem zo nodig aan.";
  }).catch(function (err) { msg.textContent = err.message; }).then(function () { b.disabled = false; });
});

/* Na downloaden een uitleg tonen (bijv. "Voor SnelStart": vanuit de downloadlijst slepen) */
document.addEventListener("click", function (e) {
  var a = e.target.closest && e.target.closest("[data-dl-hint]"); if (!a) return;
  var h = document.getElementById(a.getAttribute("data-dl-hint")); if (h) h.hidden = false;
});

/* Creditfactuur: ± wisselt het teken van de bedragen (incl. en excl. samen) */
document.addEventListener("click", function (e) {
  var b = e.target.closest && e.target.closest("[data-negate]"); if (!b) return;
  e.preventDefault();
  var form = b.closest("form");
  ["amount_incl", "amount_excl"].forEach(function (n) {
    var i = form && form.querySelector('[name="' + n + '"]'); if (!i || !i.value.trim()) return;
    var v = i.value.trim();
    i.value = v.charAt(0) === "-" ? v.slice(1) : "-" + v;
    i.dispatchEvent(new Event("input", { bubbles: true }));
  });
});

/* Direct zoeken: formulier met data-live="#a,#b" ververst die blokken tijdens het typen (en meteen bij het kruisje). */
(function () {
  document.querySelectorAll("form[data-live]").forEach(function (form) {
    var input = form.querySelector('input[type=search], input[name=q]');
    if (!input) return;
    var targets = form.getAttribute("data-live").split(","), timer = null, ctrl = null, last = input.value;
    function run() {
      if (input.value === last) return;
      last = input.value;
      var params = new URLSearchParams(new FormData(form));
      Array.from(params.keys()).forEach(function (k) { if (!String(params.get(k) || "").trim()) params.delete(k); });
      var url = (form.getAttribute("action") || location.pathname) + (params.toString() ? "?" + params.toString() : "");
      if (ctrl) ctrl.abort();
      ctrl = window.AbortController ? new AbortController() : null;
      fetch(url, { credentials: "same-origin", signal: ctrl ? ctrl.signal : undefined, headers: { "X-Live-Search": "1" } })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          var doc = new DOMParser().parseFromString(html, "text/html");
          targets.forEach(function (sel) {
            var cur = document.querySelector(sel.trim()), nw = doc.querySelector(sel.trim());
            if (cur && nw) cur.replaceWith(nw);
          });
          try { history.replaceState(null, "", url); } catch (e) {}
        }).catch(function () {});
    }
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(run, input.value ? 250 : 0); });
    input.addEventListener("search", function () { clearTimeout(timer); run(); });   // kruisje in het zoekveld
    form.addEventListener("submit", function (e) { e.preventDefault(); clearTimeout(timer); last = null; run(); });
  });
})();

/* Aantekening afronden: eerst vragen of de single export met CADdossier gedraaid is (data-cadcheck op het formulier). */
(function () {
  var pending = null, dlg = null;
  function getDlg() {
    if (dlg) return dlg;
    dlg = document.getElementById("caddlg");
    if (dlg) dlg.addEventListener("click", onClick);
    return dlg;
  }
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!getDlg() || !dlg.showModal) return;
    if (!f.hasAttribute || !f.hasAttribute("data-cadcheck")) return;
    var inp = f.querySelector('input[name="cad_export"]');
    if (!inp || inp.value) return;
    var mode = f.getAttribute("data-cadcheck"), done;
    if (mode === "button") done = e.submitter && e.submitter.value === "afgerond";
    else { var sel = f.querySelector('select[name="status"]'); done = sel && sel.value === "afgerond" && f.getAttribute("data-was") !== "afgerond"; }
    if (!done) return;
    if (mode === "button") { var ta = f.querySelector("textarea[required]"); if (ta && !ta.value.trim()) return; }   // eerst de browsercontrole
    e.preventDefault(); e.stopImmediatePropagation();
    pending = { form: f, submitter: e.submitter, inp: inp };
    dlg.showModal();
  }, true);
  function onClick(e) {
    var b = e.target.closest("[data-cad]"); if (!b || !pending) return;
    var k = b.getAttribute("data-cad"); dlg.close();
    if (k === "nee") { pending = null; return; }
    pending.inp.value = k === "ja" ? "1" : "nvt";
    var p = pending; pending = null;
    if (p.form.requestSubmit) p.form.requestSubmit(p.submitter && p.submitter.form === p.form ? p.submitter : undefined); else p.form.submit();
  }
})();

/* Projectmap: 'Verplaatsen naar' vullen met alle mappen zodra het menu opengaat. */
(function () {
  var cache = {};
  document.addEventListener("toggle", function (e) {
    var d = e.target;
    if (!d.classList || !d.classList.contains("itemmenu") || !d.open) return;
    document.querySelectorAll("details.itemmenu[open]").forEach(function (o) { if (o !== d) o.open = false; });
    var sel = d.querySelector("select[data-dirs]");
    if (!sel || sel.getAttribute("data-loaded")) return;
    var url = sel.getAttribute("data-dirs");
    (cache[url] = cache[url] || fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }))
      .then(function (js) {
        if (js.error) { sel.innerHTML = ""; sel.add(new Option(js.error, sel.getAttribute("data-cur"))); return; }
        var self = sel.getAttribute("data-self"), cur = sel.getAttribute("data-cur");
        sel.innerHTML = "";
        sel.add(new Option(js.number + " (projectmap)", ""));
        js.folders.forEach(function (f) {
          if (self && (f === self || f.indexOf(self + "/") === 0)) return;
          var depth = f.split("/").length - 1, o = new Option("  ".repeat(depth) + f.split("/").pop(), f);
          sel.add(o);
        });
        sel.value = cur || "";
        sel.setAttribute("data-loaded", "1");
      }).catch(function () { delete cache[url]; });
  }, true);
})();
