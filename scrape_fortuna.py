"""
Scrapt Fortuna-Düsseldorf-Heimspiele über OpenLigaDB (ohne Cloudflare/Playwright)
und schreibt fortuna.json.

- Läuft stabil auf GitHub Actions (kein 403-Challenge-Blocker).
- Übernimmt neue Anstoßzeiten automatisch (Upsert über Gegner-Schlüssel,
  damit Datums-/Uhrzeitänderungen alte Einträge ersetzen).
- Behält bei API-Ausfall (0 Events) die bestehende fortuna.json.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

from scrape_common import write_events_json

OUT_FILE = Path("fortuna.json")
BERLIN_TZ = ZoneInfo("Europe/Berlin")

# Bei Bedarf Saison/Liga anpassen (im Screenshot war 3. Liga zu sehen).
LEAGUES = [
    ("bl3", "2026", False),
    ("dfb", "2026", True),
]


def _normalize_opp(name: str) -> str:
    s = (name or "").strip().lower()
    s = s.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    s = re.sub(r"\b(fc|sv|vfb|tsv|sc|sg|1\.\s*fc|fsv|tus|bsv)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def _is_fortuna_home(match: dict) -> bool:
    t1 = match.get("team1") or {}
    name = (t1.get("teamName") or t1.get("shortName") or "").lower()
    return "fortuna" in name and ("düsseldorf" in name or "duesseldorf" in name)


def _format_match_datetime(raw_iso: str) -> tuple[str, str]:
    if not raw_iso:
        return "", ""
    try:
        dt = datetime.fromisoformat(raw_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=BERLIN_TZ)
        else:
            dt = dt.astimezone(BERLIN_TZ)
        date_str = dt.strftime("%Y-%m-%d")
        time_str = dt.strftime("%H:%M")
        # 00:00 wird bei vielen Feeds als Platzhalter für "noch offen" genutzt
        if time_str == "00:00":
            time_str = ""
        return date_str, time_str
    except ValueError:
        return raw_iso[:10], ""


def fetch_fortuna_events() -> list[list[str]]:
    events: list[list[str]] = []
    seen_ids: set[int] = set()

    headers = {"User-Agent": "Mozilla/5.0 (compatible; FortunaScraper/1.0)"}

    for league, season, is_pokal in LEAGUES:
        url = f"https://api.openligadb.de/getmatchdata/{league}/{season}"
        resp = requests.get(url, headers=headers, timeout=25)
        if resp.status_code == 404:
            print(f"Fortuna: Liga {league}/{season} nicht gefunden (404), überspringe.")
            continue
        resp.raise_for_status()

        matches = resp.json()
        if not isinstance(matches, list):
            continue

        for m in matches:
            if not _is_fortuna_home(m):
                continue

            match_id = m.get("matchID")
            if isinstance(match_id, int):
                if match_id in seen_ids:
                    continue
                seen_ids.add(match_id)

            date_str, time_str = _format_match_datetime(m.get("matchDateTime") or "")
            if not date_str:
                continue

            t2 = m.get("team2") or {}
            opp = (t2.get("shortName") or t2.get("teamName") or "Gegner offen").strip()

            note_parts = []
            if is_pokal:
                note_parts.append("DFB-Pokal")
            note_parts.append(f"Anstoß: {time_str} Uhr" if time_str else "Anstoß noch offen")

            events.append([
                date_str,
                "",
                f"Fortuna – {opp}",
                "arena",
                ", ".join(note_parts),
            ])

    events.sort(key=lambda r: (r[0], r[2]))
    return events


def load_existing_events() -> list[list[str]]:
    if not OUT_FILE.exists():
        return []
    try:
        data = json.loads(OUT_FILE.read_text(encoding="utf-8"))
        return [r for r in data if isinstance(r, list) and len(r) >= 3]
    except Exception as e:
        print("Fortuna Warnung: bestehende fortuna.json nicht lesbar:", e)
        return []


def upsert_fortuna_json(new_events: list[list[str]]) -> None:
    existing = load_existing_events()

    if not new_events:
        print("Fortuna: keine Events geladen -> bestehende fortuna.json bleibt unverändert.")
        return

    # Indexiert nach normalisiertem Gegner, damit geänderte Uhrzeiten/Tage
    # desselben Heimspiels den alten Eintrag sauber ersetzen.
    by_opp: dict[str, list[str]] = {}
    for row in existing:
        opp_key = _normalize_opp(row[2].replace("Fortuna –", "").replace("Fortuna -", ""))
        by_opp[opp_key or f"{row[0]}|{row[2]}"] = row

    added = 0
    updated = 0

    for row in new_events:
        opp_key = _normalize_opp(row[2].replace("Fortuna –", "").replace("Fortuna -", ""))
        key = opp_key or f"{row[0]}|{row[2]}"

        if key not in by_opp:
            added += 1
        elif by_opp[key] != row:
            updated += 1
        by_opp[key] = row

    merged = sorted(by_opp.values(), key=lambda r: (r[0], r[2]))

    # Falls scrape_common.write_events_json ein anderes Format erwartet,
    # hier direkt konsistent schreiben:
    try:
        write_events_json(str(OUT_FILE), merged, label="Fortuna")
    except TypeError:
        OUT_FILE.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(f"Fortuna: {len(merged)} Events gespeichert (+{added} neu, ~{updated} aktualisiert).")


def main() -> None:
    try:
        events = fetch_fortuna_events()
    except Exception as e:
        print("Fortuna Fehler:", e)
        if OUT_FILE.exists():
            print("Fortuna: behalte bestehende fortuna.json trotz Fehler.")
            sys.exit(0)
        sys.exit(1)

    if not events:
        print("Fortuna: keine Events gefunden, nichts überschrieben.")
        if OUT_FILE.exists():
            sys.exit(0)
        sys.exit(1)

    upsert_fortuna_json(events)


if __name__ == "__main__":
    main()
