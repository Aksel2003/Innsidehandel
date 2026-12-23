"""Tolker meldepliktig-handel-meldinger fra Newsweb med regex.

Kilde er meldingsteksten (body) og, når den mangler tall, MAR-skjemaet i PDF-vedlegget.
Resultatet er en dict per melding. Meldinger der regex ikke gir et sikkert svar får
needs_llm=True, slik at llm.py kan prøve et billig LLM-kall på akkurat dem.
"""
from __future__ import annotations

import re

# Grove kurser til NOK. Byttes ut med Norges Banks API når kursoppfølging bygges.
FX_TO_NOK = {"NOK": 1.0, "EUR": 11.7, "USD": 10.2, "SEK": 1.07, "DKK": 1.57, "GBP": 13.5}

NUM = r"\d{1,3}(?:[  .,]\d{3}(?!\d))+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
CUR = r"NOK|EUR|USD|SEK|DKK|GBP|kr\.?|kroner"
SHARE_WORD = (r"(?:ordinary |new |class [ab] )?(?:shares?|aksjer?|egenkapitalbevis|bevis|"
              r"depositary receipts?|units?|grunnfondsbevis)")

BUY = r"\b(?:bought|buys?|purchased?|purchases|acquired?|acquires|acquisition|kj[øo]pt|kj[øo]per|kj[øo]p|ervervet|erverver|erverv)\b"
SELL = r"\b(?:sold|sells?|sale|disposed?|disposal|divested|solgt|selger|salg|avhendet|realisert)\b"

# Grunner til å forkaste en melding (ikke en ordinær markedshandel).
EXCLUDE = [
    ("opsjon/RSU", r"\b(?:options?|opsjon\w*|RSUs?|PSUs?|warrants?|tegningsrett\w*|"
                   r"restricted (?:stock|share)\w*|performance share\w*|share awards?|"
                   r"synthetic shares?|syntetiske aksjer)\b"),
    ("aksjeprogram/bonus", r"\b(?:share sav\w+|savings? plan|aksjespar\w*|share purchase (?:plan|program\w*)|"
                           r"employee share\w*|ansatt\w*\s*aksje\w*|aksjeprogram\w*|aksjeinsentiv\w*|"
                           r"incentive\w*|insentiv\w*|LTIP?|bonus\w*|matching shares?|"
                           r"(?:share|equity) (?:based )?(?:program|programme|plan)|remuneration|godtgjørelse|"
                           r"in lieu of (?:cash|salary|fees)|board (?:fees?|remuneration)|styrehonorar\w*)\b"),
    ("tildeling", r"\b(?:grant(?:ed|s)?|award(?:ed|s)?|allocat\w+|allott\w+|allotment|tildel\w*|vest\w*|"
                  r"release of (?:employee )?restricted)\b"),
    ("emisjon", r"\b(?:private placement|rettet emisjon|emisjon\w*|rights issue|share issue|subscri\w+|"
                r"tegn(?:et|ing|er|e)\b|offering|kapitalforhøyelse|capital increase|IPO|"
                r"repair issue|reparasjonsemisjon|bookbuild\w*)\b"),
    ("ikke aksjer/lån/overføring/bud", r"\b(?:share lend\w*|lent out|aksjelån\w*|loan of shares|share loan|lån av aksjer|"
                           r"re-?deliver\w*|tilbakelever\w*|tender offer|tendering|acceptance of the\s+\w*\s*offer|"
                           r"offer price|tilbudspris|gift|gave|inherit\w*|arv|pledge\w*|pantsatt\w*|"
                           r"internal transfer|intern overføring|intra-?group|konsernintern\w*|"
                           r"transferred? (?:of )?(?:\S+ )?shares to|"
                           r"conversion|konverter\w*|scrip|dividend reinvest\w*|in kind|tingsinnskudd|"
                           r"distribut\w+ (?:of )?shares|shares (?:in the company )?as dividends?|utbytte i aksjer|"
                           r"capital reduction|kapitalnedsettelse|internal restructuring|intern restrukturering|redistribution of shares|"
                           r"merger|fusjon|demerger|fisjon|exchange of shares|aksjebytte|"
                           r"total return swap|TRS|forward contract|terminkontrakt\w*|"
                           r"bonds?|obligasjon\w*|convertible|konvertibel\w*|notes)\b"),
]

HOLDING = re.compile(r"\b(?:owns?|holds?|holding|controls?|following (?:this|the)|after the (?:transaction|trade)|"
                     r"etter (?:handelen|transaksjonen|kjøpet|salget)|beholdning|eier (?:nå|etter|også))\b", re.I)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{1,2}\.?\s+[A-Za-zæøå]+\s+\d{4}|\d{1,2}:\d{2}(?::\d{2})?")

ROLES = [  # (navn, vekt, regex) – første treff med høyest vekt vinner
    ("CEO", 3.0, r"\b(?:CEO|chief executive(?: officer)?|daglig leder|administrerende direktør|"
                 r"adm\.?\s*dir\w*|konsernsjef|managing director|banksjef|sparebanksjef|"
                 r"administrerende banksjef|president and chief executive)\b"),
    ("Leder", 2.0, r"\b(?:CFO|COO|CTO|CCO|CIO|CSO|CHRO|chief \w+ officer|finansdirektør|"
                   r"økonomidirektør|\w*direktør|EVP|SVP|executive vice president|"
                   r"senior vice president|vice president|konserndirektør|"
                   r"member of (?:the )?(?:group |corporate )?(?:executive|management)|"
                   r"konsernledelse\w*|ledergruppe\w*)\b"),
    ("Styreleder", 1.75, r"(?<!vice )(?<!deputy )\b(?:chair(?:man|woman|person)?(?: of the board)?|styreleder|styrets leder|"
                         r"board chair)\b"),
    ("Styremedlem", 1.5, r"\b(?:board member|member of the board|director of the board|styremedlem\w*|"
                         r"nestleder|deputy chair\w*|vice chair\w*|non-executive director|"
                         r"board of directors)\b"),
    ("Ansattrepr.", 1.0, r"\b(?:employee[- ](?:elected|representative)|ansattvalgt|ansattrepresentant)\b"),
]
# Storeier/annen nærstående får vekt 1.0.

CONTACT_CUT = re.compile(
    r"\n\s*(?:for (?:further|more|additional) (?:information|details)|contacts?\b|kontakt\w*\b|"
    r"for ytterligere|for mer informasjon|about \w|om \w|this (?:information|announcement) is subject|"
    r"denne (?:opplysningen|meldingen)|utsteder er forpliktet|disclosure regulation)",
    re.I)


def parse_number(s: str, price: bool = False) -> float | None:
    """Tolker 1,234.5 / 1 234,5 / 2.500 / 44,28. Med price=True tolkes ett enkelt
    skilletegn som desimal (NOK 48.048 = 48,048 kr), ellers som tusenskille."""
    s = s.strip().replace(" ", " ")
    if not s:
        return None
    s = s.replace(" ", "")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) > 2 or (not price and len(parts[-1]) == 3 and len(parts[0]) <= 3 and parts[0] != "0"):
            s = s.replace(sep, "")          # tusenskille
        else:
            s = s.replace(sep, ".")         # desimal
    try:
        return float(s)
    except ValueError:
        return None


def _main_text(body: str) -> str:
    """Brødteksten uten kontaktinfo og standardtekst nederst."""
    m = CONTACT_CUT.search("\n" + body)
    return body[: max(m.start() - 1, 0)] if m and m.start() > 80 else body


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s*\n\s*", " ", text)
    # Ikke del på punktum i tall (1.000) eller forkortelser som "adm. dir."
    return [s for s in re.split(r"(?<=[a-zæøå\)])\.\s+(?=[A-ZÆØÅ])", text) if s.strip()]


def _find_shares(sent: str) -> float | None:
    # "bought 50,000 shares", "kjøpt 2.500 egenkapitalbevis", "acquired a total of 10 000 shares"
    m = re.search(rf"(?:{BUY}|{SELL})\s+(?:(?:a )?total(?:t| of)?\s+|in total\s+|totalt\s+)?({NUM})\s+(?:\w+\s+){{0,2}}?{SHARE_WORD}",
                  sent, re.I)
    if not m:
        # "50,000 shares were purchased" – men ikke beholdning etter handelen
        for m2 in re.finditer(rf"({NUM})\s+(?:\w+\s+){{0,2}}?{SHARE_WORD}", sent, re.I):
            before = sent[max(0, m2.start() - 60): m2.start()].lower()
            if re.search(r"hold|own|total of|beholdning|eier|følgende|following|after|etter|controls", before):
                continue
            return parse_number(m2.group(1))
        return None
    return parse_number(m.group(1))


def _find_price(sent: str) -> tuple[float | None, str | None]:
    pats = [
        rf"(?:average |volume[- ]weighted |gjennomsnittlig |snitt)?(?:price|kurs|pris|kurs)\w*(?: of| på| per share| pr\.? aksje| av)?[^0-9\n]{{0,25}}?({CUR})?\s*({NUM})\s*({CUR}|,-)?",
        rf"({CUR})\s*({NUM})\s*(?:per|pr\.?|/)\s*(?:share|aksje|bevis|egenkapitalbevis)",
        rf"()({NUM})\s*({CUR})\s*(?:per|pr\.?|/)\s*(?:share|aksje|bevis|egenkapitalbevis)",
    ]
    for p in pats:
        m = re.search(p, sent, re.I)
        if m:
            cur = (m.group(1) or (m.group(3) if m.lastindex and m.lastindex >= 3 else None) or "NOK")
            cur = "NOK" if cur.lower().startswith("kr") or cur == ",-" else cur.upper()
            val = parse_number(m.group(2), price=True)
            if val and val > 0:
                return val, cur
    return None, None


def _total_value(text: str) -> tuple[float | None, str | None]:
    m = re.search(rf"(?:total (?:amount|value|consideration|of)|totalt|samlet|for (?:a total of )?)\s*({CUR})\s*({NUM})\s*(million|mill\.?|mnok|m)?\b",
                  text, re.I)
    if not m:
        return None, None
    v = parse_number(m.group(2))
    if v and m.group(3):
        v *= 1_000_000
    cur = "NOK" if m.group(1).lower().startswith("kr") else m.group(1).upper()
    return v, cur


def _pdf_trades(pdf: str) -> tuple[list[tuple[float, float]], str | None, str | None, str | None]:
    """Henter (pris, volum)-par, valuta, posisjon og 'nature of transaction' fra MAR-skjemaet."""
    pairs: list[tuple[float, float]] = []
    cur = None
    pos = None
    nature = None
    if re.search(r"Gjennomsnittlig pris per enhet", pdf):
        return _krt1500(pdf)
    m = re.search(r"Positi\s?on\s*/\s*status\s+(.{3,80})", pdf, re.I)
    if m:
        pos = re.sub(r"\s{2,}.*", "", m.group(1)).strip()
    m = re.search(r"Natur\s?e of the(?:\s+transaction)?\s+(.{3,120})", pdf, re.I)
    if m:
        nature = re.sub(r"\s{3,}", " ", m.group(1)).strip()
        nature = re.sub(r"^transaction\s+", "", nature, flags=re.I)
    for block in re.finditer(r"Volume\(?s?\)?", pdf, re.I):
        seg = pdf[block.end(): block.end() + 1200]
        seg = re.split(r"\n\s*(?:d\)|Aggregated)", seg, maxsplit=1, flags=re.I)[0]
        for line in seg.splitlines():
            line = DATE.sub(" ", line)
            nums = re.findall(rf"(?:({CUR})\s*)?({NUM})(?:\s*({CUR}))?", line, re.I)
            nums = [(a or c, b) for a, b, c in nums]
            if len(nums) >= 2:
                c, p = nums[0]
                v = nums[1][1]
                price, vol = parse_number(p, price=True), parse_number(v)
                if price and vol and vol >= 1:
                    pairs.append((price, vol))
                    if c:
                        cur = "NOK" if c.lower().startswith("kr") else c.upper()
        if pairs:
            break
    return pairs, cur, pos, nature


def _krt1500(pdf: str) -> tuple[list[tuple[float, float]], str | None, str | None, str | None]:
    """Finanstilsynets norske skjema KRT-1500 ("Transaksjonstype : Kjøp", "Gjennomsnittlig pris per enhet : 0,45",
    "Aggregert volum : 120 000"). Én blokk per transaksjon."""
    t = re.sub(r"[ \t]+", " ", pdf)
    pairs = []
    for b in re.finditer(r"Gjennomsnittlig pris per enhet\s*:\s*([\d .,]+?)\s*\n.*?Aggregert volum\s*:\s*([\d .,]+?)\s*\n", t, re.S):
        price, vol = parse_number(b.group(1).strip(), price=True), parse_number(b.group(2).strip())
        if price and vol:
            pairs.append((price, vol))
    m = re.search(r"Valuta\s*:\s*([A-Z]{3})", t)
    cur = m.group(1) if m else None
    m = re.search(r"Stilling/Rolle\s*\n\s*(.{3,80})", t)
    pos = m.group(1).strip() if m else None
    kinds = sorted(set(re.findall(r"Transaksjonstype\s*:\s*(.{3,60})", t)))
    opt = re.findall(r"aksjeopsjonsprogram\?\s*:\s*(Ja|Nei)", t)
    nature = ", ".join(k.strip() for k in kinds) or None
    if nature and "Ja" in opt:
        nature += " (opsjonsprogram)"
    return pairs, cur, pos, nature


def _holding_after(main: str, shares: float | None) -> float | None:
    """Beholdning etter handelen ("holds a total of 35,723 shares", "ny beholdning er 2.000 bevis").
    Ved flere tall (direkte, via selskap, samlet) brukes det største."""
    best = None
    for sent in _sentences(main):
        if not HOLDING.search(sent):
            continue
        for m in re.finditer(rf"({NUM})\s+(?:\w+\s+){{0,2}}?{SHARE_WORD}(?!\s*(?:options?|warrants?|RSU))", sent, re.I):
            if re.search(rf"(?:{BUY}|{SELL})\W+(?:\w+\W+){{0,3}}$", sent[max(0, m.start() - 50): m.start()], re.I):
                continue  # dette er selve handelen, ikke beholdningen
            v = parse_number(m.group(1))
            if v is not None and (best is None or v > best):
                best = v
    return best


def classify_role(text: str) -> tuple[str, float]:
    best = ("Storeier/annen", 1.0)
    for name, w, pat in ROLES:
        if re.search(pat, text, re.I) and w > best[1]:
            best = (name, w)
    return best


def parse_message(msg: dict, pdf_texts: list[str]) -> dict:
    title = msg.get("title", "")
    body = msg.get("body") or ""
    main = _main_text(body)
    pdf = "\n".join(pdf_texts)
    pdf_pairs, pdf_cur, pdf_pos, pdf_nature = _pdf_trades(pdf) if pdf else ([], None, None, None)

    # --- Forkastingsgrunner (tittel, brødtekst og 'nature' i skjemaet)
    # Setninger om beholdning etter handelen ("eier også 185 000 opsjoner") skal ikke forkaste.
    trade_sents = [x for x in _sentences(main) if not HOLDING.search(x)]
    excl_text = " ".join([title, *trade_sents, pdf_nature or ""])
    excluded = [name for name, pat in EXCLUDE if re.search(pat, excl_text, re.I)]

    # --- Kjøp eller salg
    side_text = " ".join([title, main, pdf_nature or ""])
    n_buy = len(re.findall(BUY, side_text, re.I))
    n_sell = len(re.findall(SELL, side_text, re.I))
    if pdf_nature:
        if re.search(BUY, pdf_nature, re.I) and not re.search(SELL, pdf_nature, re.I):
            n_buy += 3
        elif re.search(SELL, pdf_nature, re.I) and not re.search(BUY, pdf_nature, re.I):
            n_sell += 3
    side = "BUY" if n_buy > n_sell else "SELL" if n_sell > n_buy else None

    # --- Antall og kurs fra setninger i brødteksten
    pairs: list[tuple[float, float]] = []
    currency = None
    for s in _sentences(main):
        if not re.search(f"{BUY}|{SELL}", s, re.I):
            continue
        sh = _find_shares(s)
        pr, cur = _find_price(s)
        if sh and pr:
            pairs.append((pr, sh))
            currency = currency or cur
    source = "body"
    if not pairs and pdf_pairs:
        pairs, currency, source = pdf_pairs, pdf_cur or "NOK", "pdf"

    shares = sum(v for _, v in pairs) if pairs else None
    value = sum(p * v for p, v in pairs) if pairs else None
    price = value / shares if pairs and shares else None
    if value is None:
        value, currency = _total_value(main)
        source = "total" if value else None
    currency = currency or "NOK"
    value_nok = value * FX_TO_NOK.get(currency, 1.0) if value else None

    # --- Rolle: skjemaets "position/status" er mest presis, ellers brødteksten
    role, weight = classify_role(pdf_pos) if pdf_pos else ("Storeier/annen", 1.0)
    if weight == 1.0:
        role, weight = classify_role(title + " " + main[:700])

    isin = None
    m = re.search(r"\b([A-Z]{2}\s?\d{3}\s?\d{3}\s?\d{3}\s?\d|[A-Z]{2}[A-Z0-9]{9}\d)\b", pdf + " " + main)
    if m:
        isin = m.group(1).replace(" ", "")
    m = re.search(r"Date\s+of\s+the\s+(?:transaction\s+)?.*?(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})", pdf, re.I | re.S)
    trade_date = m.group(1) if m and m.end() - m.start() < 200 else None

    # Relativ størrelse: hvor mye endres innsiderens beholdning?
    holding_after = _holding_after(main, shares) if shares else None
    holding_change_pct = None
    if holding_after is not None and shares:
        before = holding_after - shares if side == "BUY" else holding_after + shares if side == "SELL" else None
        if before is not None and before >= 0:
            holding_change_pct = None if before == 0 else round(100 * shares / before, 1)
        else:
            holding_after = None

    unclear = []
    if side is None:
        unclear.append("kjøp/salg uklart")
    if value_nok is None:
        unclear.append("fant ikke beløp")
    if n_buy and n_sell and source != "pdf":
        unclear.append("både kjøp og salg nevnt")
    if price and value_nok and (price <= 0 or value_nok > 5e10):
        unclear.append("urimelige tall")

    name = extract_name(body, pdf, msg.get("issuerName"))
    return {
        "messageId": msg["messageId"],
        "name": name,
        "name_key": name_key(name),
        "published": msg["publishedTime"],
        "issuer": msg.get("issuerName"),
        "ticker": msg.get("issuerSign"),
        "title": title,
        "side": side,
        "shares": shares,
        "price": round(price, 4) if price else None,
        "currency": currency,
        "value_nok": round(value_nok) if value_nok else None,
        "holding_after": holding_after,
        "holding_change_pct": holding_change_pct,   # None + holding_after==shares betyr første kjøp
        "role": role,
        "role_weight": weight,
        "position_text": pdf_pos,
        "nature_text": pdf_nature,
        "isin": isin,
        "trade_date": trade_date,
        "excluded": excluded,
        "amount_source": source,
        "unclear": unclear,
        "needs_llm": bool(unclear) and not excluded,
        "parsed_by": "regex",
        "correction_for": msg.get("correctionForMessageId") or None,
    }


# ---------------------------------------------------------------- navn på innsider
_NAME = r"[A-ZÆØÅ][a-zæøåéèüöäáí'’]+(?:-[A-ZÆØÅ][a-zæøåéèüöäáí]+)?"
_FULLNAME = rf"(?:{_NAME}|[A-ZÆØÅ]\.)(?:\s+(?:{_NAME}|[A-ZÆØÅ]\.|von|van|de|af)){{1,4}}"
_STOP = set("""The This Following Please Reference Oslo Norway Sandnes Bergen Stavanger Hamilton Bermuda London
Stockholm Copenhagen January February March April May June July August September October November December
Januar Februar Mars Mai Juni Juli Oktober Desember Mandatory Notification Notifiable Trade Primary Insider
Board Chief Executive Officer Financial Company Group Bank Sparebank SpareBank Selskapet Styret Euronext Growth
Stock Exchange Securities Trading Act Market Abuse Regulation Managers Transaction Meldepliktig Handel Daglig
Investor Relations Contact Kontakt About Om Close Associate Person Discharging Managerial
Finanstilsynet Referansenummer Mottaker Dato Skjema Rapporterer Transaksjon Transaksjoner Primærinnsider Primærinnsidere Name Navn Employee Share Saving Purchase Plan Programme Long-Term Incentive Offer Shares""".split())
_COMPANY_SUFFIX = re.compile(r"\b(?:AS|ASA|AB|A/S|Ltd|Limited|Inc|LLC|Holding|Holdings|Invest|Capital|Group|GmbH|BV|plc|PLC|SA|AG)\b\.?$")


def extract_name(body: str, pdf: str, issuer: str | None) -> str | None:
    """Navnet på innsideren (personen, ikke selskapet til en nærstående)."""
    text = re.sub(r"\s+", " ", body or "")
    issuer_words = set((issuer or "").replace(",", " ").split())

    def ok(n: str) -> bool:
        words = n.split()
        return (len(words) >= 2 and not any(w in _STOP or w in issuer_words for w in words)
                and not _COMPANY_SUFFIX.search(n))

    pos = re.search(r"Position\s*/\s*status\s+([^\n]{3,160})", pdf or "", re.I)
    both = text + " " + (pos.group(1) if pos else "")
    suffix_after = re.compile(r"\s*(?:A/S|AS|ASA|ApS|AB|Ltd|Limited|Inc|LLC|GmbH|BV|plc|SA|AG)\b")
    for kw in re.finditer(r"(?:close(?:ly)? associate[ds]?|nærstående|related (?:party|to)|closely related|"
                          r"controlled by|kontrollert av|owned by|eid av|eiet av)", both, re.I):
        window = both[kw.end(): kw.end() + 140]
        for m in re.finditer(_FULLNAME, window):
            if ok(m.group(0)) and not suffix_after.match(window[m.end():]):
                return m.group(0)
    if pdf:
        m = re.search(r"a\)\s*Name\s+([^\n]{3,80})", pdf)
        if m:
            n = re.split(r"\s{2,}", m.group(1).strip())[0]
            if ok(n):
                return n
    for m in re.finditer(_FULLNAME, text[:600]):
        words = m.group(0).split()
        while words and (words[0] in _STOP or words[0] in issuer_words or words[0] in ("People", "Operation", "Operations")):
            words.pop(0)  # "Chief People & Operation Officer Torodd Gøystdal" -> "Torodd Gøystdal"
        if ok(" ".join(words)):
            return " ".join(words)
    return None


def name_key(name: str | None) -> str | None:
    """Fornavn + etternavn i små bokstaver, for å kjenne igjen samme person."""
    if not name:
        return None
    w = [x for x in re.split(r"[\s.]+", name.lower()) if len(x) > 1]
    return f"{w[0]} {w[-1]}" if len(w) >= 2 else None
