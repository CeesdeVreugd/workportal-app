"""Inkoopfacturen (crediteuren): één plek per factuur met PDF, status, vragen, opmerkingen en logboek.

Facturen komen binnen via de mailbox (Microsoft Graph, alleen lezen) of door uploaden.
Statussen: nieuw -> erp (verwerkt in Komdex) of buiten (verwerkt buiten Komdex om) -> snelstart (verwerkt in SnelStart); of afgewezen.
Elke status is direct te kiezen (ook terug naar nieuw).
Een open vraag (question_to) staat los van de status.
"""
import base64
import hashlib
import io
import os
import re
import threading
import traceback
import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, g, current_app

from .db import query, execute, get_db
from .permissions import require, can, LEZEN, BEWERKEN, BEHEER
from .util import now_iso, now_utc, to_float, to_int, safe_filename, fmt_eur, safe_path

bp = Blueprint("crediteuren", __name__, url_prefix="/inkoopfacturen")

MODULE = "crediteuren"
STATUS = {"nieuw": "Nieuw", "erp": "Verwerkt in Komdex", "buiten": "Verwerkt buiten Komdex om",
          "ss_eerst": "In SnelStart, nog Komdex", "snelstart": "Afgerond (Komdex en SnelStart)", "afgewezen": "Afgewezen"}
STATUS_BADGE = {"nieuw": "b-blue", "erp": "b-purple", "buiten": "b-purple", "ss_eerst": "b-purple", "snelstart": "b-ok",
                "afgewezen": "b-bad", "vraag": "b-warn", "afronden": "b-warn"}
TODO_FINISH = ("", "gevraagd", "mislukt")   # mail_archive: Komdex + SnelStart klaar, boekhouder moet nog afronden
FLOW_OK = " AND parked_with IS NULL AND IFNULL(ext_question, 0) = 0 AND IFNULL(is_reminder, 0) = 0"   # volgende in de stroom
SQL_FINISH = "i.status = 'snelstart' AND IFNULL(i.mail_archive, '') IN ('', 'gevraagd', 'mislukt')"
OPEN = ("nieuw", "erp", "buiten", "ss_eerst")   # nog niet afgerond
TO_SNELSTART = ("erp", "buiten")         # klaar voor SnelStart
DEFAULT_MAILBOX = "factuur@devreugd-pt.nl"
OWN_NAME = re.compile(r"vreugd\s*productie|productietechniek", re.I)
POLL_SECONDS = 300
_poll_lock = threading.Lock()


# ------------------------------------------------------------------ PDF uitlezen

_AMOUNT = r"(?:€|eur|euro)?\s*(-?\d{1,3}(?:[.\s]\d{3})*(?:,\d{2})|-?\d+(?:,\d{2})|-?\d{1,3}(?:,\d{3})*\.\d{2})"
_MON = r"(?:jan|feb|mrt|maa|mar|apr|mei|may|mai|jun|jul|aug|sep|okt|oct|nov|dec|dez)"
_DATE = (r"(\d{1,2}[-./]\d{1,2}[-./]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.?\s+" + _MON + r"[a-zä]*\.?,?\s+\d{4}"
         r"|" + _MON + r"[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})")
_MONTHS = {"jan": 1, "feb": 2, "mrt": 3, "maa": 3, "mar": 3, "mär": 3, "apr": 4, "mei": 5, "may": 5, "mai": 5, "jun": 6, "jul": 7, "aug": 8,
           "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12, "dez": 12}


def parse_amount(s):
    if s is None:
        return None
    s = str(s).strip().replace("€", "").replace(" ", "").replace(" ", "").replace("−", "-").replace("–", "-")
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.endswith("-"):
        neg, s = True, s[:-1]
    if s.startswith("-"):
        neg, s = True, s[1:]
    if s.startswith("+"):
        s = s[1:]
    if neg:
        v = parse_amount(s)
        return -v if v is not None else None
    if re.search(r",\d{2}$", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.search(r"\.\d{2}$", s):
        s = s.replace(",", "")
    else:
        s = s.replace(".", "").replace(",", ".")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def parse_date(s):
    if not s:
        return None
    s = s.strip().lower()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    else:
        m = re.match(r"(\d{1,2})[-./](\d{1,2})[-./](\d{2,4})$", s)
        if m:
            d, mo, y = int(m[1]), int(m[2]), int(m[3])
        else:
            m = re.match(r"(\d{1,2})\.?\s+([a-zä]+)\.?,?\s+(\d{4})$", s)
            if m and m[2][:3] in _MONTHS:
                d, mo, y = int(m[1]), _MONTHS[m[2][:3]], int(m[3])
            else:   # Engels: "Nov 15, 2026"
                m = re.match(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$", s)
                if not m or m[1][:3] not in _MONTHS:
                    return None
                d, mo, y = int(m[2]), _MONTHS[m[1][:3]], int(m[3])
    if y < 100:
        y += 2000
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _find(patterns, text, group=1):
    for p in patterns:
        m = re.search(p, text, re.I | re.M)
        if m:
            return m.group(group).strip()
    return None


_INCL_LABEL = (r"(?:totaal|total|eindtotaal)\s*(?:€|eur)?\s*(?:bedrag\s*)?(?:incl\.?|inclusief|including|inkl\.?)"
               r"|(?<!sub)(?<!sub )totaal\s*(?:in\s*)?(?:eur|euro|€)(?!\w)(?!\s*(?:excl|exclusief|ex\.))"
               r"|te\s*betalen|te\s*voldoen|factuurbedrag|totaalbedrag|eindbedrag|eindtotaal|amount\s*due|amount\s*payable"
               r"|to\s*pay(?:\s*in\s*(?:eur|euro|€))?|total\s*due|grand\s*total|gesamtbetrag|rechnungsbetrag"
               r"|(?<![a-z])incl\.?\s*(?:btw|vat)|inclusief\s*btw")
_VAT_LABEL = r"(?:btw|b\.\s?t\.\s?w\.|vat|mwst|ust)\.?\s*(?:bedrag\s*)?(?:eur\s*)?(?:\d{1,2}(?:[,.]\d{1,2})?\s*%)?|\d{1,2}(?:[,.]\d)?\s*%\s*(?:btw|vat)"
_EXCL_LABEL = (r"(?:totaal|total)\s*(?:€|eur)?\s*(?:bedrag\s*)?(?:excl\.?|exclusief|excluding|exkl\.?|net)"
               r"|btw[\s-]*(?:basis|grondslag)|basis\s*btw|grondslag|taxable\s*amount|netto\s*bedrag|nettobetrag|totaal\s*netto"
               r"|(?<![a-z])excl\.?\s*(?:btw|vat)|exclusief\s*btw|^\s*netto(?:\s*(?:eur|€))?(?=\s)")
_SUBTOTAL_LABEL = r"subtotaal|sub\s*total"   # alleen als er niets beters is (vracht/toeslagen staan er vaak nog onder)
_PO_LABEL = (r"(?:uw|your|ihre?)\s*(?:referentie|ref(?:erence|erenz)?\.?|kenmerk|zeichen|order\s*(?:nummer|nr\.?|no\.?|number)?"
             r"|bestel(?:ling|nummer|nr\.?)?|bestellung|inkoop\s*(?:order)?\s*(?:nummer|nr\.?)?)"
             r"|inkoop\s*(?:order)?\s*(?:nummer|nr\.?)|purchase\s*order\s*(?:number|no\.?|nr\.?)?|p\.?o\.?\s*(?:number|nr\.?|no\.?|#)"
             r"|customer\s*(?:ref(?:erence)?|po)|bestellnummer|referentie|reference|kenmerk")
_AMOUNT_SL = _AMOUNT.replace(r"(?:€|eur|euro)?\s*", r"(?:€|eur|euro)?[ \t]*", 1)   # bedrag op dezelfde regel
_INVNO_VALUE = re.compile(r"^(?=[A-Z0-9\-/.]*\d)[A-Z0-9][A-Z0-9\-/.]{2,24}$", re.I)
_DATE_VALUE = re.compile(r"^" + _DATE + r"$", re.I)
_INVNO_LABEL = r"fact(?:uur)?\.?\s*(?:nr|nummer|no)\.?|invoice\s*(?:no|number|nr)\.?|rechnungs?\s*(?:nr|nummer)\.?"
_DATE_LABEL = r"fact(?:uur)?\.?\s*datum|invoice\s*date|rechnungsdatum"
_VATAMT_LABEL = r"btw-?bedrag|bedrag\s*btw|vat\s*amount|mwst[\s-]*betrag"
_AMT_TOKEN = re.compile(r"(?<![\d.,])(-?\d{1,3}(?:\.\d{3})+,\d{2}|-?\d+,\d{2}|-?\d{1,3}(?:,\d{3})+\.\d{2}|-?\d+\.\d{2})(?!\d)"
                        r"(?!\s*(?:%|kg\b|st\b|stuks|mtr|m\b|/))", re.I)


def _line_amount(text, label, stop=None):
    """Bedrag op dezelfde regel na het kopje: het laatste bedrag (gewicht, % en aantallen tellen niet mee).
    stop: tekst waar een ander totaal begint (dan daar afkappen)."""
    for m in re.finditer(r"(?:" + label + r")", text, re.I | re.M):
        end = text.find("\n", m.end())
        rest = text[m.end(): end if end >= 0 else len(text)]
        if stop:
            cut = re.search(stop, rest, re.I)
            if cut:
                rest = rest[:cut.start()]
        nums = [n for n in _AMT_TOKEN.findall(rest) if parse_amount(n)]   # 0,00 telt niet ("To pay: 0,00" na vooruitbetaling)
        if nums:
            return nums[-1]
    return None


_AMOUNT_ONLY = re.compile(r"^(?:€|eur)?\s*" + _AMOUNT + r"$", re.I)
_LEGAL = re.compile(r"([A-Z0-9][\w&'.\-]*(?:\s+[\w&'.\-]+){0,5}?\s+(?:B\.?V\.?|N\.?V\.?|GmbH|V\.?O\.?F\.?|BVBA|Ltd\.?|AG|S\.?A\.?))(?=\s|$|,)")


def _lines(words):
    """Woorden (pdfplumber) per regel, van boven naar onder."""
    rows = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if rows and abs(rows[-1][0] - w["top"]) <= 2.5:
            rows[-1][1].append(w)
        else:
            rows.append([w["top"], [w]])
    return [(top, sorted(ws, key=lambda w: w["x0"])) for top, ws in rows]


def _below_amount(words, label, value_re=None):
    """Bedrag (of ander gegeven) dat ónder een kopje staat (totaalregels als tabel: 'Totaal excl. btw' met het bedrag
    op de regel eronder), of direct rechts ervan op dezelfde regel."""
    value_re = value_re or _AMOUNT_ONLY
    lines = _lines(words)
    pat = re.compile(label, re.I)
    for i, (top, ws) in enumerate(lines):
        text, spans = "", []
        for w in ws:
            if text:
                text += " "
            spans.append((len(text), len(text) + len(w["text"]), w))
            text += w["text"]
        for m in pat.finditer(text):
            hit = [w for a, b, w in spans if a < m.end() and b > m.start()]
            if not hit:
                continue
            x0, x1 = min(w["x0"] for w in hit), max(w["x1"] for w in hit)
            # waarde rechts op dezelfde regel, of op bijna dezelfde hoogte (kopje en waarde in een andere letter)
            lt = min(w["top"] for w in hit)
            lb = max(w["bottom"] for w in hit)
            near = [w for t2, ws2 in lines[max(0, i - 2):i + 3] for w in ws2
                    if w["x0"] > x1 and w["x0"] - x1 < 220 and abs((w["top"] + w["bottom"]) / 2 - (lt + lb) / 2) <= max(3.0, (lb - lt) * 0.7)]
            for w in sorted(near, key=lambda w: w["x0"]):
                tx = w["text"].lstrip(":").strip()
                if tx and value_re.match(tx):
                    return tx
                if tx and not re.match(r"^[:.\-]*$", tx) and value_re is not _AMOUNT_ONLY:
                    break   # er staat iets anders tussen: geen waarde van dit kopje
            best = None
            for top2, ws2 in lines[i + 1:i + 4]:
                if top2 - top > 45:
                    break
                for w in ws2:
                    if not value_re.match(w["text"]):
                        continue
                    if w["x1"] < x0 - 12 or w["x0"] > x1 + 12:
                        continue   # niet onder het kopje
                    d = (top2 - top) + abs((w["x0"] + w["x1"]) / 2 - (x0 + x1) / 2) / 4
                    if best is None or d < best[0]:
                        best = (d, w["text"])
                if best:
                    return best[1]
    return None


def _po_ref(text):
    """Inkoopnummer van De Vreugd: begint altijd met 4 cijfers (4267, 4267-0, 4268-20260101)."""
    sep = r"[\s.:#\-]*"
    m = re.search(r"(?:" + _PO_LABEL + r")" + sep + r"(\d{4}(?:\s*-\s*\d{1,8})?)(?![\d,.])", text, re.I)
    if not m:
        m = re.search(r"(?<![\d.,/])(\d{4}\s*-\s*20\d{6})(?!\d)", text)   # 4267-20260131: inkoopnummer met ordernummer
    return re.sub(r"\s+", "", m.group(1)) if m else None


def _supplier(text):
    for line in text.splitlines()[:12]:
        m = _LEGAL.search(line)
        if m and not OWN_NAME.search(m.group(1)):
            words = m.group(1).split()
            for k in range(1, len(words) // 2 + 1):   # logo-tekst + naam: "LM Systems LM Systems BV" -> "LM Systems BV"
                if words[:k] == words[k:2 * k]:
                    words = words[k:]
                    break
            return " ".join(words)[:80]
    head = text.splitlines()[:15]
    # geen naam met B.V. e.d. in de kop (logo als plaatje): dan de website als aanwijzing, bijv. "bmn-bv.nl"
    for line in head:
        wm = re.search(r"(?:www\.|https?://)([\w-]+(?:\.[\w-]+)+)", line, re.I) or re.search(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", line)
        if wm and "devreugd-pt" not in wm.group(1).lower():
            return wm.group(1).lower()[:80]
    addr = re.compile(r"\d{4}\s?[A-Z]{2}\b|@|www\.|^\s*[TFEM]\s|\btel\b|\bfax\b|iban|kvk|btw|^\W*\d|factuur|invoice|rechnung|vreugd\s*productie|\||:|nummer|\bnr\b|referentie|\s\d+\s?[a-z]?$|afleveradres|pagina", re.I)
    first = next((l.strip() for l in head if len(re.sub(r"[^A-Za-z]", "", l)) >= 3 and not addr.search(l)), None)
    return (first or "")[:80] or None


def _close_vat(excl, vat):
    """Past het btw-bedrag bij een gangbaar tarief (21%, 9%, 0%) over dit excl.-bedrag?"""
    if not excl or excl <= 0:
        return False
    pct = vat / excl * 100
    return any(abs(pct - t) < 0.15 for t in (21, 9, 6, 19, 20, 7))


_DASHES = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
                         "\u00a0": " ", "\u2007": " ", "\u202f": " ", "\u00ad": "-"})


def _clean(v):
    v = (v or "").translate(_DASHES)
    # tekens die de PDF niet kan vertalen komen als "(cid:16)"; tussen cijfers is dat (vrijwel altijd) een streepje:
    # 15(cid:16)10(cid:16)2026 -> 15-10-2026, 4288(cid:16)20260000 -> 4288-20260000
    v = re.sub(r"(?<=\d)\s?\(cid:\d+\)\s?(?=\d)", "-", v)
    return re.sub(r"\(cid:\d+\)", "", v)


def _signs(t):
    """Negatieve bedragen op één manier schrijven ("-123,45"): ook "123,45-", "- € 123,45", "€ - 123,45" en "(123,45)"."""
    t = re.sub(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2})-(?![\d-])", r"-\1", t)   # 123,45-  (minteken erachter)
    t = re.sub(r"-\s*€\s*(?=\d)", "€ -", t)                    # -€ 123,45 / - € 123,45
    t = re.sub(r"€\s*-\s+(?=\d)", "€ -", t)                    # € - 123,45
    t = re.sub(r"\((\s*€?\s*)(\d[\d.]*,\d{2})\s*\)", r"\1-\2", t)   # (123,45)
    return t


CREDIT_RE = re.compile(r"\b(?:credit\s*(?:factuur|nota|note|invoice|memo)|creditfactuur|creditnota|gutschrift|avoir|nota\s+de\s+cr[ée]dit)\b", re.I)


def is_credit_text(text):
    """Creditfactuur? Alleen kijken naar de kop (eerste regels): in de voorwaarden van een gewone factuur staat soms ook 'creditnota'."""
    for line in (text or "").splitlines()[:40]:
        ln = line.strip()
        m = CREDIT_RE.search(ln)
        # als kopje: de regel begint ermee ("CREDITNOTA", "Creditnotanummer: …") of het is (bijna) de hele regel
        if m and (m.start() <= 2 or len(ln) <= len(m.group(0)) + 25):
            return True
    return False


def extract(data):
    """Leest factuurnummer, datums, bedragen en ons inkoopnummer uit een (tekst-)PDF. Geeft altijd een dict; ontbrekend = None."""
    out = {"invoice_no": None, "invoice_date": None, "due_date": None, "amount_incl": None, "amount_excl": None,
           "erp_ref": None, "supplier_guess": None, "text": "", "credit": False}
    words = []
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            allp = pdf.pages[:40]
            # kop staat op de eerste pagina('s), de totalen op de laatste: bij lange facturen beide lezen
            idx = sorted({0, 1, len(allp) - 2, len(allp) - 1} & set(range(len(allp))))
            pages = [allp[i] for i in idx]
            # vetgedrukt als dubbel over elkaar gedrukte letters (Loxam): anders "FFaaccttuuuurr NNrr.."
            try:
                pages = [p.dedupe_chars(tolerance=1) for p in pages]
            except Exception:  # noqa: BLE001
                pass
            text = "\n".join((p.extract_text() or "") for p in pages)
            # Kopjes in een kleinere letter dan de waarde (Heleon) raken bij de standaard regel-indeling door elkaar
            # ("F D O P a a e rd c k ..."). Daarom ook de tekst met een strakkere regel-indeling erachter, als reserve.
            try:
                strict = "\n".join((p.extract_text(y_tolerance=1) or "") for p in pages)
                if strict and strict != text:
                    text = text + "\n" + strict
            except Exception:  # noqa: BLE001
                pass
            # woorden met positie van de laatste pagina (daar staan de totalen) en de eerste (kopgegevens)
            for p in ([pages[-1]] + ([pages[0]] if len(pages) > 1 else [])):
                words.append(p.extract_words(keep_blank_chars=False, use_text_flow=False, y_tolerance=1))
    except Exception:
        return out
    if not text.strip():
        return out
    # andere streepjes (‐ ‑ – — −) en harde spaties gelijk maken, anders worden 15‑10‑2026 en 4288‑20260000 niet herkend
    text = _signs(_clean(text))
    for ws in words:
        for w in ws:
            w["text"] = _signs(_clean(w["text"]))
    sep = r"[\s.:#\-]*"
    num = r"((?=[A-Z0-9\-/.]*\d)[A-Z0-9][A-Z0-9\-/.]{2,24})(?![A-Za-z])"   # met minstens één cijfer (niet "Klantnummer")
    out["invoice_no"] = _find([
        r"(?:factuur|invoice|facture)\s*n[°º]\.?\s*((?:[A-Z]{1,5}\s)?(?=[A-Z0-9\-/.]*\d)[A-Z0-9][A-Z0-9\-/.]{2,24})(?![A-Za-z])",
        r"credit\s*(?:nota|factuur|note|invoice)\s*(?:nummer|nr\.?|no\.?|number|#)?" + sep + num,
        r"gutschrifts?\s*(?:nummer|nr\.?)" + sep + num,
        r"factuur\s*(?:nummer|nr\.?|no\.?)" + sep + num,
        r"invoice\s*(?:number|no\.?|nr\.?|#)" + sep + num,
        r"rechnungs?\s*(?:nummer|nr\.?)" + sep + num,
        r"^\s*factuur" + sep + r"([A-Z]{0,4}[\-]?\d[\dA-Z\-/.]{2,20})",
    ], text)
    combo = re.search(r"factuur(?:nummer|nr\.?)?\s*/\s*(?:factuur)?datum[\s:]*((?=[A-Z0-9\-]*\d)[A-Z0-9][A-Z0-9\-]{2,24})\s*/\s*" + _DATE, text, re.I)
    if combo:
        out["invoice_no"] = combo.group(1)
    if out["invoice_no"]:
        out["invoice_no"] = out["invoice_no"].rstrip(".-/")
    out["invoice_date"] = parse_date(combo.group(2)) if combo else None
    out["invoice_date"] = out["invoice_date"] or parse_date(_find([
        r"factuur\s*datum" + sep + _DATE, r"invoice\s*date" + sep + _DATE, r"rechnungsdatum" + sep + _DATE,
        r"document\s*datum" + sep + _DATE, r"^\s*datum" + sep + _DATE, r"\bdatum" + sep + _DATE, r"\bdate" + sep + _DATE,
        r"^[A-Za-z'’.\-\s]{2,40},\s*" + _DATE], text))   # "'s-Hertogenbosch, 02 oktober 2026"
    out["due_date"] = parse_date(_find([
        r"verval\s*(?:datum|dag)" + sep + _DATE, r"betal\w*\s*termijn[^\n]{0,20}?(?:tot|voor|vóór|uiterlijk)\s*" + _DATE, r"vervalt\s*op" + sep + _DATE, r"due\s*date" + sep + _DATE,
        r"betalen\s*(?:voor|vóór|uiterlijk)" + sep + _DATE, r"f[äa]llig(?:keit)?" + sep + _DATE], text))
    gap = r"[^\n\d€-]{0,25}"
    incl = _line_amount(text, _INCL_LABEL, r"\bexcl|exclusief|\bnetto")
    excl = _line_amount(text, _EXCL_LABEL, r"\bincl|inclusief|te\s*betalen|eindbedrag|(?<!sub)totaal\s*(?:in\s*)?(?:eur|€)")
    if not excl:   # "btw 21,00 % over 1.421,11  298,43": het bedrag na "over" is de grondslag (excl.)
        om = re.search(r"\b(?:btw|vat|b\.t\.w\.)\b[^\n]*?\b(?:over|van|on|auf)\s*(?:€|eur)?\s*" + _AMOUNT_SL, text, re.I)
        excl = om.group(1) if om else None
    for ws in words:   # totalen als tabel: bedrag onder het kopje
        incl = incl or _below_amount(ws, _INCL_LABEL)
        excl = excl or _below_amount(ws, _EXCL_LABEL)
    for ws in words:   # factuurnummer/-datum in een tabel onderaan (bijv. "Fact.nr." met het nummer eronder)
        if not out["invoice_no"]:
            v = _below_amount(ws, _INVNO_LABEL, _INVNO_VALUE)
            out["invoice_no"] = v.rstrip(".-/") if v else None
        if not out["invoice_date"]:
            out["invoice_date"] = parse_date(_below_amount(ws, _DATE_LABEL, _DATE_VALUE))
        if not out["due_date"]:   # "Vervaldatum" als kopje met de datum eronder
            out["due_date"] = parse_date(_below_amount(ws, r"verval\s*(?:datum|dag)|due\s*date|f[äa]llig(?:keit)?", _DATE_VALUE))
    if not out["invoice_date"]:
        # losse datum zonder kopje (bijv. rechts naast het debiteurnummer): de eerste datum die geen
        # verval-, lever- of orderdatum is
        for line in text.splitlines()[:40]:
            if re.search(r"verval|due|f[äa]llig|lever|order|bestel|pakbon|periode|geldig|\btot\b|\bvan\b|termijn", line, re.I):
                continue
            dm = re.search(r"(?<![\d/.-])" + _DATE + r"(?![\d/.-])", line, re.I)
            if dm and parse_date(dm.group(1)):
                out["invoice_date"] = parse_date(dm.group(1))
                break
    excl = excl or _find([r"(?:" + _SUBTOTAL_LABEL + r")" + gap + _AMOUNT_SL], text)
    for ws in words:
        excl = excl or _below_amount(ws, _SUBTOTAL_LABEL)
    if not incl:
        incl = _find([r"^\s*totaal(?!\s*(?:btw|vat|excl|netto))[^\n\d€-]{0,15}" + _AMOUNT_SL,
                      r"^\s*total(?!\s*(?:vat|excl|net))[^\n\d€-]{0,15}" + _AMOUNT_SL], text)
    if not incl:
        for ws in words:   # kolom "Totaal" naast "Excl. BTW" en "Bedrag BTW" (wordt hieronder met de btw gecontroleerd)
            incl = incl or _below_amount(ws, r"(?<![\w.])(?:totaal|total)(?![\w ]*(?:btw|vat|excl|netto))")
    out["amount_incl"] = parse_amount(incl)
    out["amount_excl"] = parse_amount(excl)
    # al (deels) betaald: 'Amount due' / 'Te betalen' is dan 0 of minder dan de factuur zelf; de kosten zijn het factuurtotaal
    tot = parse_amount(_find([r"(?:invoice\s*amount|factuurbedrag|rechnungsbetrag)" + gap + _AMOUNT_SL,
                              r"^\s*(?:grand\s*)?total(?!\s*(?:due|vat|excl|net|payable|outstanding))[^\n\d€-]{0,15}" + _AMOUNT_SL,
                              r"^\s*totaal(?!\s*(?:btw|vat|excl|netto|te\s*betalen|openstaand))[^\n\d€-]{0,15}" + _AMOUNT_SL], text))
    if tot and tot > 0 and (out["amount_incl"] is None or (abs(out["amount_incl"]) < tot - 0.004
                                                           and re.search(r"\bpayments?\b|\bpaid\b|betaald|voldaan|ontvangen|bezahlt|received", text, re.I))):
        out["amount_incl"] = tot
    # creditfactuur: bedragen eerst zonder minteken narekenen, aan het eind negatief maken
    credit = is_credit_text(text) or any(v is not None and v < 0 for v in (out["amount_incl"], out["amount_excl"]))
    for k in ("amount_incl", "amount_excl"):
        if out[k] is not None:
            out[k] = abs(out[k])
    if out["amount_incl"] is None:
        nums = [parse_amount(x) for x in re.findall(r"€\s*" + _AMOUNT, text)]
        nums = [abs(n) for n in nums if n]
        if nums:
            out["amount_incl"] = max(nums)
    if out["amount_incl"] is not None and out["amount_excl"] is not None and out["amount_excl"] > out["amount_incl"] > 0:
        out["amount_incl"], out["amount_excl"] = out["amount_excl"], out["amount_incl"]
    # btw-bedrag: om een ontbrekend bedrag uit te rekenen, of een fout gevonden incl.-bedrag te herkennen
    vat = None
    for line in text.splitlines():
        if not re.search(r"(?<![a-z])(?:btw|b\.\s?t\.\s?w\.|vat|mwst)(?![a-z])", line, re.I):
            continue
        if re.search(r"basis|grondslag|nummer|\bnr\b|identific|excl|incl|totaal|total|eori|kvk|iban", line, re.I):
            continue
        nums = _AMT_TOKEN.findall(line)
        v = parse_amount(nums[-1]) if nums else None
        if v:
            vat = abs(v)
            break
    if vat is None:
        for ws in words:
            vat = vat or (abs(parse_amount(_below_amount(ws, _VATAMT_LABEL)) or 0) or None)
    ex, inc = out["amount_excl"], out["amount_incl"]
    if vat and ex and inc is None and _close_vat(ex, vat):
        out["amount_incl"] = round(ex + vat, 2)
    elif vat and inc and ex is None and _close_vat(inc - vat, vat):
        out["amount_excl"] = round(inc - vat, 2)
    elif vat and ex and inc and abs(ex + vat - inc) > 0.02:
        if _close_vat(inc - vat, vat):
            # excl. zonder toeslagen gelezen (bijv. "Nettobedrag" vóór milieu/tol): excl. = totaal - btw
            out["amount_excl"] = round(inc - vat, 2)
        elif _close_vat(ex, vat):
            out["amount_incl"] = round(ex + vat, 2)   # incl. verkeerd gelezen (bijv. een regelbedrag): excl. + btw klopt wel
    if out["amount_excl"] is None and out["amount_incl"] and re.search(
            r"reverse[\s-]*charge|btw\s*verlegd|verlegde\s*btw|vat\s*(?:is\s*)?not\s*applicable|\b0\s*%\s*(?:btw|vat)", text, re.I):
        out["amount_excl"] = out["amount_incl"]   # geen btw (verlegd / buitenland): excl. = incl.
    if credit:
        for k in ("amount_incl", "amount_excl"):
            if out[k]:
                out[k] = -abs(out[k])
    out["credit"] = credit
    # vervaldatum uit de betalingstermijn ("betaling binnen 30 dagen", "30 dagen netto")
    if not out["due_date"] and out["invoice_date"]:
        dm = re.search(r"(?:binnen|within|innerhalb)\s*(\d{1,3})\s*(?:dagen|days|tagen)|(\d{1,3})\s*(?:dagen|days|tage)\s*(?:netto|net|na\s*factuurdatum)", text, re.I)
        if dm:
            days = int(dm.group(1) or dm.group(2))
            if 0 < days <= 120:
                out["due_date"] = (datetime.strptime(out["invoice_date"], "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")
    # geen vervaldatum of betalingstermijn gevonden: factuurdatum + 30 dagen
    if not out["due_date"] and out["invoice_date"]:
        out["due_date"] = (datetime.strptime(out["invoice_date"], "%Y-%m-%d") + timedelta(days=30)).strftime("%Y-%m-%d")
        out["due_assumed"] = True
    out["erp_ref"] = _po_ref(text)
    if not out["erp_ref"] or "-" not in out["erp_ref"]:
        for ws in words:
            v = _below_amount(ws, _PO_LABEL, re.compile(r"^\d{4}(?:-\d{1,8})?$"))
            if v and (not out["erp_ref"] or len(v) > len(out["erp_ref"])):
                out["erp_ref"] = v
                break
    out["supplier_guess"] = _supplier(text)
    out["text"] = text
    return out


# ------------------------------------------------------------------ leverancier herkennen uit de relaties

_GENERIC_DOMAINS = {"gmail.com", "hotmail.com", "hotmail.nl", "outlook.com", "outlook.nl", "live.nl", "live.com", "icloud.com",
                    "me.com", "yahoo.com", "ziggo.nl", "kpnmail.nl", "planet.nl", "home.nl", "xs4all.nl", "upcmail.nl",
                    "onmicrosoft.com", "devreugd-pt.nl", "exactonline.nl", "snelstart.nl", "twinfield.com", "basecone.com",
                    # facturatieplatforms: één afzender voor heel veel verschillende bedrijven
                    "exact.com", "exactonline.com", "e-boekhouden.nl", "moneybird.com", "moneybird.nl", "jortt.nl", "informer.nl",
                    "yukiworks.nl", "yuki.nl", "visma.net", "visma.com", "afas.nl", "afasonline.nl", "rompslomp.nl", "tradeshift.com",
                    "zenvoices.com", "unit4.com", "accountview.nl", "kingfinance.nl", "minox.nl", "gripp.com", "teamleader.eu",
                    "sendgrid.net", "mailgun.org", "amazonses.com", "mandrillapp.com"}
_OWN_POSTCODES = {"6669NA"}


OWN_DOMAINS = {"devreugd-pt.nl"}
_FWD_SUBJ = re.compile(r"^\s*((fw|fwd|doorst|tr|wg|wtr)\s*:\s*)+", re.I)


def _own_addr(a):
    return (a or "").lower().split("@")[-1] in OWN_DOMAINS


def forwarded_sender(text):
    """Afzender uit een doorgestuurde mail halen ("Van: Naam <adres>" / "From: …" in de tekst): (adres, naam, onderwerp)
    of None. Eigen adressen (een collega die het eerder doorstuurde) worden overgeslagen."""
    lines = (text or "").replace("\r", "").split("\n")
    for i, line in enumerate(lines):
        m = re.match(r"^\s*\**\s*(van|from|de|von)\s*:\s*\**\s*(.+)$", line, re.I)
        if not m:
            continue
        val = m.group(2).strip()
        em = re.search(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", val)
        if not em and i + 1 < len(lines):   # adres soms op de volgende regel
            em = re.search(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", lines[i + 1])
        if not em:
            continue
        addr = em.group(0).lower()
        if _own_addr(addr):
            continue
        name = re.sub(r"<[^>]*>|\[mailto:[^\]]*\]|mailto:\S+", "", val).replace(addr, "").strip(" \"'<>[]()") or None
        subj = None
        for l2 in lines[i + 1:i + 8]:
            ms = re.match(r"^\s*\**\s*(onderwerp|subject|objet|betreff)\s*:\s*\**\s*(.+)$", l2, re.I)
            if ms:
                subj = ms.group(2).strip()
                break
        return addr, name, subj
    return None


def _domain(v):
    v = str(v or "").strip().lower()
    if not v:
        return None
    v = v.split("@")[-1]
    v = re.sub(r"^[a-z]+://", "", v).split("/")[0].split("?")[0]
    v = re.sub(r"^www\d?\.", "", v)
    parts = [p for p in v.split(".") if p]
    if len(parts) < 2:
        return None
    d = ".".join(parts[-3:]) if parts[-2] in ("co", "com") and len(parts) > 2 else ".".join(parts[-2:])
    return None if d in _GENERIC_DOMAINS else d


def _digits_phone(v):
    d = re.sub(r"\D", "", str(v or ""))
    if d.startswith("0031"):
        d = "0" + d[4:]
    elif d.startswith("31") and len(d) == 11:
        d = "0" + d[2:]
    return d if len(d) >= 9 else None


def _dom_core(d):
    """Kern van een domein: bmn-bv.nl -> 'bmn', fabory.com -> 'fabory', lm-systems.nl -> 'lmsystems'."""
    if not d:
        return None
    lab = d.split(".")[0].lower()
    lab = re.sub(r"[-_.]?(bv|b-v|nv|nl|groep|group|holding|benelux|nederland|online|shop|webshop)$", "", lab)
    core = re.sub(r"[^a-z0-9]", "", lab)
    return core if len(core) >= 3 else None


def _name_has_core(name, core):
    """Begint de naam (of de afkorting van de naam) met de kern van het domein?"""
    from .relaties import _norm
    if not core:
        return False
    full = _yk(_norm(name))
    words = re.findall(r"[a-z0-9]+", _yk((name or "").lower()))
    initials = "".join(w[0] for w in words if w not in ("de", "het", "van", "en", "bv", "b", "v", "nv"))
    if full.startswith(core) or (words and words[0] == core):
        return 2
    return 1 if initials.startswith(core) else 0   # afkorting telt minder zwaar


def _yk(v):
    """ij en y gelijk behandelen (Waaijenberg = Waayenberg)."""
    return (v or "").replace("ij", "y")


def match_supplier(conn, text, mail_from=None, hint=None):
    """Zoekt de leverancier in de relaties op meerdere kenmerken: naam op de factuur, e-maildomein van de afzender,
    website/e-mail op de factuur, postcode, telefoonnummer en eerdere facturen van hetzelfde adres.
    Geeft (id, naam, redenen) als het overtuigend is, anders None."""
    from .relaties import name_key as _nk, _norm as _nm
    name_key = lambda v: _yk(_nk(v))   # noqa: E731
    _norm = lambda v: _yk(_nm(v))      # noqa: E731
    text = text or ""
    # ons eigen adresblok (factuuradres, t.a.v. Cees de Vreugd) hoort niet bij de leverancier: eruit halen
    text = "\n".join(l for l in text.splitlines()
                     if not re.search(r"t\.\s?a\.\s?v\.?|\battn\b|edisonring|6669\s?na|vreugd\s*productie|productietechniek", l, re.I))
    tkey = name_key(text)
    tnorm = _norm(text)
    hkey = name_key(hint) if hint else ""   # naam van de afzender in de mail, bijv. "Digitale factuur van Waaijenberg Coatings BV"
    head_key = name_key("\n".join(text.splitlines()[:15]))   # kop van de factuur: daar staat de afzender
    tdom = {d for d in (_domain(x) for x in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|www\.)[\w.-]+\.[a-z]{2,}"
                                                       r"|\b[\w-]+\.(?:nl|com|de|be|eu|net|org|co\.uk)\b", text, re.I)) if d}
    tpc = {re.sub(r"\s", "", m).upper() for m in re.findall(r"\b\d{4}\s?[A-Za-z]{2}\b", text)} - _OWN_POSTCODES
    tph = {d for d in (_digits_phone(m) for m in re.findall(r"(?:\+|00)?\d[\d\s\-().]{8,16}\d", text)) if d}
    mdom = _domain(mail_from)
    mcore = _yk(_dom_core(mdom) or "") or None
    tcores = {_yk(cc) for cc in (_dom_core(d) for d in tdom) if cc}
    prev = None
    if mail_from and mdom:   # niet bij een gedeeld afzenderadres (bijv. mail@klantmail.snelstart.nl: daar mailen veel bedrijven mee)
        prev = conn.execute("SELECT supplier_id FROM invoices WHERE mail_from = ? AND supplier_id IS NOT NULL"
                            " ORDER BY id DESC LIMIT 1", (mail_from.lower(),)).fetchone()
    best = []
    for c in conn.execute("SELECT id, name, short_name, email, website, postcode, phone, relation_type FROM customers"
                          " WHERE IFNULL(active, 1) = 1"):
        if OWN_NAME.search(c["name"] or ""):
            continue   # onszelf (De Vreugd Productietechniek); andere "De Vreugd"-bedrijven (Transport) zijn wél leverancier
        score, why = 0.0, []
        nk = name_key(c["name"])
        full = _norm(c["name"])
        if len(full) >= 8 and full in tnorm and full != nk:
            score += 4
            why.append("volledige naam op de factuur")   # bijv. "Fabory Nederland BV" letterlijk
        elif len(nk) >= 4 and nk in tkey:
            score += 3
            why.append("naam op de factuur" + (" (kop)" if nk in head_key else ""))
        elif c["short_name"] and len(name_key(c["short_name"])) >= 5 and name_key(c["short_name"]) in tkey:
            score += 2
            why.append("verkorte naam op de factuur")
        doms = {d for d in (_domain(c["email"]), _domain(c["website"])) if d}
        if mdom and mdom in doms:
            score += 3
            why.append("e-maildomein afzender")
        elif mcore and _name_has_core(c["name"], mcore):
            lvl = _name_has_core(c["name"], mcore)
            score += 3 if lvl == 2 else 2
            why.append("e-maildomein afzender past bij de naam" if lvl == 2 else "e-maildomein afzender past bij de afkorting")
        tl = max([_name_has_core(c["name"], tc) for tc in tcores] or [0])
        if not (doms & tdom) and tl:
            score += 1.5 if tl == 2 else 1
            long_core = tl == 2 and any(len(tc) >= 8 and _name_has_core(c["name"], tc) == 2 for tc in tcores)
            why.append("website op de factuur is de naam" if long_core else "website op de factuur past bij de naam")
        if hkey and len(nk) >= 5 and nk in hkey:
            score += 3
            why.append("naam afzender van de mail")
        if doms & tdom:
            score += 2
            why.append("website/e-mail op de factuur")
        pc = re.sub(r"\s", "", c["postcode"] or "").upper()
        if len(pc) == 6 and pc in tpc:
            score += 2
            why.append("postcode")
        ph = _digits_phone(c["phone"])
        if ph and ph in tph:
            score += 2
            why.append("telefoonnummer")
        if prev and prev["supplier_id"] == c["id"]:
            score += 4
            why.append("eerdere factuur van dit e-mailadres")
        if not score:
            continue
        if c["relation_type"] in ("leverancier", "beide"):
            score += 0.5
        elif c["relation_type"] in ("klant", "prospect"):
            score -= 1   # een factuur komt van een leverancier
        if any(_name_has_core(c["name"], cc) == 2 for cc in ({mcore} | tcores) if cc):
            score += 0.7   # naam begint met het domein (bmn-bv.nl -> "BMN ..."): voorrang bij dubbele relaties
        strong = len([w for w in why if not w.startswith("verkorte")]) >= 2 or "e-maildomein afzender" in why \
            or "e-maildomein afzender past bij de naam" in why or "website op de factuur is de naam" in why \
            or ("naam afzender van de mail" in why and len(nk) >= 8) \
            or "eerdere factuur van dit e-mailadres" in why or "volledige naam op de factuur" in why \
            or (any(w.startswith("naam op de factuur") for w in why) and len(nk) >= 8)
        best.append((score, strong, c["id"], c["name"], why))
    if not best:
        return None
    if len(best) > 1:
        # bij gelijke stand (bijv. dubbele relatie uit Komdex): de relatie die al eerder facturen had iets voorrang
        counts = {r["supplier_id"]: r["n"] for r in conn.execute(
            f"SELECT supplier_id, COUNT(*) AS n FROM invoices WHERE supplier_id IN ({','.join('?' * len(best))}) GROUP BY supplier_id",
            [b[2] for b in best])}
        best = [(b[0] + (0.6 if counts.get(b[2]) else 0), b[1], b[2], b[3], b[4]) for b in best]
    best.sort(key=lambda b: -b[0])
    top = best[0]
    if not top[1]:
        return None
    if len(best) > 1 and best[1][0] >= top[0] - 0.5 and top[0] < 5:
        return None   # twijfel tussen twee relaties: niet gokken
    return top[2], top[3], top[4]


# ------------------------------------------------------------------ opslaan (ook buiten een request)

def _upload_dir(app=None):
    d = (app or current_app).config["UPLOAD_DIR"]
    os.makedirs(d, exist_ok=True)
    return d


def _store_file(conn, upload_dir, invoice_id, data, filename, user_id=None, kind="invoice", mime="application/pdf"):
    sub = now_utc().strftime("%Y%m")
    os.makedirs(os.path.join(upload_dir, sub), exist_ok=True)
    ext = (os.path.splitext(filename or "")[1].lower() or ".pdf")[:10]
    if not re.match(r"^\.[a-z0-9]{1,9}$", ext):
        ext = ".bin"
    rel = f"{sub}/{uuid.uuid4().hex}{ext}"
    with open(os.path.join(upload_dir, rel), "wb") as fh:
        fh.write(data)
    cur = conn.execute(
        "INSERT INTO files (entity, entity_id, kind, filename, stored_name, mime, size, caption, created_by, created_at)"
        " VALUES ('invoice',?,?,?,?,?,?,?,?,?)",
        (invoice_id, kind, filename, rel, mime or "application/octet-stream", len(data), None, user_id, now_iso()))
    return cur.lastrowid


def invoice_score(x, filename=""):
    """Hoe erg lijkt een PDF op een factuur (en niet op algemene voorwaarden, een pakbon of een brochure)?"""
    n = (filename or "").lower()
    sc = 0
    sc += 3 if x.get("invoice_no") else 0
    sc += 3 if x.get("amount_incl") is not None else 0
    sc += 1 if x.get("amount_excl") is not None else 0
    sc += 1 if x.get("invoice_date") else 0
    sc += 1 if x.get("erp_ref") else 0
    if re.search(r"factuur|invoice|rechnung|faktura|nota", n):
        sc += 3
    if re.search(r"voorwaarden|conditions|terms|agb|bedingungen|leveringscond|privacy|brochure|catalog|pakbon|packing|delivery\s*note|offerte|quotation", n):
        sc -= 6
    txt = (x.get("text") or "")[:3000].lower()
    if re.search(r"algemene\s+(verkoop|leverings)?\s*voorwaarden|general\s+terms|allgemeine\s+geschäftsbedingungen", txt) and not x.get("invoice_no"):
        sc -= 4
    if re.search(r"\b(factuur|invoice|rechnung)\b", txt):
        sc += 1
    return sc


def log(conn, invoice_id, text, user_id=None):
    conn.execute("INSERT INTO invoice_log (invoice_id, user_id, action, created_at) VALUES (?,?,?,?)",
                 (invoice_id, user_id, text, now_iso()))


REMINDER_RE = re.compile(r"(?<![a-z])(?:\d+\s*(?:e|ste|de)\s*)?(?:betalings?herinnering|herinnering|aanmaning|sommatie|ingebrekestelling"
                         r"|payment\s*reminder|reminder|overdue\s*(?:invoice|notice)|zahlungserinnerung|mahnung|rappel|relance)(?![a-z])", re.I)


def is_reminder_doc(subject, text):
    """Betalingsherinnering van een leverancier (geen nieuwe factuur): op het onderwerp van de mail, of in de kop van de PDF."""
    if REMINDER_RE.search(_FWD_SUBJ.sub("", subject or "")):
        return True
    head = "\n".join((text or "").splitlines()[:30])
    return bool(re.search(r"^\s*(?:\d+\s*(?:e|ste|de)\s*)?(?:betalings?herinnering|herinnering|aanmaning|sommatie|payment reminder|reminder"
                          r"|zahlungserinnerung|mahnung)\b", head, re.I | re.M)
                or re.search(r"betalingsherinnering|(?:de|uw)\s*betaling\s*van\s*(?:bijgesloten|onderstaande)\s*factu|nog\s*niet\s*(?:hebben\s*)?ontvangen", text or "", re.I))


def create_invoice(conn, upload_dir, data, filename, source="upload", user_id=None, mail=None, extra=None, x=None):
    """Maakt een factuurkaart van een PDF (bij mail: één kaart per mail, de overige bestanden als bijlage).
    extra = [(naam, bytes, mime), ...]. Geeft (id, nieuw?) terug; dubbele PDF's worden herkend."""
    sha = hashlib.sha256(data).hexdigest()
    dup = conn.execute("SELECT id FROM invoices WHERE sha256 = ?", (sha,)).fetchone()
    if dup:
        return dup["id"], False
    x = x or extract(data)
    mail = mail or {}
    supplier = None
    if mail.get("from_addr") and _own_addr(mail["from_addr"]):
        supplier = None   # van een collega (niet herkend als doorgestuurd): naam uit de factuur halen
    elif mail.get("from_addr") and not _domain(mail["from_addr"]):
        supplier = mail.get("from_name") or None   # gedeeld afzenderadres (facturatieplatform): naam uit de mail, niet de vorige factuur
    elif mail.get("from_addr"):
        prev = conn.execute("SELECT supplier FROM invoices WHERE mail_from = ? AND IFNULL(supplier,'') <> ''"
                            " ORDER BY id DESC LIMIT 1", (mail["from_addr"],)).fetchone()
        supplier = prev["supplier"] if prev else (mail.get("from_name") or None)
    if _bad_supplier(supplier):
        supplier = None
    supplier = supplier or x["supplier_guess"]
    m = match_supplier(conn, x["text"], mail.get("from_addr"), hint=mail.get("from_name"))
    supplier_id = supplier_match = None
    if m:
        supplier_id, supplier, why = m
        supplier_match = ", ".join(why)
        try:
            from .leren import apply as learned_apply
            learned_apply(conn, supplier_id, data, x)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    reminder = is_reminder_doc(mail.get("subject"), x.get("text"))
    original = None
    if x["invoice_no"] and supplier:
        same = conn.execute("SELECT id FROM invoices WHERE invoice_no = ? AND supplier = ? AND IFNULL(is_reminder, 0) = 0 ORDER BY id",
                            (x["invoice_no"], supplier)).fetchone()
        if same and not reminder:
            return same["id"], False
        original = same["id"] if same else None
        if reminder and conn.execute("SELECT 1 FROM invoices WHERE invoice_no = ? AND supplier = ? AND is_reminder = 1 AND reminder_done_at IS NULL",
                                     (x["invoice_no"], supplier)).fetchone():
            pass   # al een open herinnering voor deze factuur: toch als nieuwe herinnering bewaren (bijv. 2e herinnering)
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO invoices (status, supplier, invoice_no, invoice_date, due_date, amount_incl, amount_excl, erp_ref, source,"
        " mail_id, mail_from, mail_subject, received_at, sha256, created_by, created_at, updated_at)"
        " VALUES ('nieuw',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (supplier, x["invoice_no"], x["invoice_date"], x["due_date"], x["amount_incl"], x["amount_excl"], x["erp_ref"], source,
         mail.get("key"), mail.get("from_addr"), mail.get("subject"), mail.get("received") or now, sha, user_id, now, now))
    iid = cur.lastrowid
    if reminder:
        conn.execute("UPDATE invoices SET is_reminder = 1, reminder_of = ?, erp_ref = NULL WHERE id = ?", (original, iid))
    if supplier_id:
        conn.execute("UPDATE invoices SET supplier_id = ?, supplier_match = ? WHERE id = ?", (supplier_id, supplier_match, iid))
    if mail.get("conv"):
        conn.execute("UPDATE invoices SET mail_conv = ? WHERE id = ?", (mail["conv"], iid))
    if mail.get("fwd_by"):
        conn.execute("UPDATE invoices SET mail_fwd_by = ? WHERE id = ?", (mail["fwd_by"], iid))
    fid = _store_file(conn, upload_dir, iid, data, safe_filename(filename) or "factuur.pdf", user_id)
    conn.execute("UPDATE invoices SET file_id = ? WHERE id = ?", (fid, iid))
    for ename, edata, emime in (extra or []):
        _store_file(conn, upload_dir, iid, edata, safe_filename(ename) or "bijlage", user_id, kind="attachment", mime=emime)
    if source == "mail":
        log(conn, iid, (f"Binnengekomen per mail, doorgestuurd door {mail.get('fwd_name') or mail.get('fwd_by')}; oorspronkelijk van "
                        if mail.get("fwd_by") else "Binnengekomen per mail van ")
                       + f"{mail.get('from_name') or mail.get('from_addr') or 'onbekend'}"
                       f" ({mail.get('subject') or 'geen onderwerp'})"
                       + (f"; {len(extra)} andere bijlage(n) bij deze kaart: " + ", ".join(e[0] for e in extra) if extra else ""))
    else:
        log(conn, iid, "Geüpload", user_id)
    if reminder:
        log(conn, iid, "Herkend als betalingsherinnering van de leverancier" + (" (bij een factuur die al in WorkPortal staat)" if original else "")
            + ": staat bij Herinneringen")
    labels = {"invoice_no": "factuurnummer", "invoice_date": "factuurdatum", "due_date": "vervaldatum",
              "amount_excl": "bedrag excl.", "amount_incl": "bedrag incl.", "erp_ref": "inkoopnummer"}
    found = [k for k in labels if x.get(k)]
    if found:
        log(conn, iid, "Gegevens automatisch uitgelezen: " + ", ".join(
            labels[k] + (" (niet op de factuur: factuurdatum + 30 dagen)" if k == "due_date" and x.get("due_assumed") else "") for k in found))
    if x.get("learned"):
        log(conn, iid, "Uitgelezen met wat eerder is geleerd van deze leverancier: " + ", ".join(labels[k] for k in x["learned"] if k in labels))
    if supplier_id:
        log(conn, iid, f"Leverancier herkend uit de relaties: {supplier} (op {supplier_match})")
    conn.commit()
    return iid, True


def merge_mail_cards(conn, user_id=None):
    """Kaarten die uit dezelfde mail komen (van vóór 'één kaart per mail') samenvoegen: de kaart die het meest op een
    factuur lijkt blijft, de andere bestanden (bijv. algemene voorwaarden) worden bijlagen. Alleen kaarten die nog
    'nieuw' zijn en waar niemand iets bij heeft gezet."""
    rows = conn.execute("SELECT i.*, f.filename AS fname FROM invoices i LEFT JOIN files f ON f.id = i.file_id"
                        " WHERE i.source = 'mail' AND i.mail_id LIKE '%:%'").fetchall()
    groups = {}
    for r in rows:
        groups.setdefault(r["mail_id"].split(":")[0], []).append(r)
    merged = 0
    for mid, cards in groups.items():
        if len(cards) < 2:
            continue
        cards.sort(key=lambda r: (-invoice_score(dict(r), r["fname"] or ""), r["id"]))
        best = cards[0]
        for r in cards[1:]:
            busy = r["status"] != "nieuw" or r["question_to"] or conn.execute(
                "SELECT 1 FROM invoice_notes WHERE invoice_id = ? LIMIT 1", (r["id"],)).fetchone()
            if busy:
                continue
            conn.execute("UPDATE files SET entity_id = ?, kind = 'attachment' WHERE entity = 'invoice' AND entity_id = ?",
                         (best["id"], r["id"]))
            conn.execute("DELETE FROM invoices WHERE id = ?", (r["id"],))
            log(conn, best["id"], f"Samengevoegd: '{r['fname'] or 'bestand'}' uit dezelfde mail is nu een bijlage van deze kaart", user_id)
            merged += 1
        conn.execute("UPDATE invoices SET mail_id = ? WHERE id = ?", (mid, best["id"]))
    if merged:
        conn.commit()
    return merged


def _bad_supplier(v):
    v = (v or "").strip()
    return len(re.sub(r"[^A-Za-z]", "", v)) < 3 or bool(re.match(r"^(invoice|factuur|rechnung|faktura|creditnota|credit\s*note)\b", v, re.I))


def _fix_forward(conn, iid, r):
    """Oudere kaart van een door een collega doorgestuurde mail: de leverancier uit de doorgestuurde mail halen."""
    if not mail_configured():
        return False
    import requests
    from .mail import _graph_token
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    try:
        rb = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{r['mail_id'].split(':')[0]}?$select=body",
                          headers={"Authorization": f"Bearer {_graph_token()}", "Prefer": 'outlook.body-content-type="text"'}, timeout=30)
        fs = forwarded_sender((rb.json().get("body") or {}).get("content") or "") if rb.status_code < 400 else None
    except Exception:  # noqa: BLE001
        return False
    if not fs:
        return False
    conn.execute("UPDATE invoices SET mail_fwd_by = ?, mail_from = ? WHERE id = ?", (r["mail_from"], fs[0], iid))
    log(conn, iid, f"Doorgestuurde mail herkend: leverancier {fs[1] or ''} <{fs[0]}> (doorgestuurd door {r['mail_from']})")
    conn.commit()
    return True


def reread(conn, upload_dir, iid, overwrite=False, user_id=None):
    """Factuur opnieuw uitlezen (na verbeteringen in het uitlezen). overwrite=False: alleen lege velden aanvullen.
    De leverancier wordt gekoppeld aan de relaties als die herkend wordt en er nog geen koppeling is (of bij overwrite)."""
    r = conn.execute("SELECT i.*, f.stored_name FROM invoices i LEFT JOIN files f ON f.id = i.file_id WHERE i.id = ?", (iid,)).fetchone()
    if not r or not r["stored_name"]:
        return []
    if r["source"] == "mail" and r["mail_id"] and not r["mail_fwd_by"] and _own_addr(r["mail_from"]):
        if _fix_forward(conn, iid, r):
            r = conn.execute("SELECT i.*, f.stored_name FROM invoices i LEFT JOIN files f ON f.id = i.file_id WHERE i.id = ?", (iid,)).fetchone()
            overwrite = True
    from .util import file_path
    try:
        with open(file_path(r), "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    x = extract(data)
    # wat iemand zelf heeft aangepast blijft staan; de rest (automatisch uitgelezen) mag vervangen worden
    labels = {"invoice_no": "factuurnummer", "invoice_date": "factuurdatum", "due_date": "vervaldatum",
              "amount_incl": "bedrag incl.", "amount_excl": "bedrag excl.", "erp_ref": ("inkoopnummer", "inkooporder ERP")}
    manual = " ".join(l["action"] for l in conn.execute(
        "SELECT action FROM invoice_log WHERE invoice_id = ? AND action LIKE 'Gegevens aangepast:%'", (iid,)))
    upd = {}
    if overwrite or not r["supplier_id"]:
        m = match_supplier(conn, x["text"], r["mail_from"], hint=None if r["supplier_id"] else r["supplier"])
        if m and m[0] != r["supplier_id"]:
            upd.update(supplier_id=m[0], supplier=m[1], supplier_match=", ".join(m[2]))
        elif not m and overwrite and r["supplier_id"] and (r["supplier_match"] or "") == "eerdere factuur van dit e-mailadres":
            # alleen gekoppeld omdat een ander bedrijf eerder via hetzelfde (gedeelde) adres mailde: loskoppelen
            upd.update(supplier_id=None, supplier=x["supplier_guess"] or None, supplier_match=None)
        elif not m and not r["supplier_id"] and x["supplier_guess"] and _bad_supplier(r["supplier"]):
            upd["supplier"] = x["supplier_guess"]   # bijv. "Invoice ." vervangen door de naam uit de kop
    sid = upd["supplier_id"] if "supplier_id" in upd else r["supplier_id"]
    if sid and not r["is_reminder"]:
        try:
            from .leren import apply as learned_apply
            learned_apply(conn, sid, data, x)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    for k in ("invoice_no", "invoice_date", "due_date", "amount_incl", "amount_excl", "erp_ref"):
        lab = labels[k] if isinstance(labels[k], tuple) else (labels[k],)
        by_hand = any(l in manual for l in lab)
        if x.get(k) is not None and (overwrite or r[k] in (None, "") or not by_hand) and x[k] != r[k]:
            upd[k] = x[k]
    if upd:
        conn.execute("UPDATE invoices SET " + ", ".join(f"{k} = ?" for k in upd) + ", updated_at = ? WHERE id = ?",
                     list(upd.values()) + [now_iso(), iid])
        names = {"invoice_no": "factuurnummer", "invoice_date": "factuurdatum", "due_date": "vervaldatum", "amount_incl": "bedrag incl.",
                 "amount_excl": "bedrag excl.", "erp_ref": "inkoopnummer", "supplier": "leverancier"}
        log(conn, iid, "Opnieuw uitgelezen: " + ", ".join(names[k] for k in upd if k in names)
            + (f" (leverancier uit de relaties, op {upd['supplier_match']})" if upd.get("supplier_match") else "")
            + (" (koppeling via gedeeld afzenderadres losgemaakt)" if "supplier_id" in upd and not upd["supplier_id"] else "")
            + (" – met wat eerder is geleerd van deze leverancier" if x.get("learned") else ""), user_id)
        conn.commit()
    return [k for k in upd if k not in ("supplier_match", "supplier_id")]


# ------------------------------------------------------------------ mailbox (Microsoft Graph, alleen lezen)

def _setting(conn, key, default=None):
    r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return r["value"] if r and r["value"] not in (None, "") else default


def _set(conn, key, value):
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def mail_configured():
    return all(os.environ.get(k) for k in ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET"))


def poll_mailbox(conn, upload_dir):
    """Haalt nieuwe PDF-bijlagen op uit de factuurmailbox. Wijzigt niets in de mailbox. Geeft (nieuw, melding)."""
    if not _poll_lock.acquire(blocking=False):
        return 0, "Ophalen loopt al."
    try:
        return _poll(conn, upload_dir)
    finally:
        _poll_lock.release()


MAIL_TAG = re.compile(r"\[WP-F(\d+)\]")


def _reply_text(t):
    """Alleen het nieuwe deel van een reactie (zonder het geciteerde bericht eronder)."""
    t = (t or "").replace("\r\n", "\n")
    cut = re.search(r"^\s*(?:-{2,}\s*(?:Oorspronkelijk|Original|Ursprüngliche)|Van:\s|From:\s|Von:\s|Op .{5,80} schreef|On .{5,80} wrote|>)",
                    t, re.I | re.M)
    if cut:
        t = t[:cut.start()]
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _store_reply(conn, upload_dir, box, headers, m, frm, iid):
    """Reactie van de leverancier op een mail vanaf de factuurkaart: als bericht in het gesprek, bijlagen bij de kaart."""
    import json
    import requests
    mid = m["id"]
    body = ""
    rb = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{mid}?$select=uniqueBody,body,toRecipients,ccRecipients",
                      headers=dict(headers, Prefer='outlook.body-content-type="text"'), timeout=30)
    if rb.status_code < 400:
        js = rb.json()
        body = _reply_text((js.get("uniqueBody") or {}).get("content") or (js.get("body") or {}).get("content") or "")
    rcpt = {"to": [], "cc": []}
    if rb.status_code < 400:
        for k, fld in (("to", "toRecipients"), ("cc", "ccRecipients")):
            rcpt[k] = [((x.get("emailAddress") or {}).get("address") or "").lower() for x in (js.get(fld) or [])]
            rcpt[k] = [a for a in rcpt[k] if a]
    names = []
    if m.get("hasAttachments"):
        ar = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{mid}/attachments", headers=headers, timeout=60)
        if ar.status_code < 400:
            for a in ar.json().get("value", []):
                if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or a.get("isInline"):
                    continue
                data = base64.b64decode(a.get("contentBytes") or "")
                if data:
                    _store_file(conn, upload_dir, iid, data, safe_filename(a.get("name") or "bijlage"), None, kind="attachment",
                                mime=a.get("contentType") or "application/octet-stream")
                    names.append(a.get("name") or "bijlage")
    meta = {"from": (frm.get("address") or "").lower(), "from_name": frm.get("name") or "", "subject": m.get("subject") or "",
            "files": names, "msg_id": mid, "to": rcpt["to"], "cc": rcpt["cc"]}
    who = frm.get("name") or frm.get("address") or "leverancier"
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, created_at, mail_meta) VALUES (?,?,?,?,?)",
                 (iid, "mail_in", body or "(geen tekst)", (m.get("receivedDateTime") or now_iso()).replace("Z", "+00:00")[:25],
                  json.dumps(meta, ensure_ascii=False)))
    log(conn, iid, f"Reactie per mail van {who}" + (f" met {len(names)} bijlage(n)" if names else ""))
    try:
        apply_categories(conn, iid, box)   # antwoord binnen: categorie 'vraag' eraf
    except Exception as exc:  # noqa: BLE001
        print(f"[WorkPortal] Categorie na reactie mislukt: {exc}", flush=True)
    # wie de mail verstuurde krijgt een melding
    last = conn.execute("SELECT created_by FROM invoice_notes WHERE invoice_id = ? AND kind = 'mail_uit' AND created_by IS NOT NULL"
                        " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    inv = conn.execute("SELECT supplier, invoice_no FROM invoices WHERE id = ?", (iid,)).fetchone()
    if last:
        try:
            from .notify import notify_user
            notify_user(conn, last["created_by"], f"Reactie van {who}",
                        f"Op je mail over factuur {inv['supplier'] or ''} {inv['invoice_no'] or ''}".strip() + ": " + (body[:140] or "(bijlage)"),
                        url=f"/inkoopfacturen/{iid}#extern", email=False)
        except Exception as exc:  # pragma: no cover
            print(f"[WorkPortal] Melding reactie leverancier mislukt: {exc}", flush=True)


def _graph_get(url, **kw):
    from .mail import graph_retry
    return graph_retry("GET", url, **kw)


def _poll(conn, upload_dir):
    import requests
    try:
        merge_mail_cards(conn)
    except Exception as exc:  # noqa: BLE001
        print(f"[WorkPortal] Samenvoegen kaarten mislukt: {exc}", flush=True)
    from .mail import _graph_token
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    since = _setting(conn, "cred_since")
    if not since:
        since = (now_utc() - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _set(conn, "cred_since", since)
    headers = {"Authorization": f"Bearer {_graph_token()}"}
    refreshed = False
    url = (f"https://graph.microsoft.com/v1.0/users/{box}/mailFolders/inbox/messages"
           f"?$filter=receivedDateTime ge {since}"
           f"&$select=id,subject,from,receivedDateTime,hasAttachments,conversationId&$orderby=receivedDateTime asc&$top=50")
    new = 0
    pages = 0
    while url and pages < 10:
        pages += 1
        from .mail import graph_retry, graph_error_text, GRAPH_TRANSIENT
        r = graph_retry("GET", url, headers=headers, timeout=30)
        if r.status_code in (401, 403) and not refreshed:
            # net een recht toegevoegd in Entra? Het bewaarde token kent dat nog niet: één keer een nieuw token halen
            refreshed = True
            headers = {"Authorization": f"Bearer {_graph_token(force=True)}"}
            pages -= 1
            continue
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message") or r.text[:200]
            except ValueError:
                msg = r.text[:200]
            if r.status_code in GRAPH_TRANSIENT:
                raise RuntimeError(f"Mailbox {box} lezen: " + graph_error_text(r.status_code))
            raise RuntimeError(f"Mailbox {box} lezen mislukt ({r.status_code}): {msg}" + _mail_hint(r.status_code, box))
        js = r.json()
        for m in js.get("value", []):
            mid = m["id"]
            if conn.execute("SELECT 1 FROM invoice_mail_seen WHERE message_id = ?", (mid,)).fetchone():
                continue
            frm = (m.get("from") or {}).get("emailAddress") or {}
            tag = MAIL_TAG.search(m.get("subject") or "")
            target = int(tag.group(1)) if tag and conn.execute("SELECT 1 FROM invoices WHERE id = ?", (int(tag.group(1)),)).fetchone() else None
            if not target and m.get("conversationId"):
                # antwoord in de mailwisseling van een factuur waarop wij vanaf de kaart hebben gereageerd
                hit = conn.execute("SELECT i.id FROM invoices i WHERE i.mail_conv = ? AND EXISTS (SELECT 1 FROM invoice_notes n"
                                   " WHERE n.invoice_id = i.id AND n.kind = 'mail_uit') ORDER BY i.id DESC LIMIT 1",
                                   (m["conversationId"],)).fetchone()
                target = hit["id"] if hit else None
            if target:
                _store_reply(conn, upload_dir, box, headers, m, frm, target)
                conn.execute("INSERT OR IGNORE INTO invoice_mail_seen (message_id, received_at) VALUES (?,?)",
                             (mid, m.get("receivedDateTime")))
                conn.commit()
                continue
            if not m.get("hasAttachments"):
                conn.execute("INSERT OR IGNORE INTO invoice_mail_seen (message_id, received_at) VALUES (?,?)",
                             (mid, m.get("receivedDateTime")))
                conn.commit()
                continue
            ar = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{mid}/attachments",
                              headers=headers, timeout=60)
            if ar.status_code >= 400:
                from .mail import graph_error_text
                raise RuntimeError("Bijlagen lezen: " + graph_error_text(ar.status_code, "mislukt"))
            # één kaart per mail: de PDF die het meest op een factuur lijkt is de factuur, de rest zijn bijlagen
            files = []
            for a in ar.json().get("value", []):
                if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or a.get("isInline"):
                    continue
                data = base64.b64decode(a.get("contentBytes") or "")
                if not data:
                    continue
                name = a.get("name") or "bijlage"
                files.append((name, data, (a.get("contentType") or "application/octet-stream")))
            pdfs = [f for f in files if f[1].startswith(b"%PDF")]
            if pdfs:
                scored = []
                for f in pdfs:
                    fx = extract(f[1])
                    scored.append((invoice_score(fx, f[0]), f, fx))
                scored.sort(key=lambda t: -t[0])
                main, mx = scored[0][1], scored[0][2]
                extra = [f for f in files if f is not main]
                received = (m.get("receivedDateTime") or "").replace("Z", "+00:00")
                maildata = {"key": mid, "conv": m.get("conversationId"), "from_addr": (frm.get("address") or "").lower(),
                            "from_name": frm.get("name"), "subject": m.get("subject"), "received": received or None}
                if _own_addr(maildata["from_addr"]) or _FWD_SUBJ.match(m.get("subject") or ""):
                    # door een collega doorgestuurd: de leverancier staat in de doorgestuurde mail
                    try:
                        rb = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{mid}?$select=body",
                                          headers=dict(headers, Prefer='outlook.body-content-type="text"'), timeout=30)
                        fs = forwarded_sender((rb.json().get("body") or {}).get("content") or "") if rb.status_code < 400 else None
                    except Exception:  # noqa: BLE001
                        fs = None
                    if fs:
                        maildata.update(fwd_by=maildata["from_addr"], fwd_name=maildata["from_name"],
                                        from_addr=fs[0], from_name=fs[1] or fs[0])
                new_iid, created = create_invoice(conn, upload_dir, main[1], main[0], source="mail", x=mx, extra=extra, mail=maildata)
                new += 1 if created else 0
                if created and conn.execute("SELECT is_reminder FROM invoices WHERE id = ?", (new_iid,)).fetchone()["is_reminder"]:
                    move_reminder_mail(conn, new_iid)
            conn.execute("INSERT OR IGNORE INTO invoice_mail_seen (message_id, received_at) VALUES (?,?)",
                         (mid, m.get("receivedDateTime")))
            conn.commit()
        url = js.get("@odata.nextLink")
    try:
        sync_categories(conn, box, headers)
    except Exception as exc:  # noqa: BLE001 - categorieën zijn bijzaak, het ophalen zelf is gelukt
        print(f"[WorkPortal] Outlook-categorieën uitlezen mislukt: {exc}", flush=True)
    return new, None


# Outlook-kleuren van categorieën (Graph: preset0 .. preset24)
CAT_PRESETS = {   # zoals de nieuwe Outlook ze toont (de Graph-namen wijken daar soms van af)
    "preset0": "#E74C3C", "preset1": "#F7630C", "preset2": "#F08C2E", "preset3": "#E6B800", "preset4": "#4CAF50",
    "preset5": "#1ABC9C", "preset6": "#8A9A2B", "preset7": "#33B5E5", "preset8": "#9B59B6", "preset9": "#C2185B",
    "preset10": "#9AA0A6", "preset11": "#4A6378", "preset12": "#9E9E9E", "preset13": "#616161", "preset14": "#212121",
    "preset15": "#A93226", "preset16": "#C0580A", "preset17": "#6D3B1F", "preset18": "#B7950B", "preset19": "#2E7D32",
    "preset20": "#117864", "preset21": "#5F6B1E", "preset22": "#1E3A8A", "preset23": "#5B2C6F", "preset24": "#B0559A",
}


def category_colors(conn):
    """{categorienaam: hexkleur} uit de bewaarde categorielijst van de mailbox (leeg als die niet gelezen kon worden)."""
    import json
    try:
        raw = json.loads(_setting(conn, "cred_cat_colors", "") or "{}")
    except ValueError:
        raw = {}
    return {k: CAT_PRESETS.get(v, "#8A90A6") for k, v in raw.items()}


def sync_categories(conn, box, headers):
    """Outlook-categorieën uitlezen (alleen lezen): de categorielijst met kleuren van de mailbox (recht MailboxSettings.Read,
    hooguit 1x per uur) en de categorieën van de factuurmails van openstaande en recente facturen (recht Mail.Read)."""
    import json
    import requests
    last = _setting(conn, "cred_cat_at", "")
    if not last or _setting(conn, "cred_cat_err", "") or (now_utc() - datetime.fromisoformat(last)).total_seconds() > 3600:
        r = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/outlook/masterCategories", headers=headers, timeout=30)
        if r.status_code == 403:   # recht net toegevoegd: met een vers token nog eens
            from .mail import _graph_token
            headers = {"Authorization": f"Bearer {_graph_token(force=True)}"}
            r = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/outlook/masterCategories", headers=headers, timeout=30)
        if r.status_code < 400:
            _set(conn, "cred_cat_colors", json.dumps({c.get("displayName"): c.get("color") for c in r.json().get("value", [])
                                                      if c.get("displayName")}, ensure_ascii=False))
            _set(conn, "cred_cat_err", "")
        else:
            _set(conn, "cred_cat_err", f"categorielijst niet leesbaar ({r.status_code}); recht MailboxSettings.Read nodig voor de kleuren")
        _set(conn, "cred_cat_at", now_iso())
    rows = conn.execute("SELECT id, mail_id, mail_categories FROM invoices WHERE source = 'mail' AND mail_id IS NOT NULL"
                        " AND (status NOT IN ('snelstart', 'afgewezen') OR updated_at >= ?) ORDER BY id DESC LIMIT 300",
                        ((now_utc() - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),)).fetchall()
    for i in range(0, len(rows), 20):
        part = rows[i:i + 20]
        reqs = [{"id": str(r["id"]), "method": "GET",
                 "url": f"/users/{box}/messages/{(r['mail_id'] or '').split(':')[0]}?$select=categories"} for r in part]
        br = requests.post("https://graph.microsoft.com/v1.0/$batch", json={"requests": reqs}, headers=headers, timeout=40)
        if br.status_code >= 400:
            return
        cur = {str(r["id"]): r["mail_categories"] for r in part}
        for res in br.json().get("responses", []):
            if res.get("status", 500) >= 400:
                continue
            val = json.dumps((res.get("body") or {}).get("categories") or [], ensure_ascii=False)
            if cur.get(res.get("id")) != val:
                conn.execute("UPDATE invoices SET mail_categories = ? WHERE id = ?", (val, int(res["id"])))
                try:
                    adopt_categories(conn, int(res["id"]), json.loads(val), box)
                except Exception as exc:  # noqa: BLE001
                    print(f"[WorkPortal] Status uit Outlook overnemen mislukt (factuur {res.get('id')}): {exc}", flush=True)
        conn.commit()


def adopt_categories(conn, iid, cats, box):
    """Iemand heeft in Outlook een statuscategorie op de factuurmail gezet: die status in WorkPortal overnemen, zodat
    WorkPortal en de mail gelijk lopen. (Weghalen in Outlook zet de status niet terug; terugzetten gaat in WorkPortal.)"""
    cmap = category_map(conn)
    if not cmap or not cats:
        return
    r = conn.execute("SELECT * FROM invoices WHERE id = ?", (iid,)).fetchone()
    if not r or r["status"] == "afgewezen" or r["ext_question"]:
        return   # bij een open vraag aan de leverancier geen status overnemen (komt bij de volgende wijziging in Outlook)
    now = now_iso()
    done = []
    if cmap.get("afgewezen") in cats and r["status"] != "snelstart":
        conn.execute("UPDATE invoices SET status='afgewezen', rejected_at=?, reject_reason=?, question_to=NULL, updated_at=? WHERE id=?",
                     (now, "Afgewezen via de Outlook-categorie", now, iid))
        log(conn, iid, "Status overgenomen uit Outlook: Afgewezen")
        conn.commit()
        apply_categories(conn, iid, box)
        return
    route, ss = r["route"], bool(r["snelstart_at"])
    if not route and cmap.get("komdex") in cats:
        route = "komdex"
        done.append(STATUS["erp"])
    elif not route and cmap.get("buiten") in cats:
        route = "buiten"
        done.append(STATUS["buiten"])
    if not ss and cmap.get("snelstart") in cats:
        ss = True
        done.append("Verwerkt in SnelStart")
        conn.execute("UPDATE invoices SET snelstart_at = ? WHERE id = ?", (now, iid))
    if not done:
        return
    if route != r["route"]:
        conn.execute("UPDATE invoices SET erp_at = ? WHERE id = ?", (now, iid))
    new = ("snelstart" if ss else ("erp" if route == "komdex" else "buiten")) if route else ("ss_eerst" if ss else "nieuw")
    conn.execute("UPDATE invoices SET status = ?, route = ?, updated_at = ? WHERE id = ?", (new, route, now, iid))
    log(conn, iid, "Status overgenomen uit Outlook: " + ", ".join(done) + f" → {STATUS[new]}")
    conn.commit()
    if new == "snelstart" and r["status"] != "snelstart":
        _ask_archive(conn, iid, None)
    apply_categories(conn, iid, box)   # bijv. een dubbele (Komdex én buiten Komdex) rechtzetten


def _mail_hint(status, box):
    """Uitleg bij een geweigerde mailbox: ontbreekt het recht, of houdt Exchange de mailbox tegen?"""
    if status not in (401, 403):
        return ""
    from .mail import graph_roles
    roles = graph_roles()
    have = ", ".join(roles) or "geen"
    if not ({"Mail.Read", "Mail.ReadWrite", "Mail.ReadBasic.All"} & set(roles)):
        return (f" — Oorzaak: de app-registratie heeft het toepassingsrecht Mail.Read nog niet (of zonder beheerderstoestemming)."
                f" Nu aanwezig: {have}. Voeg in Entra bij de app-registratie onder API-machtigingen > Microsoft Graph >"
                f" Toepassingsmachtigingen 'Mail.Read' toe en klik op 'Beheerderstoestemming verlenen'.")
    return (f" — Mail.Read is aanwezig, maar Exchange weigert de mailbox {box}. Waarschijnlijk staat er een ApplicationAccessPolicy"
            f" waarin {box} niet is opgenomen: voeg de mailbox toe aan de toegestane groep (zie README, Inkoopfacturen)."
            f" Wijzigingen in Exchange kunnen tot een uur duren.")


def scheduled_poll(conn, app, state):
    """Vanuit de planner: elke 5 minuten de mailbox, als dat aanstaat."""
    try:
        mark_existing_reminders(conn)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    if _setting(conn, "cred_mail_on", "0") != "1" or not mail_configured():
        return
    t = now_utc().timestamp()
    if t - state.get("cred_poll", 0) < POLL_SECONDS:
        return
    state["cred_poll"] = t
    try:
        n, _ = poll_mailbox(conn, _upload_dir(app))
        # elk half uur: mails van facturen die nog níet door de boekhouder zijn afgerond horen niet in de Verwerkt-map
        if t - state.get("cred_repair", 0) > 1800:
            state["cred_repair"] = t
            k = repair_archived(conn)
            if k:
                print(f"[WorkPortal] Inkoopfacturen: {k} mail(s) uit de Verwerkt-map terug naar Postvak IN", flush=True)
        _set(conn, "cred_last_poll", now_iso())
        _set(conn, "cred_last_error", "")
        if n:
            print(f"[WorkPortal] Inkoopfacturen: {n} nieuwe factuur/facturen uit de mailbox", flush=True)
    except Exception as exc:
        _set(conn, "cred_last_poll", now_iso())
        _set(conn, "cred_last_error", str(exc)[:400])
        traceback.print_exc()


# ------------------------------------------------------------------ helpers voor de schermen

def _to_finish(r):
    return r["status"] == "snelstart" and (r["mail_archive"] or "") in TODO_FINISH


def _status_key(r):
    if r["status"] in OPEN and (r["question_to"] or r["parked_with"]):
        return "vraag"
    if _to_finish(r):
        return "afronden"
    return r["status"]


def _drag_name(r):
    """Bestandsnaam bij slepen: "Leverancier Factuurnummer.pdf" (zonder tekens die Windows niet toestaat)."""
    name = " ".join(x for x in ((r["supplier"] or "").strip(), (r["invoice_no"] or "").strip()) if x) or "Factuur"
    return re.sub(r'[\\/:*?"<>|]+', "-", name)[:120].strip(" .") + ".pdf"


def _label(r):
    if _status_key(r) == "vraag":
        return "Vraag open bij " + (r["question_name"] or "collega")
    if r["status"] == "afgewezen":
        return "Afgewezen door " + (r["rejected_name"] or "onbekend")
    if _to_finish(r):
        return "Af te ronden door boekhouder"
    if r["status"] == "snelstart":
        return "Afgerond · " + ("buiten Komdex om" if r["route"] == "buiten" else "Komdex") + " + SnelStart"
    return STATUS.get(r["status"], r["status"])


def _users():
    return query("SELECT u.id, u.name FROM users u WHERE u.active = 1 ORDER BY u.name")


def _load(iid):
    r = query("SELECT i.*, q.name AS question_name, qb.name AS question_by_name, rb.name AS rejected_name,"
              " (SELECT name FROM users WHERE id = i.parked_with) AS parked_name, (SELECT name FROM users WHERE id = i.parked_by) AS parked_by_name FROM invoices i"
              " LEFT JOIN users q ON q.id = i.question_to LEFT JOIN users qb ON qb.id = i.question_by"
              " LEFT JOIN users rb ON rb.id = i.rejected_by"
              " WHERE i.id = ?", (iid,), one=True)
    if not r:
        abort(404)
    return r


def _notify(user_id, title, body, iid):
    try:
        from .notify import notify_user
        notify_user(get_db(), user_id, title, body, url=url_for("crediteuren.detail", iid=iid) + "#gesprek", email="auto")
    except Exception:
        traceback.print_exc()


def open_counts():
    """Voor menu en dashboard. 'todo' = wat de ingelogde gebruiker zelf nog moet doen:
    vragen aan hem/haar; de boekhouder: nog boeken in SnelStart + af te ronden; anderen met bewerkrecht: nog in Komdex."""
    if not getattr(g, "user", None) or not can(MODULE):
        return {}
    uid = g.user["id"]
    r = query("SELECT SUM(status='nieuw' AND question_to IS NULL AND parked_with IS NULL) AS nieuw,"
              " SUM(status IN ('nieuw','erp','buiten','ss_eerst','snelstart') AND (question_to IS NOT NULL OR parked_with IS NOT NULL OR ext_question = 1)) AS vraag,"
              " SUM(status IN ('nieuw','erp','buiten')) AS erp,"
              " SUM(status IN ('nieuw','ss_eerst') AND ext_question = 0 AND question_to IS NULL AND parked_with IS NULL) AS komdex_todo,"
              " SUM(status IN ('nieuw','erp','buiten') AND question_to IS NULL AND parked_with IS NULL) AS ss_todo,"
              " SUM(" + SQL_FINISH.replace("i.", "") + " AND ext_question = 0 AND question_to IS NULL) AS fin_todo,"
              " SUM(status IN ('nieuw','erp','buiten','ss_eerst','snelstart') AND (question_to = ? OR parked_with = ?)) AS mij FROM invoices"
              " WHERE IFNULL(is_reminder, 0) = 0", (uid, uid), one=True)
    rem = query("SELECT COUNT(*) AS n FROM invoices WHERE is_reminder = 1 AND reminder_done_at IS NULL", one=True)["n"] or 0
    out = {k: (r[k] or 0) for k in ("nieuw", "vraag", "erp", "mij")}
    out["herinneringen"] = 0
    owner = archive_owner(get_db())
    parts = []
    if out["mij"]:
        parts.append(f"{out['mij']} vraag{'en' if out['mij'] != 1 else ''} aan jou")
    todo = out["mij"]
    if owner and uid == owner:
        todo += (r["ss_todo"] or 0) + (r["fin_todo"] or 0)
        if r["ss_todo"]:
            parts.append(f"{r['ss_todo']} nog boeken in SnelStart")
        if r["fin_todo"]:
            parts.append(f"{r['fin_todo']} af te ronden")
        if rem:
            todo += rem
            parts.append(f"{rem} betalingsherinnering{'en' if rem != 1 else ''} af te werken")
    elif can(MODULE, BEWERKEN):
        todo += r["komdex_todo"] or 0
        if r["komdex_todo"]:
            parts.append(f"{r['komdex_todo']} nog verwerken in Komdex")
    out["todo"] = todo
    out["todo_title"] = "Voor jou: " + ", ".join(parts) if parts else ""
    return out


# ------------------------------------------------------------------ routes

FILTERS = [
    ("open", "Alles open"),
    ("nieuw", "Nieuw"),
    ("komdex", "Nog in Komdex"),
    ("erp", "Nog in SnelStart"),
    ("vraag", "Vraag open"),
    ("afronden", "Af te ronden"),
    ("mij", "Wacht op mij"),
    ("boekhouding", "Voor de boekhouding"),
    ("afgewezen", "Afgewezen"),
    ("klaar", "Afgerond"),
    ("alle", "Alle"),
]


@bp.route("/")
@require(MODULE)
def index():
    # zoekterm en filter onthouden (ook na een statuswijziging of terug van een factuur); leegmaken met het kruisje
    from flask import session
    args = {k: v for k, v in request.args.items() if (v or "").strip() and k not in ("partial",)}
    if args or request.headers.get("X-Live-Search"):
        session["cred_list"] = args
    elif session.get("cred_list"):
        return redirect(url_for("crediteuren.index", **session["cred_list"]))
    q = (request.args.get("q") or "").strip()
    # zoeken zonder gekozen filter: overal zoeken (ook afgerond en vorig jaar)
    flt = request.args.get("filter") or ("alle" if q else "open")
    where, params = [], []
    uid = g.user["id"]
    cond = {
        "open": "(i.status IN ('nieuw','erp','buiten','ss_eerst') OR " + SQL_FINISH + ")",
        "afronden": SQL_FINISH,
        "nieuw": "i.status = 'nieuw' AND i.question_to IS NULL AND i.parked_with IS NULL",
        "erp": "i.status IN ('nieuw','erp','buiten')",       # nog te boeken in SnelStart (Komdex gedaan of nog niet)
        "komdex": "i.status IN ('nieuw','ss_eerst')",        # nog te verwerken in Komdex (SnelStart gedaan of nog niet)
        "vraag": "i.status IN ('nieuw','erp','buiten','ss_eerst','snelstart') AND (i.question_to IS NOT NULL OR i.parked_with IS NOT NULL OR i.ext_question = 1)",
        "mij": "i.status IN ('nieuw','erp','buiten','ss_eerst') AND (i.question_to = ? OR i.parked_with = ?)",
        "boekhouding": "i.status <> 'snelstart' AND EXISTS (SELECT 1 FROM invoice_notes n WHERE n.invoice_id = i.id AND n.for_accounting = 1 AND IFNULL(n.handled, 0) = 0)",
        "afgewezen": "i.status = 'afgewezen'",
        "klaar": "i.status = 'snelstart' AND NOT (" + SQL_FINISH + ")",
        "alle": "1=1",
    }
    if flt in ("herinneringen", "herinneringen_af"):
        return redirect(url_for("crediteuren.reminders", f="af" if flt == "herinneringen_af" else None, q=q or None))
    if flt not in cond:
        flt = "open"
    where.append(cond[flt])
    where.append("IFNULL(i.is_reminder, 0) = 0")   # betalingsherinneringen staan op een eigen tabblad
    if flt == "mij":
        params += [uid, uid]
    if q:
        terms = [t for t in q.split() if t][:6]
        for t in terms:   # elk woord moet ergens voorkomen (leverancier, nummer, inkoopnummer, omschrijving, onderwerp, afzender, bedrag)
            amt = t.replace("€", "").replace(".", "").replace(",", ".")
            where.append("(i.supplier LIKE ? OR i.invoice_no LIKE ? OR i.erp_ref LIKE ? OR i.description LIKE ? OR i.mail_subject LIKE ?"
                         " OR i.mail_from LIKE ? OR printf('%.2f', i.amount_incl) LIKE ? OR i.invoice_date LIKE ?)")
            params += [f"%{t}%"] * 6 + [f"%{amt}%", f"%{t}%"]
    rows = query(
        "SELECT i.*, q.name AS question_name, (SELECT name FROM users WHERE id = i.rejected_by) AS rejected_name,"
        " (SELECT name FROM users WHERE id = i.parked_with) AS parked_name,"
        " (SELECT COUNT(*) FROM invoice_notes n WHERE n.invoice_id = i.id AND n.for_accounting = 1 AND IFNULL(n.handled, 0) = 0) AS acc_notes,"
        " (SELECT n.kind FROM invoice_notes n WHERE n.invoice_id = i.id AND n.kind IN ('mail_uit', 'mail_in')"
        "   ORDER BY n.created_at DESC, n.id DESC LIMIT 1) AS last_mail,"
        " (SELECT l.action || ' · ' || IFNULL(u.name, 'systeem') FROM invoice_log l LEFT JOIN users u ON u.id = l.user_id"
        "   WHERE l.invoice_id = i.id ORDER BY l.id DESC LIMIT 1) AS last_action"
        " FROM invoices i LEFT JOIN users q ON q.id = i.question_to WHERE " + " AND ".join(where) +
        " ORDER BY CASE WHEN i.status IN ('nieuw','erp','buiten','ss_eerst') THEN 0 ELSE 1 END, i.received_at DESC, i.id DESC LIMIT 500", params)
    fin = SQL_FINISH.replace("i.", "")
    c = query("SELECT SUM(status IN ('nieuw','erp','buiten','ss_eerst') OR (" + fin + ")) AS open, SUM(" + fin + ") AS afronden, SUM(status='nieuw' AND question_to IS NULL AND parked_with IS NULL) AS nieuw,"
              " SUM(status IN ('nieuw','erp','buiten')) AS erp, SUM(status IN ('nieuw','ss_eerst')) AS komdex,"
              " SUM(status IN ('erp','buiten')) AS erp_klaar, SUM(status = 'ss_eerst') AS ss_klaar, SUM(status IN ('nieuw','erp','buiten','ss_eerst','snelstart') AND (question_to IS NOT NULL OR parked_with IS NOT NULL OR ext_question = 1)) AS vraag,"
              " SUM(status IN ('nieuw','erp','buiten','ss_eerst') AND (question_to = ? OR parked_with = ?)) AS mij, SUM(status='afgewezen') AS afgewezen,"
              " SUM(status='snelstart' AND NOT (" + fin + ")) AS klaar, COUNT(*) AS alle,"
              " SUM(status IN ('nieuw','erp','buiten','ss_eerst') AND due_date IS NOT NULL AND due_date <= date('now','+7 day')) AS verval,"
              " SUM(status = 'afgewezen' AND rejected_at >= date('now','start of month')) AS af_maand"
              " FROM invoices WHERE IFNULL(is_reminder, 0) = 0", (uid, uid), one=True)
    counts = {k: (c[k] or 0) for k in c.keys()}
    rc = query("SELECT SUM(reminder_done_at IS NULL) AS o, SUM(reminder_done_at IS NOT NULL) AS d, COUNT(*) AS a FROM invoices WHERE is_reminder = 1", one=True)
    counts["herinneringen"], counts["herinneringen_af"] = rc["o"] or 0, rc["d"] or 0

    counts["boekhouding"] = query("SELECT COUNT(DISTINCT n.invoice_id) AS n FROM invoice_notes n JOIN invoices i ON i.id = n.invoice_id"
                                  " WHERE n.for_accounting = 1 AND IFNULL(n.handled, 0) = 0 AND i.status <> 'snelstart'", one=True)["n"] or 0
    items = []
    scol = _step_colors(get_db())
    for r in rows:
        d = dict(r)
        d["skey"] = _status_key(r)
        d["label"] = _label(r)
        d["to_finish"] = _to_finish(r)
        d["chips"] = status_chips(r, scol)
        items.append(d)
    conn = get_db()
    mail = {"on": _setting(conn, "cred_mail_on", "0") == "1", "box": _setting(conn, "cred_mailbox", DEFAULT_MAILBOX),
            "last": _setting(conn, "cred_last_poll"), "error": _setting(conn, "cred_last_error"), "configured": mail_configured()}
    hist = hist_state(conn)
    if not hist["from"]:
        hist["from"] = f"{now_utc().year - 1}-01-01"
    return render_template("crediteuren/index.html", hist=hist, done_folder=_archive_folder(conn), items=items, flt=flt, q=q, counts=counts, FILTERS=FILTERS,
                           STATUS_BADGE=STATUS_BADGE, mail=mail, cat_colors=category_colors(get_db()), cat_hide=set(category_map(get_db()).values()),
                           step_color=_step_colors(get_db()), soon=(now_utc() + timedelta(days=7)).strftime("%Y-%m-%d"))


@bp.route("/uploaden", methods=["POST"])
@require(MODULE, BEWERKEN)
def upload():
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        flash("Kies een of meer PDF-bestanden.", "error")
        return redirect(url_for("crediteuren.index"))
    conn = get_db()
    made, dup, skipped, last = 0, 0, [], None
    for f in files:
        data = f.read()
        if not data.startswith(b"%PDF"):
            skipped.append(f.filename)
            continue
        iid, created = create_invoice(conn, _upload_dir(), data, f.filename, source="upload", user_id=g.user["id"])
        last = iid
        made += created
        dup += not created
    if skipped:
        flash("Geen PDF, overgeslagen: " + ", ".join(skipped), "error")
    if dup:
        flash(f"{dup} factuur/facturen stond(en) er al in.", "info")
    if made == 1 and len(files) == 1:
        return redirect(url_for("crediteuren.detail", iid=last))
    if made:
        flash(f"{made} factuur/facturen toegevoegd.", "success")
    return redirect(url_for("crediteuren.index"))


@bp.route("/ophalen", methods=["POST"])
@require(MODULE, BEWERKEN)
def fetch():
    conn = get_db()
    if not mail_configured():
        flash("De Microsoft-koppeling is niet ingesteld (GRAPH_TENANT_ID, GRAPH_CLIENT_ID, GRAPH_CLIENT_SECRET).", "error")
        return redirect(url_for("crediteuren.index"))
    try:
        n, msg = poll_mailbox(conn, _upload_dir())
        _set(conn, "cred_last_poll", now_iso())
        _set(conn, "cred_last_error", "")
        flash(msg or (f"{n} nieuwe factuur/facturen opgehaald." if n else "Geen nieuwe facturen in de mailbox."),
              "success" if n else "info")
    except Exception as exc:
        _set(conn, "cred_last_error", str(exc)[:400])
        flash(f"Ophalen mislukt: {exc}", "error")
    return redirect(url_for("crediteuren.index"))


@bp.route("/<int:iid>")
@require(MODULE)
def detail(iid):
    r = _load(iid)
    conn = get_db()
    if r["status"] == "nieuw" and not r["seen_at"] and r["created_by"] != g.user["id"]:
        conn.execute("UPDATE invoices SET seen_at = ?, seen_by = ? WHERE id = ?", (now_iso(), g.user["id"], iid))
        log(conn, iid, "Bekeken", g.user["id"])
        conn.commit()
        r = _load(iid)
    notes = query("SELECT n.*, u.name AS who, t.name AS to_name FROM invoice_notes n LEFT JOIN users u ON u.id = n.created_by"
                  " LEFT JOIN users t ON t.id = n.to_user WHERE n.invoice_id = ? ORDER BY n.id", (iid,))
    logs = query("SELECT l.*, u.name AS who FROM invoice_log l LEFT JOIN users u ON u.id = l.user_id"
                 " WHERE l.invoice_id = ? ORDER BY l.id DESC", (iid,))
    d = dict(r)
    d["skey"] = _status_key(r)
    d["label"] = _label(r)
    d["to_finish"] = _to_finish(r)
    lm = query("SELECT kind FROM invoice_notes WHERE invoice_id = ? AND kind IN ('mail_uit', 'mail_in') ORDER BY created_at DESC, id DESC LIMIT 1",
               (iid,), one=True)
    d["chips"] = status_chips(dict(d, last_mail=lm["kind"] if lm else None), _step_colors(get_db()))
    next_inv = None
    changed_msg = (request.args.get("gewijzigd") or "")[:120]
    if changed_msg:
        lane = request.args.get("baan")
        if lane == "afronden":
            # na definitief afronden: de volgende factuur die de boekhouder nog moet afronden (niet geblokkeerd door een vraag)
            next_inv = query(f"SELECT id, supplier, invoice_no, status FROM invoices i WHERE id <> ? AND question_to IS NULL{FLOW_OK}"
                             f" AND {SQL_FINISH} ORDER BY received_at, id LIMIT 1", [iid], one=True)
        want = {"komdex": ("nieuw", "ss_eerst"), "snelstart": ("nieuw", "erp", "buiten")}.get(lane, OPEN)
        next_inv = next_inv if lane == "afronden" else \
            query(f"SELECT id, supplier, invoice_no, status FROM invoices WHERE id <> ? AND question_to IS NULL{FLOW_OK}"
                  f" AND status IN ({','.join('?' * len(want))}) ORDER BY received_at, id LIMIT 1", [iid, *want], one=True) \
            or query(f"SELECT id, supplier, invoice_no, status FROM invoices WHERE id <> ? AND question_to IS NULL{FLOW_OK}"
                     f" AND status IN ({','.join('?' * len(OPEN))}) ORDER BY received_at, id LIMIT 1", [iid, *OPEN], one=True)
    back = safe_path(request.args.get("terug"), url_for("crediteuren.index"))
    if changed_msg and request.args.get("baan") == "afronden":
        back = url_for("crediteuren.index", filter="afronden")
    attachments = query("SELECT * FROM files WHERE entity = 'invoice' AND entity_id = ? AND kind = 'attachment' ORDER BY id", (iid,))
    import json
    rel = query("SELECT email FROM customers WHERE id = ?", (r["supplier_id"],), one=True) if r["supplier_id"] else None
    prev_to = next((json.loads(n["mail_meta"]).get("to") for n in reversed(notes) if n["kind"] == "mail_uit" and n["mail_meta"]), None)
    # standaard: terug naar het adres waar de factuurmail vandaan kwam; anders het adres van de relatie
    sender = r["mail_from"] if r["mail_from"] and not _own_addr(r["mail_from"]) else ""
    mail_to = sender or ", ".join(prev_to or []) or (rel["email"] if rel and rel["email"] else "")
    mail_options = []
    for lab, adr in (("afzender factuurmail", sender), ("relatie", rel["email"] if rel and rel["email"] else ""),
                     ("vorige mail", ", ".join(prev_to or []))):
        if adr and adr.lower() not in [a.lower() for _, a in mail_options]:
            mail_options.append((lab, adr))
    mail_subject = f"Factuur {r['invoice_no'] or ''} – De Vreugd Productietechniek".replace("Factuur  ", "Factuur ")
    if r["mail_fwd_by"] and r["mail_subject"]:
        mail_subject = "RE: " + _FWD_SUBJ.sub("", r["mail_subject"]).strip()
    reply_note = None
    if request.args.get("antwoord"):
        reply_note = next((n for n in notes if n["kind"] == "mail_in" and str(n["id"]) == request.args.get("antwoord")), None)
        if reply_note and reply_note["mail_meta"]:
            rm = json.loads(reply_note["mail_meta"])
            mail_to = rm.get("from") or mail_to
            mail_subject = "RE: " + re.sub(r"^\s*((re|aw|antw|fw|fwd)\s*:\s*)+", "", rm.get("subject") or "", flags=re.I)
    metas = {n["id"]: json.loads(n["mail_meta"]) for n in notes if n["mail_meta"]}
    cred_box = _setting(get_db(), "cred_mailbox", DEFAULT_MAILBOX)
    ra_last, ra_to, ra_cc = _reply_all(notes, cred_box)
    reply_all = None
    if ra_last and not reply_note and request.args.get("mail") != "nieuw":
        lm = metas.get(ra_last["id"]) or {}
        reply_all = {"note": ra_last, "to": ", ".join(ra_to), "cc": ", ".join(ra_cc),
                     "subject": "RE: " + re.sub(r"^\s*((re|aw|antw|fw|fwd)\s*:\s*)+", "", MAIL_TAG.sub("", lm.get("subject") or "").strip()
                                               or (r["mail_subject"] or ""), flags=re.I)}
        mail_to = reply_all["to"] or mail_to
    suppliers = query("SELECT id, name, city, email, relation_type FROM customers WHERE IFNULL(active, 1) = 1 OR id = ?"
                      " ORDER BY CASE WHEN relation_type IN ('leverancier', 'beide') THEN 0 WHEN relation_type IS NULL THEN 1 ELSE 2 END,"
                      " name", (r["supplier_id"] or 0,))
    orig = None
    if r["is_reminder"]:
        orig = query("SELECT * FROM invoices WHERE id = ?", (r["reminder_of"],), one=True) if r["reminder_of"] else None
        if not orig and r["invoice_no"]:
            orig = query("SELECT * FROM invoices WHERE invoice_no = ? AND IFNULL(is_reminder, 0) = 0 AND id <> ? ORDER BY id LIMIT 1",
                         (r["invoice_no"], iid), one=True)
        if orig:
            orig = dict(orig, label=STATUS.get(orig["status"], orig["status"]))
    rem_done_by = query("SELECT name FROM users WHERE id = ?", (r["reminder_done_by"],), one=True) if r["reminder_done_by"] else None
    from .leren import rules_for, describe as learned_describe
    learned = {k: learned_describe(v) for k, v in rules_for(get_db(), r["supplier_id"]).items()}
    return render_template("crediteuren/detail.html", learned=learned, orig=orig, rem_done_by=rem_done_by, r=d, notes=notes, logs=logs, users=_users(), STATUS_BADGE=STATUS_BADGE,
                           back=back, suppliers=suppliers, attachments=attachments, mail_to=mail_to, mail_subject=mail_subject,
                           metas=metas, cred_box=cred_box, reply_note=reply_note, reply_all=reply_all,
                           drag_name=_drag_name(r), mail_options=mail_options, changed_msg=changed_msg, next_inv=next_inv,
                           next_lane=request.args.get("baan"), STATUS=STATUS,
                           archive_folder=_archive_folder(get_db()),
                           archive_me=_may_archive(get_db()), archive_owner_name=_owner_name(get_db()), ss_ok=_may_snelstart(get_db()), cat_colors=category_colors(get_db()),
                           cat_hide=set(category_map(get_db()).values()))


def _reply_all(notes, box):
    """'Antwoord allen' op de allerlaatste mail met de leverancier: (laatste mail-notitie, aan, cc).
    Laatste mail binnengekomen -> aan de afzender, cc iedereen die erop stond; laatste mail van ons -> dezelfde ontvangers."""
    import json
    mails = [n for n in notes if n["kind"] in ("mail_in", "mail_uit") and n["mail_meta"]]
    if not mails:
        return None, [], []
    last = mails[-1]
    m = json.loads(last["mail_meta"])
    own = {(box or "").lower()}
    if last["kind"] == "mail_uit":
        to, cc = list(m.get("to") or []), list(m.get("cc") or [])
    else:
        to = [m.get("from")] if m.get("from") else []
        cc = list(m.get("to") or []) + list(m.get("cc") or [])
        prev = next((json.loads(n["mail_meta"]) for n in reversed(mails) if n["kind"] == "mail_uit"), None)
        if prev:   # oudere reacties hebben geen ontvangerslijst: wie wij toen mailden hoort er ook bij
            cc += list(prev.get("to") or []) + list(prev.get("cc") or [])
    seen, out_to, out_cc = set(own), [], []
    for lst, out in ((to, out_to), (cc, out_cc)):
        for a in lst:
            if a and a.lower() not in seen:
                seen.add(a.lower())
                out.append(a)
    return last, out_to, out_cc


@bp.route("/<int:iid>/gegevens", methods=["POST"])
@require(MODULE, BEWERKEN)
def save(iid):
    r = _load(iid)
    f = request.form
    sup_id = to_int(f.get("supplier_id")) if "supplier_id" in f else r["supplier_id"]
    rel = query("SELECT id, name FROM customers WHERE id = ?", (sup_id,), one=True) if sup_id else None
    vals = {
        "supplier": rel["name"] if rel else ((f.get("supplier") or "").strip()[:150] or (None if "supplier_id" in f and r["supplier_id"] else r["supplier"])),
        "invoice_no": (f.get("invoice_no") or "").strip()[:60] or None,
        "invoice_date": f.get("invoice_date") or None,
        "due_date": f.get("due_date") or None,
        "amount_incl": parse_amount(f.get("amount_incl")),
        "amount_excl": parse_amount(f.get("amount_excl")),
        "erp_ref": (f.get("erp_ref") or "").strip()[:60] or None,
    }
    changed = [k for k, v in vals.items() if (r[k] if not isinstance(v, float) else (r[k] if r[k] is None else round(r[k], 2))) != v]
    if (rel["id"] if rel else None) != r["supplier_id"]:
        execute("UPDATE invoices SET supplier_id = ?, supplier_match = ? WHERE id = ?",
                (rel["id"] if rel else None, "handmatig gekozen" if rel else None, iid))
        if "supplier" not in changed:
            changed.append("supplier")
    if changed:
        execute("UPDATE invoices SET " + ", ".join(f"{k} = ?" for k in vals) + ", updated_at = ? WHERE id = ?",
                list(vals.values()) + [now_iso(), iid])
        names = {"supplier": "leverancier", "invoice_no": "factuurnummer", "invoice_date": "factuurdatum", "due_date": "vervaldatum",
                 "amount_incl": "bedrag incl.", "amount_excl": "bedrag excl.", "erp_ref": "inkoopnummer", "description": "omschrijving"}
        conn = get_db()
        log(conn, iid, "Gegevens aangepast: " + ", ".join(names[k] for k in changed), g.user["id"])
        conn.commit()
        flash("Gegevens opgeslagen.", "success")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/leren", methods=["POST"])
@require(MODULE, BEWERKEN)
def learn(iid):
    """Eerst de gegevens opslaan, dan per veld onthouden waar de waarde in de PDF staat (voor deze leverancier)."""
    save(iid)
    from .leren import learn_from, save_rules, LABELS, describe
    conn = get_db()
    r = conn.execute("SELECT i.*, f.stored_name FROM invoices i LEFT JOIN files f ON f.id = i.file_id WHERE i.id = ?", (iid,)).fetchone()
    if not r["supplier_id"]:
        flash("Koppel eerst de leverancier aan een relatie: er wordt per leverancier geleerd.", "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    from .util import file_path
    try:
        with open(file_path(r), "rb") as fh:
            data = fh.read()
        rules = learn_from(data, dict(r))
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        flash("De PDF kon niet gelezen worden om van te leren.", "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    missing = [LABELS[k] for k in ("invoice_no", "invoice_date", "amount_incl", "amount_excl", "erp_ref") if r[k] not in (None, "") and k not in rules]
    if rules:
        save_rules(conn, r["supplier_id"], iid, rules, g.user["id"])
        log(conn, iid, "Geleerd voor " + (r["supplier"] or "deze leverancier") + ": "
            + "; ".join(f"{LABELS[k]} {describe(v)}" for k, v in rules.items()), g.user["id"])
        conn.commit()
        msg = f"Geleerd voor {r['supplier']}: " + ", ".join(LABELS[k] for k in rules)
        msg = msg.rstrip(".") + (". Niet in de PDF teruggevonden: " + ", ".join(missing) if missing else "")
        flash(msg.rstrip(".") + ".", "success")
    else:
        flash("Geen van de ingevulde waarden is in de PDF teruggevonden; er is niets geleerd.", "error")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/geleerd")
@require(MODULE)
def learned():
    from .leren import LABELS, describe
    rows = query("SELECT e.*, c.name AS supplier, u.name AS by_name FROM extract_rules e JOIN customers c ON c.id = e.supplier_id"
                 " LEFT JOIN users u ON u.id = e.created_by ORDER BY c.name, e.field")
    return render_template("crediteuren/geleerd.html", rows=rows, LABELS=LABELS, describe=describe,
                           order={k: i for i, k in enumerate(LABELS)})


@bp.route("/geleerd/<int:rid>/wissen", methods=["POST"])
@require(MODULE, BEWERKEN)
def learned_delete(rid):
    execute("DELETE FROM extract_rules WHERE id = ?", (rid,))
    flash("Geleerde regel gewist.", "success")
    return redirect(request.form.get("next") or url_for("crediteuren.learned"))


@bp.route("/<int:iid>/opnieuw-uitlezen", methods=["POST"])
def reread_one(iid):
    _load(iid)
    if not can("crediteuren", 2):
        abort(403)
    done = reread(get_db(), _upload_dir(), iid, overwrite=True, user_id=g.user["id"])
    flash("Opnieuw uitgelezen; bijgewerkt: " + ", ".join(done) if done else "Opnieuw uitgelezen; er is niets veranderd.", "ok")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/opnieuw-uitlezen", methods=["POST"])
def reread_all():
    if not can("crediteuren", 3):
        abort(403)
    conn = get_db()
    merged = merge_mail_cards(conn, g.user["id"])
    n = 0
    for r in conn.execute("SELECT id FROM invoices WHERE status NOT IN ('snelstart', 'afgewezen') ORDER BY id").fetchall():
        if reread(conn, _upload_dir(), r["id"], overwrite=False, user_id=g.user["id"]):
            n += 1
    flash((f"{merged} losse kaart(en) uit dezelfde mail samengevoegd (nu bijlage). " if merged else "")
          + f"Openstaande facturen opnieuw uitgelezen: {n} bijgewerkt. Wat iemand zelf had aangepast is blijven staan.", "ok")
    return redirect(url_for("crediteuren.index"))


@bp.route("/<int:iid>/mailen", methods=["POST"])
def mail_supplier(iid):
    """Mail aan de leverancier vanuit de factuurmailbox; de reactie komt via [WP-F<id>] in het onderwerp terug op deze kaart."""
    import json
    r = _load(iid)
    if not can("crediteuren", 2):
        abort(403)
    f = request.form
    split = lambda v: [a.strip() for a in re.split(r"[;,\s]+", v or "") if a.strip()]   # noqa: E731
    to, cc = split(f.get("to")), split(f.get("cc"))
    if f.get("cc_me") and g.user["email"] and g.user["email"] not in cc:
        cc.append(g.user["email"])
    bad = [a for a in to + cc if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", a)]
    body = (f.get("body") or "").replace("\r\n", "\n").strip()
    subject = (f.get("subject") or "").strip() or f"Factuur {r['invoice_no'] or ''}".strip()
    back = url_for("crediteuren.detail", iid=iid) + "#extern"
    if not to or bad or not body:
        flash("Vul een geldig e-mailadres en een bericht in." + (f" Niet geldig: {', '.join(bad)}" if bad else ""), "error")
        return redirect(back)
    # doorgestuurd door een collega: niet op die doorgestuurde mail antwoorden (dan krijgt de collega hem), maar een nieuwe mail
    orig = (r["mail_id"] or "").split(":")[0] if r["source"] == "mail" and not r["mail_fwd_by"] else ""
    orig_subject = r["mail_subject"] or ""
    # antwoord op een reactie van de leverancier: op dát bericht antwoorden (blijft in dezelfde mailwisseling)
    rn = query("SELECT * FROM invoice_notes WHERE id = ? AND invoice_id = ? AND kind = 'mail_in'",
               (to_int(f.get("reply_to")), iid), one=True) if f.get("reply_to") else None
    if rn and rn["mail_meta"]:
        rm = json.loads(rn["mail_meta"])
        if rm.get("msg_id"):
            orig, orig_subject = rm["msg_id"], re.sub(r"^\s*((re|aw|antw|fw|fwd)\s*:\s*)+", "", rm.get("subject") or orig_subject, flags=re.I)
    if f.get("reply_all") and not rn:
        # antwoord allen op de laatste mail: in de mailwisseling van de laatste reactie (of de factuurmail);
        # was er nog niets binnengekomen en geen factuurmail, dan dezelfde mail opnieuw met het [WP-F]-onderwerp
        notes = query("SELECT * FROM invoice_notes WHERE invoice_id = ? ORDER BY id", (iid,))
        lin = next((n for n in reversed(notes) if n["kind"] == "mail_in" and n["mail_meta"]
                    and json.loads(n["mail_meta"]).get("msg_id")), None)
        if lin:
            rm = json.loads(lin["mail_meta"])
            orig, orig_subject = rm["msg_id"], re.sub(r"^\s*((re|aw|antw|fw|fwd)\s*:\s*)+", "", rm.get("subject") or orig_subject, flags=re.I)
        elif not orig:
            lout = next((json.loads(n["mail_meta"]) for n in reversed(notes) if n["kind"] == "mail_uit" and n["mail_meta"]), None)
            if lout and lout.get("subject"):
                subject = re.sub(r"^\s*((re|aw|antw|fw|fwd)\s*:\s*)+", "", lout["subject"], flags=re.I)
                subject = "RE: " + MAIL_TAG.sub("", subject).strip()
    in_thread = bool(orig)
    if in_thread:
        subject = "RE: " + orig_subject.strip()   # zoals Graph 'reply' het zelf doet; Outlook zet het antwoord onder de vorige mail
    else:
        if r["mail_fwd_by"] and not f.get("subject"):
            subject = "RE: " + _FWD_SUBJ.sub("", r["mail_subject"] or subject).strip()
        subject = MAIL_TAG.sub("", subject).strip() + f" [WP-F{iid}]"
    atts = []
    if f.get("attach_pdf") and r["file_id"]:
        from .util import file_path
        fr = query("SELECT * FROM files WHERE id = ?", (r["file_id"],), one=True)
        if fr:
            with open(file_path(fr), "rb") as fh:
                atts.append((fr["filename"] or "factuur.pdf", fh.read(), "application/pdf"))
    from .mail import send_mail_with_files, reply_in_thread, graph_message
    conn = get_db()
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    signer = "crediteuren:" + (g.user["name"] or "")
    if in_thread:
        if not r["mail_conv"] and not rn:
            gm = graph_message(box, orig)
            if gm and gm.get("conversationId"):
                conn.execute("UPDATE invoices SET mail_conv = ? WHERE id = ?", (gm["conversationId"], iid))
                subject = "RE: " + (gm.get("subject") or r["mail_subject"] or "")
        ok, err = reply_in_thread(box, orig, to, body, atts, cc=cc or None, signer=signer)
    else:
        ok, err = send_mail_with_files(box, to, subject, body, atts, cc=cc or None, signer=signer)
    if not ok:
        flash(f"Mail versturen is niet gelukt: {err}", "error")
        return redirect(back)
    now = now_iso()
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, created_by, created_at, mail_meta) VALUES (?,?,?,?,?,?)",
                 (iid, "mail_uit", body[:5000], g.user["id"], now,
                  json.dumps({"to": to, "cc": cc, "subject": subject, "pdf": bool(atts), "from": box,
                              "reply_to": rn["id"] if rn else None}, ensure_ascii=False)))
    conn.execute("UPDATE invoices SET ext_question = 1 WHERE id = ?", (iid,))
    log(conn, iid, f"Mail aan leverancier ({', '.join(to)}): {subject[:80]}", g.user["id"])
    conn.commit()
    flash(f"Mail verstuurd aan {', '.join(to)}. De reactie komt hier bij Extern – leverancier.", "ok")
    return redirect(back)


DONE_FOLDER = "01-Verwerkt"


def archive_mails(conn, iid, box, folder, back=False):
    """Afgeronde factuur: de factuurmail met alle mails uit dezelfde mailwisseling(en) (ook reacties en onze verzonden mails)
    naar de map 'folder' in de factuurmailbox. Bewaarde bericht-id's worden bijgewerkt (verplaatsen geeft een nieuw id).
    back=True: per ongeluk afgerond en teruggezet -> de mails uit 'folder' weer naar Postvak IN.
    Geeft (aantal, foutmelding of None)."""
    import json
    from .mail import graph_configured, graph_message, graph_folder_id, graph_conversation, graph_move, graph_wellknown_id, GraphError
    r = conn.execute("SELECT * FROM invoices WHERE id = ?", (iid,)).fetchone()
    if not r:
        return 0, None
    if not graph_configured():
        print(f"[WorkPortal] MAILS {'TERUGZETTEN' if back else 'VERPLAATSEN'} (Microsoft-koppeling niet ingesteld): factuur {iid}"
              f" {'uit' if back else 'naar'} map '{folder}'", flush=True)
        log(conn, iid, f"Mails teruggezet uit map '{folder}' naar Postvak IN (testmodus)" if back
            else f"Mails verplaatst naar map '{folder}' (testmodus, geen Microsoft-koppeling)")
        conn.execute("UPDATE invoices SET mail_archive = ? WHERE id = ?", (None if back else "verplaatst", iid))
        conn.commit()
        return 0, None
    orig = (r["mail_id"] or "").split(":")[0] if r["source"] == "mail" else ""
    notes = conn.execute("SELECT id, mail_meta FROM invoice_notes WHERE invoice_id = ? AND kind = 'mail_in' AND mail_meta IS NOT NULL",
                         (iid,)).fetchall()
    try:
        convs, ids = [], {orig} if orig else set()
        if r["mail_conv"]:
            convs.append(r["mail_conv"])
        for mid in [orig] + [json.loads(n["mail_meta"]).get("msg_id") for n in notes]:
            if mid:
                ids.add(mid)
                gm = graph_message(box, mid)
                if gm and gm.get("conversationId") and gm["conversationId"] not in convs:
                    convs.append(gm["conversationId"])
        if not convs and not ids:
            return 0, None
        fid = graph_folder_id(box, folder)
        skip = {fid} | {x for x in (graph_wellknown_id(box, "deleteditems"), graph_wellknown_id(box, "drafts")) if x}
        inbox = graph_wellknown_id(box, "inbox") if back else None
        msgs = {}
        # Niet blind de hele mailwisseling: sommige leveranciers (facturatiesystemen) zetten al hun mails in één
        # 'gesprek', en een betaalvraag in hetzelfde gesprek is nog niet afgehandeld. Daarom alleen: de factuurmail,
        # de mails die aan deze kaart gekoppeld zijn, en onze eigen (verzonden) mails in het gesprek.
        # De hele mailwisseling gaat mee (alles blijft bij elkaar), behalve de factuurmail van een ándere kaart die nog
        # níet is afgerond: die hoort nog in Postvak IN (bij terugzetten maakt dat niet uit: dan gaat alles terug).
        open_cards = {(x["mail_id"] or "").split(":")[0] for x in conn.execute(
            "SELECT mail_id FROM invoices WHERE id <> ? AND source = 'mail' AND mail_id IS NOT NULL AND IFNULL(is_reminder, 0) = 0"
            " AND NOT (status IN ('snelstart', 'afgewezen') AND IFNULL(mail_archive, '') IN ('verplaatst', 'afgerond', 'bezig', 'laten'))", (iid,))}
        for c in convs:
            for m in graph_conversation(box, c, fields="id,parentFolderId,from,subject"):
                if back or m["id"] in ids or m["id"] not in open_cards:
                    msgs[m["id"]] = m.get("parentFolderId")
        for mid in ids:   # bijv. een reactie die alleen via [WP-F] in het onderwerp gekoppeld is
            msgs.setdefault(mid, None)
        moved, newid = 0, {}
        for mid, parent in msgs.items():
            if back:
                if parent != fid or not inbox:   # alleen wat in de Verwerkt-map staat terug naar Postvak IN
                    continue
            elif parent in skip:   # al in de map, of in Verwijderde items / Concepten: laten staan
                continue
            try:
                nid = graph_move(box, mid, inbox if back else fid)
            except GraphError as e:
                if e.status == 404:   # al verplaatst of verwijderd
                    continue
                raise
            moved += 1
            if nid:
                newid[mid] = nid
        if orig in newid:
            rest = (r["mail_id"] or "")[len(orig):]
            conn.execute("UPDATE invoices SET mail_id = ? WHERE id = ?", (newid[orig] + rest, iid))
        for n in notes:
            m = json.loads(n["mail_meta"])
            if m.get("msg_id") in newid:
                m["msg_id"] = newid[m["msg_id"]]
                conn.execute("UPDATE invoice_notes SET mail_meta = ? WHERE id = ?", (json.dumps(m, ensure_ascii=False), n["id"]))
        if back:
            log(conn, iid, f"Mail{'s' if moved != 1 else ''} teruggezet uit map '{folder}' naar Postvak IN ({moved})" if moved
                else f"Geen mails meer in map '{folder}'")
            conn.execute("UPDATE invoices SET mail_archive = NULL WHERE id = ?", (iid,))
        else:
            log(conn, iid, f"Mail{'s' if moved != 1 else ''} verplaatst naar map '{folder}' ({moved})" if moved
                else f"Mail stond al in map '{folder}'")
            conn.execute("UPDATE invoices SET mail_archive = 'verplaatst' WHERE id = ?", (iid,))
        conn.commit()
        return moved, None
    except GraphError as e:
        err = (f"recht Mail.ReadWrite ontbreekt in de Microsoft-koppeling" if e.status == 403 else str(e))
    except Exception as e:  # pragma: no cover - netwerk
        err = str(e)[:300]
    log(conn, iid, (f"Mails niet teruggezet uit '{folder}': " if back else f"Mails niet verplaatst naar '{folder}': ") + err)
    if not back:
        conn.execute("UPDATE invoices SET mail_archive = 'mislukt' WHERE id = ?", (iid,))
    conn.commit()
    return 0, err


def archive_owner(conn):
    """De verantwoordelijke boekhouder (één persoon, Beheer > Instellingen): krijgt de vraag of de mail van een
    afgeronde factuur naar 'Verwerkt' mag. None als er niemand gekozen is."""
    uid = to_int(_setting(conn, "cred_bookkeeper", ""))
    if not uid:
        return None
    row = conn.execute("SELECT id FROM users WHERE id = ? AND active = 1", (uid,)).fetchone()
    return row["id"] if row else None


def archive_targets(conn):
    o = archive_owner(conn)
    return [o] if o else []


def _may_archive(conn):
    """Mag de huidige gebruiker de vraag beantwoorden? De boekhouder; is die niet ingesteld, dan wie beheerrechten op inkoopfacturen heeft."""
    o = archive_owner(conn)
    return g.user["id"] == o if o else can("crediteuren", 3)


def _owner_name(conn):
    o = archive_owner(conn)
    row = conn.execute("SELECT name FROM users WHERE id = ?", (o,)).fetchone() if o else None
    return row["name"] if row else "de boekhouder"


def _archive_folder(conn):
    return (_setting(conn, "cred_done_folder", DONE_FOLDER) or DONE_FOLDER).strip() or DONE_FOLDER


def repair_archived(conn, box=None, max_age_days=60):
    """Eenmalig/op verzoek: factuurmails van kaarten die NIET zijn afgerond maar wel in de Verwerkt-map staan
    (bijv. meegenomen omdat ze in hetzelfde mailgesprek zaten) terug naar Postvak IN. Geeft het aantal."""
    from .mail import graph_configured, graph_message, graph_folder_id, graph_move, graph_wellknown_id, GraphError
    if not graph_configured():
        return 0
    box = box or _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    folder = _archive_folder(conn)
    try:
        fid, inbox = graph_folder_id(box, folder), graph_wellknown_id(box, "inbox")
    except Exception as exc:  # noqa: BLE001
        print(f"[WorkPortal] Verwerkt-map controleren: {exc}", flush=True)
        return 0
    if not (fid and inbox):
        return 0
    n = 0
    rows = conn.execute("SELECT id, mail_id FROM invoices WHERE source = 'mail' AND mail_id IS NOT NULL AND IFNULL(is_reminder, 0) = 0"
                        " AND NOT (status IN ('snelstart', 'afgewezen') AND IFNULL(mail_archive, '') IN ('verplaatst', 'afgerond', 'bezig'))"
                        " AND received_at >= ?", ((now_utc() - timedelta(days=max_age_days)).strftime("%Y-%m-%d"),)).fetchall()
    for r in rows:
        mid = r["mail_id"].split(":")[0]
        gm = graph_message(box, mid, fields="id,parentFolderId")
        if not gm or gm.get("parentFolderId") != fid:
            continue
        keep = conn.execute("SELECT mail_archive FROM invoices WHERE id = ?", (r["id"],)).fetchone()["mail_archive"]
        k, err = archive_mails(conn, r["id"], box, folder, back=True)   # hele mailwisseling terug
        if err:
            continue
        conn.execute("UPDATE invoices SET mail_archive = ? WHERE id = ?", (None if keep == "verplaatst" else keep, r["id"]))
        log(conn, r["id"], f"Mail stond in '{folder}' terwijl de factuur nog niet door de boekhouder is afgerond (niet door WorkPortal verplaatst;"
                           f" mogelijk een regel in Outlook of met de hand): teruggezet naar Postvak IN")
        conn.commit()
        n += 1
    return n


def _ask_archive(conn, iid, actor):
    """Komdex + SnelStart klaar: tussenstap 'af te ronden door boekhouder'. De boekhouder krijgt een melding; bij een
    factuur uit de mailbox met de vraag of de mail naar 'Verwerkt' mag."""
    r = conn.execute("SELECT supplier, invoice_no, mail_archive, source FROM invoices WHERE id = ?", (iid,)).fetchone()
    if r["mail_archive"] in ("verplaatst", "bezig"):
        return
    conn.execute("UPDATE invoices SET mail_archive = 'gevraagd' WHERE id = ?", (iid,))
    conn.commit()
    folder = _archive_folder(conn)
    name = f"{r['supplier'] or 'Factuur'} {r['invoice_no'] or ''}".strip()
    try:
        from .notify import notify_user
        for uid in archive_targets(conn):
            if uid != actor:   # wie het zelf doet krijgt de vraag meteen in het venster
                if r["source"] == "mail":
                    notify_user(conn, uid, "Factuur af te ronden", f"{name} is verwerkt in Komdex en SnelStart. Rond hem af"
                                f" en geef aan of de mail (met de onderliggende mails) naar de map '{folder}' mag.",
                                url=f"/inkoopfacturen/{iid}", email=False)
                else:
                    notify_user(conn, uid, "Factuur af te ronden", f"{name} is verwerkt in Komdex en SnelStart. Rond hem af.",
                                url=f"/inkoopfacturen/{iid}", email=False)
    except Exception as exc:  # pragma: no cover
        print(f"[WorkPortal] Melding afronden mislukt: {exc}", flush=True)


CAT_STEPS = [("komdex", "Verwerkt in Komdex"), ("buiten", "Verwerkt buiten Komdex om"),
             ("snelstart", "Verwerkt in SnelStart"), ("afgewezen", "Afgewezen"),
             ("vraag", "Vraag uitstaand (intern of extern)")]
_CAT_GUESS = {"komdex": r"komdex", "buiten": r"buiten", "snelstart": r"snel\s*start", "afgewezen": r"afgewezen|afwijz",
              "vraag": r"vraag"}


STEP_DEFAULT = {"komdex": "#2E7D32", "buiten": "#8A6D3B", "snelstart": "#E67E22", "afgewezen": "#E53935", "vraag": "#E0A800"}


def _step_colors(conn):
    """Kleur per stap, gelijk aan de Outlook-categorie die erbij hoort (anders vaste kleuren: Komdex groen, SnelStart oranje …)."""
    cols, cmap = category_colors(conn), category_map(conn)
    return {k: cols.get(cmap.get(k), d) for k, d in STEP_DEFAULT.items()}


def status_chips(r, colors):
    """De status als losse stappen onder elkaar, elk in de kleur van zijn Outlook-categorie: [(tekst, kleur), …]."""
    keys = r.keys() if hasattr(r, "keys") else r
    if r["status"] == "afgewezen":
        return [("Afgewezen" + (f" door {r['rejected_name']}" if "rejected_name" in keys and r["rejected_name"] else ""), colors["afgewezen"])]
    out = []
    if r["status"] == "snelstart" and not _to_finish(r):
        return [("Afgerond", "#1E7A3C")]
    if r["route"] == "komdex":
        out.append(("Verwerkt in Komdex", colors["komdex"]))
    elif r["route"] == "buiten":
        out.append(("Verwerkt buiten Komdex om", colors["buiten"]))
    if r["snelstart_at"] and r["status"] in ("snelstart", "ss_eerst"):
        out.append(("Verwerkt in SnelStart", colors["snelstart"]))
    if not out:
        out.append(("Nieuw", "#0059B3"))
    if r["question_to"]:
        out.append(("Vraag open bij " + ((r["question_name"] if "question_name" in keys else None) or "collega"), colors["vraag"]))
    if r["parked_with"]:
        out.append(("Ligt bij " + ((r["parked_name"] if "parked_name" in keys else None) or "collega"), colors["vraag"]))
    if r["ext_question"]:
        out.append(("Vraag bij leverancier", colors["vraag"]))
    if _to_finish(r):
        out.append(("Af te ronden door boekhouder", "#E0A800"))
    return out


def category_map(conn):
    """{stap: Outlook-categorie} (Beheer > Instellingen). Niet ingesteld: raden op naam uit de categorielijst van de mailbox."""
    import json
    try:
        saved = json.loads(_setting(conn, "cred_cat_map", "") or "null")
    except ValueError:
        saved = None
    if isinstance(saved, dict):
        return {k: v for k, v in saved.items() if v}
    names = list(category_colors(conn))
    out = {}
    for k, rx in _CAT_GUESS.items():
        hit = [n for n in names if re.search(rx, n, re.I)]
        if k == "komdex":
            hit = [n for n in hit if not re.search(_CAT_GUESS["buiten"], n, re.I)]
        if hit:
            out[k] = hit[0]
    return out


def apply_categories(conn, iid, box):
    """De Outlook-categorie van de factuurmail laten passen bij de status in WorkPortal. Andere categorieën die iemand
    zelf heeft gegeven blijven staan; alleen de categorieën uit de instelling worden gezet of weggehaald."""
    import json
    from .mail import graph_configured, _gcall, GraphError
    r = conn.execute("SELECT * FROM invoices WHERE id = ?", (iid,)).fetchone()
    if not r or r["source"] != "mail" or not r["mail_id"] or r["is_reminder"]:
        return
    cmap = category_map(conn)
    if not cmap:
        return
    want = set()
    if r["status"] == "afgewezen":
        want.add(cmap.get("afgewezen"))
    else:
        if r["route"] in ("komdex", "buiten"):
            want.add(cmap.get(r["route"]))
        if r["snelstart_at"]:
            want.add(cmap.get("snelstart"))
    if r["status"] != "afgewezen" and cmap.get("vraag"):
        # vraag uitstaand: intern bij een collega, of extern (onze laatste mail aan de leverancier is nog niet beantwoord)
        if r["question_to"] or r["ext_question"]:
            want.add(cmap["vraag"])
    want.discard(None)
    managed = set(cmap.values())
    mid = r["mail_id"].split(":")[0]
    if not graph_configured():
        cur = json.loads(r["mail_categories"] or "[]")
        new = [c for c in cur if c not in managed] + sorted(want)
        if set(new) != set(cur):
            print(f"[WorkPortal] OUTLOOK-CATEGORIE (Microsoft-koppeling niet ingesteld): factuur {iid} -> {new}", flush=True)
            conn.execute("UPDATE invoices SET mail_categories = ? WHERE id = ?", (json.dumps(new, ensure_ascii=False), iid))
            log(conn, iid, "Outlook-categorie: " + (", ".join(sorted(want)) or "weggehaald"))
            conn.commit()
        return
    from .mail import graph_message, graph_conversation, graph_wellknown_id
    try:
        # alle mails die bij deze factuur horen: de factuurmail, de reacties en de hele mailwisseling (ook Verzonden items)
        msgs = {}
        convs = [r["mail_conv"]] if r["mail_conv"] else []
        ids = [mid] + [json.loads(n["mail_meta"]).get("msg_id") for n in conn.execute(
            "SELECT mail_meta FROM invoice_notes WHERE invoice_id = ? AND kind = 'mail_in' AND mail_meta IS NOT NULL", (iid,))]
        for m_id in [x for x in ids if x]:
            gm = graph_message(box, m_id, fields="id,categories,conversationId,parentFolderId")
            if gm:
                msgs[gm["id"]] = gm
                if gm.get("conversationId") and gm["conversationId"] not in convs:
                    convs.append(gm["conversationId"])
        for c in convs:
            for m in graph_conversation(box, c, fields="id,categories,parentFolderId"):
                msgs.setdefault(m["id"], m)
        if not msgs:
            log(conn, iid, "Outlook-categorie niet gezet: mail niet gevonden")
            conn.commit()
            return
        skip = {x for x in (graph_wellknown_id(box, "deleteditems"), graph_wellknown_id(box, "drafts")) if x}
        changed, main_cats = 0, None
        for m_id, m in msgs.items():
            if m.get("parentFolderId") in skip:
                continue
            cur = m.get("categories") or []
            new = [c for c in cur if c not in managed] + sorted(want)
            if m_id == mid:
                main_cats = new
            if set(new) != set(cur):
                _gcall("PATCH", f"/users/{box}/messages/{m_id}", json={"categories": new})
                changed += 1
    except GraphError as e:
        log(conn, iid, "Outlook-categorie niet gezet: " + ("recht Mail.ReadWrite ontbreekt" if e.status == 403 else str(e)[:120]))
        conn.commit()
        return
    if main_cats is not None:
        conn.execute("UPDATE invoices SET mail_categories = ? WHERE id = ?", (json.dumps(main_cats, ensure_ascii=False), iid))
    if changed:
        log(conn, iid, "Outlook-categorie: " + (", ".join(sorted(want)) or "weggehaald") + f" ({changed} mail{'s' if changed != 1 else ''})")
    conn.commit()


_bg_lock = __import__("threading").Lock()


def _bg(iid, *jobs):
    """Microsoft-werk op de achtergrond (de knop hoeft niet te wachten); één tegelijk, zodat categorie zetten en
    verplaatsen (dat geeft het bericht een nieuw id) elkaar niet in de weg zitten."""
    import sqlite3
    import threading
    db_path = current_app.config["DB_PATH"]

    def run():
        with _bg_lock:
            conn = sqlite3.connect(db_path, timeout=30)
            conn.row_factory = sqlite3.Row
            try:
                box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
                for job in jobs:
                    try:
                        if job == "categorie":
                            apply_categories(conn, iid, box)
                        elif job == "verplaatsen":
                            archive_mails(conn, iid, box, _archive_folder(conn))
                        elif job == "terugzetten":
                            archive_mails(conn, iid, box, _archive_folder(conn), back=True)
                    except Exception as exc:  # pragma: no cover
                        print(f"[WorkPortal] {job} mislukt (factuur {iid}): {exc}", flush=True)
            finally:
                conn.close()
    threading.Thread(target=run, daemon=True).start()


def _archive_bg(iid):
    _bg(iid, "categorie", "verplaatsen")


@bp.route("/categorieen", methods=["POST"])
def categories_refresh():
    """Beheer: categorielijst (met kleuren) en de categorieën van de factuurmails nu opnieuw ophalen,
    of de categorieën bij alle openstaande/recente facturen opnieuw zetten volgens de status."""
    if not (can("crediteuren", 3) or can("beheer", 3)):
        abort(403)
    conn = get_db()
    back = safe_path(request.form.get("terug"), url_for("crediteuren.index"))
    if not mail_configured():
        flash("De Microsoft-koppeling is niet ingesteld.", "error")
        return redirect(back)
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    if request.form.get("action") == "toepassen":
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM invoices WHERE source = 'mail' AND mail_id IS NOT NULL AND (status NOT IN ('snelstart', 'afgewezen')"
            " OR updated_at >= ?) ORDER BY id", ((now_utc() - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),))]
        for iid in ids:
            _bg(iid, "categorie")
        flash(f"De Outlook-categorieën worden bij {len(ids)} factuurmail(s) bijgewerkt volgens de status (op de achtergrond).", "ok")
        return redirect(back)
    from .mail import _graph_token
    _set(conn, "cred_cat_at", "")
    try:
        sync_categories(conn, box, {"Authorization": f"Bearer {_graph_token(force=True)}"})
    except Exception as exc:  # noqa: BLE001
        flash(f"Categorieën ophalen mislukt: {str(exc)[:200]}", "error")
        return redirect(back)
    err = _setting(conn, "cred_cat_err", "")
    n = len(category_colors(conn))
    flash(err if err else f"Categorieën opnieuw opgehaald: {n} in de categorielijst, en de categorieën van de factuurmails zijn bijgewerkt.",
          "error" if err else "ok")
    return redirect(back)


@bp.after_request
def _sync_category(resp):
    """Na elke wijziging aan een factuurkaart (status, vraag, antwoord, mail, afwijzen …) de Outlook-categorie bijwerken."""
    try:
        iid = (request.view_args or {}).get("iid")
        if request.method == "POST" and iid and resp.status_code < 400 and request.endpoint not in ("crediteuren.delete",):
            r = get_db().execute("SELECT source, mail_id FROM invoices WHERE id = ?", (iid,)).fetchone()
            if r and r["source"] == "mail" and r["mail_id"] and request.endpoint != "crediteuren.mail_archive":
                _bg(iid, "categorie")
    except Exception as exc:  # pragma: no cover
        print(f"[WorkPortal] Categorie bijwerken niet gestart: {exc}", flush=True)
    return resp


@bp.route("/<int:iid>/status", methods=["POST"])
@require(MODULE, BEWERKEN)
def set_status(iid):
    """Twee losse stappen, in willekeurige volgorde:
    - Komdex: 'Verwerkt in Komdex' óf 'Verwerkt buiten Komdex om' (nooit allebei; nog eens klikken = uit);
    - SnelStart: aan/uit.
    De status volgt daaruit: allebei gedaan = afgerond. 'Nieuw' zet alles terug."""
    r = _load(iid)
    if not can("crediteuren", 2):
        abort(403)
    act = request.form.get("status") or {"terug": "nieuw"}.get(request.form.get("action"), request.form.get("action"))
    why = _blocked(r, finishing=False)
    if (act == "snelstart" or (act == "nieuw" and r["snelstart_at"])) and not _may_snelstart(get_db()):
        flash("Verwerkt in SnelStart zetten of terugzetten mag alleen de boekhouder of een beheerder van inkoopfacturen.", "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    if why and act == "snelstart" and _may_archive(get_db()):
        why = None   # de boekhouder mag SnelStart wel zetten terwijl de vraag bij de leverancier loopt (afronden blijft geblokkeerd)
    if why:
        flash(why, "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    conn = get_db()
    now, uid = now_iso(), g.user["id"]
    route = r["route"] if r["status"] != "afgewezen" else None
    ss = bool(r["snelstart_at"]) and r["status"] != "afgewezen"
    msg = None
    if act in ("erp", "buiten"):
        want = "komdex" if act == "erp" else "buiten"
        if route == want:
            route, msg = None, f"{STATUS[act]} uitgezet"
        else:
            route, msg = want, STATUS[act]
            conn.execute("UPDATE invoices SET erp_at=?, erp_by=? WHERE id=?", (now, uid, iid))
    elif act == "snelstart":
        ss = not ss
        msg = "Verwerkt in SnelStart" + ("" if ss else " uitgezet")
        if ss:
            conn.execute("UPDATE invoices SET snelstart_at=?, snelstart_by=? WHERE id=?", (now, uid, iid))
    elif act == "nieuw":
        route, ss, msg = None, False, "Terug naar Nieuw"
    else:
        return redirect(url_for("crediteuren.detail", iid=iid))
    new = ("snelstart" if ss else ("erp" if route == "komdex" else "buiten")) if route else ("ss_eerst" if ss else "nieuw")
    conn.execute("UPDATE invoices SET status=?, route=?, snelstart_at=CASE WHEN ? THEN snelstart_at ELSE NULL END, updated_at=? WHERE id=?",
                 (new, route, 1 if ss else 0, now, iid))
    log(conn, iid, f"Status: {msg}" + (f" → {STATUS[new]}" if STATUS[new] != msg else ""), uid)
    conn.commit()
    if new == "snelstart" and r["status"] != "snelstart":
        _ask_archive(conn, iid, uid)
    elif r["status"] == "snelstart" and new != "snelstart":
        # per ongeluk afgerond en teruggezet: mails weer uit 'Verwerkt' naar Postvak IN, opnieuw afronden later
        if r["source"] == "mail" and r["mail_archive"] in ("verplaatst", "bezig"):
            conn.execute("UPDATE invoices SET mail_archive = 'terug' WHERE id = ?", (iid,))
            conn.commit()
            _bg(iid, "categorie", "terugzetten")
        else:
            conn.execute("UPDATE invoices SET mail_archive = NULL WHERE id = ?", (iid,))
            conn.commit()

    # na het wijzigen een venster: door naar de volgende factuur of op deze kaart blijven
    lane = "komdex" if act in ("erp", "buiten") else ("snelstart" if act == "snelstart" else "")
    return redirect(url_for("crediteuren.detail", iid=iid, gewijzigd=msg, baan=lane or None))


def _blocked(r, finishing=False):
    """Zolang er een vraag bij de leverancier openstaat geen status geven of afronden; met een open interne vraag niet afronden."""
    if r["ext_question"]:
        return "Er staat nog een vraag bij de leverancier open. Rond die eerst af (knop 'Vraag bij leverancier afronden')."
    if finishing and r["question_to"]:
        return f"Er staat nog een vraag open bij {r['question_name'] or 'een collega'}. Afronden kan als die beantwoord of ingetrokken is."
    return None


def _may_snelstart(conn):
    """'Verwerkt in SnelStart' zetten (of weer uitzetten): alleen de boekhouder en wie beheerrechten op inkoopfacturen
    heeft (Beheer > Rechten)."""
    o = archive_owner(conn)
    return can("crediteuren", 3) or (o is not None and g.user["id"] == o)


@bp.route("/<int:iid>/vraag-leverancier-afronden", methods=["POST"])
@require(MODULE, BEWERKEN)
def ext_question_done(iid):
    r = _load(iid)
    if r["ext_question"]:
        conn = get_db()
        conn.execute("UPDATE invoices SET ext_question = 0, updated_at = ? WHERE id = ?", (now_iso(), iid))
        conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, created_by, created_at) VALUES (?,?,?,?,?)",
                     (iid, "mail_klaar", "Vraag bij de leverancier afgerond.", g.user["id"], now_iso()))
        log(conn, iid, "Vraag bij leverancier afgerond", g.user["id"])
        conn.commit()
        flash("Vraag bij de leverancier afgerond. Je kunt weer een status geven.", "ok")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/mail-verwerkt", methods=["POST"])
@require(MODULE, BEWERKEN)
def mail_archive(iid):
    """Antwoord op 'mail naar Verwerkt?': verplaatsen (op de achtergrond) of laten staan; daarna naar 'naar' (volgende factuur e.d.)."""
    r = _load(iid)
    conn = get_db()
    folder = _archive_folder(conn)
    why = _blocked(r, finishing=True) if request.form.get("afronden") == "1" else None
    done = None
    if why:
        flash(why, "error")
    elif r["status"] == "snelstart" and _may_archive(conn) and request.form.get("afronden") == "1":
        if r["source"] != "mail":
            conn.execute("UPDATE invoices SET mail_archive = 'afgerond' WHERE id = ?", (iid,))
            log(conn, iid, "Afgerond door de boekhouder", g.user["id"])
            conn.commit()
            done = "Factuur afgerond"
        elif request.form.get("verplaatsen") == "1":
            conn.execute("UPDATE invoices SET mail_archive = 'bezig' WHERE id = ?", (iid,))
            log(conn, iid, f"Afgerond door de boekhouder; mail naar map '{folder}'", g.user["id"])
            conn.commit()
            _archive_bg(iid)
            done = f"Factuur afgerond, mail gaat naar {folder}"
        else:
            conn.execute("UPDATE invoices SET mail_archive = 'laten' WHERE id = ?", (iid,))
            log(conn, iid, "Afgerond door de boekhouder; mail blijft in het postvak", g.user["id"])
            conn.commit()
            done = "Factuur afgerond"
    if done and not request.form.get("naar"):
        # venster met de drie keuzes: volgende af te ronden factuur, op de kaart blijven of naar het overzicht
        return redirect(url_for("crediteuren.detail", iid=iid, gewijzigd=done, baan="afronden"))
    if done:
        flash(done + ".", "ok")
    nxt = safe_path(request.form.get("naar"), url_for("crediteuren.detail", iid=iid))
    return redirect(nxt)


@bp.route("/<int:iid>/afwijzen", methods=["POST"])
@require(MODULE, BEWERKEN)
def reject(iid):
    r = _load(iid)
    reason = (request.form.get("reason") or "").strip()
    if not reason:
        flash("Geef een reden voor het afwijzen.", "error")
        return redirect(safe_path(request.form.get("terug"), url_for("crediteuren.detail", iid=iid)))
    if r["status"] == "snelstart":
        abort(400)
    if _blocked(r):
        flash(_blocked(r), "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    conn = get_db()
    now, uid = now_iso(), g.user["id"]
    conn.execute("UPDATE invoices SET status='afgewezen', rejected_at=?, rejected_by=?, reject_reason=?, question_to=NULL,"
                 " updated_at=? WHERE id=?", (now, uid, reason[:500], now, iid))
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, created_by, created_at) VALUES (?,?,?,?,?)",
                 (iid, "afwijzing", reason[:2000], uid, now))
    log(conn, iid, "Afgewezen: " + reason[:120], uid)
    conn.commit()

    flash("Factuur afgewezen.", "success")
    back = safe_path(request.form.get("terug"), "")
    if back:
        return redirect(back)
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/vraag", methods=["POST"])
@require(MODULE, BEWERKEN)
def ask(iid):
    r = _load(iid)
    to = request.form.get("to_user", type=int)
    body = (request.form.get("body") or "").strip()
    target = query("SELECT id, name FROM users WHERE id = ? AND active = 1", (to,), one=True) if to else None
    if not target or not body:
        flash("Kies een collega en schrijf je vraag.", "error")
        return redirect(url_for("crediteuren.detail", iid=iid))
    conn = get_db()
    now, uid = now_iso(), g.user["id"]
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, to_user, created_by, created_at) VALUES (?,?,?,?,?,?)",
                 (iid, "vraag", body[:4000], target["id"], uid, now))
    conn.execute("UPDATE invoices SET question_to=?, question_by=?, question_at=?, updated_at=? WHERE id=?",
                 (target["id"], uid, now, now, iid))
    log(conn, iid, f"Vraag gesteld aan {target['name']}", uid)
    conn.commit()
    if target["id"] != uid:
        _notify(target["id"], f"Vraag over factuur {r['supplier'] or ''} {r['invoice_no'] or ''}".strip(),
                f"{g.user['name']} vraagt: {body[:400]}", iid)
    flash(f"Vraag gesteld aan {target['name']}.", "success")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/reactie", methods=["POST"])
@require(MODULE)
def comment(iid):
    r = _load(iid)
    body = (request.form.get("body") or "").strip()
    if not body:
        return redirect(url_for("crediteuren.detail", iid=iid))
    acc = 1 if request.form.get("for_accounting") else 0
    uid = g.user["id"]
    answers = bool(r["question_to"]) and (r["question_to"] == uid or request.form.get("close_question"))
    if not can(MODULE, BEWERKEN) and r["question_to"] != uid:
        abort(403)
    conn = get_db()
    now = now_iso()
    kind = "antwoord" if answers else ("boekhouding" if acc else "opmerking")
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, for_accounting, created_by, created_at) VALUES (?,?,?,?,?,?)",
                 (iid, kind, body[:4000], acc, uid, now))
    if answers:
        asker = r["question_by"]
        conn.execute("UPDATE invoices SET question_to=NULL, updated_at=? WHERE id=?", (now, iid))
        log(conn, iid, "Vraag beantwoord", uid)
        conn.commit()
        if asker and asker != uid:
            _notify(asker, f"Antwoord op je vraag over factuur {r['supplier'] or ''} {r['invoice_no'] or ''}".strip(),
                    f"{g.user['name']}: {body[:400]}", iid)
    else:
        log(conn, iid, "Opmerking voor de boekhouding" if acc else "Opmerking geplaatst", uid)
        conn.commit()
    return redirect(url_for("crediteuren.detail", iid=iid) + "#gesprek")


@bp.route("/<int:iid>/opmerking/<int:nid>/afgehandeld", methods=["POST"])
@require(MODULE, BEWERKEN)
def note_done(iid, nid):
    n = query("SELECT * FROM invoice_notes WHERE id = ? AND invoice_id = ?", (nid, iid), one=True) or abort(404)
    execute("UPDATE invoice_notes SET handled = ? WHERE id = ?", (0 if n["handled"] else 1, nid))
    if n["for_accounting"]:
        conn = get_db()
        log(conn, iid, "Opmerking voor de boekhouding " + ("weer open gezet" if n["handled"] else "afgehandeld"), g.user["id"])
        conn.commit()
    return redirect(url_for("crediteuren.detail", iid=iid) + "#gesprek")


@bp.route("/<int:iid>/neerleggen", methods=["POST"])
@require(MODULE, BEWERKEN)
def park(iid):
    """Factuur neerleggen bij een collega om uit te zoeken: hij gaat uit de verwerkstroom tot de collega hem teruggeeft."""
    r = _load(iid)
    to = request.form.get("to_user", type=int)
    note = (request.form.get("note") or "").strip()[:2000]
    target = query("SELECT id, name FROM users WHERE id = ? AND active = 1", (to,), one=True) if to else None
    if not target or not note:
        flash("Kies een collega en schrijf wat er uitgezocht moet worden.", "error")
        return redirect(url_for("crediteuren.detail", iid=iid) + "#gesprek")
    conn, now, uid = get_db(), now_iso(), g.user["id"]
    conn.execute("UPDATE invoices SET parked_with = ?, parked_by = ?, parked_at = ?, parked_note = ?, updated_at = ? WHERE id = ?",
                 (target["id"], uid, now, note, now, iid))
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, to_user, created_by, created_at) VALUES (?,?,?,?,?,?)",
                 (iid, "opmerking", f"Neergelegd bij {target['name']} om uit te zoeken: {note}", target["id"], uid, now))
    log(conn, iid, f"Neergelegd bij {target['name']}", uid)
    conn.commit()
    if target["id"] != uid:
        _notify(target["id"], f"Factuur uitzoeken: {r['supplier'] or ''} {r['invoice_no'] or ''}".strip(),
                f"{g.user['name']} heeft deze factuur bij je neergelegd: {note[:400]}", iid)
    flash(f"Neergelegd bij {target['name']}. De factuur komt niet meer in de verwerkstroom tot {target['name']} hem teruggeeft.", "success")
    nxt = query(f"SELECT id FROM invoices WHERE id <> ? AND question_to IS NULL{FLOW_OK}"
                + f" AND status IN ({','.join('?' * len(OPEN))}) ORDER BY received_at, id LIMIT 1", [iid, *OPEN], one=True)
    return redirect(url_for("crediteuren.detail", iid=nxt["id"]) if nxt and request.form.get("verder") else url_for("crediteuren.index"))


@bp.route("/<int:iid>/teruggeven", methods=["POST"])
@require(MODULE)
def unpark(iid):
    r = _load(iid)
    uid = g.user["id"]
    if not r["parked_with"]:
        return redirect(url_for("crediteuren.detail", iid=iid))
    if uid not in (r["parked_with"], r["parked_by"]) and not can(MODULE, BEHEER):
        abort(403)
    note = (request.form.get("note") or "").strip()[:2000]
    conn, now = get_db(), now_iso()
    conn.execute("UPDATE invoices SET parked_with = NULL, parked_at = NULL, parked_note = NULL, updated_at = ? WHERE id = ?", (now, iid))
    by_me = uid == r["parked_with"]
    txt = (f"Uitgezocht en teruggegeven door {g.user['name']}" if by_me else f"Teruggehaald van {r['parked_name'] or 'collega'}") + (f": {note}" if note else "")
    conn.execute("INSERT INTO invoice_notes (invoice_id, kind, body, created_by, created_at) VALUES (?,?,?,?,?)", (iid, "antwoord" if by_me else "opmerking", txt, uid, now))
    log(conn, iid, "Teruggegeven" if by_me else "Teruggehaald", uid)
    conn.commit()
    if by_me and r["parked_by"] and r["parked_by"] != uid:
        _notify(r["parked_by"], f"Factuur terug: {r['supplier'] or ''} {r['invoice_no'] or ''}".strip(), txt[:400], iid)
    flash("Teruggegeven: de factuur staat weer in de verwerkstroom." if by_me else "Teruggehaald.", "success")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/vraag-intrekken", methods=["POST"])
@require(MODULE, BEWERKEN)
def question_cancel(iid):
    """Open vraag aan een collega intrekken (de melding 'Vraag open bij …' verdwijnt)."""
    r = _load(iid)
    if r["question_to"] and not (r["question_by"] == g.user["id"] or (can(MODULE, BEHEER) and r["question_to"] != g.user["id"])):
        abort(403)   # alleen wie de vraag stelde (of de beheerder) trekt hem in
    if r["question_to"]:
        conn = get_db()
        conn.execute("UPDATE invoices SET question_to = NULL, question_by = NULL, question_at = NULL, updated_at = ? WHERE id = ?",
                     (now_iso(), iid))
        log(conn, iid, f"Vraag aan {r['question_name'] or 'collega'} ingetrokken", g.user["id"])
        conn.commit()
        flash("Vraag ingetrokken.", "ok")
    return redirect(url_for("crediteuren.detail", iid=iid))


@bp.route("/<int:iid>/bericht/<int:nid>/verwijderen", methods=["POST"])
@require(MODULE, BEWERKEN)
def note_delete(iid, nid):
    """Mail of opmerking uit het gesprek halen (alleen in WorkPortal; de mail blijft in Outlook staan)."""
    n = query("SELECT * FROM invoice_notes WHERE id = ? AND invoice_id = ?", (nid, iid), one=True) or abort(404)
    mine = n["created_by"] == g.user["id"]
    if n["kind"] == "afwijzing" or not (n["kind"] in ("mail_uit", "mail_in") or mine or can(MODULE, BEHEER)):
        abort(403)
    conn = get_db()
    label = {"mail_uit": "mail aan leverancier", "mail_in": "reactie leverancier"}.get(n["kind"], n["kind"])
    conn.execute("DELETE FROM invoice_notes WHERE id = ?", (nid,))
    if n["kind"] == "vraag":
        # de vraag is weg, dus de factuur wacht ook niet meer op die collega
        conn.execute("UPDATE invoices SET question_to = NULL, question_by = NULL, question_at = NULL WHERE id = ? AND question_to = ?",
                     (iid, n["to_user"]))
        label = "vraag aan collega"
    log(conn, iid, f"Uit het gesprek verwijderd: {label} van {n['created_at'][:16].replace('T', ' ')} ({(n['body'] or '')[:60]})", g.user["id"])
    conn.commit()
    flash("Verwijderd uit het gesprek.", "ok")
    return redirect(url_for("crediteuren.detail", iid=iid) + ("#extern" if n["kind"] in ("mail_uit", "mail_in") else "#gesprek"))


@bp.route("/<int:iid>/verwijderen", methods=["POST"])
@require(MODULE, BEHEER)
def delete(iid):
    r = _load(iid)
    from .util import delete_file
    for fr in query("SELECT id FROM files WHERE entity = 'invoice' AND entity_id = ?", (iid,)):
        delete_file(fr["id"])
    execute("DELETE FROM invoices WHERE id = ?", (iid,))
    flash(f"Factuur {r['supplier'] or ''} {r['invoice_no'] or ''} verwijderd.".replace("  ", " "), "success")
    return redirect(url_for("crediteuren.index"))


# ------------------------------------------------------------------ archief: facturen uit de map 'Verwerkt' ophalen

HIST_BATCH = 20


def hist_state(conn):
    return {"state": _setting(conn, "cred_hist_state", "") or "", "from": _setting(conn, "cred_hist_from", "") or "",
            "cursor": _setting(conn, "cred_hist_cursor", "") or "", "n": int(_setting(conn, "cred_hist_n", "0") or 0),
            "seen": int(_setting(conn, "cred_hist_seen", "0") or 0), "error": _setting(conn, "cred_hist_error", "") or "",
            "done_at": _setting(conn, "cred_hist_done", "") or ""}


def hist_batch(conn, upload_dir):
    """Eén portie mails uit de Verwerkt-map (nieuwste eerst, tot de gekozen datum) als afgeronde factuurkaart opslaan.
    Er wordt niets in de mailbox veranderd. Dubbele facturen (zelfde PDF of zelfde nummer+leverancier) worden overgeslagen."""
    from .mail import _graph_token, graph_retry, graph_error_text, graph_folder_id
    st = hist_state(conn)
    if st["state"] != "bezig":
        return 0
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    fid = graph_folder_id(box, _archive_folder(conn))
    headers = {"Authorization": f"Bearer {_graph_token()}"}
    flt = f"receivedDateTime ge {st['from']}T00:00:00Z"
    if st["cursor"]:
        flt += f" and receivedDateTime lt {st['cursor']}"
    r = graph_retry("GET", f"https://graph.microsoft.com/v1.0/users/{box}/mailFolders/{fid}/messages?$filter={flt}"
                           f"&$select=id,subject,from,receivedDateTime,hasAttachments,conversationId,categories"
                           f"&$orderby=receivedDateTime desc&$top={HIST_BATCH}", headers=headers, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Map '{_archive_folder(conn)}' lezen: " + graph_error_text(r.status_code, "mislukt"))
    msgs = r.json().get("value", [])
    if not msgs:
        _set(conn, "cred_hist_state", "klaar")
        _set(conn, "cred_hist_done", now_iso())
        return 0
    cmap = category_map(conn)
    new = 0
    for m in msgs:
        _set(conn, "cred_hist_cursor", m.get("receivedDateTime") or st["cursor"])
        _set(conn, "cred_hist_seen", str(int(_setting(conn, "cred_hist_seen", "0") or 0) + 1))
        if not m.get("hasAttachments"):
            continue
        ar = _graph_get(f"https://graph.microsoft.com/v1.0/users/{box}/messages/{m['id']}/attachments", headers=headers, timeout=60)
        if ar.status_code >= 400:
            continue
        files = []
        for a in ar.json().get("value", []):
            if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or a.get("isInline"):
                continue
            data = base64.b64decode(a.get("contentBytes") or "")
            if data:
                files.append((a.get("name") or "bijlage", data, a.get("contentType") or "application/octet-stream"))
        pdfs = [f for f in files if f[1].startswith(b"%PDF")]
        if not pdfs:
            continue
        scored = sorted(((invoice_score(extract(f[1]), f[0]), f) for f in pdfs), key=lambda t: -t[0])
        main = scored[0][1]
        frm = (m.get("from") or {}).get("emailAddress") or {}
        received = (m.get("receivedDateTime") or "").replace("Z", "+00:00")
        maildata = {"key": m["id"], "conv": m.get("conversationId"), "from_addr": (frm.get("address") or "").lower(),
                    "from_name": frm.get("name"), "subject": m.get("subject"), "received": received or None}
        iid, created = create_invoice(conn, upload_dir, main[1], main[0], source="mail", extra=[f for f in files if f is not main], mail=maildata)
        if not created:
            continue
        cats = set(m.get("categories") or [])
        route = "komdex" if cmap.get("komdex") in cats else ("buiten" if cmap.get("buiten") in cats else None)
        when = m.get("receivedDateTime") or now_iso()
        if cmap.get("afgewezen") and cmap["afgewezen"] in cats:
            conn.execute("UPDATE invoices SET status = 'afgewezen', rejected_at = ?, reject_reason = 'Afgewezen (uit het archief)', mail_archive = 'afgerond' WHERE id = ?",
                         (when, iid))
            status_txt = "Afgewezen"
        else:
            conn.execute("UPDATE invoices SET status = 'snelstart', route = ?, erp_at = ?, snelstart_at = ?, mail_archive = 'afgerond' WHERE id = ?",
                         (route, when, when, iid))
            status_txt = STATUS["snelstart"]
        log(conn, iid, f"Uit het archief opgehaald (map '{_archive_folder(conn)}'): status {status_txt}")
        conn.commit()
        new += 1
    _set(conn, "cred_hist_n", str(int(_setting(conn, "cred_hist_n", "0") or 0) + new))
    conn.commit()
    return new


def scheduled_hist(conn, app, state):
    """Archief ophalen op de achtergrond: elke minuut een portie, tot de gekozen datum."""
    if _setting(conn, "cred_hist_state", "") != "bezig" or not mail_configured():
        return
    t = now_utc().timestamp()
    if t - state.get("cred_hist", 0) < 60:
        return
    state["cred_hist"] = t
    try:
        hist_batch(conn, _upload_dir(app))
        _set(conn, "cred_hist_error", "")
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        _set(conn, "cred_hist_error", str(exc)[:300])
        traceback.print_exc()
    conn.commit()


@bp.route("/archief", methods=["POST"])
@require(MODULE, BEHEER)
def hist_start():
    conn = get_db()
    act = request.form.get("action")
    if act == "stop":
        _set(conn, "cred_hist_state", "gestopt")
        flash("Archief ophalen gestopt. Je kunt het later verder laten gaan.", "ok")
    else:
        frm = (request.form.get("vanaf") or "")[:10]
        try:
            datetime.strptime(frm, "%Y-%m-%d")
        except ValueError:
            flash("Kies een geldige datum.", "error")
            return redirect(url_for("crediteuren.index"))
        st = hist_state(conn)
        if act == "verder" and st["from"] == frm and st["cursor"]:
            pass   # verder vanaf waar hij was
        else:
            _set(conn, "cred_hist_cursor", "")
            _set(conn, "cred_hist_n", "0")
            _set(conn, "cred_hist_seen", "0")
        _set(conn, "cred_hist_from", frm)
        _set(conn, "cred_hist_state", "bezig")
        _set(conn, "cred_hist_error", "")
        from .util import audit
        audit("archief ophalen gestart", "crediteuren", None, f"vanaf {frm}")
        flash(f"Archief ophalen gestart: facturen uit '{_archive_folder(conn)}' vanaf {datetime.strptime(frm, '%Y-%m-%d').strftime('%d-%m-%Y')}. "
              "Dit loopt op de achtergrond (ongeveer 20 mails per minuut).", "ok")
    conn.commit()
    return redirect(url_for("crediteuren.index", filter="alle"))


@bp.route("/<int:iid>/herinnering", methods=["POST"])
@require(MODULE, BEWERKEN)
def reminder(iid):
    """Betalingsherinnering van de leverancier: afhandelen (met opmerking), toch een gewone factuur, of handmatig markeren."""
    r = _load(iid)
    conn = get_db()
    act = request.form.get("action")
    now = now_iso()
    if act == "af":
        note = (request.form.get("note") or "").strip()[:1000] or None
        conn.execute("UPDATE invoices SET reminder_done_at = ?, reminder_done_by = ?, reminder_note = ?, updated_at = ? WHERE id = ?",
                     (now, g.user["id"], note, now, iid))
        log(conn, iid, "Betalingsherinnering afgewerkt" + (f": {note}" if note else ""), g.user["id"])
        flash("Herinnering afgewerkt.", "ok")
    elif act == "open":
        conn.execute("UPDATE invoices SET reminder_done_at = NULL, reminder_done_by = NULL, updated_at = ? WHERE id = ?", (now, iid))
        log(conn, iid, "Betalingsherinnering weer open", g.user["id"])
    elif act == "geen":
        conn.execute("UPDATE invoices SET is_reminder = 0, reminder_done_at = NULL, updated_at = ? WHERE id = ?", (now, iid))
        log(conn, iid, "Geen herinnering: als gewone factuur behandelen", g.user["id"])
        flash("Staat weer bij de gewone facturen.", "ok")
    elif act == "wel":
        orig = None
        if r["invoice_no"]:
            o = conn.execute("SELECT id FROM invoices WHERE invoice_no = ? AND IFNULL(is_reminder, 0) = 0 AND id <> ? ORDER BY id LIMIT 1",
                             (r["invoice_no"], iid)).fetchone()
            orig = o["id"] if o else None
        conn.execute("UPDATE invoices SET is_reminder = 1, reminder_of = COALESCE(reminder_of, ?), reminder_done_at = NULL, updated_at = ? WHERE id = ?",
                     (orig, now, iid))
        log(conn, iid, "Gemarkeerd als betalingsherinnering", g.user["id"])
        conn.commit()
        moved = move_reminder_mail(conn, iid)
        flash("Gemarkeerd als betalingsherinnering: staat nu bij Herinneringen" + (" en de mail staat in de map 02-Aanmaningen." if moved else "."), "ok")
    conn.commit()
    if act == "af":
        nxt = conn.execute("SELECT id FROM invoices WHERE is_reminder = 1 AND reminder_done_at IS NULL ORDER BY received_at LIMIT 1").fetchone()
        return redirect(url_for("crediteuren.detail", iid=nxt["id"]) if nxt else url_for("crediteuren.reminders"))
    return redirect(url_for("crediteuren.detail", iid=iid))


def mark_existing_reminders(conn):
    """Eenmalig: bestaande kaarten met 'herinnering'/'aanmaning' in het onderwerp markeren als betalingsherinnering."""
    if _setting(conn, "cred_rem_scan", "") == "1":
        return
    for r in conn.execute("SELECT id, mail_subject, status, invoice_no, supplier FROM invoices WHERE IFNULL(is_reminder, 0) = 0").fetchall():
        if r["mail_subject"] and REMINDER_RE.search(_FWD_SUBJ.sub("", r["mail_subject"])):
            o = conn.execute("SELECT id FROM invoices WHERE invoice_no = ? AND supplier = ? AND IFNULL(is_reminder, 0) = 0 AND id <> ? ORDER BY id LIMIT 1",
                             (r["invoice_no"], r["supplier"], r["id"])).fetchone() if r["invoice_no"] else None
            done = now_iso() if r["status"] in ("snelstart", "afgewezen") else None
            conn.execute("UPDATE invoices SET is_reminder = 1, reminder_of = ?, reminder_done_at = ? WHERE id = ?", (o["id"] if o else None, done, r["id"]))
            log(conn, r["id"], "Herkend als betalingsherinnering (onderwerp van de mail)")
            if not done:
                conn.commit()
                move_reminder_mail(conn, r["id"])
    _set(conn, "cred_rem_scan", "1")
    conn.commit()


@bp.route("/herinneringen")
@require(MODULE)
def reminders():
    """Tabblad Herinneringen: betalingsherinneringen van leveranciers, apart af te werken door de boekhouding."""
    f = request.args.get("f") or "open"
    q = (request.args.get("q") or "").strip()
    where = ["i.is_reminder = 1", "i.reminder_done_at IS NULL" if f == "open" else ("i.reminder_done_at IS NOT NULL" if f == "af" else "1=1")]
    params = []
    for t in [t for t in q.split() if t][:6]:
        where.append("(i.supplier LIKE ? OR i.invoice_no LIKE ? OR i.mail_subject LIKE ? OR i.mail_from LIKE ? OR printf('%.2f', i.amount_incl) LIKE ?)")
        params += [f"%{t}%"] * 4 + [f"%{t.replace('.', '').replace(',', '.')}%"]
    rows = query("SELECT i.*, o.id AS orig_id, o.status AS orig_status, o.snelstart_at AS orig_ss, u.name AS done_name FROM invoices i"
                 " LEFT JOIN invoices o ON o.id = i.reminder_of LEFT JOIN users u ON u.id = i.reminder_done_by"
                 " WHERE " + " AND ".join(where) + " ORDER BY i.received_at DESC LIMIT 500", params)
    c = query("SELECT SUM(reminder_done_at IS NULL) AS o, SUM(reminder_done_at IS NOT NULL) AS a, COUNT(*) AS t FROM invoices WHERE is_reminder = 1", one=True)
    counts = {"open": c["o"] or 0, "af": c["a"] or 0, "alle": c["t"] or 0}
    return render_template("crediteuren/herinneringen.html", rows=rows, f=f, q=q, counts=counts, STATUS=STATUS, STATUS_BADGE=STATUS_BADGE)


def reminder_count():
    if "_cred_rem" not in g:
        g._cred_rem = (query("SELECT COUNT(*) AS n FROM invoices WHERE is_reminder = 1 AND reminder_done_at IS NULL", one=True)["n"] or 0) if can(MODULE) else 0
    return g._cred_rem


REMINDER_FOLDER = "02-Aanmaningen"


def move_reminder_mail(conn, iid):
    """Mail van een betalingsherinnering naar de map 02-Aanmaningen (instelling cred_reminder_folder; leeg = laten staan)."""
    folder = (_setting(conn, "cred_reminder_folder", REMINDER_FOLDER) or "").strip()
    r = conn.execute("SELECT source, mail_id FROM invoices WHERE id = ?", (iid,)).fetchone()
    if not folder or not r or r["source"] != "mail" or not r["mail_id"] or not mail_configured():
        return None
    from .mail import graph_folder_id, graph_move
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    try:
        new_id = graph_move(box, r["mail_id"].split(":")[0], graph_folder_id(box, folder))
        if new_id:
            conn.execute("UPDATE invoices SET mail_id = ? WHERE id = ?", (new_id, iid))
        log(conn, iid, f"Mail verplaatst naar de map '{folder}'")
        conn.commit()
        return True
    except Exception as exc:  # noqa: BLE001 - verplaatsen is bijzaak
        log(conn, iid, f"Mail naar '{folder}' verplaatsen mislukt: {str(exc)[:200]}")
        conn.commit()
        return False


# ------------------------------------------------------------------ mailcontrole: waar staan de mails van open facturen?

def mail_locations(conn, box=None):
    """Voor elke factuur die nog niet door de boekhouder is afgerond: in welke map staat de factuurmail?
    Geeft {mapnaam: [factuur-rijen]} met de speciale groepen 'Geen mail (geüpload)' en 'Niet gevonden (verwijderd?)'."""
    from .mail import graph_message, _gcall, GraphError
    box = box or _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    names = {}

    def fname(fid):
        if fid not in names:
            try:
                names[fid] = _gcall("GET", f"/users/{box}/mailFolders/{fid}", params={"$select": "displayName"}).get("displayName") or "?"
            except GraphError:
                names[fid] = "?"
        return names[fid]
    rows = conn.execute("SELECT id, supplier, invoice_no, status, mail_id, mail_from, mail_conv, mail_subject, mail_archive, source, received_at FROM invoices"
                        " WHERE IFNULL(is_reminder, 0) = 0 AND (status IN ('nieuw','erp','buiten','ss_eerst')"
                        " OR (status = 'snelstart' AND IFNULL(mail_archive, '') IN ('', 'gevraagd', 'mislukt')))"
                        " ORDER BY received_at").fetchall()
    from concurrent.futures import ThreadPoolExecutor
    mails = [r for r in rows if r["source"] == "mail" and r["mail_id"]]
    with ThreadPoolExecutor(max_workers=8) as ex:   # parallel: honderden mails binnen een paar seconden
        found = dict(zip([r["id"] for r in mails],
                         ex.map(lambda r: (graph_message(box, r["mail_id"].split(":")[0], fields="id,parentFolderId") or {}).get("parentFolderId"), mails)))
    # niet gevonden op het bewaarde id: de mail is verplaatst (in Outlook krijgt een verplaatste mail een nieuw id).
    # Zoeken op ontvangsttijd + afzender (of de mailwisseling) en het id bijwerken.
    lost = [r for r in mails if not found.get(r["id"])]

    def relink(r):
        """Eerst via de mailwisseling (conversationId), dan op ontvangsttijd (±2 min) met dezelfde afzender."""
        frm = (r["mail_from"] or "").lower()
        def pick(cands):
            same = [m for m in cands if (((m.get("from") or {}).get("emailAddress") or {}).get("address") or "").lower() == frm]
            att = [m for m in same if m.get("hasAttachments")] or same
            if r["received_at"]:
                rec = (r["received_at"] or "")[:19]
                exact = [m for m in att if (m.get("receivedDateTime") or "")[:19] == rec]
                if exact:
                    return exact[0]
            return att[0] if len(att) == 1 else None
        # 1. zoeken op factuurnummer (onderwerp, tekst, bijlagenaam), anders op het onderwerp van de factuurmail
        for term in [x for x in (r["invoice_no"], r["mail_subject"]) if x and len(x.strip()) >= 4]:
            try:
                q = '"' + re.sub(r'["\\]', " ", term.strip())[:120] + '"'
                cands = _gcall("GET", f"/users/{box}/messages", params={"$search": q,
                               "$select": "id,parentFolderId,from,receivedDateTime,hasAttachments,subject", "$top": "25"}).get("value") or []
                same = [m for m in cands if (((m.get("from") or {}).get("emailAddress") or {}).get("address") or "").lower() == frm]
                pool = [m for m in (same or cands) if m.get("hasAttachments")] or (same or cands)
                rec = (r["received_at"] or "")[:19]
                exact = [m for m in pool if rec and (m.get("receivedDateTime") or "")[:19] == rec]
                if exact or len(pool) == 1 or (same and pool):
                    return (exact or pool)[0]
            except GraphError:
                pass
        if r["mail_conv"]:
            try:
                esc = r["mail_conv"].replace("'", "''")
                hit = pick(_gcall("GET", f"/users/{box}/messages", params={"$filter": f"conversationId eq '{esc}'",
                           "$select": "id,parentFolderId,from,receivedDateTime,hasAttachments", "$top": "50"}).get("value") or [])
                if hit:
                    return hit
            except GraphError:
                pass
        rec = (r["received_at"] or "")[:19]
        if len(rec) == 19:
            try:
                t0 = datetime.strptime(rec, "%Y-%m-%dT%H:%M:%S")
                lo, hi = (t0 - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"), (t0 + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
                return pick(_gcall("GET", f"/users/{box}/messages", params={"$filter": f"receivedDateTime ge {lo} and receivedDateTime le {hi}",
                            "$select": "id,parentFolderId,from,receivedDateTime,hasAttachments", "$top": "25"}).get("value") or [])
            except (GraphError, ValueError):
                return None
        return None
    if lost:
        with ThreadPoolExecutor(max_workers=8) as ex:
            hits = list(ex.map(relink, lost))
        g._relinked = (sum(1 for h in hits if h), len(lost))
        for r, hit in zip(lost, hits):
            if hit:
                old = r["mail_id"].split(":")[0]
                conn.execute("UPDATE invoices SET mail_id = ? WHERE id = ?", (hit["id"] + r["mail_id"][len(old):], r["id"]))
                found[r["id"]] = hit.get("parentFolderId")
        conn.commit()
    out = {}
    for r in rows:
        if r["source"] != "mail" or not r["mail_id"]:
            key, fid = "Geen mail (geüpload of met de hand)", None
        else:
            fid = found.get(r["id"])
            key = fname(fid) if fid else "Niet gevonden (verwijderd of definitief weg)"
        out.setdefault(key, []).append(dict(r, folder_id=fid))
    return out


@bp.route("/mailcontrole", methods=["GET", "POST"])
@require(MODULE, BEHEER)
def mail_check():
    """Beheer: waar staan de mails van de facturen die nog open zijn (of door de boekhouder afgerond moeten worden)?"""
    conn = get_db()
    if not mail_configured():
        flash("De mailbox is niet gekoppeld.", "error")
        return redirect(url_for("crediteuren.index"))
    box = _setting(conn, "cred_mailbox", DEFAULT_MAILBOX)
    if request.method == "POST" and request.form.get("action") == "afronden":
        ids = [int(x) for x in request.form.getlist("iid") if x.isdigit()]
        n = 0
        for iid in ids[:500]:
            r = conn.execute("SELECT id, status FROM invoices WHERE id = ?", (iid,)).fetchone()
            if not r or r["status"] != "snelstart":
                continue   # alleen wat al in Komdex en SnelStart verwerkt is
            conn.execute("UPDATE invoices SET mail_archive = 'verplaatst' WHERE id = ?", (iid,))
            log(conn, iid, f"Afgerond (mailcontrole): de mail stond al in '{request.form.get('map') or 'de Verwerkt-map'}'", g.user["id"])
            n += 1
        conn.commit()
        flash(f"{n} factu{'ren' if n != 1 else 'ur'} afgerond." + (" Facturen die nog niet in Komdex én SnelStart verwerkt zijn, zijn overgeslagen." if n < len(ids) else ""), "ok")
        return redirect(url_for("crediteuren.mail_check"))
    if request.method == "POST":
        from .mail import graph_move, graph_wellknown_id, GraphError
        inbox = graph_wellknown_id(box, "inbox")
        ids = [int(x) for x in request.form.getlist("iid") if x.isdigit()]
        n = 0
        for iid in ids[:500]:
            r = conn.execute("SELECT id, mail_id FROM invoices WHERE id = ? AND source = 'mail'", (iid,)).fetchone()
            if not r or not r["mail_id"]:
                continue
            mid = r["mail_id"].split(":")[0]
            folder_from = request.form.get("map") or ""
            if folder_from == _archive_folder(conn):   # hele mailwisseling terug, zodat alles bij elkaar blijft
                k, err = archive_mails(conn, iid, box, folder_from, back=True)
                if err:
                    continue
            else:
                try:
                    nid = graph_move(box, mid, inbox)
                except GraphError:
                    continue
                if nid:
                    conn.execute("UPDATE invoices SET mail_id = ? WHERE id = ?", (nid + r["mail_id"][len(mid):], iid))
            conn.execute("UPDATE invoices SET mail_archive = NULL WHERE id = ? AND mail_archive = 'verplaatst'", (iid,))
            log(conn, iid, "Mail(wisseling) teruggezet naar Postvak IN (mailcontrole)", g.user["id"])
            conn.commit()
            n += 1
        flash(f"{n} mail{'s' if n != 1 else ''} teruggezet naar Postvak IN.", "ok")
        return redirect(url_for("crediteuren.mail_check"))
    try:
        groups = mail_locations(conn, box)
    except Exception as exc:  # noqa: BLE001
        flash(f"Mailbox lezen mislukt: {exc}", "error")
        return redirect(url_for("crediteuren.index"))
    from .mail import graph_wellknown_id
    inbox_name = None
    try:
        from .mail import _gcall
        inbox_name = _gcall("GET", f"/users/{box}/mailFolders/inbox", params={"$select": "displayName"}).get("displayName")
    except Exception:  # noqa: BLE001
        pass
    rl = getattr(g, "_relinked", None)
    if rl:
        flash(f"{rl[0]} van de {rl[1]} mails met een verouderde koppeling (verplaatst in Outlook) zijn teruggevonden en opnieuw gekoppeld.", "ok" if rl[0] else "error")
    total = sum(len(v) for v in groups.values())
    order = sorted(groups.items(), key=lambda kv: (kv[0] != inbox_name, -len(kv[1])))
    return render_template("crediteuren/mailcontrole.html", groups=order, total=total, inbox_name=inbox_name, box=box, STATUS=STATUS,
                           done_folder=_archive_folder(conn))
