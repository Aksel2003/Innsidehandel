#!/usr/bin/env python3
"""Henter og tolker meldepliktig handel fra Newsweb.

  python fetch_insider.py              # siste 30 dager, lagrer data/trades.json
  python fetch_insider.py --days 7     # kortere periode
  python fetch_insider.py --llm        # bruk Claude Haiku på uklare meldinger (krever ANTHROPIC_API_KEY)

Kjøringen er inkrementell: meldinger som allerede ligger i data/trades.json hentes
ikke på nytt, så skriptet kan kjøres hvert 15. minutt fra GitHub Actions.
"""
from __future__ import annotations

import argparse
import json

import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import history
import newsweb
import parse
import portfolio
import signals

ROOT = Path(__file__).parent
DEFAULT_OUT = ROOT / "data" / "trades.json"


def load(path: Path) -> dict[str, dict]:
    if path.exists():
        return {str(t["messageId"]): t for t in json.loads(path.read_text())["trades"]}
    return {}


def save(path: Path, trades: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(trades.values(), key=lambda t: t["published"], reverse=True)
    path.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "trades": rows}, ensure_ascii=False, indent=1))


def apply_llm(t: dict, msg: dict, pdf_text: str) -> None:
    import llm
    try:
        r = llm.extract(msg["title"], msg.get("body") or "", pdf_text)
    except Exception as e:  # nettverk, kvote o.l. – behold regex-resultatet
        t["llm_error"] = str(e)[:200]
        return
    if r is None:
        return
    t["parsed_by"] = "llm"
    t["needs_llm"] = False
    if not r.is_market_trade:
        t["excluded"] = [f"llm: {r.exclusion_reason or 'ikke markedshandel'}"]
    t["side"] = r.side or t["side"]
    if r.shares and r.price:
        cur = (r.currency or "NOK").upper()
        t.update(shares=r.shares, price=r.price, currency=cur,
                 value_nok=round(r.shares * r.price * parse.FX_TO_NOK.get(cur, 1.0)), amount_source="llm")
    if r.role:
        t["role"] = r.role
        t["role_weight"] = {"CEO": 3.0, "Leder": 2.0, "Styreleder": 1.75, "Styremedlem": 1.5,
                            "Ansattrepr.": 1.0}.get(r.role, 1.0)


def mark_duplicates(trades: dict[str, dict]) -> None:
    """Rettede meldinger og norsk/engelsk-dubletter skal ikke telle to ganger."""
    corrected = {str(t["correction_for"]) for t in trades.values() if t.get("correction_for")}
    seen: dict[tuple, str] = {}
    for key, t in sorted(trades.items(), key=lambda kv: kv[1]["published"]):
        t["duplicate_of"] = None
        if key in corrected:
            t["duplicate_of"] = "rettet av ny melding"
            continue
        if not t["shares"]:
            continue
        sig = (t["ticker"], t["side"], round(t["shares"]), round(t["price"] or 0, 2), t["published"][:10])
        if sig in seen:
            t["duplicate_of"] = seen[sig]
        else:
            seen[sig] = key


def save_prices(tickers: set[str]) -> None:
    """Sluttkurser siste ~14 måneder for grafene på nettsiden (data/prices.json)."""
    cutoff = (date.today() - timedelta(days=430)).isoformat()
    out = {}
    for t in sorted(tickers):
        px = signals.prices(t)
        if px:
            out[t] = [[d, round(c, 4)] for d, c, _ in px["rows"] if d >= cutoff]
    (ROOT / "data" / "prices.json").write_text(json.dumps(out, separators=(",", ":")))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--llm", action="store_true", help="LLM-fallback for uklare meldinger")
    ap.add_argument("--min-value", type=float, default=100_000)
    ap.add_argument("--refresh", action="store_true", help="tolk alle meldinger på nytt")
    ap.add_argument("--no-signals", action="store_true", help="hopp over historikk og kursdata")
    args = ap.parse_args()

    trades = {} if args.refresh else load(args.out)
    today = date.today()
    msgs = newsweb.list_messages(today - timedelta(days=args.days), today)
    new = [m for m in msgs if str(m["messageId"]) not in trades]
    print(f"{len(msgs)} meldinger i perioden, {len(new)} nye", file=sys.stderr)

    use_llm = args.llm and __import__("llm").available()
    if args.llm and not use_llm:
        print("ANTHROPIC_API_KEY mangler – hopper over LLM-fallback", file=sys.stderr)

    for i, m in enumerate(new, 1):
        full = newsweb.get_message(m["messageId"])
        pdfs = [newsweb.pdf_to_text(newsweb.get_attachment(m["messageId"], a["id"]))
                for a in full.get("attachments", []) if a["name"].lower().endswith(".pdf")]
        t = parse.parse_message(full, pdfs)
        if use_llm and t["needs_llm"]:
            apply_llm(t, full, "\n".join(pdfs))
        t["url"] = newsweb.message_url(m["messageId"])
        trades[str(m["messageId"])] = t
        if i % 25 == 0:
            print(f"  {i}/{len(new)}", file=sys.stderr)

    mark_duplicates(trades)

    # Signaler: trenger historikk fra Newsweb og kursdata for selskapene med aktuelle handler
    recent = (today - timedelta(days=120)).isoformat()
    tickers = {t["ticker"] for t in trades.values()
               if t["published"][:10] >= recent and t["side"] and not t["excluded"]}
    hist = history.update(tickers) if not args.no_signals else {}
    signals.compute([t for t in trades.values() if t["published"][:10] >= recent], hist)
    for t in trades.values():
        if t.get("duplicate_of"):
            t["score"], t["score_parts"] = 0.0, []
        else:
            t["score"], t["score_parts"] = signals.score(t, args.min_value)
    save(args.out, trades)

    if not args.no_signals:
        pf = portfolio.update(list(trades.values()))
        save_prices(tickers | {x["ticker"] for x in pf["positions"]} | {portfolio.BENCH})

    rows = sorted((t for t in trades.values() if t["score"]), key=lambda t: -t["score"])
    print(f"\n{'Score':>6}  {'Dato':10}  {'Ticker':7} {'Side':4} {'Beløp (NOK)':>13}  {'Kurs':>9}  Rolle")
    for t in rows:
        print(f"{t['score']:6.2f}  {t['published'][:10]}  {t['ticker']:7} {t['side']:4} "
              f"{t['value_nok']:13,.0f}  {t['price']:9.2f}  {t['role']}")
    n = len(trades)
    excl = sum(1 for t in trades.values() if t["excluded"])
    unclear = sum(1 for t in trades.values() if t["needs_llm"])
    print(f"\n{n} meldinger: {len(rows)} med score, {excl} forkastet (opsjoner/program/emisjon o.l.), "
          f"{unclear} uklare{'' if use_llm else ' (kjør med --llm for å tolke dem)'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
