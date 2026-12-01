#!/usr/bin/env python3
"""Historisk test av Innsideporteføljen: hva hadde skjedd om porteføljen hadde fulgt dagens
regler (portfolio.py) og dagens score (signals.py) fra desember 2023?

Bruker hendelsestabellen fra build.py, så signalene er regnet med bare det som var kjent da
meldingen kom. Kurser er justert for utbytte, og sammenligningen er OBX Total Return Index.
Resultatet lagres i data/backtest_portfolio.json og vises på porteføljefanen.

Merk: poengene i scoren ble valgt ut fra de samme årene, så resultatet er nok bedre enn
man kan regne med framover.
"""
from __future__ import annotations

import bisect
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import portfolio as P  # noqa: E402
import signals  # noqa: E402
from backtest.evaluate import as_trade  # noqa: E402

D = ROOT / "backtest" / "data"
OUT = ROOT / "data" / "backtest_portfolio.json"
BENCH = "OBX"


class Series:
    def __init__(self, rows):
        self.d = [r[0] for r in rows]
        self.a = [r[2] for r in rows]  # justert for utbytte

    def at(self, day: str) -> float | None:
        i = bisect.bisect_right(self.d, day) - 1
        return self.a[i] if i >= 0 else None


def main() -> None:
    raw = json.loads((D / "prices.json").read_text())
    px = {k: Series(v["rows"]) for k, v in raw.items()}
    bench = px[BENCH]
    e = pd.read_csv(D / "events.csv")
    e = e[e.value_nok >= 100_000]
    buys, sells = [], {}
    for r in e.itertuples():
        t = as_trade(r)
        sc = signals.score(t)[0]
        if r.side == "BUY" and sc >= P.MIN_SCORE:
            buys.append({"ticker": r.ticker, "day": r.entry, "score": sc, "role": r.role, "messageId": int(r.messageId)})
        elif r.side == "SELL" and sc <= -2:
            sells.setdefault(r.ticker, []).append(r.entry)
    start = min(b["day"] for b in buys)
    days = [d for d in bench.d if d >= start]
    cash, positions, closed, equity = P.START_CASH, [], [], []
    b0 = bench.at(days[0])
    pending = sorted(buys, key=lambda b: (b["day"], -b["score"]))
    pi = 0
    pure, pure_b, prev_day, invested_days = 1.0, 1.0, None, 0
    for day in days:
        # Ren avkastning: bare aksjene som var eid fra i går til i dag, og OBX de samme dagene
        if positions and prev_day:
            v0 = sum(x["shares"] * px[x["ticker"]].at(prev_day) for x in positions)
            v1 = sum(x["shares"] * px[x["ticker"]].at(day) for x in positions)
            pure *= v1 / v0
            pure_b *= bench.at(day) / bench.at(prev_day)
            invested_days += 1
        prev_day = day
        # Salg
        keep = []
        for pos in positions:
            c = px[pos["ticker"]].at(day)
            reason = None
            if any(pos["entry_date"] < s <= day for s in sells.get(pos["ticker"], [])):
                reason = "innsider solgte"
            elif c / pos["entry_price"] - 1 <= P.STOP:
                reason = "stopp-tap"
            elif (date.fromisoformat(day) - date.fromisoformat(pos["entry_date"])).days >= P.HOLD_DAYS:
                reason = "3 måneder"
            if reason:
                proceeds = pos["shares"] * c * (1 - P.FEE)
                cash += proceeds
                closed.append({**pos, "exit_date": day, "return": round(100 * (proceeds / pos["cost"] - 1), 1),
                               "reason": reason, "bench_return": round(100 * (bench.at(day) / bench.at(pos["entry_date"]) - 1), 1)})
            else:
                keep.append(pos)
        positions = keep
        # Kjøp
        while pi < len(pending) and pending[pi]["day"] <= day:
            o = pending[pi]; pi += 1
            c = px[o["ticker"]].at(day)
            if c is None:
                continue
            value = cash + sum(x["shares"] * px[x["ticker"]].at(day) for x in positions)
            held = sum(x["shares"] * c for x in positions if x["ticker"] == o["ticker"])
            amount = min(P.target_weight(o["score"]) * value, P.MAX_PER_COMPANY * value - held, cash / (1 + P.FEE))
            if amount < P.MIN_TRADE:
                continue
            cash -= amount * (1 + P.FEE)
            positions.append({"ticker": o["ticker"], "score": o["score"], "role": o["role"], "messageId": o["messageId"],
                              "entry_date": day, "entry_price": c, "shares": amount / c, "cost": amount * (1 + P.FEE)})
        value = cash + sum(x["shares"] * px[x["ticker"]].at(day) for x in positions)
        equity.append([day, round(value), round(P.START_CASH * bench.at(day) / b0), round(100 * (1 - cash / value), 1),
                       round(100_000 * pure), round(100_000 * pure_b)])

    def stats(col: int) -> dict:
        v = [x[col] for x in equity]
        peak, dd = v[0], 0.0
        for x in v:
            peak = max(peak, x); dd = min(dd, x / peak - 1)
        yrs = (date.fromisoformat(equity[-1][0]) - date.fromisoformat(equity[0][0])).days / 365.25
        return {"total": round(100 * (v[-1] / v[0] - 1), 1), "annual": round(100 * ((v[-1] / v[0]) ** (1 / yrs) - 1), 1),
                "max_drawdown": round(100 * dd, 1)}

    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "start": equity[0][0], "end": equity[-1][0], "benchmark": "OBX",
        "portfolio": stats(1), "bench": stats(2), "pure": stats(4), "pure_bench": stats(5),
        "invested_days_pct": round(100 * invested_days / len(equity)),
        "trades": len(closed) + len(positions), "closed": len(closed),
        "winners_pct": round(100 * sum(c["return"] > 0 for c in closed) / max(1, len(closed))),
        "beat_bench_pct": round(100 * sum(c["return"] > c["bench_return"] for c in closed) / max(1, len(closed))),
        "avg_trade_pct": round(sum(c["return"] for c in closed) / max(1, len(closed)), 1),
        "avg_trade_bench_pct": round(sum(c["bench_return"] for c in closed) / max(1, len(closed)), 1),
        "avg_invested_pct": round(sum(x[3] for x in equity) / len(equity)),
        "signals": len(buys),
        "median_trade_vs_bench": round(sorted(c["return"] - c["bench_return"] for c in closed)[len(closed) // 2], 1),
        "top": [{"ticker": c["ticker"], "date": c["entry_date"], "return": c["return"]}
                for c in sorted(closed, key=lambda c: -c["return"])[:3]],
        "equity": [[x[0], x[4], x[5]] for x in equity],  # ren avkastning: innsidekjøpene og OBX samme dager
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print({k: v for k, v in out.items() if k != "equity"})


if __name__ == "__main__":
    main()
