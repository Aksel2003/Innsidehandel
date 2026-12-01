#!/usr/bin/env python3
"""Henter og tolker ALLE innsidemeldinger i data/history.json (ca. 3 år) for tilbaketesten.

Resultatet (tolkede handler, uten meldingstekst) lagres i backtest/data/parsed.json.
Kjøringen kan avbrytes og startes igjen; meldinger som allerede er tolket hoppes over.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import newsweb  # noqa: E402
import parse  # noqa: E402

OUT = ROOT / "backtest" / "data" / "parsed.json"
KEEP = ("messageId", "name_key", "published", "ticker", "side", "shares", "price", "currency", "value_nok",
        "holding_after", "holding_change_pct", "role", "role_weight", "trade_date", "excluded",
        "amount_source", "unclear", "correction_for")


def one(mid: int) -> dict:
    full = newsweb.get_message(mid)
    body_only = parse.parse_message(full, [])
    pdfs = []
    # PDF-skjemaet trengs når teksten mangler tall, og gir mer presis rolle og handelsdato
    for a in full.get("attachments", []):
        if a["name"].lower().endswith(".pdf"):
            pdfs.append(newsweb.pdf_to_text(newsweb.get_attachment(mid, a["id"])))
    t = parse.parse_message(full, pdfs) if pdfs else body_only
    return {k: t.get(k) for k in KEEP}


def main() -> None:
    hist = json.loads((ROOT / "data" / "history.json").read_text())
    done = json.loads(OUT.read_text()) if OUT.exists() else {}
    todo = [int(k) for k in hist["insider"] if k not in done]
    print(f"{len(done)} ferdig, {len(todo)} igjen", file=sys.stderr)
    with ProcessPoolExecutor(max(2, (os.cpu_count() or 2) * 2)) as ex:
        futs = {ex.submit(one, m): m for m in todo}
        for n, f in enumerate(as_completed(futs), 1):
            try:
                done[str(futs[f])] = f.result()
            except Exception as e:
                print(f"feil {futs[f]}: {e}", file=sys.stderr)
            if n % 250 == 0:
                OUT.parent.mkdir(parents=True, exist_ok=True)
                OUT.write_text(json.dumps(done, ensure_ascii=False, separators=(",", ":")))
                print(f"  {n}/{len(todo)}", file=sys.stderr)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(done, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
