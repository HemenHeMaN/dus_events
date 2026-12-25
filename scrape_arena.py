"""
Scrapt die Events der Merkur Spiel-Arena aus dem Kalender von d-live.de.
Schreibt nach Firestore (events/arena). Fortuna-Spiele werden rausgefiltert,
die liefert scrape_fortuna.py.
"""
import datetime as dt

from playwright.sync_api import sync_playwright

from scrape_common import (UA, HAS_EVENT_DATES, is_fortuna_title, parse_events,
                           write_events_json)

URL = "https://www.d-live.de/events/eventkalender"
ORT = "MERKUR SPIEL-ARENA"
OUT_FILE = "arena.json"
BIS = (dt.date.today() + dt.timedelta(days=183)).isoformat()


def cookies_wegklicken(page):
    for name in ("Alle akzeptieren", "Alle erlauben", "Alles akzeptieren", "Akzeptieren"):
        try:
            page.get_by_role("button", name=name).first.click(timeout=2000)
            print("Cookie-Banner geschlossen:", name)
            return
        except Exception:
            pass
    print("Kein Cookie-Banner gefunden")


def alles_laden(page):
    leer = 0
    for step in range(100):
        alle = parse_events(page.inner_text("body"), "arena")
        if alle and alle[-1][0] > BIS:
            break
        btn = page.get_by_text("Mehr Events anzeigen").first
        try:
            # Klick direkt im Browser, damit kein Overlay ihn abfängt
            btn.evaluate("el => el.click()", timeout=5000)
        except Exception:
            print("Kein 'Mehr Events anzeigen' mehr")
            break
        page.wait_for_timeout(3000)
        neu = len(parse_events(page.inner_text("body"), "arena"))
        print(f"Klick {step + 1}: {len(alle)} -> {neu} Termine", flush=True)
        leer = leer + 1 if neu <= len(alle) else 0
        if leer >= 3:
            break


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(locale="de-DE", user_agent=UA["User-Agent"]).new_page()
        # Für die Fehlersuche: welche Daten lädt die Seite nach?
        page.on("request", lambda r: print("REQUEST", r.method, r.url[:250], r.post_data[:200] if r.post_data else "")
                if r.resource_type in ("xhr", "fetch") and "d-live.de" in r.url else None)

        response = page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        print("HTTP", response.status if response else "?")
        cookies_wegklicken(page)
        try:
            page.wait_for_function(HAS_EVENT_DATES, timeout=30000)
        except Exception:
            print(page.inner_text("body")[:2000])
            raise
        alles_laden(page)

        text = page.inner_text("body")
        browser.close()

    events = parse_events(text, "arena", ORT)
    print(len(parse_events(text, "arena")), "Termine gesamt,", len(events), "davon", ORT)
    for e in events:
        print(" ", e[0], e[2], e[4])
    events = [e for e in events if not is_fortuna_title(e[2])]

    if not events:
        print("---- Seitentext zur Fehlersuche ----")
        print(text[:3000])

    write_events_json(OUT_FILE, events, label="Arena")


if __name__ == "__main__":
    main()
