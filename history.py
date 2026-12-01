"""Historikk fra Newsweb som signalene trenger, lagret i data/history.json.

* insider: alle meldepliktig-handel-meldinger siste 3 år (tittel, ticker, dato). For selskaper
  med ferske innsidehandler hentes også meldingsteksten, slik at vi vet hvem som handlet og
  om det var kjøp eller salg (brukes til rutine vs. sjelden kjøp).
* reports: datoer for kvartals-/halvårsrapporter (kategori 1002) og årsrapporter (1001) per selskap.

Første kjøring tar noen minutter. Senere kjøringer henter bare det som er nytt.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import newsweb
import parse

PATH = Path(__file__).parent / "data" / "history.json"
YEARS = 3
REPORT_CATEGORIES = {1001, 1002}


def load() -> dict:
    if PATH.exists():
        return json.loads(PATH.read_text())
    return {"insider": {}, "insider_until": None, "reports": {}, "issuers": {}}


def save(h: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(h, ensure_ascii=False, separators=(",", ":")))


def _log(msg: str) -> None:
    print(msg, file=sys.stderr)


def update_insider_list(h: dict) -> None:
    today = date.today()
    start = date.fromisoformat(h["insider_until"]) - timedelta(days=2) if h["insider_until"] \
        else today - timedelta(days=365 * YEARS)
    msgs = newsweb.list_messages(start, today)
    for m in msgs:
        key = str(m["messageId"])
        h["insider"].setdefault(key, {"t": m["issuerSign"], "d": m["publishedTime"][:10],
                                      "title": m["title"], "i": m["issuerId"]})
        h["issuers"][m["issuerSign"]] = m["issuerId"]
    h["insider_until"] = today.isoformat()
    _log(f"historikk: {len(h['insider'])} innsidemeldinger siden {min(v['d'] for v in h['insider'].values())}")


def update_details(h: dict, tickers: set[str], max_fetch: int = 2000) -> None:
    """Henter meldingstekst for historiske meldinger i selskapene som er aktuelle nå."""
    todo = [k for k, v in h["insider"].items() if v["t"] in tickers and "s" not in v]
    if todo:
        _log(f"historikk: henter tekst for {min(len(todo), max_fetch)} meldinger")
    for n, key in enumerate(todo[:max_fetch], 1):
        try:
            msg = newsweb.get_message(int(key))
        except Exception:
            continue
        t = parse.parse_message(msg, [])
        v = h["insider"][key]
        v["s"] = t["side"] or ""
        v["x"] = bool(t["excluded"])
        v["n"] = parse.name_key(parse.extract_name(msg.get("body") or "", "", msg.get("issuerName")))
        if n % 200 == 0:
            _log(f"  {n}/{len(todo)}")
            save(h)


def update_reports(h: dict, tickers: set[str]) -> None:
    today = date.today()
    for t in tickers:
        r = h["reports"].get(t)
        if r and r["checked"] == today.isoformat():
            continue
        issuer = h["issuers"].get(t)
        if not issuer:
            continue
        start = date.fromisoformat(r["checked"]) - timedelta(days=3) if r else today - timedelta(days=400)
        try:
            data = newsweb._call("POST", "list", {"issuer": issuer, "fromDate": start.isoformat(),
                                                  "toDate": today.isoformat()}).json()["data"]["messages"]
        except Exception:
            continue
        dates = set(r["dates"]) if r else set()
        for m in data:
            if any(c["id"] in REPORT_CATEGORIES for c in m["category"]):
                dates.add(m["publishedTime"][:10])
        h["reports"][t] = {"checked": today.isoformat(), "dates": sorted(dates)}


def update(tickers: set[str]) -> dict:
    h = load()
    update_insider_list(h)
    update_details(h, tickers)
    update_reports(h, tickers)
    h["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    save(h)
    return h
