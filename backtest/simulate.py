#!/usr/bin/env python3
"""Historisk test av innsidekjøpene, vist på fanen «Historisk test».

To strategier, med de samme salgsreglene som Innsideporteføljen (etter 3 måneder, ved 20 %
fall eller når en innsider i selskapet selger), 0,1 % kurtasje og kurser med utbytte:

  * alle:  kjøper hvert innsidekjøp på minst 100 000 kr. Ingen utvelgelse, så ingen skjevhet.
  * score: kjøper bare kjøp med høy score, der scoren for hvert år er satt UTELUKKENDE ut fra
           tidligere år (walk-forward). For 2025 brukes kjøp fra des. 2023 – sep. 2024, for 2026
           kjøp fram til sep. 2025 (3-månedersutfallet må være kjent før året starter).
           Dermed er testårene ukjente da poengene ble satt. Første testår er 2025.

Avkastningen er ren: hver handel er like stor (ingen kontanter), og indeksen følger verdien av
aksjene som eies fra dag til dag. OBX Total Return regnes over de samme dagene.
Resultatet lagres i data/backtest_portfolio.json.
"""
from __future__ import annotations

import bisect
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import portfolio as P  # noqa: E402

D = ROOT / "backtest" / "data"
OUT = ROOT / "data" / "backtest_portfolio.json"
BENCH = "OBX"
TOP_SHARE = 0.15      # andel av kjøpene i treningsdataene som regnes som «høy score»
SHRINK = 0.5          # halverer de anslåtte effektene, siden de er usikre

# Kjennetegnene modellen får velge mellom (samme som ble vurdert for scoren på nettsiden)
FEATURES = {
    "Daglig leder": lambda e: e.role == "CEO",
    "Annen leder": lambda e: e.role == "Leder",
    "Klynge 2": lambda e: e.cluster == 1,
    "Klynge 3+": lambda e: e.cluster >= 2,
    "Stort mot omsetning": lambda e: e.pct_adv >= 0.1,
    "Mot strømmen": lambda e: (e.r60 <= -0.15) | (e.r20 <= -0.10),
    "Etter svak rapport": lambda e: (e.days_after_report <= 14) & (e.r_since_report <= -0.05),
    "Lite selskap": lambda e: e.adv < 5e6,
    "Sjelden": lambda e: e.rare == 1,
    "Stor økning i beholdning": lambda e: e.holding.isin(["stor", "første"]),
    "Over 10 mill. kr": lambda e: e.value_nok > 1e7,
}


class Series:
    def __init__(self, rows):
        self.d = [r[0] for r in rows]
        self.a = [r[2] for r in rows]  # justert for utbytte

    def at(self, day: str) -> float | None:
        i = bisect.bisect_right(self.d, day) - 1
        return self.a[i] if i >= 0 else None


def features(e: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({k: f(e).fillna(False).astype(float) for k, f in FEATURES.items()}, index=e.index)


def walk_forward(buys: pd.DataFrame) -> tuple[pd.Series, list[dict]]:
    """Velger kjøp for hvert testår med en modell som bare har sett tidligere år."""
    lo, hi = buys.ex_3m.quantile([0.01, 0.99])
    y_all = buys.ex_3m.clip(lo, hi)
    X_all = features(buys)
    chosen = pd.Series(False, index=buys.index)
    models = []
    for year in sorted({p[:4] for p in buys.published if p[:4] >= "2025"}):
        train = (buys.entry <= f"{int(year) - 1}-09-30") & y_all.notna()
        test = buys.published.str[:4] == year
        X, y = X_all[train].values, y_all[train].values
        X1 = np.column_stack([np.ones(len(X)), X])
        # Ridge-regresjon: drar effektene mot null, så tilfeldige utslag i små grupper betyr mindre
        lam = 5.0 * len(X) ** 0.5
        reg = np.eye(X1.shape[1]) * lam
        reg[0, 0] = 0
        beta = np.linalg.solve(X1.T @ X1 + reg, X1.T @ y) * SHRINK
        pred_train = X1 @ beta
        cut = np.quantile(pred_train, 1 - TOP_SHARE)
        pred_test = np.column_stack([np.ones(test.sum()), X_all[test].values]) @ beta
        chosen[test] = pred_test >= cut - 1e-12
        models.append({"year": year, "trained_on": int(train.sum()), "chosen": int(chosen[test].sum()),
                       "of": int(test.sum()),
                       "weights": {k: round(100 * b, 2) for k, b in zip(FEATURES, beta[1:]) if abs(b) >= 0.0005}})
    return chosen, models


def run(orders: list[dict], sells: dict, px: dict, bench: Series, start: str) -> dict:
    """Like store kjøp, ingen kontantgrense. Returnerer ren avkastningsindeks og OBX samme dager."""
    days = [d for d in bench.d if d >= start]
    orders = sorted((o for o in orders if o["day"] >= start), key=lambda o: o["day"])
    positions, closed, equity = [], [], []
    idx, bidx, prev, oi = 1.0, 1.0, None, 0
    for day in days:
        if positions and prev:
            v0 = sum(x["shares"] * px[x["ticker"]].at(prev) for x in positions)
            v1 = sum(x["shares"] * px[x["ticker"]].at(day) for x in positions)
            idx *= v1 / v0
            bidx *= bench.at(day) / bench.at(prev)
        prev = day
        keep = []
        for pos in positions:
            c = px[pos["ticker"]].at(day)
            sold = any(pos["entry_date"] < s <= day for s in sells.get(pos["ticker"], []))
            if sold or c / pos["entry_price"] - 1 <= P.STOP or \
                    (date.fromisoformat(day) - date.fromisoformat(pos["entry_date"])).days >= P.HOLD_DAYS:
                ret = (1 - P.FEE) * c / pos["entry_price"] / (1 + P.FEE) - 1
                closed.append({"ticker": pos["ticker"], "entry_date": pos["entry_date"], "exit_date": day,
                               "return": round(100 * ret, 1),
                               "bench_return": round(100 * (bench.at(day) / bench.at(pos["entry_date"]) - 1), 1)})
            else:
                keep.append(pos)
        positions = keep
        while oi < len(orders) and orders[oi]["day"] <= day:
            o = orders[oi]; oi += 1
            c = px[o["ticker"]].at(day)
            if c:
                # Kurtasjen trekkes ved kjøp: litt færre aksjer for samme beløp
                positions.append({"ticker": o["ticker"], "entry_date": day, "entry_price": c,
                                  "shares": 1000 / (1 + P.FEE) / c})
        equity.append([day, round(100_000 * idx), round(100_000 * bidx)])

    def stats(col: int) -> dict:
        v = [x[col] for x in equity]
        peak, dd = v[0], 0.0
        for x in v:
            peak = max(peak, x); dd = min(dd, x / peak - 1)
        yrs = (date.fromisoformat(equity[-1][0]) - date.fromisoformat(equity[0][0])).days / 365.25
        return {"total": round(100 * (v[-1] / v[0] - 1), 1), "annual": round(100 * ((v[-1] / v[0]) ** (1 / yrs) - 1), 1),
                "max_drawdown": round(100 * dd, 1)}

    ex = sorted(c["return"] - c["bench_return"] for c in closed)
    return {"start": equity[0][0], "end": equity[-1][0], "pf": stats(1), "bench": stats(2),
            "trades": oi, "beat_bench_pct": round(100 * sum(x > 0 for x in ex) / max(1, len(ex))),
            "median_trade_vs_bench": round(ex[len(ex) // 2], 1) if ex else None,
            "top": [{"ticker": c["ticker"], "return": c["return"]} for c in sorted(closed, key=lambda c: -c["return"])[:3]],
            "equity": equity}


WAIT_DAYS = 20     # Strutz-regelen: vent inntil 20 handelsdager (ca. én måned) ...
WAIT_MAX = 0.0     # ... på at sluttkursen er på eller under innsiderens kurs. Ellers kjøpes ikke aksjen.


def wait_orders(buys: pd.DataFrame, raw: dict, parsed: dict) -> tuple[list[dict], list[dict]]:
    """Kjøp samme dag og kjøp etter Strutz-regelen, for de samme innsidekjøpene (der kursen er kjent)."""
    same, wait = [], []
    for r in buys.itertuples():
        t = parsed.get(str(r.messageId), {})
        rows = raw[r.ticker]["rows"]
        if not t.get("price") or t.get("currency", "NOK") != raw[r.ticker]["currency"]:
            continue
        same.append({"ticker": r.ticker, "day": r.entry})
        i0 = bisect.bisect_left([x[0] for x in rows], r.entry)
        # Fra dagen etter meldingen: første sluttkurs på eller under innsiderens kurs
        for j in range(i0 + 1, min(i0 + 1 + WAIT_DAYS, len(rows))):
            if rows[j][1] <= t["price"] * (1 + WAIT_MAX):
                wait.append({"ticker": r.ticker, "day": rows[j][0]})
                break
    return same, wait


def yearly(res: dict) -> list[dict]:
    eq, out = res["equity"], []
    for y in sorted({q[0][:4] for q in eq}):
        before = [q for q in eq if q[0] < f"{y}-01-01"]
        upto = [q for q in eq if q[0] <= f"{y}-12-31"]
        a, z = (before[-1] if before else eq[0]), upto[-1]
        if eq[0][0] <= f"{y}-01-31":  # bare hele år
            out.append({"year": y, "pf": round(100 * (z[1] / a[1] - 1), 1), "bench": round(100 * (z[2] / a[2] - 1), 1)})
    return out


def main() -> None:
    raw = json.loads((D / "prices.json").read_text())
    px = {k: Series(v["rows"]) for k, v in raw.items()}
    bench = px[BENCH]
    e = pd.read_csv(D / "events.csv")
    e = e[e.value_nok >= 100_000]
    sells = {}
    for r in e[e.side == "SELL"].itertuples():
        sells.setdefault(r.ticker, []).append(r.entry)
    buys = e[e.side == "BUY"].copy()
    chosen, models = walk_forward(buys)
    order = lambda df: [{"ticker": r.ticker, "day": r.entry} for r in df.itertuples()]
    start_all = buys.entry.min()
    # Første år scoren kan settes uten å ha sett utfallet er 2025; testen starter ved første kjøp det året
    start_wf = min(buys[chosen].entry)
    out = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "benchmark": "OBX",
        "all": run(order(buys), sells, px, bench, start_all),
        "all_same_period": run(order(buys), sells, px, bench, start_wf),
        "score": run(order(buys[chosen]), sells, px, bench, start_wf),
        "models": models,
    }
    out["all_same_period"].pop("top")
    parsed = json.loads((D / "parsed.json").read_text())
    same, wait = wait_orders(buys, raw, parsed)
    out["entry_same"] = run(same, sells, px, bench, start_all)
    out["entry_wait"] = run(wait, sells, px, bench, start_all)
    for k in ("entry_same", "entry_wait"):
        out[k]["years"] = yearly(out[k])
    out["entry_wait"]["signals"] = len(same)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    for k in ("all", "all_same_period", "score", "entry_same", "entry_wait"):
        print(k, {x: v for x, v in out[k].items() if x != "equity"})
    print(json.dumps(models, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
