"""
Holt die Events der Merkur Spiel-Arena aus den JSON-Daten des D.LIVE-Kalenders
und schreibt sie nach Firestore (events/arena). Kein Browser nötig.
Fortuna-Spiele liefert scrape_fortuna.py und werden hier rausgefiltert.
"""
import requests

from scrape_common import UA, is_fortuna_title, write_events_json

URL = "https://www.d-live.de/events/eventkalender/dates?total=9999&vip=false"
DOMAIN = "merkur-spiel-arena.de"
OUT_FILE = "arena.json"


def to_row(entry):
    """Wandelt einen JSON-Eintrag in [start, ende, name, venue, note] um."""
    # Bei verschobenen Events steht der neue Termin in postponed_date
    termin = entry.get("postponed_date") or entry.get("date") or {}
    start = termin.get("starting_time") or termin.get("formatted")
    if not start:
        return None

    # Die Zeiten tragen zwar ein "Z", sind aber deutsche Ortszeit
    # (offene Termine stehen als 00:00 drin) -> nicht umrechnen
    teile = []
    for label, key in (("Einlass", "opening_time"), ("Beginn", "starting_time"),
                       ("Ende", "closing_time")):
        zeit = (termin.get(key) or "")[11:16]
        if zeit and zeit != "00:00":
            teile.append(f"{label}: {zeit} Uhr")

    name = (entry.get("title") or "").strip()
    zusatz = (entry.get("description") or "").strip()
    if zusatz:
        name = f"{name} / {zusatz}"
    return [start[:10], "", name, "arena", " | ".join(teile)]


def main():
    response = requests.get(URL, headers=UA, timeout=60)
    response.raise_for_status()
    alle = response.json()["dates"]

    events = []
    for entry in alle:
        if DOMAIN not in (entry.get("url_detail") or ""):
            continue
        status = f"{entry.get('status')} {entry.get('status_label')}".lower()
        if "abgesagt" in status or "cancel" in status:
            continue
        row = to_row(entry)
        if row and not is_fortuna_title(row[2]):
            events.append(row)

    print(f"{len(alle)} Termine gesamt, {len(events)} davon in der Arena ohne Fortuna")
    for e in sorted(events):
        print(" ", e[0], e[2], "|", e[4])

    write_events_json(OUT_FILE, events, label="Arena")


if __name__ == "__main__":
    main()
