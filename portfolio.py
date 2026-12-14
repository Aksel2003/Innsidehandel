"""Innsideporteføljen: en teoretisk portefølje som følger innsidekjøpene.

Regler (vises også på nettsiden):
  * Start 1. desember 2026 med 100 000 kr. Ingen tilbakedatering: bare kjøp publisert fra start.
  * Kjøpssignal: innsidekjøp med score >= MIN_SCORE (ikke forkastet, ikke dublett, ikke handel
    utenfor markedet).
  * Størrelse: 3 % av porteføljeverdien for score 6, pluss 2 prosentpoeng per scorepoeng over 6,
    maks 7 % (6,5 = 4 %, 7 = 5 %, 7,5 = 6 %, 8 = 7 %). Maks 15 % i ett selskap.
    Det kjøpes så lenge det er kontanter igjen.
    Er det for lite kontanter, kjøpes det som er igjen (minst 2 000 kr), ellers hoppes kjøpet over.
  * Kurs: sluttkursen samme dag hvis meldingen kom før kl. 16 norsk tid, ellers neste handelsdag.
  * Salg: etter 3 måneder (91 dager), ved -20 % fra kjøpskurs (stopp-tap), eller hvis en
    innsider i selskapet selger for minst 100 000 kr (salg har score <= -2,5).
  * Kurtasje 0,1 % per handel. Kontanter gir ingen rente.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import signals

PATH = Path(__file__).parent / "data" / "portfolio.json"
START = "2026-12-01"
START_CASH = 100_000.0
MIN_SCORE = 6.0
HOLD_DAYS = 91
STOP = -0.20
FEE = 0.001
MAX_PER_COMPANY = 0.15
MIN_TRADE = 2_000
BENCH = "OSEBX"


def target_weight(score: float) -> float:
    return max(0.03, min(0.07, 0.03 + 0.02 * (score - MIN_SCORE)))


def load() -> dict:
    if PATH.exists():
        return json.loads(PATH.read_text())
    return {"start": START, "cash": START_CASH, "positions": [], "closed": [], "log": [],
            "seen": [], "pending": [], "equity": []}


def save(p: dict) -> None:
    PATH.write_text(json.dumps(p, ensure_ascii=False, indent=1))


def _close_on(rows: list, day: str) -> tuple[str, float] | None:
    """Første sluttkurs på eller etter dagen."""
    for d, c, _ in rows:
        if d >= day:
            return d, c
    return None


def _close_at(rows: list, day: str) -> float | None:
    """Siste sluttkurs på eller før dagen."""
    last = None
    for d, c, _ in rows:
        if d > day:
            break
        last = c
    return last


def _execution_day(published: str) -> str:
    """Før 15:00 UTC (16:00 norsk vintertid) handles det på sluttkurs samme dag, ellers neste dag."""
    ts = datetime.fromisoformat(published.replace("Z", "+00:00"))
    day = ts.date()
    if ts.hour >= 15:
        day += timedelta(days=1)
    return day.isoformat()


def _value(p: dict, day: str) -> float:
    v = p["cash"]
    for pos in p["positions"]:
        px = signals.prices(pos["ticker"])
        c = _close_at(px["rows"], day) if px else None
        v += pos["shares"] * (c or pos["entry_price"])
    return v


def _log(p: dict, day: str, kind: str, text: str, **kw) -> None:
    p["log"].append({"date": day, "kind": kind, "text": text, **kw})


def update(trades: list[dict]) -> dict:
    p = load()
    today = date.today().isoformat()

    # 1. Nye signaler blir ventende ordrer
    seen = set(p["seen"])
    for t in sorted(trades, key=lambda t: t["published"]):
        mid = t["messageId"]
        if mid in seen or t["published"][:10] < p["start"]:
            continue
        if t["side"] == "BUY" and (t.get("score") or 0) >= MIN_SCORE and not t.get("duplicate_of"):
            p["pending"].append({"messageId": mid, "ticker": t["ticker"], "issuer": t["issuer"],
                                 "score": t["score"], "name": t.get("name"), "role": t["role"],
                                 "insider_price": t.get("price"), "day": _execution_day(t["published"])})
            seen.add(mid)
        elif t["side"] == "SELL" and (t.get("score") or 0) <= -2 and not t.get("duplicate_of"):
            p["pending"].append({"messageId": mid, "ticker": t["ticker"], "sell_signal": True,
                                 "name": t.get("name"), "day": _execution_day(t["published"])})
            seen.add(mid)
    p["seen"] = sorted(seen)

    # 2. Gå gjennom handelsdager fra siste verdsettelse til i dag
    bench = signals.prices(BENCH)
    if not bench:
        save(p)
        return p
    last_done = p["equity"][-1][0] if p["equity"] else None
    if last_done is None:
        base = _close_at(bench["rows"], (date.fromisoformat(p["start"]) - timedelta(days=1)).isoformat())
        p["bench_base"] = base
        p["equity"].append([(date.fromisoformat(p["start"]) - timedelta(days=1)).isoformat(), START_CASH, START_CASH])
        last_done = p["equity"][-1][0]
    # Bare ferdige handelsdager (dagens sluttkurs er klar etter kl. 17 norsk tid)
    now = datetime.now(timezone.utc)
    done_until = today if now.hour >= 16 else (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    days = [d for d, _, _ in bench["rows"] if last_done < d <= done_until]

    pure = p.setdefault("pure", {"idx": 1.0, "bench_idx": 1.0})
    prev_day = last_done
    for day in days:
        # Ren avkastning: bare aksjene som var eid fra forrige handelsdag, og indeksen de samme dagene
        held = [(pos, signals.prices(pos["ticker"])) for pos in p["positions"]]
        v0 = sum(pos["shares"] * (_close_at(px["rows"], prev_day) or pos["entry_price"]) for pos, px in held if px)
        v1 = sum(pos["shares"] * (_close_at(px["rows"], day) or pos["entry_price"]) for pos, px in held if px)
        if v0 > 0:
            pure["idx"] *= v1 / v0
            pure["bench_idx"] *= _close_at(bench["rows"], day) / _close_at(bench["rows"], prev_day)
        prev_day = day
        # Salg: tid, stopp-tap eller innsidesalg
        sell_tickers = {o["ticker"] for o in p["pending"] if o.get("sell_signal") and o["day"] <= day}
        keep = []
        for pos in p["positions"]:
            px = signals.prices(pos["ticker"])
            c = _close_at(px["rows"], day) if px else None
            if c is None:
                keep.append(pos)
                continue
            reason = None
            if pos["ticker"] in sell_tickers:
                reason = "innsider solgte"
            elif c / pos["entry_price"] - 1 <= STOP:
                reason = "stopp-tap −20 %"
            elif (date.fromisoformat(day) - date.fromisoformat(pos["entry_date"])).days >= HOLD_DAYS:
                reason = "3 måneder holdt"
            if reason:
                proceeds = pos["shares"] * c * (1 - FEE)
                p["cash"] += proceeds
                ret = proceeds / pos["cost"] - 1
                p["closed"].append({**pos, "exit_date": day, "exit_price": round(c, 4),
                                    "proceeds": round(proceeds, 2), "return": round(100 * ret, 2), "reason": reason})
                _log(p, day, "sell", f"Solgte {pos['ticker']} ({reason})", ticker=pos["ticker"],
                     amount=round(proceeds), ret=round(100 * ret, 1))
            else:
                keep.append(pos)
        p["positions"] = keep
        p["pending"] = [o for o in p["pending"] if not (o.get("sell_signal") and o["day"] <= day)]

        # Kjøp: ventende ordrer med handelsdag i dag eller tidligere
        still = []
        for o in sorted((o for o in p["pending"] if not o.get("sell_signal")), key=lambda o: -o["score"]):
            if o["day"] > day:
                still.append(o)
                continue
            px = signals.prices(o["ticker"])
            hit = _close_on(px["rows"], o["day"]) if px else None
            if not hit:
                if (date.fromisoformat(day) - date.fromisoformat(o["day"])).days > 5:
                    _log(p, day, "skip", f"Hoppet over {o['ticker']}: fant ikke kurs", ticker=o["ticker"])
                else:
                    still.append(o)
                continue
            if hit[0] > day:
                still.append(o)
                continue
            exec_day, price = hit
            value = _value(p, day)
            held = sum(x["shares"] * price for x in p["positions"] if x["ticker"] == o["ticker"])
            amount = min(target_weight(o["score"]) * value, MAX_PER_COMPANY * value - held, p["cash"] / (1 + FEE))
            if amount < MIN_TRADE:
                why = "maks 15 % i selskapet" if MAX_PER_COMPANY * value - held < MIN_TRADE else "for lite kontanter"
                _log(p, day, "skip", f"Hoppet over {o['ticker']} (score {o['score']:.1f}): {why}".replace(".", ","), ticker=o["ticker"])
                continue
            shares = amount / price
            cost = amount * (1 + FEE)
            p["cash"] -= cost
            p["positions"].append({"ticker": o["ticker"], "issuer": o["issuer"], "messageId": o["messageId"],
                                   "score": o["score"], "name": o.get("name"), "role": o.get("role"),
                                   "insider_price": o.get("insider_price"), "entry_date": exec_day,
                                   "entry_price": round(price, 4), "shares": round(shares, 4), "cost": round(cost, 2),
                                   "exit_by": (date.fromisoformat(exec_day) + timedelta(days=HOLD_DAYS)).isoformat()})
            _log(p, day, "buy", f"Kjøpte {o['ticker']} for {amount:,.0f} kr (score {o['score']:.1f})".replace(",", " ").replace(".", ","),
                 ticker=o["ticker"], amount=round(amount), messageId=o["messageId"])
        p["pending"] = still + [o for o in p["pending"] if o.get("sell_signal")]

        bc = _close_at(bench["rows"], day)
        p["equity"].append([day, round(_value(p, day), 2), round(START_CASH * bc / p["bench_base"], 2),
                            round(START_CASH * pure["idx"], 2), round(START_CASH * pure["bench_idx"], 2)])

    # 3. Dagens øyeblikksbilde for nettsiden
    for pos in p["positions"]:
        px = signals.prices(pos["ticker"])
        c = px["rows"][-1][1] if px else pos["entry_price"]
        pos["price_now"] = round(c, 4)
        pos["value_now"] = round(pos["shares"] * c, 2)
        pos["return_now"] = round(100 * (pos["shares"] * c / pos["cost"] - 1), 2)
    p["value_now"] = round(p["cash"] + sum(x["value_now"] for x in p["positions"]), 2)
    p["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p["rules"] = {"min_score": MIN_SCORE, "hold_days": HOLD_DAYS, "stop": STOP, "fee": FEE,
                  "max_per_company": MAX_PER_COMPANY, "start_cash": START_CASH}
    save(p)
    return p
