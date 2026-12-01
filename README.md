# Innsidehandel-tracker (Oslo Børs)

Henter meldepliktig handel for primærinnsidere fra Newsweb, tolker meldingene og gir
hver handel en score. Steg 1 av planen: kartlegging av API-et og en henting av de
siste 30 dagene.

```bash
pip install -r requirements.txt
python fetch_insider.py              # siste 30 dager -> data/trades.json
python fetch_insider.py --llm        # + Claude Haiku på uklare meldinger (ANTHROPIC_API_KEY)
```

## Newsweb-API-et

Base: `https://api3.oslo.oslobors.no/v1/newsreader/`

| Kall | Hva |
|---|---|
| `POST list?category=1102&fromDate=2026-11-01&toDate=2026-12-01` | Meldinger, nyeste først. `data.messages[]`, `data.overflow` |
| `POST message?messageId=687880` | Én melding med `body` og `attachments[{id,name}]` |
| `GET attachment?messageId=687880&attachmentId=337560` | Vedlegget (PDF med MAR-skjema). POST gir 405 |
| `POST categories`, `issuers`, `markets` | Oppslagslister |

* Kategori **1102** = «MELDEPLIKTIG HANDEL FOR PRIMÆRINNSIDERE» (riktig id).
* `?category=1102` alene ga tom liste fordi API-et uten datoer bare returnerer **dagens** meldinger.
* Ingen sidenummerering: maks ca. 600 meldinger per kall, og `overflow: true` betyr at
  lista er kuttet. Skriptet henter én uke av gangen (og deler i dager ved overflow).
* Andre filtre: `issuer=<issuerId>`, `market=XOSL|MERK|XOAS`.

## Tolking

1. **Regex på meldingsteksten** (antall, kurs, kjøp/salg, rolle). Setninger om beholdning
   etter handelen ignoreres.
2. **MAR-skjemaet i PDF-en** når teksten mangler tall («se vedlagt skjema»):
   pris/volum-tabellen, «Position/status» og «Nature of the transaction».
3. **LLM-fallback** (`--llm`): bare meldinger der regex ikke fant side eller beløp.
   Claude Haiku 5.5 med strukturert output.

Forkastes (med grunn i `excluded`): opsjoner/RSU/warrants, aksjeprogram/bonus/LTI,
tildelinger, emisjon/tegning, aksjelån, obligasjoner, bud-aksept, gaver, fusjoner o.l.
Rettede meldinger og norsk/engelsk-dubletter markeres i `duplicate_of`.

**Score** = grunnscore + signaler (`signals.py`). Grunnscore = rollevekt × (1 + log10(beløp / 100 000)),
med vekter daglig leder 3, andre ledere 2, styreleder 1,75, styremedlem 1,5, storeier/annen 1.
Kjøp under 100 000 kr får 0, salg −0,5 × grunnscore.

| Signal | Kilde | Tillegg |
|---|---|---|
| Klynge: flere ulike innsidere kjøper innen 30 dager | egne data | +1 til +2 |
| Mot strømmen: kursen falt ≥15 % siste 3 mnd (≥10 % siste mnd) | Yahoo Finance | +1 / +1,5 |
| Beholdning: kjøpet i forhold til egen posisjon | meldingen | −0,5 til +1 |
| Sjelden (ikke kjøpt på >12 mnd) / rutine (samme måned 2 av 3 siste år) | Newsweb-historikk | +1 / −1 |
| Tidspunkt: ≤14 dager etter rapport og kursen falt siden | Newsweb (kategori 1002) | +0,5 |
| Størrelse: daglig omsetning <5 mill. / >100 mill. kr | Yahoo Finance | +0,5 / −0,5 |
| Kurs >25 % fra børskurs (handel utenfor markedet) | Yahoo Finance | score 0 |

`data/history.json` holder 3 års innsidemeldinger og rapportdatoer, slik at hver kjøring bare henter det nye.

## Nettside og automatisk oppdatering

`site/index.html` er en statisk side som leser `trades.json`. Workflowen
`.github/workflows/update.yml` kjører hvert 15. minutt i børstid (og kl. 21 norsk tid),
henter nye meldinger, committer `data/trades.json` og publiserer siden på GitHub Pages.

Oppsett én gang: Settings → Pages → Source: **GitHub Actions**. Valgfritt: legg
`ANTHROPIC_API_KEY` under Settings → Secrets → Actions for LLM-fallback.

Lokalt: `cp data/trades.json site/ && python -m http.server -d site`.

## Innsideporteføljen

`portfolio.py` kjører en tenkt portefølje fra 1. desember 2026 med 100 000 kr (ingen tilbakedatering).
Den kjøper innsidekjøp med score ≥ 7, 1,5 % av verdien per scorepoeng over 5 (3–8 %, maks 15 % per
selskap), til sluttkurs samme dag (før kl. 16) eller neste handelsdag. Salg etter 3 måneder, ved −20 %
eller når en innsider i selskapet selger. 0,1 % kurtasje. Sammenlignes med OSEBX. Tilstand i
`data/portfolio.json`, kursgrafer fra `data/prices.json`.

## Helsesjekk

`python health.py` sjekker at Newsweb og Yahoo svarer i forventet format, at nye meldinger fortsatt tolkes, og at dataene
oppdateres. Avslutter med kode 1 ved problemer. Kjøres daglig.

## Neste steg

* Kursdata etter kjøpet og markering når kursen er tilbake nær innsiderens kurs
* Varsler via ntfy/Telegram
* Valutakurser fra Norges Bank i stedet for faste omregningskurser
