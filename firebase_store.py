"""Schreibt die Events einer Quelle nach Firestore (Dokument events/<quelle>)."""
import datetime as dt
import json
import os
from zoneinfo import ZoneInfo

import firebase_admin
from firebase_admin import credentials, firestore

MAX_TAGE = 365  # nur die nächsten 12 Monate speichern


def _db():
    if not firebase_admin._apps:
        key = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])
        firebase_admin.initialize_app(credentials.Certificate(key))
    return firestore.client()


def _to_map(row):
    # Firestore erlaubt keine Listen in Listen, daher ein Objekt pro Event
    return {
        "start": row[0],
        "end": row[1],
        "name": row[2],
        "venue": row[3],
        "note": row[4] if len(row) > 4 else "",
    }


def write_events_firestore(source, events, label):
    # Wie bisher: vergangene Termine und Duplikate entfernen
    today = dt.datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
    limit = (dt.date.fromisoformat(today) + dt.timedelta(days=MAX_TAGE)).isoformat()
    events = [list(r) for r in {tuple(r) for r in events}
              if (r[1] or r[0]) >= today and r[0] <= limit]

    if not events:
        # Alte Daten behalten und den Workflow rot werden lassen
        raise SystemExit(f"{label}: keine Events gefunden, nichts geschrieben")

    now = dt.datetime.now(ZoneInfo("Europe/Berlin"))
    _db().collection("events").document(source).set({
        "events": [_to_map(r) for r in sorted(events, key=lambda r: (r[0], r[2]))],
        "updated": now.strftime("%Y-%m-%d %H:%M"),
    })
    print(f"{label}: {len(events)} Events nach Firestore geschrieben")


def write_events_json(out_file, events, label):
    """Gleicher Aufruf wie bisher: "meh.json" wird zum Dokument events/meh."""
    write_events_firestore(out_file.removesuffix(".json"), events, label)
