from urllib.parse import quote

import requests
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response, stream_with_context, jsonify, g

from . import relaties
from . import sharepoint as sp
from .db import query, execute, get_db
from .permissions import require, can, LEZEN, BEWERKEN, BEHEER
from .relaties import RELATION_TYPES, TYPE_LABELS
from .util import now_iso, audit, files_for, save_uploads, to_int

bp = Blueprint("klanten", __name__, url_prefix="/klanten")


def _f(name):
    v = request.form.get(name)
    return v.strip() if v and v.strip() else None


CUSTOMER_FIELDS = ["name", "short_name", "debtor_no", "relation_type", "relation_group", "address", "postcode",
                   "city", "phone", "email", "invoice_email", "website", "notes", "alert", "language"]


def customer_options(include_id=None):
    """Relaties voor keuzelijsten: actieve klanten (geen pure leveranciers)."""
    return query("SELECT id, name, city FROM customers WHERE (active = 1 AND IFNULL(relation_type, '') != 'leverancier')"
                 " OR id = ? ORDER BY name COLLATE NOCASE", (include_id or 0,))


def ask_snelstart(customer_id, next_url):
    """Eerste keer dat een klant wordt gebruikt zonder klantnummer SnelStart: vraag het één keer."""
    if not customer_id or not can("klanten", BEWERKEN):
        return None
    c = query("SELECT debtor_no, snelstart_asked, relation_type FROM customers WHERE id = ?", (customer_id,), one=True)
    if not c or c["debtor_no"] or c["snelstart_asked"] or c["relation_type"] == "leverancier":
        return None
    return redirect(url_for("klanten.snelstart", cid=customer_id, next=next_url))


@bp.route("/")
@require("klanten", LEZEN)
def index():
    q = (request.args.get("q") or "").strip()
    tab = request.args.get("tab")
    view = request.args.get("view") or ("projecten" if tab == "projecten" else "relaties")
    if view == "projecten":
        return redirect(url_for("projecten.index", q=q or None))
    flt = request.args.get("filter") or (tab if tab in ("klanten", "leveranciers", "alle", "vervallen") else None)
    like = f"%{q}%"
    if True:
        view = "relaties"
        flt = flt if flt in ("klanten", "leveranciers", "alle", "vervallen") else "klanten"
        where = ["(c.name LIKE ? OR IFNULL(c.short_name,'') LIKE ? OR IFNULL(c.city,'') LIKE ? OR IFNULL(c.debtor_no,'') LIKE ?"
                 " OR IFNULL(c.komdex_id,'') = ?)"]
        params = [like, like, like, like, q]
        if flt == "klanten":
            where.append("c.active = 1 AND IFNULL(c.relation_type,'') IN ('klant','beide','instelling','prospect','')")
        elif flt == "leveranciers":
            where.append("c.active = 1 AND c.relation_type IN ('leverancier','beide')")
        elif flt == "vervallen":
            where.append("c.active = 0")
        customers = query(
            "SELECT c.*, (SELECT COUNT(*) FROM projects p WHERE p.customer_id = c.id) AS n_projects,"
            " (SELECT COUNT(*) FROM tickets t WHERE t.customer_id = c.id AND t.status NOT IN ('afgerond','gefactureerd')) AS n_open"
            " FROM customers c WHERE " + " AND ".join(where) + " ORDER BY c.name COLLATE NOCASE", params)
    counts = query("SELECT COUNT(*) AS alle, SUM(active = 1 AND IFNULL(relation_type,'') IN ('klant','beide','instelling','prospect',''))"
                   " AS klanten, SUM(active = 1 AND relation_type IN ('leverancier','beide')) AS leveranciers,"
                   " SUM(active = 0) AS vervallen FROM customers", one=True)
    return render_template("klanten/index.html", customers=customers, q=q, view=view, flt=flt,
                           counts=counts, TYPE_LABELS=TYPE_LABELS)


def _customer_values():
    vals = {f: _f(f) for f in CUSTOMER_FIELDS}
    if vals["relation_type"] not in TYPE_LABELS:
        vals["relation_type"] = None
    from .talen import LANG_LABELS
    if vals["language"] not in LANG_LABELS:
        vals["language"] = "nl"
    return vals


@bp.route("/nieuw", methods=["GET", "POST"])
@require("klanten", BEWERKEN)
def new():
    if request.method == "POST":
        vals = _customer_values()
        if not vals["name"]:
            flash("Vul een naam in.", "error")
            return render_template("klanten/customer_form.html", c=request.form, TYPES=RELATION_TYPES)
        dup = query("SELECT id, name FROM customers WHERE lower(name) = lower(?)", (vals["name"],), one=True)
        if dup and not request.form.get("confirm_dup"):
            flash(f"Er bestaat al een relatie '{dup['name']}'. Klik nogmaals op Opslaan om toch een nieuwe aan te maken.", "error")
            return render_template("klanten/customer_form.html", c=request.form, TYPES=RELATION_TYPES, dup=dup)
        now = now_iso()
        cid = execute(f"INSERT INTO customers ({', '.join(CUSTOMER_FIELDS)}, created_at, updated_at)"
                      f" VALUES ({', '.join('?' * len(CUSTOMER_FIELDS))}, ?, ?)",
                      [vals[f] for f in CUSTOMER_FIELDS] + [now, now])
        audit("aangemaakt", "customer", cid, vals["name"])
        flash("Relatie aangemaakt.", "ok")
        return redirect(url_for("klanten.customer", cid=cid))
    return render_template("klanten/customer_form.html", c={"relation_type": "klant"}, TYPES=RELATION_TYPES)


@bp.route("/<int:cid>")
@require("klanten", LEZEN)
def customer(cid):
    c = query("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    locations = query("SELECT * FROM locations WHERE customer_id = ? ORDER BY name", (cid,))
    contacts = query("SELECT ct.*, l.name AS location FROM contacts ct LEFT JOIN locations l ON l.id = ct.location_id"
                     " WHERE ct.customer_id = ? ORDER BY ct.name", (cid,))
    installations = query("SELECT i.*, l.name AS location, p.number AS project_no FROM installations i"
                          " LEFT JOIN locations l ON l.id = i.location_id LEFT JOIN projects p ON p.id = i.project_id"
                          " WHERE i.customer_id = ? ORDER BY i.name", (cid,))
    projects = query("SELECT * FROM projects WHERE customer_id = ? ORDER BY number DESC", (cid,))
    tickets = query("SELECT t.*, i.name AS installation FROM tickets t LEFT JOIN installations i ON i.id = t.installation_id"
                    " WHERE t.customer_id = ? ORDER BY t.created_at DESC LIMIT 50", (cid,))
    sp_on = _sp_on()
    from .util import history
    log = history("customer", cid, limit=300)
    return render_template("klanten/customer.html", log=log, c=c, locations=locations, contacts=contacts,
                           installations=installations, projects=projects, tickets=tickets, TYPE_LABELS=TYPE_LABELS,
                           sp_on=sp_on, sp_folder=sp.customer_folder(get_db(), cid) if sp_on else None)


@bp.route("/<int:cid>/bewerken", methods=["GET", "POST"])
@require("klanten", BEWERKEN)
def edit(cid):
    c = query("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    if request.method == "POST":
        vals = _customer_values()
        if not vals["name"]:
            flash("Vul een naam in.", "error")
            return render_template("klanten/customer_form.html", c=request.form, edit=True, cid=cid, TYPES=RELATION_TYPES,
                                   komdex_id=c["komdex_id"])
        active = 1 if request.form.get("active") else 0
        execute(f"UPDATE customers SET {', '.join(f + ' = ?' for f in CUSTOMER_FIELDS)}, active = ?, updated_at = ? WHERE id = ?",
                [vals[f] for f in CUSTOMER_FIELDS] + [active, now_iso(), cid])
        names = {"name": "naam", "short_name": "korte naam", "debtor_no": "debiteurnummer", "relation_type": "soort", "relation_group": "groep",
                 "address": "adres", "postcode": "postcode", "city": "plaats", "phone": "telefoon", "email": "e-mail", "invoice_email": "factuur-e-mail",
                 "website": "website", "notes": "notities", "alert": "waarschuwing", "language": "taal"}
        changed = [names.get(f, f) for f in CUSTOMER_FIELDS if str(vals[f] or "") != str(c[f] or "")] + (["actief"] if active != (c["active"] or 0) else [])
        audit("gewijzigd", "customer", cid, ", ".join(changed) if changed else None)
        flash("Relatie opgeslagen.", "ok")
        return redirect(url_for("klanten.customer", cid=cid))
    return render_template("klanten/customer_form.html", c=c, edit=True, cid=cid, TYPES=RELATION_TYPES,
                           komdex_id=c["komdex_id"])


@bp.route("/<int:cid>/verwijderen", methods=["POST"])
@require("klanten", BEHEER)
def delete(cid):
    c = query("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    execute("DELETE FROM customers WHERE id = ?", (cid,))
    audit("verwijderd", "customer", cid, c["name"])
    flash(f"Relatie {c['name']} verwijderd.", "ok")
    return redirect(url_for("klanten.index"))


# ---------------------------------------------------------------- onderdelen van een klant

@bp.route("/<int:cid>/locatie", methods=["POST"])
@require("klanten", BEWERKEN)
def add_location(cid):
    lid = to_int(request.form.get("id"))
    if not _f("name"):
        flash("Vul een naam voor de locatie in.", "error")
    elif lid:
        execute("UPDATE locations SET name=?, address=?, postcode=?, city=? WHERE id=? AND customer_id=?",
                (_f("name"), _f("address"), _f("postcode"), _f("city"), lid, cid))
        audit("locatie gewijzigd", "customer", cid, _f("name"))
        flash("Locatie opgeslagen.", "ok")
    else:
        execute("INSERT INTO locations (customer_id, name, address, postcode, city) VALUES (?,?,?,?,?)",
                (cid, _f("name"), _f("address"), _f("postcode"), _f("city")))
        audit("locatie toegevoegd", "customer", cid, _f("name"))
        flash("Locatie toegevoegd.", "ok")
    return redirect(url_for("klanten.customer", cid=cid) + "#locaties")


@bp.route("/<int:cid>/contact", methods=["POST"])
@require("klanten", BEWERKEN)
def add_contact(cid):
    ctid = to_int(request.form.get("id"))
    loc = to_int(request.form.get("location_id"))
    if not _f("name"):
        flash("Vul een naam voor de contactpersoon in.", "error")
    elif ctid:
        execute("UPDATE contacts SET name=?, function=?, phone=?, email=?, location_id=? WHERE id=? AND customer_id=?",
                (_f("name"), _f("function"), _f("phone"), _f("email"), loc, ctid, cid))
        audit("contactpersoon gewijzigd", "customer", cid, _f("name"))
        flash("Contactpersoon opgeslagen.", "ok")
    else:
        execute("INSERT INTO contacts (customer_id, location_id, name, function, phone, email) VALUES (?,?,?,?,?,?)",
                (cid, loc, _f("name"), _f("function"), _f("phone"), _f("email")))
        audit("contactpersoon toegevoegd", "customer", cid, _f("name"))
        flash("Contactpersoon toegevoegd.", "ok")
    return redirect(url_for("klanten.customer", cid=cid) + "#contacten")


@bp.route("/<int:cid>/installatie", methods=["POST"])
@require("klanten", BEWERKEN)
def add_installation(cid):
    iid = to_int(request.form.get("id"))
    bring = "\n".join(x.strip() for x in (request.form.get("bring") or "").replace(",", "\n").splitlines() if x.strip()) or None
    vals = (_f("name"), _f("serial"), _f("year"), to_int(request.form.get("location_id")),
            to_int(request.form.get("project_id")), to_int(request.form.get("service_interval_months")),
            _f("next_service"), _f("notes"), _f("alert"), bring)
    if not vals[0]:
        flash("Vul een naam voor de installatie in.", "error")
    elif iid:
        execute("UPDATE installations SET name=?, serial=?, year=?, location_id=?, project_id=?, service_interval_months=?,"
                " next_service=?, notes=?, alert=?, bring=? WHERE id=? AND customer_id=?", vals + (iid, cid))
        audit("installatie gewijzigd", "customer", cid, vals[0])
        flash("Installatie opgeslagen.", "ok")
    else:
        iid = execute("INSERT INTO installations (name, serial, year, location_id, project_id, service_interval_months,"
                      " next_service, notes, alert, bring, customer_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)", vals + (cid,))
        audit("installatie toegevoegd", "customer", cid, vals[0])
        flash("Installatie toegevoegd.", "ok")
    if iid:
        save_uploads("installation", iid, field="files")
    if request.form.get("back") == "installatie" and iid:
        return redirect(url_for("klanten.installation", iid=iid))
    return redirect(url_for("klanten.customer", cid=cid) + f"#inst{iid or ''}")


COUNTRY_NL = {"de": "Duitsland", "be": "België", "fr": "Frankrijk", "gb": "Verenigd Koninkrijk", "lu": "Luxemburg", "at": "Oostenrijk",
              "ch": "Zwitserland", "dk": "Denemarken", "pl": "Polen", "es": "Spanje", "it": "Italië", "cz": "Tsjechië", "se": "Zweden",
              "no": "Noorwegen", "ie": "Ierland", "pt": "Portugal", "hu": "Hongarije", "nl": "Nederland"}


@bp.route("/api/adres")
def address_search():
    """Adres zoeken in het buitenland (OpenStreetMap via Photon). Nederlandse adressen zoekt de browser zelf bij PDOK.
    Alleen de zoektekst gaat naar de dienst, verder niets."""
    from .util import rate_limited
    if not (can("klanten", BEWERKEN) or can("service", BEWERKEN) or can("crediteuren", BEWERKEN)):
        return jsonify({"error": "Geen rechten."}), 403
    q = (request.args.get("q") or "").strip()[:200]
    if len(q) < 3:
        return jsonify({"results": []})
    if rate_limited("adres", 60, 300):
        return jsonify({"error": "Even wachten, te veel zoekopdrachten."}), 429
    try:
        r = requests.get("https://photon.komoot.io/api/", params={"q": q, "limit": 8},
                         headers={"User-Agent": "WorkPortal De Vreugd Productietechniek"}, timeout=10)
        feats = r.json().get("features", []) if r.status_code < 400 else []
    except Exception:  # noqa: BLE001
        return jsonify({"error": "De adressendienst is nu niet bereikbaar."}), 502
    out, seen = [], set()
    for f in feats:
        pr = f.get("properties") or {}
        cc = (pr.get("countrycode") or "").lower()
        street = pr.get("street") or (pr.get("name") if pr.get("type") in ("street", "house") else None)
        nr = pr.get("housenumber") or ""
        city = pr.get("city") or pr.get("town") or pr.get("village") or pr.get("district") or pr.get("county") or ""
        if not (street or city):
            continue
        country = COUNTRY_NL.get(cc) or pr.get("country") or ""
        res = {"address": " ".join(x for x in (street or "", nr) if x).strip(), "postcode": pr.get("postcode") or "",
               "city": city + (f", {country}" if country and cc != "nl" else ""), "country": country}
        label = ", ".join(x for x in (res["address"], " ".join(x for x in (res["postcode"], city) if x), country) if x)
        if pr.get("name") and pr.get("type") not in ("street", "house") and pr.get("name") not in label:
            label = pr["name"] + " – " + label
        if label in seen:
            continue
        seen.add(label)
        res["label"] = label
        out.append(res)
    return jsonify({"results": out})


@bp.route("/api/snel/<kind>", methods=["POST"])
def quick_add(kind):
    """Snel toevoegen vanuit een keuzelijst (bijv. bij een nieuw ticket): klant, locatie, machine of contactpersoon."""
    if not (can("klanten", BEWERKEN) or can("service", BEWERKEN) or (kind == "leverancier" and can("crediteuren", BEWERKEN))):
        return jsonify({"error": "Je hebt geen rechten om dit toe te voegen."}), 403
    js = request.get_json(silent=True) or {}
    v = lambda k: (str(js.get(k) or "").strip() or None)
    name = v("name")
    if not name:
        return jsonify({"error": "Vul een naam in."}), 400
    cid = to_int(js.get("customer_id"))
    if kind not in ("klant", "leverancier"):
        if not cid or not query("SELECT 1 FROM customers WHERE id = ?", (cid,), one=True):
            return jsonify({"error": "Kies eerst een klant."}), 400
    if kind == "klant":
        dup = query("SELECT id, name FROM customers WHERE lower(name) = lower(?)", (name,), one=True)
        if dup:
            return jsonify({"id": dup["id"], "label": dup["name"], "existing": True})
        now = now_iso()
        new_id = execute("INSERT INTO customers (name, city, email, phone, relation_type, active, created_at, updated_at)"
                         " VALUES (?,?,?,?, 'klant', 1, ?, ?)", (name, v("city"), v("email"), v("phone"), now, now))
        audit("aangemaakt (snel)", "customer", new_id, name)
        return jsonify({"id": new_id, "label": name})
    if kind == "leverancier":
        dup = query("SELECT id, name FROM customers WHERE lower(name) = lower(?)", (name,), one=True)
        if dup:
            return jsonify({"id": dup["id"], "label": dup["name"], "existing": True})
        now = now_iso()
        new_id = execute("INSERT INTO customers (name, city, email, website, relation_type, active, created_at, updated_at)"
                         " VALUES (?,?,?,?, 'leverancier', 1, ?, ?)", (name, v("city"), v("email"), v("website"), now, now))
        audit("aangemaakt (snel, leverancier)", "customer", new_id, name)
        return jsonify({"id": new_id, "label": name})
    if kind == "locatie":
        new_id = execute("INSERT INTO locations (customer_id, name, address, postcode, city) VALUES (?,?,?,?,?)",
                         (cid, name, v("address"), v("postcode"), v("city")))
        return jsonify({"id": new_id, "label": name, "customer_id": cid})
    if kind == "contact":
        new_id = execute("INSERT INTO contacts (customer_id, name, function, phone, email) VALUES (?,?,?,?,?)",
                         (cid, name, v("function"), v("phone"), v("email")))
        return jsonify({"id": new_id, "label": name, "customer_id": cid})
    if kind == "machine":
        loc = to_int(js.get("location_id"))
        if loc and not query("SELECT 1 FROM locations WHERE id = ? AND customer_id = ?", (loc, cid), one=True):
            loc = None
        new_id = execute("INSERT INTO installations (customer_id, name, serial, year, location_id) VALUES (?,?,?,?,?)",
                         (cid, name, v("serial"), v("year"), loc))
        audit("aangemaakt (snel)", "installation", new_id, name)
        label = name + (f" · SN {v('serial')}" if v("serial") else "")
        return jsonify({"id": new_id, "label": label, "customer_id": cid})
    return jsonify({"error": "Onbekend soort"}), 404


@bp.route("/<int:cid>/onderdeel/<kind>/<int:oid>/verwijderen", methods=["POST"])
@require("klanten", BEWERKEN)
def delete_sub(cid, kind, oid):
    table = {"locatie": "locations", "contact": "contacts", "installatie": "installations"}.get(kind) or abort(404)
    row = query(f"SELECT name FROM {table} WHERE id = ? AND customer_id = ?", (oid, cid), one=True)
    execute(f"DELETE FROM {table} WHERE id = ? AND customer_id = ?", (oid, cid))
    if row:
        audit({"locatie": "locatie", "contact": "contactpersoon", "installatie": "installatie"}[kind] + " verwijderd", "customer", cid, row["name"])
    flash("Verwijderd.", "ok")
    return redirect(url_for("klanten.customer", cid=cid))


@bp.route("/installatie/<int:iid>")
@require("klanten", LEZEN)
def installation(iid):
    i = query("SELECT i.*, c.name AS customer, c.alert AS customer_alert, l.name AS location, p.number AS project_no, p.name AS project_name"
              " FROM installations i JOIN customers c ON c.id = i.customer_id LEFT JOIN locations l ON l.id = i.location_id"
              " LEFT JOIN projects p ON p.id = i.project_id WHERE i.id = ?", (iid,), one=True) or abort(404)
    tickets = query("SELECT * FROM tickets WHERE installation_id = ? ORDER BY created_at DESC", (iid,))
    visits = query("SELECT v.*, t.number, t.title FROM visits v JOIN tickets t ON t.id = v.ticket_id"
                   " WHERE t.installation_id = ? ORDER BY v.date DESC", (iid,))
    locations = query("SELECT * FROM locations WHERE customer_id = ? ORDER BY name", (i["customer_id"],))
    projects = query("SELECT id, number, name FROM projects WHERE customer_id = ? OR id = ? ORDER BY number DESC",
                     (i["customer_id"], i["project_id"] or 0))
    return render_template("klanten/installation.html", i=i, tickets=tickets, visits=visits, locations=locations,
                           projects=projects, files=files_for("installation", iid), edit=request.args.get("bewerken"))


# ---------------------------------------------------------------- oude projectlinks -> nieuwe modules

def _sp_on():
    return sp.connected(get_db())


@bp.route("/projecten/nieuw")
def old_new_project():
    return redirect(url_for("projecten.new", **request.args.to_dict()))


@bp.route("/projecten/<int:pid>")
@bp.route("/projecten/<int:pid>/<path:rest>")
def old_project(pid, rest=None):
    from .werk import werk_url
    p = query("SELECT kind FROM projects WHERE id = ?", (pid,), one=True) or abort(404)
    ep = {"map": "project_folder", "bestand": "project_file", "bewerken": "edit"}.get(rest or "", "detail")
    return redirect(werk_url(ep, p, pid=pid, **request.args.to_dict()))


# ---------------------------------------------------------------- klantmap in SharePoint

@bp.route("/<int:cid>/klantmap", methods=["GET", "POST"])
def klantmap(cid):
    if not (can("klanten", BEWERKEN) or can("projecten", BEWERKEN) or can("orders", BEWERKEN)):
        abort(403)
    from .werk import make_folder as _make_folder, werk_url
    c = query("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    if not _sp_on():
        flash("SharePoint is niet gekoppeld.", "error")
        return redirect(url_for("klanten.customer", cid=cid))
    pid = to_int(request.values.get("project"))
    prow = query("SELECT * FROM projects WHERE id = ?", (pid,), one=True) if pid else None
    from .util import safe_path
    nxt = safe_path(request.values.get("next"), "") or (werk_url("detail", prow, pid=pid) if prow else url_for("klanten.customer", cid=cid))
    if not nxt.startswith("/"):
        nxt = url_for("klanten.customer", cid=cid)
    conn = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "overslaan":
            if pid:
                flash("Map niet aangemaakt. Dat kan later alsnog via de project- of orderpagina.", "info")
            return ask_snelstart(cid, nxt) or redirect(nxt)
        try:
            if action == "nieuw":
                item = sp.create_customer_folder(conn, cid)
                msg = f"Klantmap '{item['name']}' aangemaakt en gekoppeld."
            else:
                fid = request.form.get("folder_id")
                f = query("SELECT * FROM sp_folders WHERE item_id = ?", (fid,), one=True)
                if not f:
                    flash("Kies een klantmap.", "error")
                    return redirect(request.full_path)
                sp.link_folder(conn, fid, cid)
                msg = f"Klantmap '{f['name']}' gekoppeld aan {c['name']}."
            audit("klantmap", "customer", cid, msg)
            flash(msg, "ok")
        except sp.GraphError as exc:
            flash(f"SharePoint gaf een fout ({exc.status}): {exc.message}", "error")
            return redirect(request.full_path)
        except (requests.RequestException, RuntimeError) as exc:
            flash(f"SharePoint niet bereikbaar: {exc}", "error")
            return redirect(request.full_path)
        if pid:
            r = _make_folder(pid, nxt)
            if r:
                return r
            return ask_snelstart(cid, nxt) or redirect(nxt)
        return redirect(nxt)
    current = sp.customer_folder(conn, cid)
    return render_template("klanten/klantmap.html", c=c, pid=pid, next=nxt, current=current,
                           new_name=sp.customer_folder_name(conn, c["name"], c["debtor_no"]),
                           suggestions=sp.suggestions(conn, cid),
                           folders=query("SELECT * FROM sp_folders WHERE missing = 0 AND customer_id IS NULL ORDER BY name COLLATE NOCASE"),
                           project=prow)


@bp.route("/<int:cid>/klantmap/ontkoppelen", methods=["POST"])
@require("klanten", BEHEER)
def klantmap_unlink(cid):
    execute("UPDATE sp_folders SET customer_id = NULL, auto = 0 WHERE customer_id = ?", (cid,))
    flash("Klantmap ontkoppeld.", "ok")
    return redirect(url_for("klanten.customer", cid=cid))


# ---------------------------------------------------------------- klantnummer SnelStart

@bp.route("/<int:cid>/klantnummer", methods=["GET", "POST"])
@require("klanten", BEWERKEN)
def snelstart(cid):
    c = query("SELECT * FROM customers WHERE id = ?", (cid,), one=True) or abort(404)
    from .util import safe_path
    nxt = safe_path(request.values.get("next"), "") or url_for("klanten.customer", cid=cid)
    if not nxt.startswith("/"):
        nxt = url_for("klanten.customer", cid=cid)
    if request.method == "POST":
        nr = _f("debtor_no")
        if request.form.get("later") or not nr:
            execute("UPDATE customers SET snelstart_asked = 1 WHERE id = ?", (cid,))
        else:
            execute("UPDATE customers SET debtor_no = ?, snelstart_asked = 1, updated_at = ? WHERE id = ?", (nr, now_iso(), cid))
            audit("klantnummer SnelStart", "customer", cid, nr)
            flash(f"Klantnummer SnelStart {nr} opgeslagen bij {c['name']}.", "ok")
        return redirect(nxt)
    return render_template("klanten/snelstart.html", c=c, next=nxt)


# ---------------------------------------------------------------- import uit Komdex

@bp.route("/importeren", methods=["GET", "POST"])
@require("klanten", BEHEER)
def import_upload():
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Kies de Excel-export uit Komdex.", "error")
            return redirect(url_for("klanten.import_upload"))
        try:
            records, warnings = relaties.parse_any(f.read())
        except Exception as exc:
            flash(f"Inlezen mislukt: {exc}", "error")
            return redirect(url_for("klanten.import_upload"))
        token = relaties.store(records, warnings, f.filename)
        return redirect(url_for("klanten.import_review", token=token))
    total = query("SELECT COUNT(*) c, SUM(komdex_id IS NOT NULL) k FROM customers", one=True)
    return render_template("klanten/import.html", total=total)


@bp.route("/importeren/<token>", methods=["GET", "POST"])
@require("klanten", BEHEER)
def import_review(token):
    data = relaties.load(token)
    if not data:
        flash("Deze import is verlopen. Upload het bestand opnieuw.", "error")
        return redirect(url_for("klanten.import_upload"))
    if request.method == "POST":
        decisions = {k[4:]: v for k, v in request.form.items() if k.startswith("dec_")}
        p = relaties.plan(data["records"])
        missing = [c["rec"]["name"] for c in p["conflicts"] if not decisions.get(c["rec"]["komdex_id"])]
        if missing:
            flash(f"Maak eerst een keuze bij: {', '.join(missing[:5])}{' …' if len(missing) > 5 else ''}", "error")
            return render_template("klanten/import_review.html", token=token, data=data, p=p, decisions=decisions,
                                   TYPE_LABELS=TYPE_LABELS, FIELD_LABELS=relaties.FIELD_LABELS)
        stats = relaties.apply(data["records"], decisions)
        relaties.discard(token)
        audit("relaties geïmporteerd", "customer", None,
              f"{data['filename']}: {stats['nieuw']} nieuw, {stats['bijgewerkt']} bijgewerkt, {stats['gekoppeld']} gekoppeld")
        msg = (f"Import klaar: {stats['nieuw']} nieuw, {stats['bijgewerkt']} bijgewerkt, "
               f"{stats['gekoppeld']} gekoppeld aan een bestaande relatie, {stats['ongewijzigd']} ongewijzigd.")
        if stats["namen"]:
            msg += f" {len(stats['namen'])} naam/namen gewijzigd."
        if stats["dubbel"]:
            msg += (" Let op: " + ", ".join(stats["dubbel"]) + " kon niet gekoppeld worden omdat die app-relatie al aan"
                    " een ander Komdex-ID is gekoppeld; toegevoegd als aparte relatie.")
        flash(msg, "ok")
        return redirect(url_for("klanten.index"))
    p = relaties.plan(data["records"])
    return render_template("klanten/import_review.html", token=token, data=data, p=p, decisions={},
                           TYPE_LABELS=TYPE_LABELS, FIELD_LABELS=relaties.FIELD_LABELS)
