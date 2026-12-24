"""
Gemeinsame Hilfsfunktionen für alle einzelnen Scraper (scrape_arena.py,
scrape_dome.py, scrape_meh.py, scrape_messe.py).

Jeder einzelne Scraper importiert daraus, was er braucht, läuft aber als
eigener, unabhängiger Prozess.
"""
import re
import datetime as dt
from urllib.parse import urlsplit

# Schreibt nach Firestore (Dokument events/<quelle>)
from firebase_store import write_events_json  # noqa: F401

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

# Nur Links mit Datum am Ende. Überschriften werden nur aus der eigenen
# Event-Karte genommen: Sobald ein Block mehrere Events enthält, wird
# abgebrochen (sonst landen fremde Titel, z.B. "Fortuna", beim Konzert).
JS_CALENDAR = r"""els => {
    const dated = /\d{2}-\d{2}-\d{4}\/?$|\d{4}-\d{2}-\d{2}/;
    const clean = h => h.split(/[?#]/)[0];
    return els.filter(e => dated.test(clean(e.href))).map(e => {
        let n = e;
        for (let i = 0; i < 7 && n; i++, n = n.parentElement) {
            const events = new Set(Array.from(n.querySelectorAll('a[href]'))
                .map(a => clean(a.href)).filter(h => dated.test(h)));
            if (events.size > 1) break;
            const texts = Array.from(n.querySelectorAll('h1,h2,h3,h4,h5'))
                .map(h => h.innerText.trim()).filter(Boolean);
            if (texts.length > 0) return [clean(e.href), texts.join(' / ')];
        }
        return [clean(e.href), ""];
    });
}"""

HAS_EVENT_LINKS = r"""() => Array.from(document.querySelectorAll('a[href]'))
    .some(a => /\d{2}-\d{2}-\d{4}\/?$|\d{4}-\d{2}-\d{2}/.test(a.href.split(/[?#]/)[0]))"""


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
    return bool(re.search(r"fortuna|\bf95\b", title, re.IGNORECASE))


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
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})$", slug)
    if m:
        return f"{m[3]}-{m[2]}-{m[1]}", slug
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", path)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}", slug
    return None, slug


def dlive(page, venue, url):
    """Scrapt einen D.Live-Eventkalender (Arena / Dome / MEH) inkl. Zeiten
    von den jeweiligen Detailseiten."""
    # Nicht auf "networkidle" warten: Tracking-Skripte können das verhindern
    response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
    print(venue, "- HTTP", response.status if response else "?", flush=True)

    try:
        page.wait_for_function(HAS_EVENT_LINKS, timeout=30000)
    except Exception:
        print(venue, "- keine Event-Links. Seitentitel:", page.title())
        print(page.inner_text("body")[:800])
        raise
    page.wait_for_timeout(1500)

    stagnant = 0
    for step in range(40):
        before = len(page.eval_on_selector_all('a[href]', JS_CALENDAR))
        btn = page.locator("button, a").filter(
            has_text=re.compile(r"mehr\s+events\s+anzeigen", re.I))
        if btn.count() == 0 or not btn.first.is_visible():
            break
        clicked = False
        for force in (False, True):
            try:
                btn.first.scroll_into_view_if_needed(timeout=5000)
                btn.first.click(force=force, timeout=10000)
                clicked = True
                break
            except Exception as e:
                print(f"{venue}: Klick fehlgeschlagen:", e)
                page.wait_for_timeout(600)
        if not clicked:
            break
        page.wait_for_timeout(2000)
        after = len(page.eval_on_selector_all('a[href]', JS_CALENDAR))
        print(f"{venue}: Klick {step + 1} -> Event-Links {before} -> {after}", flush=True)
        stagnant = stagnant + 1 if after <= before else 0
        if stagnant >= 2:
            break

    links = page.eval_on_selector_all('a[href]', JS_CALENDAR)

    found = {}
    for href, title in links:
        date, slug = _extract_date_from_href(href)
        if not date:
            continue

        title = title.strip() or slug_title(slug)
        if is_fortuna_title(slug) and not is_fortuna_title(title):
            title = slug_title(slug)
        # Derselbe Link kommt oft mehrfach vor: echten Titel nicht überschreiben
        if href not in found or found[href][1] == slug_title(slug):
            found[href] = (date, title)

    out = []
    print(venue, "-", len(found), "Termine gefunden", flush=True)

    for href, (date, title) in found.items():
        print(" ", date, title, flush=True)
        uhrzeit = detail_time(page, href)
        out.append([date, "", title, venue, uhrzeit])

    return out
