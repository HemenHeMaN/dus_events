"""
Gemeinsame Hilfsfunktionen für alle einzelnen Scraper (scrape_arena.py,
scrape_dome.py, scrape_meh.py, scrape_messe.py).

Jeder einzelne Scraper importiert daraus, was er braucht, läuft aber als
eigener, unabhängiger Prozess mit eigener JSON-Ausgabedatei.
"""
import datetime as dt
import re
from urllib.parse import urlsplit

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
TODAY = dt.datetime.now().date().isoformat()

JS_DETAIL = r"""() => {
    const body = document.body ? document.body.innerText : "";

    const get = label => {
        // Sucht nach Label, optional gefolgt von "ab", Doppelpunkt und der Uhrzeit
        const re = new RegExp(label + "(?:\\s+ab)?\\s*:?\\s*(\\d{1,2}[:.]\\d{2})", "i");
        const m = body.match(re);
        return m ? m[1].replace(".", ":") + " Uhr" : "";
    };

    const einlass = get("Einlass");
    const beginn  = get("Beginn");
    const ende    = get("Ende");

    const parts = [];
    if (einlass) parts.push("Einlass: " + einlass);
    if (beginn)  parts.push("Beginn: " + beginn);
    if (ende)    parts.push("Ende: " + ende);

    return parts.join(" | ");
}"""

JS_CALENDAR = r"""els => els.map(e => {
    let n = e;
    for (let i = 0; i < 7; i++) {
        n = n.parentElement;
        if (!n) break;
        // Alle Überschriften im Block einsammeln, um z.B. Künstler + Moderation zu kombinieren
        const headings = n.querySelectorAll('h1,h2,h3,h4,h5');
        if (headings && headings.length > 0) {
            const texts = Array.from(headings).map(h => h.innerText.trim()).filter(Boolean);
            if (texts.length > 0) {
                return [e.href, texts.join(' / ')];
            }
        }
    }
    return [e.href, ""];
})"""


def slug_title(slug):
    return re.sub(r"-\d{2}-\d{2}-\d{4}$", "", slug).replace("-", " ").title()


def normalize(s):
    """Normalisiert Umlaute/ß für Umlaut-unabhängige Textvergleiche."""
    if not s:
        return ""
    repl = {
        "ä": "ae", "ö": "oe", "ü": "ue",
        "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
        "ß": "ss",
    }
    for a, b in repl.items():
        s = s.replace(a, b)
    return s


def is_deg_title(title):
    """Erkennt Titel, die sich auf die Düsseldorfer EG (Eishockey) beziehen,
    unabhängig von Umlaut-Schreibweise."""
    t = normalize(title)
    return bool(re.search(r"\bDEG\b", title)) or "Duesseldorfer EG" in t


def is_fortuna_title(title):
    return "Fortuna" in title


def detail_time(page, href):
    try:
        page.goto(href, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(700)
        return page.evaluate(JS_DETAIL)
    except Exception as e:
        print("Detailseite Fehler:", href, e)
        return ""


def _extract_date_from_href(href):
    path = urlsplit(href).path.rstrip("/")
    slug = path.split("/")[-1] if path else ""
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})(?:$|[?#])", slug)
    if not m:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", path)
        if not m:
            return None, slug
        return f"{m[1]}-{m[2]}-{m[3]}", slug
    return f"{m[3]}-{m[2]}-{m[1]}", slug


def dlive(page, venue, url):
    """Scrapt einen D.Live-Eventkalender (Arena / Dome / MEH) inkl. Zeiten
    von den jeweiligen Detailseiten."""
    page.goto(url, wait_until="networkidle", timeout=60000)

    try:
        page.wait_for_selector('a[href]', timeout=5000)
        page.wait_for_timeout(1500)
    except Exception:
        pass

    prev_count = 0
    stagnant_rounds = 0

    for step in range(40):
        links_now = len(page.eval_on_selector_all('a[href]', JS_CALENDAR))
        btn = page.locator("button, a").filter(
            has_text=re.compile(r"mehr\s+events\s+anzeigen", re.I)
        )
        if btn.count() == 0:
            print(f"{venue}: Kein 'Mehr Events anzeigen'-Button mehr gefunden (Schritt {step + 1})")
            break

        target = btn.first
        clicked = False
        for attempt in range(2):
            try:
                target.scroll_into_view_if_needed(timeout=5000)
                if not target.is_visible():
                    break
                target.click(force=(attempt == 1), timeout=10000)
                clicked = True
                break
            except Exception as e:
                print(f"{venue}: Klick-Versuch {attempt + 1} fehlgeschlagen:", e)
                page.wait_for_timeout(600)

        if not clicked:
            print(f"{venue}: Abbruch bei Schritt {step + 1}, Button nicht klickbar")
            break

        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        page.wait_for_timeout(2000)

        new_count = len(page.eval_on_selector_all('a[href]', JS_CALENDAR))
        print(f"{venue}: Klick {step + 1} -> Links {links_now} -> {new_count}")

        if new_count <= links_now and new_count <= prev_count:
            stagnant_rounds += 1
            if stagnant_rounds >= 2:
                break
        else:
            stagnant_rounds = 0
        prev_count = new_count

    links = page.eval_on_selector_all('a[href]', JS_CALENDAR)

    print(f"DEBUG [{venue}] total links:", len(links))
    for href, title in links[:30]:
        print("DEBUG LINK:", href, "|", repr(title))

    found = {}
    for href, title in links:
        if not href:
            continue

        date, slug = _extract_date_from_href(href)
        if not date:
            continue

        title = title.strip() if title else slug_title(slug)
        found[href] = (date, title)

    out = []
    print(venue, "-", len(found), "Termine gefunden")
    for href, (date, title) in found.items():
        print(f"DEBUG FOUND: {date} | {title} | {href}")
        uhrzeit = detail_time(page, href)
        out.append([date, "", title, venue, uhrzeit])

    return out


# Schreibt nach Firestore statt in lokale JSON-Dateien
from firebase_store import write_events_json  # noqa: E402,F811
