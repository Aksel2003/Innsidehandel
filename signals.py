"""Signaler som sier noe om hvor interessant et innsidekjøp er, utover rolle og beløp.

Hvert signal lagres som et eget felt på handelen (t["signals"]) og gir et tillegg eller
fradrag i scoren. Nettsiden viser dem som merker med forklaring.

  klynge        flere ulike innsidere har kjøpt i samme selskap innen 30 dager
  mot_strommen  aksjen har falt mye de siste 3 månedene før kjøpet
  egen_okonomi  kjøpet er stort i forhold til innsiderens egen beholdning
  rutine        samme person har kjøpt i samme måned år etter år (Cohen, Malloy og Pomorski)
  sjelden       første kjøp fra personen/selskapet på lenge (opportunistisk)
  tidspunkt     dager siden siste kvartalsrapport; kjøp etter en rapport kursen falt på
  storrelse     selskapets daglige omsetning (likviditet) og kjøpet som andel av den
  etter_kjop    kursutvikling siden kjøpet, og om kursen er tilbake nær innsiderens kurs
"""
from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone

import requests

_S = requests.Session()
_S.headers["User-Agent"] = "Mozilla/5.0 (innsidehandel-tracker)"
_price_cache: dict[str, dict | None] = {}


# ---------------------------------------------------------------- kursdata
def prices(ticker: str) -> dict | None:
    """Daglige sluttkurser og volum siste 2 år fra Yahoo Finance (TICKER.OL)."""
    if ticker in _price_cache:
        return _price_cache[ticker]
    out = None
    for attempt in range(3):
        try:
            r = _S.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}.OL",
                       params={"range": "2y", "interval": "1d"}, timeout=30)
            if r.status_code == 404:
                break
            if r.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            rows = [(datetime.fromtimestamp(ts, timezone.utc).date().isoformat(), c, v)
                    for ts, c, v in zip(res["timestamp"], q["close"], q["volume"]) if c]
            out = {"currency": res["meta"].get("currency", "NOK"), "rows": rows}
            break
        except Exception:
            time.sleep(1)
    _price_cache[ticker] = out
    return out


def _index_on_or_before(rows: list, day: str) -> int | None:
    idx = None
    for i, (d, _, _) in enumerate(rows):
        if d <= day:
            idx = i
        else:
            break
    return idx


# ---------------------------------------------------------------- hjelpere
def trade_day(t: dict) -> str:
    """Handelsdato fra skjemaet hvis den finnes og er rimelig, ellers publiseringsdato."""
    td, pub = t.get("trade_date") or "", t["published"][:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
        try:
            d = datetime.strptime(td, fmt).date().isoformat()
        except ValueError:
            continue
        # Feiltolkede datoer (f.eks. amerikansk format) faller tilbake på publiseringsdato
        return d if 0 <= _days(d, pub) <= 30 else pub
    return pub


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


# ---------------------------------------------------------------- signalene
def cluster(t: dict, trades: list[dict]) -> dict | None:
    if t["side"] != "BUY":
        return None
    day = trade_day(t)
    others = {}
    for o in trades:
        if o is t or o["ticker"] != t["ticker"] or o["side"] != "BUY" or o["excluded"] or o.get("duplicate_of"):
            continue
        if abs(_days(trade_day(o), day)) <= 30:
            key = o.get("name_key") or f"#{o['messageId']}"
            if key != t.get("name_key"):
                others[key] = o.get("name") or o["role"]
    if not others:
        return None
    return {"n": len(others) + 1, "names": sorted(others.values())[:6]}


def contrarian(t: dict, px: dict | None) -> dict | None:
    if not px:
        return None
    rows = px["rows"]
    i = _index_on_or_before(rows, trade_day(t))
    if i is None or i < 60:
        return None
    close = rows[i][1]
    r20 = close / rows[i - 20][1] - 1
    r60 = close / rows[i - 60][1] - 1
    lo = min(c for _, c, _ in rows[max(0, i - 250): i + 1])
    hi = max(c for _, c, _ in rows[max(0, i - 250): i + 1])
    return {"r20": round(100 * r20, 1), "r60": round(100 * r60, 1),
            "fra_bunn": round(100 * (close / lo - 1), 1), "fra_topp": round(100 * (close / hi - 1), 1),
            "mot": r60 <= -0.15 or r20 <= -0.10}


def own_finances(t: dict) -> dict | None:
    h, p = t.get("holding_after"), t.get("holding_change_pct")
    if h is None or not t.get("shares"):
        return None
    first = t["side"] == "BUY" and p is None
    level = ("første" if first else "stor" if p >= 50 else "middels" if p >= 15 else "liten" if p >= 3 else "minimal")
    return {"pct": p, "first": first, "level": level}


def routine(t: dict, hist: dict) -> dict | None:
    """Rutine: personen kjøpte i samme kalendermåned i minst 2 av de 3 foregående årene.
    Sjelden: ingen kjøp fra personen (eller ingen innsidekjøp i selskapet) siste 12 måneder."""
    if t["side"] != "BUY":
        return None
    day = trade_day(t)
    d0 = date.fromisoformat(day)
    nk = t.get("name_key")
    rows = [v for k, v in hist.get("insider", {}).items()
            if v["t"] == t["ticker"] and k != str(t["messageId"]) and v.get("s") == "BUY" and not v.get("x")
            and v["d"] < day]
    if not any("s" in v for v in hist.get("insider", {}).values() if v["t"] == t["ticker"]):
        return None  # mangler historikk for selskapet
    same_person = [v for v in rows if nk and v.get("n") == nk]
    years_same_month = {v["d"][:4] for v in same_person
                        if v["d"][5:7] == day[5:7] and 0 < d0.year - int(v["d"][:4]) <= 3}
    last_person = max((v["d"] for v in same_person), default=None)
    last_company = max((v["d"] for v in rows), default=None)
    if len(years_same_month) >= 2:
        kind = "rutine"
    elif last_person is None or _days(last_person, day) > 365:
        kind = "sjelden"
    else:
        kind = "vanlig"
    return {"kind": kind, "years_same_month": sorted(years_same_month),
            "last_person": last_person, "last_company": last_company,
            "company_buys_3y": len(rows), "person_buys_3y": len(same_person)}


def timing(t: dict, hist: dict, px: dict | None) -> dict | None:
    dates = hist.get("reports", {}).get(t["ticker"], {}).get("dates", [])
    day = trade_day(t)
    before = [d for d in dates if d <= day]
    if not before:
        return None
    last = before[-1]
    out = {"report": last, "days_after": _days(last, day), "r_since_report": None}
    if px:
        rows = px["rows"]
        i0 = _index_on_or_before(rows, (date.fromisoformat(last) - timedelta(days=1)).isoformat())
        i1 = _index_on_or_before(rows, day)
        if i0 is not None and i1 is not None:
            out["r_since_report"] = round(100 * (rows[i1][1] / rows[i0][1] - 1), 1)
    return out


def size(t: dict, px: dict | None) -> dict | None:
    if not px:
        return None
    rows = px["rows"]
    i = _index_on_or_before(rows, trade_day(t))
    if i is None or i < 20:
        return None
    window = rows[max(0, i - 60): i]
    adv = sum(c * (v or 0) for _, c, v in window) / len(window)
    if px["currency"] != "NOK":
        from parse import FX_TO_NOK
        adv *= FX_TO_NOK.get(px["currency"], 1.0)
    cat = "liten" if adv < 5e6 else "mellomstor" if adv < 100e6 else "stor"
    share = round(100 * t["value_nok"] / adv, 1) if adv and t.get("value_nok") else None
    return {"adv_nok": round(adv), "cat": cat, "pct_of_adv": share}


def price_check(t: dict, px: dict | None) -> dict | None:
    """Kurs i meldingen langt fra børskursen tyder på en handel utenfor markedet (f.eks. internt salg)."""
    if not px or not t.get("price") or px["currency"] != t.get("currency", "NOK"):
        return None
    rows = px["rows"]
    i = _index_on_or_before(rows, trade_day(t))
    if i is None:
        return None
    dev = t["price"] / rows[i][1] - 1
    return {"pct": round(100 * dev, 1), "market": round(rows[i][1], 2)} if abs(dev) > 0.25 else None


def after_trade(t: dict, px: dict | None) -> dict | None:
    if not px or not t.get("price") or px["currency"] != t.get("currency", "NOK"):
        return None
    last_day, last, _ = px["rows"][-1]
    chg = last / t["price"] - 1
    return {"price_now": round(last, 2), "date": last_day, "chg": round(100 * chg, 1),
            "near": abs(chg) <= 0.03 and _days(trade_day(t), last_day) >= 5}


# ---------------------------------------------------------------- score
# Poengene er satt ut fra tilbaketesten i backtest/ (innsidekjøp på Oslo Børs des. 2023 – nov. 2026,
# meravkastning mot OSEBX etter 3 og 6 måneder). Se backtest/RESULTAT.md. Effektene er små og usikre,
# så poengene er bevisst grove og få. Ett poeng tilsvarer grovt sett 1–2 prosentpoeng meravkastning.
BASE = 5.0
ROLE_POINTS = {"CEO": 1.5, "Leder": 1.0, "Storeier/annen": 0.0, "Styreleder": 0.0, "Styremedlem": 0.0,
               "Ansattrepr.": 0.0}
ROLE_TEXT = {"CEO": "Daglig leder", "Leder": "Leder i selskapet", "Storeier/annen": "Storeier/annen"}


def score(t: dict, min_value_nok: float = 100_000) -> tuple[float, list[tuple[str, float]]]:
    """Grunnpoeng + rolle + relativ størrelse + signaler. Returnerer også oppdelingen."""
    if t["excluded"] or not t.get("value_nok") or t["value_nok"] < min_value_nok or t["side"] is None:
        return 0.0, []
    s = t.get("signals", {})
    if a := s.get("avvik"):
        return 0.0, [(f"Kurs {a['pct']:+.0f} % fra børskurs ({a['market']}), trolig handel utenfor markedet", 0.0)]
    parts = [("Kjøp over 100 000 kr" if t["side"] == "BUY" else "Salg over 100 000 kr", BASE)]
    if rp := ROLE_POINTS.get(t["role"], 0.0):
        parts.append((ROLE_TEXT.get(t["role"], t["role"]), rp))
    sz = s.get("storrelse")
    if sz and sz.get("pct_of_adv") is not None:
        if sz["pct_of_adv"] >= 10:
            parts.append(("Stor handel i forhold til omsetningen i aksjen", 0.5))
    if t["side"] == "SELL":  # salg er et svakere signal: halve poeng, med minus
        parts = [(n + (" (svakere signal, −½)" if i == 0 else ""), -0.5 * p) for i, (n, p) in enumerate(parts)]
        return round(sum(p for _, p in parts), 2), parts
    if c := s.get("klynge"):
        parts.append((f"Klynge ({c['n']} innsidere)", 1.0 if c["n"] >= 3 else 0.5))
    if (m := s.get("mot_strommen")) and m["mot"]:
        parts.append(("Kursen har falt mye på forhånd", -0.5))
    if (tm := s.get("tidspunkt")) and tm["days_after"] <= 14 and (tm["r_since_report"] or 0) <= -5:
        parts.append(("Kjøpt rett etter en rapport kursen falt på", -1.0))
    if (r := s.get("rutine")) and r["kind"] == "rutine":
        parts.append(("Rutinekjøp", -0.5))
    return round(sum(p for _, p in parts), 2), parts


def compute(trades: list[dict], hist: dict) -> None:
    active = [t for t in trades if not t["excluded"] and t["side"] and not t.get("duplicate_of")]
    for t in active:
        px = prices(t["ticker"]) if t.get("ticker") else None
        sig = {
            "klynge": cluster(t, active),
            "mot_strommen": contrarian(t, px),
            "egen_okonomi": own_finances(t),
            "rutine": routine(t, hist),
            "tidspunkt": timing(t, hist, px),
            "storrelse": size(t, px),
            "etter_kjop": after_trade(t, px),
            "avvik": price_check(t, px),
        }
        t["signals"] = {k: v for k, v in sig.items() if v}
