#!/usr/bin/env python3
"""Kurser (5 år, daglig) for alle selskaper i historikken + OSEBX, og rapportdatoer per selskap.

Lagres i backtest/data/prices.json og backtest/data/reports.json. Tickere Yahoo ikke kjenner
(typisk avnoterte selskaper) mangler, noe som gir en viss overlevelsesskjevhet i testen.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import newsweb  # noqa: E402

D = ROOT / "backtest" / "data"
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (innsidehandel-tracker)"


def yahoo(sym: str):
    for attempt in range(4):
        try:
            r = S.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                      params={"range": "5y", "interval": "1d"}, timeout=30)
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                time.sleep(5 * (attempt + 1)); continue
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
            rows = [[datetime.fromtimestamp(ts, timezone.utc).date().isoformat(), c, a, v]
                    for ts, c, a, v in zip(res["timestamp"], q["close"], adj, q["volume"]) if c and a]
            return {"currency": res["meta"].get("currency", "NOK"), "rows": rows}
        except Exception:
            time.sleep(2)
    return None


def reports(issuer: int, start: str) -> list[str]:
    out = set()
    for y0 in range(int(start[:4]), date.today().year + 1):
        data = newsweb._call("POST", "list", {"issuer": issuer, "fromDate": f"{y0}-01-01",
                                              "toDate": f"{y0}-12-31"}).json()["data"]
        for m in data["messages"]:
            if any(c["id"] in (1001, 1002) for c in m["category"]):
                out.add(m["publishedTime"][:10])
    return sorted(out)


def main() -> None:
    hist = json.loads((ROOT / "data" / "history.json").read_text())
    tickers = sorted({v["t"] for v in hist["insider"].values() if v["t"]})
    D.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as ex:
        px = dict(zip(tickers, ex.map(lambda t: yahoo(f"{t}.OL"), tickers)))
    px["OSEBX"] = yahoo("OSEBX.OL")
    px["OBX"] = yahoo("OBX.OL")  # OBX Total Return Index, sammenligning for den historiske porteføljen
    print(f"kurser: {sum(1 for v in px.values() if v)}/{len(px)}", file=sys.stderr)
    (D / "prices.json").write_text(json.dumps({k: v for k, v in px.items() if v}, separators=(",", ":")))

    start = min(v["d"] for v in hist["insider"].values())
    start = f"{int(start[:4]) - 1}{start[4:]}"
    rep = {}
    def job(t):
        try:
            return t, reports(hist["issuers"][t], start)
        except Exception:
            return t, None
    with ThreadPoolExecutor(4) as ex:
        for t, r in ex.map(job, [t for t in tickers if t in hist["issuers"]]):
            if r is not None:
                rep[t] = r
    print(f"rapportdatoer: {len(rep)}", file=sys.stderr)
    (D / "reports.json").write_text(json.dumps(rep, separators=(",", ":")))


if __name__ == "__main__":
    main()
