"""Bureaubladmelding / badge: getal op het app-icoon (telefoon, als WorkPortal op het beginscherm staat): openstaande acties van de gebruiker.
Per gebruiker instelbaar welke acties meetellen (Mijn account)."""
import json

from flask import g

from .permissions import can

DEFAULT = ("taken", "inkoop", "verkoop_klaar")


def _sources():
    from . import werk, taken, crediteuren, debiteuren
    return [
        # sleutel, omschrijving, beschikbaar?, aantal
        ("taken", "Taken: nieuw of voor vandaag", lambda: True, lambda: taken.open_count(g.user["id"])),
        ("inkoop", "Inkoopfacturen: wat jij moet doen (vragen aan jou; boekhouder: boeken en afronden)",
         lambda: can("crediteuren"), lambda: crediteuren.open_counts().get("todo", 0)),
        ("inkoop_herinneringen", "Inkoopfacturen: betalingsherinneringen van leveranciers",
         lambda: can("crediteuren"), crediteuren.reminder_count),
        ("verkoop_klaar", "Verkoopfacturen: klaar te zetten of goed te keuren door jou",
         lambda: can("debiteuren"), debiteuren.send_count),
        ("verkoop_herinneringen", "Verkoopfacturen: herinneringen klaar om te versturen",
         lambda: can("debiteuren"), debiteuren.pending_count),
        ("verkoop_vervallen", "Verkoopfacturen: vervallen facturen",
         lambda: can("debiteuren"), debiteuren.open_counts),
        ("orders", "Orders: nieuwe orders uit Komdex", lambda: can("orders", 2), werk.inbox_count),
    ]


def chosen(user=None):
    user = user or g.user
    try:
        v = json.loads(user["badge_sources"]) if user["badge_sources"] else None
    except (ValueError, TypeError, IndexError, KeyError):
        v = None
    return set(DEFAULT if v is None else v)


def options():
    """[(sleutel, omschrijving, aan?, aantal)] voor de instellingen; alleen wat de gebruiker mag zien."""
    sel = chosen()
    out = []
    for key, label, ok, fn in _sources():
        if not ok():
            continue
        try:
            n = int(fn() or 0)
        except Exception:  # noqa: BLE001 - een telling die faalt mag het icoon niet breken
            n = 0
        out.append((key, label, key in sel, n))
    return out


def count():
    return sum(n for key, _, on, n in options() if on)
