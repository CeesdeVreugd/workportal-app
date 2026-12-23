import io
import json
import os
from flask import Blueprint, render_template, request, g, send_file, abort, jsonify, url_for, flash, redirect

from .db import query, execute, get_db
from .notify import vapid_keys, push_user
from .permissions import can
from .util import file_path, now_iso, now_utc, iso, to_int, audit

bp = Blueprint("main", __name__)

ENTITY_MODULE = {
    "ticket": "service", "visit": "service", "ticket_note": "service",
    "pressure_test": "druktest", "pressure_reading": "druktest",
    "customer": "klanten", "installation": "klanten", "project": "klanten",
    "article": "kennis", "nacalc": "nacalculatie", "calc": "calculatie", "invoice": "crediteuren", "sales_invoice": "debiteuren", "dunning_letter": "debiteuren", "dunning_message": "debiteuren",
    "plan_draft": "service",
}


@bp.route("/")
def dashboard():
    data = {}
    if can("service"):
        data["open_tickets"] = query("SELECT COUNT(*) c FROM tickets WHERE status NOT IN ('afgerond','gefactureerd')", one=True)["c"]
        data["urgent"] = query("SELECT COUNT(*) c FROM tickets WHERE status NOT IN ('afgerond','gefactureerd') AND priority = 'hoog'", one=True)["c"]
        data["tickets"] = query(
            "SELECT t.*, c.name AS customer FROM tickets t LEFT JOIN customers c ON c.id = t.customer_id"
            " ORDER BY CASE WHEN t.status IN ('afgerond','gefactureerd') THEN 1 ELSE 0 END, t.updated_at DESC LIMIT 6")
        from .service import plans_query
        data["my_plans"] = plans_query("p.visit_id IS NULL AND p.date <= date('now', '+14 days') AND EXISTS (SELECT 1 FROM visit_plan_users pu"
                                       " WHERE pu.plan_id = p.id AND pu.user_id = ?)", (g.user["id"],))[:10]
        data["my_tickets"] = query("SELECT COUNT(*) c FROM tickets WHERE assigned_to = ? AND status NOT IN ('afgerond','gefactureerd')",
                                   (g.user["id"],), one=True)["c"]
    if can("druktest"):
        data["tests"] = query(
            "SELECT t.*, p.number AS project_no FROM pressure_tests t LEFT JOIN projects p ON p.id = t.project_id"
            " WHERE t.status = 'lopend' ORDER BY COALESCE(t.next_check_at, '9999') LIMIT 6")
    if can("calculatie"):
        data["calcs_open"] = query("SELECT COUNT(*) c FROM calculations WHERE status IN ('concept','verstuurd')", one=True)["c"]
        data["calcs_sent"] = query("SELECT COUNT(*) c FROM calculations WHERE status = 'verstuurd'", one=True)["c"]
    if can("nacalculatie"):
        from .nacalc import latest_results
        res = latest_results()
        data["below_margin"] = [r for r in res if r["status"] in ("bad", "warn")]
        data["nacalc_count"] = len(res)
    if can("projecten") or can("orders"):
        data["actions"] = query(
            "SELECT n.*, p.number, p.name AS pname, p.kind FROM project_notes n JOIN projects p ON p.id = n.project_id"
            " WHERE n.created_by = ? AND n.follow_up IS NOT NULL AND n.follow_done = 0 AND n.follow_up <= date('now', '+7 days')"
            " ORDER BY n.follow_up LIMIT 10", (g.user["id"],))
    if can("projecten") or can("orders"):
        from .aantekeningen import open_for_user
        data["annots"] = open_for_user(g.user["id"], limit=200)
        from .actiepunten import open_for_user as ap_open
        data["my_actions"] = ap_open(g.user["id"])
        data["today"] = now_iso()[:10]
    from .taken import my_open, REMIND_OPTS
    data["tasks"] = my_open(g.user["id"])
    data["task_open"] = query("SELECT COUNT(*) c FROM tasks WHERE assigned_to = ? AND done_at IS NULL", (g.user["id"],), one=True)["c"]
    data["staff"] = query("SELECT id, name FROM users WHERE active = 1 ORDER BY name")
    return render_template("dashboard.html", d=data, REMIND_OPTS=REMIND_OPTS)


@bp.route("/menu")
def menu():
    return render_template("menu.html")


@bp.route("/zoeken")
def search():
    q = (request.args.get("q") or "").strip()
    res = {}
    if q:
        like = f"%{q}%"
        if can("klanten"):
            res["klanten"] = query("SELECT * FROM customers WHERE name LIKE ? OR IFNULL(short_name,'') LIKE ? OR debtor_no LIKE ? OR city LIKE ? ORDER BY name LIMIT 20",
                                   (like, like, like, like))
            res["projecten"] = query("SELECT p.*, c.name AS customer FROM projects p LEFT JOIN customers c ON c.id = p.customer_id"
                                     " WHERE p.number LIKE ? OR p.name LIKE ? ORDER BY p.created_at DESC LIMIT 20", (like, like))
            res["installaties"] = query("SELECT i.*, c.name AS customer FROM installations i JOIN customers c ON c.id = i.customer_id"
                                        " WHERE i.name LIKE ? OR i.serial LIKE ? LIMIT 20", (like, like))
        if can("service"):
            res["tickets"] = query("SELECT t.*, c.name AS customer FROM tickets t LEFT JOIN customers c ON c.id = t.customer_id"
                                   " WHERE t.number LIKE ? OR t.title LIKE ? OR t.description LIKE ? ORDER BY t.updated_at DESC LIMIT 20",
                                   (like, like, like))
        if can("druktest"):
            res["druktesten"] = query("SELECT * FROM pressure_tests WHERE number LIKE ? OR drawing_no LIKE ? OR line_no LIKE ?"
                                      " ORDER BY created_at DESC LIMIT 20", (like, like, like))
        if can("calculatie"):
            res["calculaties"] = query("SELECT c.*, cu.name AS customer FROM calculations c LEFT JOIN customers cu ON cu.id = c.customer_id"
                                       " WHERE c.number LIKE ? OR c.title LIKE ? OR c.customer_text LIKE ? ORDER BY c.updated_at DESC LIMIT 20",
                                       (like, like, like))
        if can("kennis"):
            res["artikelen"] = query("SELECT * FROM articles WHERE title LIKE ? OR body LIKE ? OR tags LIKE ? LIMIT 20", (like, like, like))
    total = sum(len(v) for v in res.values())
    return render_template("search.html", q=q, res=res, total=total)


@bp.route("/account")
def account():
    devices = query("SELECT * FROM devices WHERE user_id = ? ORDER BY last_used DESC", (g.user["id"],))
    subs = query("SELECT COUNT(*) c FROM push_subscriptions WHERE user_id = ?", (g.user["id"],), one=True)["c"]
    from . import badge
    return render_template("account.html", devices=devices, subs=subs, badge_opts=badge.options())


@bp.route("/api/badge")
def api_badge():
    """Getal voor het app-icoon (navigator.setAppBadge), ook opgevraagd door de service worker bij een pushmelding."""
    from . import badge
    if not getattr(g, "user", None):
        return jsonify({"count": 0})
    resp = jsonify({"count": badge.count()})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/account/icoon", methods=["POST"])
def account_badge():
    from . import badge
    keys = {k for k, *_ in badge.options()}
    sel = [k for k in request.form.getlist("src") if k in keys]
    # keuzes voor modules waar de gebruiker (nu) geen recht op heeft blijven bewaard
    keep = [k for k in badge.chosen() if k not in keys]
    execute("UPDATE users SET badge_sources = ? WHERE id = ?", (json.dumps(sel + keep), g.user["id"]))
    audit("instellingen app-icoon gewijzigd", "user", g.user["id"], ", ".join(sel) or "geen")
    flash("Opgeslagen. Het getal op het app-icoon wordt bijgewerkt zodra je WorkPortal opent of een melding binnenkomt.", "ok")
    return redirect(url_for("main.account") + "#icoon")


@bp.route("/account/apparaat/<int:did>/verwijderen", methods=["POST"])
def remove_device(did):
    execute("DELETE FROM devices WHERE id = ? AND user_id = ?", (did, g.user["id"]))
    return render_template("redirect.html", url="/account")


def _file_row(fid):
    row = query("SELECT * FROM files WHERE id = ?", (fid,), one=True)
    if not row:
        abort(404)
    if row["entity"] in ("project", "order_inbox", "project_note"):
        if not (can("projecten") or can("orders") or can("service") or can("druktest")):
            abort(403)
    elif row["entity"] in ("action_item", "action_done", "delivery"):   # actiepunten en opleverdocumenten
        if not (can("projecten") or can("orders")):
            abort(403)
    else:
        module = ENTITY_MODULE.get(row["entity"])
        if module is None:   # onbekende soort: standaard dicht (alleen beheerders)
            if not (g.user and g.user["is_admin"]):
                abort(403)
        elif not can(module):
            abort(403)
    return row


@bp.route("/bestanden/<int:fid>")
@bp.route("/bestanden/<int:fid>/<path:name>")
def file(fid, name=None):
    from .util import inline_type, SANDBOX_CSP
    row = _file_row(fid)
    path = file_path(row)
    with open(path, "rb") as fh:
        head = fh.read(16)
    mt = inline_type(row["mime"], head)   # alleen PDF/foto/tekst inline; de rest altijd als download
    download = request.args.get("download") == "1" or mt is None
    dl_name = row["filename"]
    if request.args.get("naam"):   # nette naam bij downloaden (bijv. "Leverancier Factuurnummer.pdf"), extensie blijft die van het bestand
        import os as _o
        from .util import safe_filename
        ext = _o.path.splitext(row["filename"] or "")[1].lower()
        base = _o.path.splitext(safe_filename(request.args["naam"])[:150])[0].strip(" .")
        if base:
            dl_name = base + ext
    resp = send_file(path, mimetype=mt or "application/octet-stream", download_name=dl_name,
                     as_attachment=download, max_age=3600)
    resp.cache_control.public = False
    resp.cache_control.private = True
    if not mt or mt != "application/pdf":
        resp.headers["Content-Security-Policy"] = SANDBOX_CSP
    return resp


# ---------------------------------------------------------------- push

@bp.route("/api/ping", methods=["POST"])
def ping():
    """Houdt de sessie open zolang iemand actief is (bijv. lang typen in een formulier)."""
    return ("", 204)


@bp.route("/api/printers")
def api_printers():
    """Printers voor het afdrukvenster: de toegestane printers en de standaardprinter."""
    from . import printix
    conn = get_db()
    if not (printix.configured() and printix.printer(conn)):
        return jsonify({"printers": [], "default": ""})
    cur = printix.printer(conn)
    return jsonify({"default": f"{cur['printer_id']}|{cur['queue_id']}",
                    "printers": [{"id": f"{p['printer_id']}|{p['queue_id']}", "name": p["name"],
                                  "location": p.get("location") or "",
                                  "offline": bool(p.get("status")) and p["status"].lower() not in ("online", "connected")}
                                 for p in printix.allowed_printers(conn)]})


def _src_data(src, depth=0):
    """Bestand achter een WorkPortal-link lezen: (naam, data, foutmelding). Ook een bijlage uit een .eml (mail in een mail)."""
    from urllib.parse import urlsplit, parse_qs
    from flask import current_app
    import requests
    from werkzeug.exceptions import HTTPException
    from . import sharepoint as sp
    if not src.startswith("/") or src.startswith("//") or "\\" in src or depth > 3:
        abort(400)
    u = urlsplit(src)
    try:
        endpoint, args = current_app.url_map.bind("localhost").match(u.path, "GET")
    except HTTPException:
        abort(404)
    qs = parse_qs(u.query)
    error, name, data = None, "", None
    if endpoint in ("projecten.project_file", "orders.project_file"):
        from .werk import _project_sp
        _project_sp(args["pid"])
        rel = (qs.get("pad") or [""])[0]
        name = rel.rpartition("/")[2]
        try:
            meta, r = sp.open_file(get_db(), args["pid"], rel)
            if (meta.get("size") or 0) > 20 * 1048576:
                error = "Dit bestand is te groot om hier te bekijken (meer dan 20 MB). Download het bestand."
            else:
                data = b"".join(r.iter_content(256 * 1024))
        except ValueError:
            abort(400)
        except sp.GraphError as exc:
            error = "Dit bestand bestaat niet (meer)." if exc.status == 404 else f"SharePoint gaf een fout ({exc.status})."
        except (requests.RequestException, RuntimeError):
            error = "SharePoint is op dit moment niet bereikbaar."
    elif endpoint == "main.file":
        row = _file_row(args["fid"])
        name = row["filename"]
        if os.path.getsize(file_path(row)) > 20 * 1048576:
            error = "Dit bestand is te groot om hier te bekijken (meer dan 20 MB). Download het bestand."
        else:
            with open(file_path(row), "rb") as fh:
                data = fh.read()
    elif endpoint == "main.eml_attachment":
        from .emlview import attachment
        _n, outer, error = _src_data((qs.get("src") or [""])[0], depth + 1)
        if outer is not None:
            try:
                name, data, _m = attachment(outer, to_int((qs.get("i") or [""])[0], -1))
            except ValueError:
                abort(404)
    else:
        abort(400)
    return name, data, error


def _viewer_src():
    """Leest het bestand achter src (een link naar een bestand in WorkPortal) voor de viewers.
    Geeft (naam, data, foutmelding, terug-url, download-url)."""
    from .util import safe_path
    src = request.args.get("src") or ""
    back = safe_path(request.args.get("terug"), url_for("main.dashboard"))
    name, data, error = _src_data(src)
    dl = src + ("&" if "?" in src else "?") + "download=1"
    return name, data, error, back, dl


@bp.route("/excel")
def xlsview():
    """Excel (of CSV) bekijken binnen WorkPortal, met terug-knop. src = link naar het bestand in WorkPortal."""
    from .xlsview import render, MAX_ROWS, MAX_COLS
    name, data, error, back, dl = _viewer_src()
    sheets = []
    if data is not None:
        try:
            sheets = render(data, name)
        except ValueError as exc:
            error = str(exc)
    title = (request.args.get("titel") or name or "Excel")[:150]
    return render_template("xlsview.html", sheets=sheets, error=error, back=back, title=title, dl=dl,
                           max_rows=MAX_ROWS, max_cols=MAX_COLS)


@bp.route("/word")
def docview():
    """Word-document (.docx) lezen binnen WorkPortal, met terug-knop. src = link naar het bestand in WorkPortal."""
    from .docview import render
    name, data, error, back, dl = _viewer_src()
    doc = None
    if data is not None:
        try:
            doc = render(data)
        except ValueError as exc:
            error = str(exc)
    title = (request.args.get("titel") or name or "Word")[:150]
    return render_template("docview.html", doc=doc, error=error, back=back, title=title, dl=dl)


@bp.route("/mail")
def emlview():
    """E-mail (.eml) lezen binnen WorkPortal, met terug-knop. src = link naar het bestand in WorkPortal."""
    from .emlview import render
    name, data, error, back, dl = _viewer_src()
    mail = None
    if data is not None:
        try:
            mail = render(data)
        except ValueError as exc:
            error = str(exc)
    title = ((mail or {}).get("subject") or request.args.get("titel") or name or "E-mail")[:150]
    return render_template("emlview.html", mail=mail, error=error, back=back, title=title, dl=dl, src=request.args.get("src"))


@bp.route("/afbeelding")
def imgview():
    """Foto (bijv. een bijlage uit een mail) bekijken binnen WorkPortal, met terug- en downloadknop."""
    from .util import safe_path
    src = request.args.get("src") or ""
    if not src.startswith("/") or src.startswith("//") or "\\" in src:
        abort(400)
    back = safe_path(request.args.get("terug"), url_for("main.dashboard"))
    title = (request.args.get("titel") or "Afbeelding")[:150]
    dl = src + ("&" if "?" in src else "?") + "download=1"
    return render_template("imgview.html", src=src, back=back, title=title, dl=dl)


@bp.route("/mail/bijlage")
def eml_attachment():
    """Bijlage uit een .eml (altijd als download, of PDF/foto inline in een afgeschermd venster)."""
    from .emlview import attachment
    from .util import inline_type, SANDBOX_CSP, safe_filename
    name, data, error, back, dl = _viewer_src()
    if data is None:
        abort(404)
    try:
        aname, payload, mime = attachment(data, to_int(request.args.get("i"), -1))
    except ValueError:
        abort(404)
    mt = inline_type(mime, payload[:16]) if request.args.get("open") == "1" and request.args.get("download") != "1" else None
    resp = send_file(io.BytesIO(payload), mimetype=mt or "application/octet-stream", as_attachment=mt is None,
                     download_name=safe_filename(aname))
    resp.headers["Cache-Control"] = "private, no-store"
    if mt != "application/pdf":
        resp.headers["Content-Security-Policy"] = SANDBOX_CSP
    return resp


@bp.route("/pdf")
def pdfview():
    """PDF bekijken binnen WorkPortal, met een terug-knop (ook in de app op pc, telefoon en iPad)."""
    src = request.args.get("src") or ""
    if not src.startswith("/") or src.startswith("//") or "\\" in src:
        abort(400)
    from .util import safe_path
    back = safe_path(request.args.get("terug"), url_for("main.dashboard"))
    title = (request.args.get("titel") or "PDF")[:150]
    pr = None  # afdrukknop als het een bestand uit een project-/ordermap is en Printix is ingesteld
    try:
        from urllib.parse import urlsplit, parse_qs
        from flask import current_app
        u = urlsplit(src)
        endpoint, args = current_app.url_map.bind("localhost").match(u.path, "GET")
        if endpoint in ("projecten.project_file", "orders.project_file"):
            from .werk import _print_opts
            opts = _print_opts()
            if opts:
                pr = {"url": url_for(endpoint.split(".")[0] + ".project_folder_print", pid=args["pid"]),
                      "pad": (parse_qs(u.query).get("pad") or [""])[0], "opts": opts}
    except Exception:
        pr = None
    return render_template("pdfview.html", src=src, back=back, title=title, pr=pr)


@bp.route("/api/push/key")
def push_key():
    _, pub = vapid_keys(get_db())
    return jsonify({"key": pub})


@bp.route("/api/push/subscribe", methods=["POST"])
def push_subscribe():
    js = request.get_json(silent=True) or {}
    endpoint = js.get("endpoint")
    keys = js.get("keys") or {}
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        return jsonify({"error": "Ongeldig abonnement"}), 400
    execute("INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, created_at) VALUES (?,?,?,?,?)"
            " ON CONFLICT(endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth",
            (g.user["id"], endpoint, keys["p256dh"], keys["auth"], now_iso()))
    return jsonify({"ok": True})


@bp.route("/api/push/test", methods=["POST"])
def push_test():
    sent = push_user(get_db(), g.user["id"], "WorkPortal testmelding", "Pushmeldingen werken op dit apparaat.", "/account")
    return jsonify({"sent": sent})
