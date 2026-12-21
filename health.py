"""Helsesjekk: virker kildene og tolkingen fortsatt?

Kjøres én gang om dagen. Skriver en kort rapport og avslutter med kode 1 hvis noe er galt.
Fanger typiske brudd når Newsweb eller Yahoo endrer format: tomme lister, manglende felt,
tolking som plutselig ikke finner beløp, gamle kurser eller data som har sluttet å oppdatere.
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import newsweb
import parse
import signals

DATA = Path(__file__).parent / "data"
problems: list[str] = []
notes: list[str] = []


def check(ok: bool, good: str, bad: str) -> bool:
    (notes if ok else problems).append(good if ok else bad)
    return ok


def business_days_between(a: date, b: date) -> int:
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def newsweb_checks() -> None:
    today = date.today()
    try:
        msgs = newsweb.list_messages(today - timedelta(days=7), today)
    except Exception as e:
        check(False, "", f"Newsweb list feilet: {e!r}")
        return
    if not check(len(msgs) > 0, f"Newsweb: {len(msgs)} innsidemeldinger siste 7 dager",
                 "Newsweb: ingen innsidemeldinger siste 7 dager (kategori 1102 kan ha fått ny id)"):
        return
    keys = {"messageId", "title", "publishedTime", "issuerSign", "issuerName"}
    missing = keys - set(msgs[0])
    check(not missing, "Newsweb: alle felt i lista finnes", f"Newsweb: felt mangler i lista: {sorted(missing)}")

    # Tolk de 8 nyeste på nytt og se at tolkingen fortsatt finner side og beløp
    sample, parsed, with_pdf = msgs[:8], 0, 0
    for m in sample:
        try:
            full = newsweb.get_message(m["messageId"])
            if not full.get("body"):
                problems.append(f"Newsweb: melding {m['messageId']} har tom body")
                continue
            pdfs = []
            for a in full.get("attachments", []):
                if a["name"].lower().endswith(".pdf"):
                    pdfs.append(newsweb.pdf_to_text(newsweb.get_attachment(m["messageId"], a["id"])))
            with_pdf += bool(pdfs and any(pdfs))
            t = parse.parse_message(full, pdfs)
            if t["excluded"] or (t["side"] and t["value_nok"]):
                parsed += 1
        except Exception as e:
            problems.append(f"Newsweb/tolking feilet på {m['messageId']}: {e!r}")
    check(parsed >= len(sample) // 2,
          f"Tolking: {parsed} av {len(sample)} nye meldinger fikk side og beløp ({with_pdf} med lesbar PDF)",
          f"Tolking: bare {parsed} av {len(sample)} nye meldinger fikk side og beløp (formatet kan ha endret seg)")


def yahoo_checks() -> None:
    for tk in ("OSEBX", "EQNR"):
        px = signals.prices(tk)
        if not check(bool(px and px["rows"]), f"Yahoo: kurser for {tk}", f"Yahoo: fant ingen kurser for {tk}"):
            continue
        last = date.fromisoformat(px["rows"][-1][0])
        lag = business_days_between(last, date.today())
        check(lag <= 2, f"Yahoo: siste {tk}-kurs {last}", f"Yahoo: siste {tk}-kurs er gammel ({last})")


def data_checks() -> None:
    try:
        tr = json.loads((DATA / "trades.json").read_text())
        upd = datetime.fromisoformat(tr["updated"].replace("Z", "+00:00"))
        lag = business_days_between(upd.date(), datetime.now(timezone.utc).date())
        check(lag <= 1, f"Data: trades.json oppdatert {upd:%Y-%m-%d %H:%M} UTC",
              f"Data: trades.json ikke oppdatert siden {upd:%Y-%m-%d %H:%M} UTC (workflowen kan ha stoppet)")
        recent = [t for t in tr["trades"] if t["published"][:10] >= (date.today() - timedelta(days=14)).isoformat()
                  and not t.get("duplicate_of")]
        if recent:
            unclear = sum(1 for t in recent if t.get("unclear") and not t.get("excluded"))
            check(unclear / len(recent) < 0.4, f"Data: {unclear} av {len(recent)} handler siste 14 dager er uklare (forkastede ikke medregnet)",
                  f"Data: {unclear} av {len(recent)} handler siste 14 dager er uklare (tolkingen sliter)")
        pf = json.loads((DATA / "portfolio.json").read_text())
        check(bool(pf.get("equity")), "Data: porteføljen har verdihistorikk", "Data: porteføljen mangler verdihistorikk")
    except Exception as e:
        check(False, "", f"Data: klarte ikke lese datafilene: {e!r}")


def main() -> int:
    newsweb_checks()
    yahoo_checks()
    data_checks()
    print("OK" if not problems else "PROBLEMER")
    for p in problems:
        print("  ✗", p)
    for n in notes:
        print("  ✓", n)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
