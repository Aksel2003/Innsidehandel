#!/usr/bin/env python3
"""Sammenligner gammel og ny score på hendelsestabellen (backtest/data/events.csv).

Ny score er signals.score() slik den kjører i produksjon. Gammel score er formelen fram til
desember 2026, gjenskapt her. Innenfor utvalget = des. 2023 – des. 2025 (der vektene ble valgt),
utenfor = 2026 (bare brukt til kontroll).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import signals  # noqa: E402

SPLIT = "2026-01-01"


def as_trade(r) -> dict:
    sig = {"storrelse": {"pct_of_adv": 100 * r.pct_adv, "cat": "liten" if r.adv < 5e6 else
                         "mellomstor" if r.adv < 1e8 else "stor"},
           "mot_strommen": {"mot": bool(r.r60 <= -0.15 or r.r20 <= -0.10), "r60": 100 * r.r60}}
    if r.cluster >= 1:
        sig["klynge"] = {"n": int(r.cluster) + 1, "names": []}
    if not math.isnan(r.days_after_report):
        sig["tidspunkt"] = {"days_after": r.days_after_report,
                            "r_since_report": None if math.isnan(r.r_since_report) else 100 * r.r_since_report}
    if r.routine == 1:
        sig["rutine"] = {"kind": "rutine"}
    elif r.rare == 1:
        sig["rutine"] = {"kind": "sjelden"}
    if isinstance(r.holding, str):
        sig["egen_okonomi"] = {"level": r.holding}
    return {"excluded": [], "value_nok": r.value_nok, "side": r.side, "role": r.role,
            "role_weight": r.role_weight, "signals": sig}


def old_score(t: dict) -> float:
    if t["value_nok"] < 1e5:
        return 0.0
    s = t["signals"]
    b = t["role_weight"] * (1 + math.log10(t["value_nok"] / 1e5))
    if t["side"] == "SELL":
        return -0.5 * b
    if c := s.get("klynge"):
        b += min(2.0, 0.5 + 0.5 * (c["n"] - 1))
    if s["mot_strommen"]["mot"]:
        b += 1.5 if s["mot_strommen"]["r60"] <= -30 else 1.0
    if o := s.get("egen_okonomi"):
        b += {"første": 0.75, "stor": 1.0, "middels": 0.5, "liten": 0.0, "minimal": -0.5}[o["level"]]
    if r := s.get("rutine"):
        b += -1.0 if r["kind"] == "rutine" else 1.0
    if (tm := s.get("tidspunkt")) and tm["days_after"] <= 14 and (tm["r_since_report"] or 0) <= -5:
        b += 0.5
    b += {"liten": 0.5, "stor": -0.5}.get(s["storrelse"]["cat"], 0.0)
    return b


def main() -> None:
    e = pd.read_csv(ROOT / "backtest" / "data" / "events.csv")
    for h in ("1m", "3m", "6m"):
        lo, hi = e[f"ex_{h}"].quantile([0.01, 0.99])
        e[f"w_{h}"] = e[f"ex_{h}"].clip(lo, hi)  # kapper de 1 % mest ekstreme for å tåle enkeltaksjer
    e = e[(e.side == "BUY") & (e.value_nok >= 1e5)].copy()
    trades = [as_trade(r) for r in e.itertuples()]
    e["old"] = [old_score(t) for t in trades]
    e["new"] = [signals.score(t)[0] for t in trades]
    e["period"] = np.where(e.published < SPLIT, "inn", "ut")
    print(f"{len(e)} innsidekjøp ≥ 100 000 kr med kursdata\n")
    print("Snitt meravkastning mot OSEBX, alle kjøp (%):")
    print((100 * e.groupby("period")[["w_1m", "w_3m", "w_6m"]].mean()).round(1).to_string(), "\n")
    for col, thr in (("old", 7.0), ("new", 7.0), ("new", 7.5)):
        print(f"--- {col} score, terskel {thr}")
        for per, g in e.groupby("period"):
            out = [f"{per}: andel over terskel {100 * (g[col] >= thr).mean():.0f} %"]
            for h in ("3m", "6m"):
                d = g.dropna(subset=[f"w_{h}"])
                rho = spearmanr(d[col], d[f"w_{h}"])[0]
                hi_, lo_ = d[d[col] >= thr][f"w_{h}"], d[d[col] < thr][f"w_{h}"]
                out.append(f"{h}: rangkorr {rho:+.3f}, over {100 * hi_.mean():+.1f} % (n={len(hi_)}) "
                           f"vs under {100 * lo_.mean():+.1f} %")
            print("  " + " | ".join(out))
    print("\nPer år (3m / 6m rangkorrelasjon, og snitt over vs under terskel 7):")
    e["y"] = e.published.str[:4].replace("2023", "2024")
    for y, g in e.groupby("y"):
        out = []
        for col in ("old", "new"):
            for h in ("3m", "6m"):
                d = g.dropna(subset=[f"w_{h}"])
                out.append(f"{col} {h} {spearmanr(d[col], d[f'w_{h}'])[0]:+.2f} "
                           f"({100 * d[d[col] >= 7][f'w_{h}'].mean():+.1f} vs {100 * d[d[col] < 7][f'w_{h}'].mean():+.1f})")
        print(f"  {y}: " + " | ".join(out))
    e["kv"] = e.groupby("period")["new"].transform(lambda x: pd.qcut(x.rank(method="first"), 4, labels=[1, 2, 3, 4]))
    print("\nNy score i kvartiler (4 = høyest), snitt meravkastning %:")
    print((100 * e.groupby(["period", "kv"], observed=True)[["w_3m", "w_6m"]].mean()).round(1).to_string())
    by_year(e)


def by_year(e: pd.DataFrame) -> None:
    """Hvert kjennetegn: snitt meravkastning med minus uten, per år (antall med i parentes)."""
    e = e.copy()
    e["y"] = e.published.str[:4].replace("2023", "2024")
    styre = e.role.isin(["Styreleder", "Styremedlem"])
    flags = {
        "Daglig leder": e.role == "CEO", "Annen leder": e.role == "Leder", "Styret": styre,
        "Storeier/annen": e.role == "Storeier/annen",
        "Klynge (1+ andre før)": e.cluster >= 1, "Klynge (2+ andre før)": e.cluster >= 2,
        "Mot strømmen": (e.r60 <= -0.15) | (e.r20 <= -0.10),
        "Etter rapport, kurs falt": (e.days_after_report <= 14) & (e.r_since_report <= -0.05),
        "Lite selskap (<5 mill./dag)": e.adv < 5e6, ">10 % av dagsomsetning": e.pct_adv >= 0.1,
        "Beløp 1–10 mill. kr": (e.value_nok > 1e6) & (e.value_nok <= 1e7), "Beløp >10 mill. kr": e.value_nok > 1e7,
        "Stor økning i beholdning": e.holding.isin(["stor", "første"]), "Sjelden": e.rare == 1,
    }
    for h in ("3m", "6m"):
        print(f"\nKjennetegn, meravkastning med minus uten ({h}, prosentpoeng):")
        for name, f in flags.items():
            out = []
            for y, g in e.groupby("y"):
                d = g.dropna(subset=[f"w_{h}"])
                m = f.loc[d.index].fillna(False).astype(bool)
                out.append(f"{y} {100 * (d[m][f'w_{h}'].mean() - d[~m][f'w_{h}'].mean()):+5.1f} ({m.sum():3d})")
            print(f"  {name:28s} " + "  ".join(out))


if __name__ == "__main__":
    main()
