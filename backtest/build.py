#!/usr/bin/env python3
"""Bygger hendelsestabellen for tilbaketesten: ett innsidekjøp per rad, med signalene slik de
kunne vært regnet ut DA meldingen kom (ingen fremtidige data), og meravkastning mot OSEBX
1, 3 og 6 måneder etter kjøpsdagen.

Inndata: backtest/data/parsed.json (fetch_all.py), prices.json og reports.json (fetch_prices.py).
Utdata: backtest/data/events.csv
"""
from __future__ import annotations

import bisect
import csv
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fetch_insider import mark_duplicates  # noqa: E402
from parse import FX_TO_NOK  # noqa: E402
from signals import own_finances, trade_day  # noqa: E402

D = ROOT / "backtest" / "data"
HORIZONS = {"1m": 21, "3m": 63, "6m": 126}


class Px:
    def __init__(self, d: dict):
        self.cur = d["currency"]
        self.days = [r[0] for r in d["rows"]]
        self.close = [r[1] for r in d["rows"]]
        self.adj = [r[2] for r in d["rows"]]
        self.vol = [r[3] or 0 for r in d["rows"]]

    def on_or_before(self, day: str) -> int | None:
        i = bisect.bisect_right(self.days, day) - 1
        return i if i >= 0 else None

    def on_or_after(self, day: str) -> int | None:
        i = bisect.bisect_left(self.days, day)
        return i if i < len(self.days) else None


def entry_day(published: str) -> str:
    ts = datetime.fromisoformat(published.replace("Z", "+00:00"))
    d = ts.date() + timedelta(days=1 if ts.hour >= 15 else 0)
    return d.isoformat()


def main() -> None:
    parsed = json.loads((D / "parsed.json").read_text())
    prices = {k: Px(v) for k, v in json.loads((D / "prices.json").read_text()).items()}
    reports = json.loads((D / "reports.json").read_text())
    bench = prices["OSEBX"]
    for t in parsed.values():
        t.setdefault("excluded", [])
    mark_duplicates(parsed)
    data_start = min(t["published"][:10] for t in parsed.values())
    valid = [t for t in parsed.values() if t["side"] and not t["excluded"] and not t.get("duplicate_of")]
    buys = sorted((t for t in valid if t["side"] == "BUY"), key=lambda t: t["published"])
    events = sorted(valid, key=lambda t: t["published"])
    by_ticker: dict[str, list[dict]] = {}
    for t in buys:
        by_ticker.setdefault(t["ticker"], []).append(t)

    rows = []
    stats = {"events_in": len(events), "no_value": 0, "no_price": 0, "off_market": 0, "short": 0}
    for t in events:
        if not t.get("value_nok"):
            stats["no_value"] += 1
            continue
        px = prices.get(t["ticker"])
        if not px:
            stats["no_price"] += 1
            continue
        tday, pub = trade_day(t), t["published"][:10]
        i_t = px.on_or_before(tday)
        i0 = px.on_or_after(entry_day(t["published"]))
        if i_t is None or i0 is None or i_t < 60:
            stats["short"] += 1
            continue
        # Handel utenfor markedet (kurs > 25 % fra børskurs) scores 0 i dag, så de tas ut
        if t.get("price") and px.cur == t.get("currency", "NOK") and abs(t["price"] / px.close[i_t] - 1) > 0.25:
            stats["off_market"] += 1
            continue
        r = {"messageId": t["messageId"], "ticker": t["ticker"], "published": t["published"], "entry": px.days[i0],
             "side": t["side"], "role": t["role"], "role_weight": t["role_weight"], "value_nok": t["value_nok"],
             "lv": math.log10(t["value_nok"] / 100_000)}
        # Fremtidig meravkastning (justert for utbytte; OSEBX er en totalavkastningsindeks)
        b0 = bench.on_or_before(px.days[i0])
        for name, h in HORIZONS.items():
            if i0 + h < len(px.days):
                b1 = bench.on_or_before(px.days[i0 + h])
                ret = px.adj[i0 + h] / px.adj[i0] - 1
                br = bench.adj[b1] / bench.adj[b0] - 1
                r[f"ret_{name}"], r[f"ex_{name}"] = ret, ret - br
        # Likviditet: snitt daglig omsetning siste 60 dager før handelen, i NOK
        w = range(max(0, i_t - 60), i_t)
        adv = sum(px.close[j] * px.vol[j] for j in w) / len(w) * FX_TO_NOK.get(px.cur, 1.0)
        r["adv"] = adv
        r["pct_adv"] = t["value_nok"] / adv if adv else None
        # Mot strømmen
        r["r20"] = px.close[i_t] / px.close[i_t - 20] - 1
        r["r60"] = px.close[i_t] / px.close[i_t - 60] - 1
        lo = min(px.close[max(0, i_t - 250): i_t + 1])
        hi = max(px.close[max(0, i_t - 250): i_t + 1])
        r["fra_topp"] = px.close[i_t] / hi - 1
        r["fra_bunn"] = px.close[i_t] / lo - 1
        # Klynge: andre innsidere som har kjøpt (publisert) de siste 30 dagene før denne meldingen
        others, others_any = set(), set()
        for o in by_ticker.get(t["ticker"], []):
            if o is t:
                continue
            key = o.get("name_key") or f"#{o['messageId']}"
            if key == t.get("name_key"):
                continue
            dd = (date.fromisoformat(pub) - date.fromisoformat(o["published"][:10])).days
            if 0 <= dd <= 30 and o["published"] < t["published"]:
                others.add(key)
            if abs(dd) <= 30:
                others_any.add(key)
        r["cluster"] = len(others)
        r["cluster_lookahead"] = len(others_any)
        # Egen beholdning
        of = own_finances(t)
        r["holding"] = of["level"] if of else ""
        r["holding_pct"] = t.get("holding_change_pct")
        # Sjelden / rutine: krever 12 mnd (rutine: 2 år) historikk før kjøpet
        nk = t.get("name_key")
        prev = [o for o in by_ticker.get(t["ticker"], []) if o["published"] < t["published"]]
        prev_person = [o for o in prev if nk and o.get("name_key") == nk]
        d0 = date.fromisoformat(pub)
        has_year = (d0 - date.fromisoformat(data_start)).days >= 365
        if has_year and nk:
            last = max((o["published"][:10] for o in prev_person), default=None)
            r["rare"] = int(last is None or (d0 - date.fromisoformat(last)).days > 365)
            last_c = max((o["published"][:10] for o in prev), default=None)
            r["rare_company"] = int(last_c is None or (d0 - date.fromisoformat(last_c)).days > 365)
        years = {o["published"][:4] for o in prev_person
                 if o["published"][5:7] == pub[5:7] and 0 < d0.year - int(o["published"][:4]) <= 3}
        r["routine"] = int(len(years) >= 2) if (d0 - date.fromisoformat(data_start)).days >= 730 else None
        r["person_prev_12m"] = sum(1 for o in prev_person if (d0 - date.fromisoformat(o["published"][:10])).days <= 365)
        # Tidspunkt: dager siden siste rapport og kursendring siden
        rep = [x for x in reports.get(t["ticker"], []) if x <= tday]
        if rep:
            r["days_after_report"] = (date.fromisoformat(tday) - date.fromisoformat(rep[-1])).days
            j = px.on_or_before((date.fromisoformat(rep[-1]) - timedelta(days=1)).isoformat())
            r["r_since_report"] = px.close[i_t] / px.close[j] - 1 if j is not None else None
        rows.append(r)

    cols = sorted({k for r in rows for k in r}, key=lambda k: list(rows[0]).index(k) if k in rows[0] else 99)
    with open(D / "events.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        wr.writerows(rows)
    stats["events"] = len(rows)
    print(stats, file=sys.stderr)


if __name__ == "__main__":
    main()
