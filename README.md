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

**Score** (`signals.py`), satt ut fra en tilbaketest på tre års historikk (se `backtest/RESULTAT.md`):

| Del | Poeng |
|---|---|
| Kjøp over 100 000 kr (utgangspunkt) | 5 |
| Daglig leder / annen leder | +1,5 / +1 |
| Klynge: 2 / 3+ ulike innsidere kjøper innen 30 dager | +0,5 / +1 |
| Kjøpet er over 10 % av snittlig dagsomsetning i aksjen | +0,5 |
| Mot strømmen: kursen falt ≥15 % siste 3 mnd (≥10 % siste mnd) | −0,5 |
| Rutinekjøp (samme måned 2 av 3 siste år) | −0,5 |
| ≤14 dager etter rapport og kursen falt ≥5 % siden | −1 |
| Kurs >25 % fra børskurs (handel utenfor markedet) | score 0 |

Kjøp under 100 000 kr får 0, salg −½ × (utgangspunkt + rolle + størrelse). Sjelden kjøp, beholdningsendring og
lite selskap vises som merker, men gir ikke poeng (ingen stabil effekt i testen).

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
Den kjøper innsidekjøp med score ≥ 7, 3 % av verdien for score 7 og 3 prosentpoeng mer per poeng over (maks 6 %, maks 15 % per
selskap), til sluttkurs samme dag (før kl. 16) eller neste handelsdag. Salg etter 3 måneder, ved −20 %
eller når en innsider i selskapet selger. 0,1 % kurtasje. Sammenlignes med OSEBX. Tilstand i
`data/portfolio.json`, kursgrafer fra `data/prices.json`.

### Historisk test

`python backtest/simulate.py` kjører porteføljereglene og dagens score på innsidekjøpene fra desember 2023 (krever
dataene fra `backtest/`, se `backtest/RESULTAT.md`) og sammenligner med OBX Total Return. Resultatet lagres i
`data/backtest_portfolio.json` og vises på fanen «Historisk test». Avkastningen er ren: bare investerte penger teller
(tidsvektet), og indeksen regnes over de samme dagene. Den ekte porteføljen viser også ren avkastning mot OSEBX. Poengene ble valgt på de samme dataene, så det er en
optimistisk test.

## Helsesjekk

`python health.py` sjekker at Newsweb og Yahoo svarer i forventet format, at nye meldinger fortsatt tolkes, og at dataene
oppdateres. Avslutter med kode 1 ved problemer. Kjøres daglig.

## Neste steg

* Kursdata etter kjøpet og markering når kursen er tilbake nær innsiderens kurs
* Varsler via ntfy/Telegram
* Valutakurser fra Norges Bank i stedet for faste omregningskurser
