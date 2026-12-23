import re
import sys
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

from scrape_common import UA, write_events_json

FORTUNA_URL = "https://www.fussballdaten.de/vereine/fortuna-duesseldorf/spielplan/"
OUT_FILE = "fortuna.json"

BLOCKED_HOSTS = (
    "googletagmanager.com",
    "google-analytics.com",
    "doubleclick.net",
    "adservice.",
    "consent.",
    "taboola.com",
    "outbrain.com",
)


def _route_handler(route):
    req = route.request
    if req.resource_type in ("image", "media", "font") or any(h in req.url for h in BLOCKED_HOSTS):
        return route.abort()
    return route.continue_()


def fortuna(page):
    response = page.goto(FORTUNA_URL, wait_until="domcontentloaded", timeout=30000)
    status = response.status if response else None
    print(f"Fortuna HTTP-Status: {status} | URL: {page.url}")

    try:
        page.wait_for_selector("a[title]", timeout=20000)
    except Exception:
        title = page.title()
        snippet = re.sub(r"\s+", " ", page.content())[:300]
        print(f"Fortuna Debug Title: {title!r} | HTML: {snippet!r}")
        raise

    page.wait_for_timeout(500)

    soup = BeautifulSoup(page.content(), "html.parser")
    games = {}
    for a in soup.select("a[title]"):
        title = a.get("title", "")
        m = re.match(
            r"Fortuna Düsseldorf - (.+?) \| (\d{2})\.(\d{2})\.(\d{4}) \| (.+?) \|",
            title,
        )
        if not m:
            continue
        href = a.get("href", title)
        g = games.setdefault(
            href,
            {"opp": m[1], "date": f"{m[4]}-{m[3]}-{m[2]}", "comp": m[5], "time": None},
        )
        t = re.search(r"(\d{1,2}:\d{2})\s*Uhr", a.get_text())
        if t:
            g["time"] = t[1]

    out = []
    for g in games.values():
        pokal = "DFB" in g["comp"]
        note = f"Anstoß: {g['time']} Uhr" if g["time"] else "Anstoß noch offen"
        out.append(
            [
                g["date"],
                "",
                f"Fortuna – {g['opp']}",
                "arena",
                ("DFB-Pokal, " if pokal else "") + note,
            ]
        )
    return out


def main():
    events = []
    failed = False
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--disable-dev-shm-usage", "--no-sandbox"],
            )
            try:
                context = browser.new_context(
                    locale="de-DE",
                    user_agent=UA["User-Agent"],
                )
                context.route("**/*", _route_handler)
                page = context.new_page()
                page.set_default_timeout(25000)
                events = fortuna(page)
            finally:
                browser.close()
    except Exception as e:
        failed = True
        print("Fortuna Fehler:", e)

    if events:
        write_events_json(OUT_FILE, events, label="Fortuna")
    else:
        print("Fortuna: keine Events gefunden, nichts geschrieben")

    if failed or not events:
        sys.exit(1)


if __name__ == "__main__":
    main()
