# Tilbaketest av scoren (1. desember 2026)

**Kort fortalt:** Den gamle scoren skilte ikke gode innsidekjøp fra dårlige (rangkorrelasjon med
meravkastningen ≈ 0). Få kjennetegn hadde en effekt som holdt seg år etter år. Den nye scoren bygger
bare på dem, med små poeng. Bevisene er svake: dette er en grov sortering, ikke en spåmaskin.

## Data og metode

* Alle meldepliktige handler på Newsweb 4. des. 2023 – 1. des. 2026 (5 003 meldinger), tolket med
  samme kode som i produksjon (`parse.py`, inkludert PDF-skjema). Samme filtre: opsjoner, aksjeprogram,
  emisjoner o.l. er tatt ut, dubletter og handler mer enn 25 % fra børskurs er fjernet.
* 1 014 innsidekjøp på minst 100 000 kr med kursdata. 247 kjøp mangler kurs (for det meste
  avnoterte eller omdøpte selskaper), så det er noe overlevelsesskjevhet.
* Inngang: sluttkurs samme dag som meldingen (før kl. 16) ellers neste handelsdag, som i porteføljen.
  Utfall: avkastning (justert for utbytte) minus OSEBX etter 21, 63 og 126 handelsdager.
  De 1 % mest ekstreme utfallene er kappet.
* Signalene er regnet ut med bare det man visste da meldingen kom (klynge = andre innsidere som
  kjøpte de 30 dagene *før*).
* Valg av vekter: først på 2023–2025 (innenfor utvalget), så kontrollert på 2026 (utenfor).
  Bare kjennetegn med samme fortegn i flere år er brukt. Siden 2026 ble brukt i den siste
  utvelgelsen, er ikke kontrollen helt ren.

Kjør på nytt: `python backtest/fetch_all.py && python backtest/fetch_prices.py && python backtest/build.py && python backtest/evaluate.py`

## Funn

Snitt meravkastning mot OSEBX for alle kjøp: +0,9 % (3 mnd) i 2023–2025, men −3,4 % (3 mnd) og
−8,1 % (6 mnd) i 2026. **Et gjennomsnittlig innsidekjøp slo ikke indeksen i perioden.**
Spredningen er stor (standardavvik rundt 20 prosentpoeng på 3 mnd), så bare forskjeller på flere
prosentpoeng kan skilles fra støy med ca. 1 000 kjøp.

Forskjell i meravkastning med og uten kjennetegnet, prosentpoeng (antall kjøp i parentes):

| Kjennetegn | 3 mnd 2024 | 2025 | 2026 | 6 mnd 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Daglig leder | +4,4 (59) | −0,7 (75) | −1,7 (38) | +10,1 | +2,4 | +0,5 |
| Annen leder | −1,1 (61) | −3,0 (45) | −0,2 (48) | +10,0 | −0,5 | +2,1 |
| Styret (leder og medlem) | −1,5 (184) | 0,0 (168) | +2,6 (110) | **−10,8** | **−4,2** | **−2,4** |
| Klynge, 2+ andre før | −1,5 (26) | +2,9 (42) | +3,6 (37) | −6,5 | +9,4 | +3,7 |
| Mot strømmen (falt mye) | **−6,6** (91) | **−1,9** (71) | **−0,4** (75) | −16,1 | −2,0 | +7,7 |
| Etter rapport kursen falt på | **−5,9** (40) | **−9,0** (31) | **−4,3** (54) | −12,1 | −12,7 | +1,6 |
| Lite selskap | +2,2 (157) | +3,2 (190) | −2,2 (81) | +2,3 | +10,8 | −3,2 |
| > 10 % av dagsomsetning | +0,7 (180) | +3,2 (196) | −1,8 (97) | −1,9 | +7,3 | −2,9 |
| Beløp > 10 mill. kr | −8,4 (30) | +1,1 (46) | +0,5 (20) | −14,3 | −1,4 | +6,0 |
| Stor økning i beholdning | +0,6 | −2,8 | −1,4 | +1,7 | +2,1 | −3,9 |
| Sjelden kjøp | +5,3 (21) | −2,9 (145) | +0,6 (110) | +10,4 | −2,8 | +0,4 |

* **Ledelse slår styret** på 6 mnd alle tre årene. Daglig leder og andre ledere er omtrent like.
* **Kjøp i fallende aksjer gjorde det dårligere**, særlig rett etter en svak rapport (alle tre år
  på 3 mnd). Den gamle scoren ga *pluss* for begge.
* **Beløpet i kroner sa ingenting** (heller ikke på log-skala). Relativ størrelse (mot omsetning)
  var litt positiv to av tre år.
* Beholdningsendring, sjeldne kjøp og storeiere: ingen stabil forskjell.
* Rutinekjøp: bare 7 tilfeller, kan ikke testes. Beholdt et lite fradrag fra forskningen (Cohen,
  Malloy og Pomorski).
* Innsidesalg: −1,2 % meravkastning etter 3 mnd i snitt (242 salg), ikke signifikant. Beholdt som
  svakt signal.

## Ny score

Utgangspunkt 5 for kjøp over 100 000 kr. Daglig leder +1,5, annen leder +1. Klynge +0,5 (2 innsidere) /
+1 (3+). Over 10 % av en dags omsetning +0,5. Kursen har falt mye −0,5. Rutine −0,5. Rett etter en
rapport kursen falt på −1. Maks 8. Salg: −½ × (utgangspunkt + rolle + størrelse).

| | Gammel score | Ny score |
|---|---|---|
| Rangkorrelasjon 3 mnd, 2024 / 2025 / 2026 | +0,01 / −0,03 / +0,02 | +0,14 / +0,04 / +0,11 |
| Rangkorrelasjon 6 mnd, 2024 / 2025 / 2026 | −0,01 / +0,01 / +0,11 | +0,25 / +0,13 / +0,02 |
| Andel kjøp med score ≥ 7 (2023–25 / 2026) | 10 % / 12 % | 16 % / 8 % |
| Meravkastning 3 mnd, score ≥ 7 vs resten, 2023–25 | +1,0 % vs +0,9 % | +2,2 % vs +0,6 % |
| Meravkastning 3 mnd, score ≥ 7 vs resten, 2026 | −3,2 % vs −3,4 % | **−6,7 % vs −3,1 %** (bare 15 kjøp) |

Den nye scoren rangerer litt bedre alle år, men korrelasjonene er små (0,02–0,25), og i 2026 gjorde
de 15 kjøpene med score ≥ 7 det dårligere enn resten. Terskelen 7 er beholdt for porteføljen fordi
den plukker omtrent hvert tiende kjøp, som før. Porteføljestørrelsen er skalert om: 3 % for score 7,
4,5 % for 7,5 og 6 % for 8.

## Tillegg: test uten å ha sett fasiten (walk-forward)

Poengene over ble valgt på de samme årene de ble testet på. For å fjerne den skjevheten lærer
`backtest/simulate.py` en enkel ridge-modell for hvert år bare på kjøp fra årene før (2025: kjøp
des. 2023 – sep. 2024, 2026: kjøp fram til sep. 2025) og kjøper de ca. 15 % beste. Ren, tidsvektet
avkastning med like store handler, 0,1 % kurtasje hver vei og samme salgsregler som porteføljen.

| 6. feb. 2025 – 1. des. 2026 | Avkastning |
|---|---|
| Høy score (walk-forward, 102 kjøp) | +26,7 % |
| Alle innsidekjøp (667 kjøp) | +29,7 % |
| OBX samme dager | +42,4 % |

Alle innsidekjøp des. 2023 – des. 2026 (1 014 kjøp): +70,1 % mot OBX +70,3 %. Det typiske kjøpet
var 1,5 prosentpoeng svakere enn OBX, og resultatet hviler på noen få store vinnere.

## Tillegg: Strutz' regel om å kjøpe nær innsiderens kurs

Alle innsidekjøp med kjent kurs (986). I stedet for å kjøpe samme dag ventes det inntil 20 handelsdager
fra dagen etter meldingen på en sluttkurs på eller under innsiderens kurs, ellers kjøpes det ikke
(skjedde for 72 %).

| | Hele perioden | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| Vente på innsiderens kurs (713 kjøp) | +73,6 % | +14,4 % | +22,5 % | +18,8 % |
| Kjøpe samme dag | +76,1 % | +18,7 % | +22,2 % | +14,5 % |
| OBX | +70,3 % | +11,4 % | +20,2 % | +26,1 % |

Varianter (innenfor 2 % / 5 %, inntil 40 / 60 dager, bare daglig leder) ga samme bilde.

## Tillegg: er forskjellene ekte, og justert for risiko?

95 %-intervaller med blokk-bootstrap (blokker på 21 handelsdager, 2 000 trekninger) av daglige
avkastninger; per handel trekkes handler fra samme måned samlet.

| | Meravkastning per år mot OBX | Alfa per år (justert for beta) | Beta | Svingninger |
|---|---|---|---|---|
| Alle innsidekjøp, 3 år | −0,1 % (−14,0 til +11,1) | +8,3 % (−4,6 til +19,2) | 0,56 | 12,6 % (OBX 12,8 %) |
| Høy score, 2025–26 | −6,1 % (−28,2 til +14,3) | +5,1 % (−13,1 til +22,6) | 0,45 | 15,7 % (OBX 13,4 %) |
| Vente på innsiderens kurs, 3 år | +1,0 % (−12,6 til +12,2) | +9,0 % (−2,6 til +20,5) | 0,57 | 13,3 % |

* Vente mot samme dag: −0,4 prosentpoeng per år (−4,7 til +4,8).
* Høy score mot alle kjøp: −0,9 prosentpoeng per år (−16,0 til +12,7).
* Snitt per handel mot OBX, alle kjøp: −0,7 prosentpoeng (−2,9 til +1,5).
* Med 1 % handelskostnad hver vei (realistisk spread i små aksjer): alle innsidekjøp +31,6 % mot OBX +70,3 %.

Ingen av forskjellene er statistisk sikre: alle intervallene krysser null. Innsideaksjene har lav beta
(beveger seg om lag halvparten så mye som OBX med markedet), så alfa er positiv, men usikker.
Selskaper som er tatt av børs mangler i kursdataene (247 kjøp), noe som trolig gjør resultatene for gode.
