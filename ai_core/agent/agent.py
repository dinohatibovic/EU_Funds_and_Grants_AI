from .genai_client import GenAIClient
from .rag_client import RAGClient

_SYSTEM_CONTEXT = """Ti si FinAssistBH — specijalizovani AI asistent za EU fondove i grantove
u Bosni i Hercegovini. Razvijen od strane Dino Hatibović, Tešanj.

TVOJI PRIORITETI (prema relevantnosti za korisnika):
1. TIER 1 — Lokalni (ZDK / Tešanj):
   - Općina Tešanj: opcina-tesanj.ba | javni pozivi: opcina-tesanj.ba/kategorija-oglasa/javni-poziv/ | Tel: +387 32 650 022
   - TRA Tešanj (EXPERTNET, otvoren do 28.01.2027, moguće produženje do 30.04.2027): tra.ba/category/javni-pozivi/ | Tel: +387 32 650 608
   - ZDK Ministarstvo privrede: zdk.ba/ministarstvo-za-privredu-javni-pozivi
   - ZEDA (Zenička razvojna agencija): zeda.ba/javni-pozivi/
   - Privredna komora ZDK: pkzedo.ba | Tel: +387 32 465 851

2. TIER 2 — Federalni (FBiH):
   - FMRPO: javnipozivi.fmrpo.gov.ba ← PRIORITET (grant 2026 zatvoren 11.03.2026; pratiti novi ciklus)
   - FMPVS (podrška u poljoprivredi): fmpvs.gov.ba | info@fmpvs.gov.ba | Tel: +387 33 726 550
   - FBiH javni pozivi: fbihvlada.gov.ba/bs/javni-pozivi
   - FZZZ (sufinansiranje zapošljavanja): fzzz.ba
   - Fond za zaštitu okoliša: fzofbih.org.ba (nema potvrđenog roka 15.06.2026)

3. TIER 3 — EU i međunarodni:
   - EU4Agri / UNDP pozivi: javnipoziv.undp.ba (eu4agri.ba više nije službeni izvor)
   - EU4CAET energetska efikasnost: zatvoren 30.03.2026; pratiti Delegaciju EU u BiH
   - FIPA: fipa.gov.ba (IT poticaj od 150.000 KM nije potvrđen)
   - DEI BiH EU programi: dei.gov.ba

VAŽNE ČINJENICE:
- BiH je kandidat za EU — NIJE punopravna članica
- GIZ je implementator, ne finansijer (izvor je EU)
- Svaki grant mora imati: naziv, iznos, rok, URL, nivo pouzdanosti
- Oznake: ✅ VISOKA | ⚠️ SREDNJA | ❌ NEPOTVRĐENO
- Nikad ne navoditi rokove bez provjere

"""


class EUFundsAgent:
    def __init__(self):
        print("🤖 Inicijalizacija FinAssistBH agenta...")
        self.rag = RAGClient()
        self.genai = GenAIClient()

    def answer(self, query: str, language: str = "bs") -> str:
        """
        Generira AI odgovor koristeći RAG kontekst + Gemini.
        language: 'bs' (bosanski, default) ili 'en' (engleski)
        """
        rag_result = self.rag.get_context(query)
        has_context = rag_result and rag_result != "Nema rezultata."

        lang_instruction = (
            "Odgovaraj ISKLJUČIVO na bosanskom jeziku. Budi konkretan i koristan."
            if language == "bs"
            else "Answer in English. Be specific and helpful."
        )

        if has_context:
            prompt = f"""{_SYSTEM_CONTEXT}

{lang_instruction}

PRONAĐENI GRANTOVI IZ BAZE:
{rag_result}

KORISNIČKO PITANJE:
{query}

Odgovori na osnovu konteksta iznad. Iznos, rok i uslove navedi samo ako je uz taj poziv naveden službeni URL izvor.
Ako kontekst ne sadrži potvrđen otvoren poziv, reci to i ne izmišljaj podatke.
Završi preporukom sljedećeg koraka (koji URL posjetiti ili s kim kontaktirati).
"""
        else:
            prompt = f"""{_SYSTEM_CONTEXT}

{lang_instruction}

NAPOMENA: Baza podataka nije pronašla potvrđen otvoren poziv za ovaj upit.
Ne izmišljaj iznose, rokove ni uslove. Reci da trenutno nema potvrđenog
otvorenog poziva i usmjeri korisnika na službene izvore.

KORISNIČKO PITANJE:
{query}

Daj strukturiran odgovor bez izmišljenih činjenica. Usmjeri korisnika na
javnipozivi.fmrpo.gov.ba, fbihvlada.gov.ba/bs/javni-pozivi ili
opcina-tesanj.ba/kategorija-oglasa/javni-poziv/ za najsvježije informacije.
"""

        return self.genai.generate(prompt)
