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

MONATE = ["januar", "februar", "märz", "april", "mai", "juni", "juli",
          "august", "september", "oktober", "november", "dezember"]

# Ein Datum im sichtbaren Text, z.B. "24 / Januar / 2027" (je eine Zeile)
HAS_EVENT_DATES = r"""() => /(^|\n)\s*\d{1,2}\.?\s*\n\s*(Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s*\n\s*20\d\d/i
    .test(document.body.innerText)"""


def parse_events(text, venue, ort=""):
    """Liest Events aus dem sichtbaren Text der Kalenderseite. Aufbau je Event:
    Tag, Monat, Jahr, Wochentag, Uhrzeit, Titel, "Beginn ab ..." """
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    starts = []
    for i in range(len(lines) - 2):
        tag = lines[i].rstrip(".")
        monat = lines[i + 1].lower()
        jahr = lines[i + 2]
        if tag.isdigit() and monat in MONATE and re.fullmatch(r"20\d\d", jahr):
            date = f"{jahr}-{MONATE.index(monat) + 1:02d}-{int(tag):02d}"
            starts.append((i, date))

    out = []
    for n, (i, date) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else min(i + 12, len(lines))
        block = lines[i + 3:end]
        # Wochentag und Uhrzeit vor dem Titel überspringen
        while block and re.fullmatch(r"(?i)(montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)|\d{1,2}[:.]\d{2}( Uhr)?", block[0]):
            block = block[1:]
        if not block:
            continue
        # Optional: nur Events, in deren Karte der Veranstaltungsort steht
        if ort and ort.lower() not in " ".join(block[:8]).lower():
            continue
        m = re.search(r"Beginn(?: ab)?\s*:?\s*(\d{1,2}[:.]\d{2})", " ".join(block))
        zeit = m[1].replace(".", ":") if m else ""
        note = f"Beginn: {zeit} Uhr" if zeit not in ("", "00:00") else ""
        out.append([date, "", block[0], venue, note])
    return out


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
    """Scrapt einen D.Live-Eventkalender (Arena / Dome / MEH)."""
    response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
    print(venue, "- HTTP", response.status if response else "?", flush=True)

    try:
        page.wait_for_function(HAS_EVENT_DATES, timeout=30000)
    except Exception:
        print(venue, "- keine Termine im Text:")
        print(page.inner_text("body")[:1500])
        raise
    page.wait_for_timeout(1500)

    for step in range(40):
        before = len(parse_events(page.inner_text("body"), venue))
        btn = page.locator("button, a").filter(
            has_text=re.compile(r"mehr\s+events\s+anzeigen", re.I))
        if btn.count() == 0 or not btn.first.is_visible():
            break
        try:
            btn.first.click(force=True, timeout=10000)
        except Exception as e:
            print(f"{venue}: Klick fehlgeschlagen:", e)
            break
        page.wait_for_timeout(2500)
        after = len(parse_events(page.inner_text("body"), venue))
        print(f"{venue}: Klick {step + 1} -> Termine {before} -> {after}", flush=True)
        if after <= before:
            break

    out = parse_events(page.inner_text("body"), venue)
    print(venue, "-", len(out), "Termine gefunden")
    for e in out:
        print(" ", e[0], e[2], e[4])
    return out
