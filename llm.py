"""Billig LLM-fallback for meldinger regex ikke klarer å tolke sikkert.

Brukes bare når ANTHROPIC_API_KEY er satt. Modellen er Claude Haiku 5.5 (den
billigste), med strukturert output slik at svaret alltid følger skjemaet.
Kostnad: ca. 3-5k input-tokens per melding, dvs. under 0,01 kr per melding.
"""
from __future__ import annotations

import os
from typing import Literal, Optional

from pydantic import BaseModel, Field

MODEL = os.environ.get("INSIDER_LLM_MODEL", "claude-haiku-5-5")


class Trade(BaseModel):
    side: Optional[Literal["BUY", "SELL"]] = Field(description="BUY ved kjøp, SELL ved salg, null hvis uklart")
    is_market_trade: bool = Field(description="True kun for ordinært kjøp/salg av aksjer i markedet. False for opsjoner, RSU, "
                                              "aksjeprogram, bonus, tildeling, emisjon/tegning, aksjelån, obligasjoner, gave, arv, bud.")
    exclusion_reason: Optional[str] = Field(description="Kort grunn hvis is_market_trade er false")
    shares: Optional[float] = Field(description="Totalt antall aksjer handlet (ikke beholdning etter handelen)")
    price: Optional[float] = Field(description="Snittkurs per aksje")
    currency: Optional[str] = Field(description="NOK, EUR, USD, SEK ...")
    role: Optional[Literal["CEO", "Leder", "Styreleder", "Styremedlem", "Ansattrepr.", "Storeier/annen"]] = Field(
        description="Rollen til innsideren (eller personen en nærstående er knyttet til). CEO = daglig leder/konsernsjef")


PROMPT = """Du tolker en børsmelding om meldepliktig handel fra Oslo Børs (Newsweb).
Trekk ut handelen. Bruk null der meldingen ikke oppgir verdien. Ikke gjett tall.
Hvis det er flere transaksjoner av samme type, summer antall og regn vektet snittkurs.

Tittel: {title}

Meldingstekst:
{body}

Tekst fra vedlegg (PDF):
{pdf}
"""


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def extract(title: str, body: str, pdf: str) -> Trade | None:
    import anthropic

    client = anthropic.Anthropic()
    response = client.messages.parse(
        model=MODEL,
        max_tokens=2000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": PROMPT.format(title=title, body=body[:8000], pdf=pdf[:12000])}],
        output_format=Trade,
    )
    if response.stop_reason == "refusal":
        return None
    return response.parsed_output
