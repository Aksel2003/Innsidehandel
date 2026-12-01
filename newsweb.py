"""Klient for Newsweb-API-et (api3.oslo.oslobors.no/v1/newsreader).

Kartlagt 2026-12-01 ved å se på nettverkskallene til newsweb.oslobors.no:

  POST /v1/newsreader/list?category=1102&fromDate=YYYY-MM-DD&toDate=YYYY-MM-DD
       -> data.messages[] (nyeste først), data.overflow (bool)
       * Uten fromDate/toDate gir API-et bare DAGENS meldinger (derfor tom liste
         tidlig om morgenen).
       * Maks ca. 600 meldinger per kall. Er data.overflow true, er lista kuttet,
         og man må dele opp datointervallet (vi henter én uke av gangen).
       * Andre filtre: issuer=<issuerId>, market=<XOSL|MERK|XOAS ...>.
       * GET fungerer også, men nettsiden bruker POST.
  POST /v1/newsreader/message?messageId=<id>
       -> data.message med body (fritekst) og attachments[{id, name}]
  GET  /v1/newsreader/attachment?messageId=<id>&attachmentId=<id>
       -> selve filen (oftest PDF med MAR-skjema). POST gir 405.
  POST /v1/newsreader/categories | issuers | markets  -> oppslagslister

Kategori 1102 = "MELDEPLIKTIG HANDEL FOR PRIMÆRINNSIDERE" (MANAGERS' TRANSACTION).
"""
from __future__ import annotations

import io
import time
from datetime import date, timedelta

import requests

BASE = "https://api3.oslo.oslobors.no/v1/newsreader/"
CATEGORY_INSIDER = 1102

_session = requests.Session()
_session.headers["User-Agent"] = "innsidehandel-tracker/0.1"


def _call(method: str, endpoint: str, params: dict, retries: int = 4) -> requests.Response:
    for attempt in range(retries):
        try:
            r = _session.request(method, BASE + endpoint, params=params, timeout=60)
            if r.status_code < 500:
                r.raise_for_status()
                return r
        except requests.ConnectionError:
            pass
        time.sleep(2 ** attempt)
    r.raise_for_status()
    return r


def list_messages(from_date: date, to_date: date, category: int = CATEGORY_INSIDER,
                  chunk_days: int = 7) -> list[dict]:
    """Alle meldinger i [from_date, to_date], hentet i bolker så overflow unngås."""
    out: dict[int, dict] = {}
    start = from_date
    while start <= to_date:
        end = min(start + timedelta(days=chunk_days - 1), to_date)
        data = _call("POST", "list", {"category": category,
                                      "fromDate": start.isoformat(),
                                      "toDate": end.isoformat()}).json()["data"]
        if data.get("overflow") and chunk_days > 1:
            # For mange meldinger: del bolken opp i enkeltdager.
            for m in list_messages(start, end, category, chunk_days=1):
                out[m["messageId"]] = m
        else:
            for m in data["messages"]:
                out[m["messageId"]] = m
        start = end + timedelta(days=1)
    return sorted(out.values(), key=lambda m: m["publishedTime"], reverse=True)


def get_message(message_id: int) -> dict:
    return _call("POST", "message", {"messageId": message_id}).json()["data"]["message"]


def get_attachment(message_id: int, attachment_id: int) -> bytes:
    return _call("GET", "attachment", {"messageId": message_id,
                                       "attachmentId": attachment_id}).content


def pdf_to_text(data: bytes) -> str:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((p.extract_text(layout=True) or "") for p in pdf.pages[:20])
    except Exception:
        return ""


def message_url(message_id: int) -> str:
    return f"https://newsweb.oslobors.no/message/{message_id}"
