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

**Score** = rollevekt × (1 + log10(beløp / 100 000)). Vekter: daglig leder 3,
andre ledere 2, styreleder 1,75, styremedlem 1,5, storeier/annen 1. Kjøp under
100 000 kr får 0. Salg får −0,5 × score (svakere signal).

**Endring i beholdning** viser handelen relativt til innsiderens egen beholdning
(f.eks. +40 %, «Første kjøp» eller «Solgte alt»), hentet fra «holds a total of …»-setningen.

## Nettside og automatisk oppdatering

`site/index.html` er en statisk side som leser `trades.json`. Workflowen
`.github/workflows/update.yml` kjører hvert 15. minutt i børstid (og kl. 21 norsk tid),
henter nye meldinger, committer `data/trades.json` og publiserer siden på GitHub Pages.

Oppsett én gang: Settings → Pages → Source: **GitHub Actions**. Valgfritt: legg
`ANTHROPIC_API_KEY` under Settings → Secrets → Actions for LLM-fallback.

Lokalt: `cp data/trades.json site/ && python -m http.server -d site`.

## Neste steg

* Kursdata etter kjøpet og markering når kursen er tilbake nær innsiderens kurs
* Varsler via ntfy/Telegram
* Valutakurser fra Norges Bank i stedet for faste omregningskurser
