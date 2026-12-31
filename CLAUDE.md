# CLAUDE.md — FinAssistBH Lokalni Pozivi

## CURRENT PROJECT STATUS - August 2026

This section contains the current technical baseline. Older status sections
below are retained as historical grant-source and monitoring documentation.

### Release and repository status

- Current supported release line: `2.2.x`
- P1 completion baseline branch: `main`
- P1 completion merge commit: `9020b71`
- P1 completion test baseline: 72 passing tests

### Grant dataset and vector store

- Dataset: 31 unique grant records (`data/grants.json`, uključujući TRA EXPERTNET)
- Vector database: ChromaDB
- Collection: `eu_grants`
- Embeddings: Gemini vectors with 3072 dimensions
- Production ingestion paths use the same structured metadata model
- Ranking metadata includes grant status, verification score and source
  priority
- Non-date deadlines such as `rolling` and `periodic` are normalized to
  `null`

### Current RAG architecture

```text
Grant data
  -> structured metadata validation
  -> Gemini embedding generation
  -> ChromaDB collection eu_grants
  -> vector candidate retrieval
  -> deterministic grant quality scoring
  -> quality-aware reranking
  -> ranked grant results
  -> grounded AI answer
```

### P1 search evaluation

The P1 evaluation layer contains:

- 15 versioned relevance judgments
- offline evaluation of saved production API responses
- stable and unique grant ID validation
- API response structure validation
- deterministic ranking metric tests

Current reproducible baseline:

```text
HitRate@5: 0.8667
MRR@10:    0.7622
NDCG@10:   0.6293
```

Future changes affecting embeddings, ingestion, ChromaDB metadata,
retrieval, quality scoring or reranking must be compared with this
baseline.

---

# Dino Hatibović | Tešanj, BiH | Mart 2026.
#
# SVRHA: Ovaj fajl Claude Code čita automatski.
# Sadrži sve lokalne i regionalne pozive za grantove
# koje bot treba znati. Planirani `url_monitor.py` još nije u repozitoriju.

---

## PROJEKAT

- Naziv: EU_Funds_and_Grants_AI (FinAssistBH)
- Stack: FastAPI + ChromaDB + Google Gemini Embeddings + RAG
- Frontend: https://dinohatibovic.github.io/EU_Funds_and_Grants_AI/
- OS: Ubuntu 24.04.1 LTS (WSL2) | Python 3.13

---

## STATUS — Jun 2026.

- Verzija: v2.2.0 — sistem radi stabilno
- Baza korisnika: produkcija koristi PostgreSQL (`/health` vraća `db_type=postgresql`).
  SQLite ostaje lokalni i fallback sloj ako PostgreSQL nije dostupan.
- Historical snapshot: ChromaDB contained 19 grants in July 2026. The August 2026
  baseline contained 30 unique grant records. The December 2026 source refresh
  contains 31 unique grant records in `data/grants.json`.
- DB fallback: implementiran — server se pokreće i bez PostgreSQL veze
- CORS: whitelist konfigurisan za produkciju
- Obrisani duplikati: `agent/main_agent.py`, `ingestion/ingest_real_data.py`

---

## TIER 1 — LOKALNI POZIVI (Tešanj + ZDK Kanton)

### Općina Tešanj
```
URL:      https://opcina-tesanj.ba/
Pozivi:   https://opcina-tesanj.ba/kategorija-oglasa/javni-poziv/
Odjel:    Odjel za privredu i lokalni razvoj
Tel:      +387 32 650 022
Fokus:    Poticaji za polj., obrt, malo poduzetništvo
Napomena: www.tesanj.ba preusmjerava na opcina-tesanj.ba
```

### TRA — Agencija za razvoj općine Tešanj
```
URL:      https://tra.ba/category/javni-pozivi/
Tel:      +387 32 650 608
Email:    tra@tra.ba
Fokus:    Lokalni pozivi za MMSP u Tešnju
Aktuelno: EXPERTNET — sufinansiranje digitalizacije, prvi rok 28.01.2027.
```

### ZDK — Zeničko-dobojski kanton
```
URL:      https://zdk.ba/ministarstvo-za-privredu-javni-pozivi
Fokus:    Kantonalni poticaji za privredu
Napomena: ⭐ Prioritet — Tešanj je u ZDK
```

### ZEDA — Zenička razvojna agencija
```
URL:      https://zeda.ba/javni-pozivi/
Fokus:    Agregira ZDK pozive, refundacija troškova,
          poticaji za konkurentnost MSP
Scraping: Strukturiran HTML, relativno lak za parse
```

### Privredna komora ZDK
```
URL:      https://www.pkzedo.ba/
Fokus:    Obavještenja o federalnim i kantonalnim natječajima
Tel:      +387 32 465 851
Napomena: pkzdk.ba ne odgovara
```

---

## TIER 2 — FEDERALNI POZIVI (FBiH)

### Federalno ministarstvo poljoprivrede, vodoprivrede i šumarstva
```
URL:      https://fmpvs.gov.ba/
API:      Nema — scraping stranice
Fokus:    Program novčanih podrški u polj. i ruralnom razvoju
          (godišnji program — pratiti fmpvs.gov.ba)
Email:    info@fmpvs.gov.ba
Tel:      +387 33 726 550
Adresa:   Hamdije Čemerlića 2, 71000 Sarajevo
```

### FMRPO — Fed. ministarstvo razvoja, poduzetništva i obrta
```
URL:      https://fmrpo.gov.ba/
Pozivi:   https://javnipozivi.fmrpo.gov.ba/        ← PRIORITET
Fokus:    Grant sredstva za MSP, obrt i novo poduzetništvo
Status:   Javni konkurs 2026. zatvoren 11.03.2026.
          Ponovo se očekuje ~februar 2027. (godišnji ciklus)
          - Poticaj novoosnovanim subjektima
          - Razvoj obrta i srodnih djelatnosti
          - Jačanje konkurentnosti MSP
          - Poduzetničke zone
```

### Federalni zavod za zapošljavanje
```
URL:      https://www.fzzz.ba/
Fokus:    Sufinansiranje zapošljavanja, "Prvo radno iskustvo"
          Država plaća doprinose 12 mj. za nove radnike
```

### Fond za zaštitu okoliša FBiH
```
URL:      https://fzofbih.org.ba/
Fokus:    Energetska efikasnost, solarni paneli,
          obnovljiva energija za javne i privatne subjekte
```

### Federalni javni pozivi — agregator
```
URL:      https://fbihvlada.gov.ba/bs/javni-pozivi
Fokus:    Javni pozivi Vlade FBiH
Napomena: javnipozivi.gov.ba ne odgovara; ovo je djelimična zamjena
```

---

## TIER 3 — EU I MEĐUNARODNI POZIVI

### EU4Agri — Podrška poljoprivredi BiH
```
Pozivi:   https://javnipoziv.undp.ba/        ← Prijave ovdje
Fokus:    Ruralni razvoj, mehanizacija, prerada
          voća/povrća, certifikacija
Iznosi:   ranije 30.000 KM do 200.000 KM po projektu
Status:   Glavni projekt 2020–2025 završen; nasljednik nije potvrđen
Napomena: eu4agri.ba više nije službeni izvor (TLS greška, preusmjerenje)
Impl.:    UNDP BiH u saradnji s EU
```

### UNDP BiH
```
Pozivi:   https://javnipoziv.undp.ba/
Fokus:    Poljoprivreda, ruralni razvoj, okoliš
Napomena: www.ba.undp.org preusmjerava i često vraća 403 automatskim klijentima
```

### EU4CAET — Energetska efikasnost
```
URL:      https://eu4caet.ba/
Iznos:    99.999 EUR – 170.000 EUR po projektu
Pokriće:  50% – 80% troškova
Rok:      30. mart 2026. — ZATVOREN
Fokus:    Solarni PV, biomasa, toplotne pumpe
Impl.:    GIZ BiH
Napomena: Pratiti Delegaciju EU u BiH za eventualne nove pozive
```

### FIPA — Agencija za strane investicije
```
URL:      https://fipa.gov.ba/
Fokus:    Strane investicije i promocija BiH
Napomena: IT poticaj od 150.000 KM nije potvrđen iz službenog izvora
```

### DEI BiH — Direktorat za evropske integracije
```
URL:      https://www.dei.gov.ba/otvoreni-pozivi-23
Fokus:    EU programi specifični za BiH
Scraping: Laravel/PHP backend
Napomena: robots.txt zabranjuje AI botove
```

### eufondovikonkursi.com — Regionalni agregator
```
URL:      https://www.eufondovikonkursi.com/
Filter:   ?country=bih&sector=agriculture
Fokus:    BiH, Srbija, MK, CG — svi sektori
Scraping: Moguć, strukturiran HTML
```

---

## LOKALNI GRANTOVI — 31. decembar 2026.

```python
LOCAL_GRANTS = [
    {
        "title":    "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
        "category": "Lokalni (Tešanj)",
        "budget":   "do 80,80% usluge, max 7.214,28 KM po preduzeću",
        "deadline": "2027-01-28",
        "relevance":"Visoka",
        "url":      "https://tra.ba/2026/12/28/javni-poziv-za-mikro-mala-i-srednja-preduzeca-podrska-digitalizaciji-kroz-projekat-expertnet/",
        "note":     "Otvoren. 7 MMSP iz Tešnja. Info dan 05.01.2027. Moguće produženje do 30.04.2027.",
    },
    {
        "title":    "FMRPO Grant Sredstva 2026 — Novo poduzetništvo",
        "category": "Federalni",
        "budget":   "27.400.000 KM (5 projekata)",
        "deadline": "2026-03-11",
        "relevance":"Visoka",
        "url":      "https://javnipozivi.fmrpo.gov.ba/",
        "note":     "ZATVOREN. Ponovo se očekuje ~februar 2027.",
    },
    {
        "title":    "EU4CAET Grant — Energetska efikasnost",
        "category": "EU/GIZ",
        "budget":   "99.999 EUR – 170.000 EUR",
        "deadline": "2026-03-30",
        "relevance":"Srednja",
        "url":      "https://www.eeas.europa.eu/delegations/bosnia-and-herzegovina_en",
        "note":     "ZATVOREN. Pokrivao 50–80% troškova. Solarni, biomasa, toplotne pumpe.",
    },
    {
        "title":    "EU4Agri — Ruralni razvoj i poljoprivreda",
        "category": "EU/UNDP",
        "budget":   "ranije 30.000 KM – 200.000 KM",
        "deadline": "nije potvrđen — pratiti javnipoziv.undp.ba",
        "relevance":"Srednja",
        "url":      "https://javnipoziv.undp.ba/",
        "note":     "Glavni projekt 2020–2025 završen. eu4agri.ba nije službeni izvor.",
    },
    {
        "title":    "FBiH Program novčanih podrški u poljoprivredi",
        "category": "Federalni",
        "budget":   "Varijabilno",
        "deadline": "godišnji program — pratiti fmpvs.gov.ba",
        "relevance":"Visoka",
        "url":      "https://fmpvs.gov.ba/",
        "note":     "Kontakt: info@fmpvs.gov.ba, +387 33 726 550.",
    },
    {
        "title":    "ZEDA — Refundacija troškova konkurentnosti",
        "category": "Kantonalni (ZDK)",
        "budget":   "Do 50% refundacija",
        "deadline": "Varijabilno — pratiti zeda.ba",
        "relevance":"Visoka",
        "url":      "https://zeda.ba/javni-pozivi/",
        "note":     "Direktno relevantno za Tešanj (ZDK kanton).",
    },
    {
        "title":    "Fond za zaštitu okoliša FBiH",
        "category": "Specijalni (FBiH)",
        "budget":   "Varijabilno",
        "deadline": "nije potvrđen — pratiti fzofbih.org.ba",
        "relevance":"Srednja",
        "url":      "https://fzofbih.org.ba/",
        "note":     "Rok 2026-06-15 nije pronađen. Solarni paneli, energetska sanacija, biomasa.",
    },
    {
        "title":    "Innovate Bosnia — Grantovi za startupe",
        "category": "Nacionalni",
        "budget":   "ranije navedeno 50.000 KM",
        "deadline": None,
        "relevance":"Niska",
        "url":      "",
        "note":     "NEPROVJERENO — program nije potvrđen iz službenog izvora.",
    },
    {
        "title":    "FIPA Poticaji — IT sektor",
        "category": "Nacionalni",
        "budget":   "ranije navedeno do 150.000 KM",
        "deadline": None,
        "relevance":"Niska",
        "url":      "https://fipa.gov.ba/",
        "note":     "NEPROVJERENO — konkretan IT poticaj nije potvrđen.",
    },
]
```

---

## MONITOR_URLS_LOCAL — Stranice za praćenje

`url_monitor.py` još nije u repozitoriju. Lista ispod je planirani skup URL-ova
za buduće praćenje, usklađen s provjerom izvora od 31.12.2026.

```python
MONITOR_URLS_LOCAL = {
    # --- ZDK / Tešanj ---
    "tesanj_javni_pozivi": "https://opcina-tesanj.ba/kategorija-oglasa/javni-poziv/",   # RSS: .../kategorija-oglasa/javni-poziv/feed/
    "tesanj_startup_mladi": "https://opcina-tesanj.ba/uprava/mladi/podrska-start-up-idejama-mladih/konkursi/",
    "zdk_privreda_pozivi": "https://zdk.ba/ministarstvo-za-privredu-javni-pozivi",      # RSS: ?format=feed&type=rss
    "zdk_poljoprivreda_pozivi": "https://zdk.ba/ministarstvo-za-poljoprivredu-sumarstvo-i-vodoprivredu-javni-pozivi",
    "zdk_svi_pozivi": "https://zdk.ba/javni-pozivi-oglasi-konkursi",
    "zeda_pozivi": "https://zeda.ba/javni-pozivi/",                                  # RSS vijesti: https://zeda.ba/feed/
    "pkzdk": "https://www.pkzedo.ba/ba/index.php",                                   # pkzdk.ba ne odgovara

    # --- Federalni ---
    "fmrpo_pozivi": "https://javnipozivi.fmrpo.gov.ba/",                              # platforma za prijave
    "fmrpo_konkursi": "https://fmrpo.gov.ba/category/javni-natjecajikonkursi/",
    "fmpvs_pocetna": "https://fmpvs.gov.ba/",                                         # RSS: https://fmpvs.gov.ba/feed/ ; TLS lanac nepotpun
    "fmpvs_poticaji": "https://fmpvs.gov.ba/poticaji-odluke-2/",
    "fbih_vlada_pozivi": "https://fbihvlada.gov.ba/bs/javni-pozivi",                  # zamjena za javnipozivi.gov.ba
    "fzzz_programi": "https://www.fzzz.ba/show/projects",
    "fzofbih_konkursi": "https://fzofbih.org.ba/kategorija/javni-konkursi/",          # RSS: .../kategorija/javni-konkursi/feed/

    # --- EU / međunarodni ---
    "undp_pozivi": "https://javnipoziv.undp.ba/",                                     # ista platforma kao FMRPO
    "eu4caet": "https://eu4caet.ba/",
    "eu4caet_grantovi": "https://crp.org.ba/eu4caet-grant-sema-za-energetsku-tranziciju",
    "dei_otvoreni_pozivi": "https://www.dei.gov.ba/otvoreni-pozivi-23",               # robots.txt zabranjuje AI botove
    "fipa_javni_pozivi": "https://fipa.gov.ba/en/public-call",

    # --- Agregatori ---
    "eufondovi_polj_bih": "https://www.eufondovikonkursi.com/konkursi-poljoprivreda-bosna-i-hercegovina.ar12c27.html",
    "eufondovi_bih": "https://www.eufondovikonkursi.com/fondovi-konkursi-bosna-i-hercegovina.c27.html",
    "webalkans_opportunities": "https://webalkans.eu/en/opportunities/",
    # --- Dodatni izvori ---
    "tra_tesanj": "https://tra.ba/category/javni-pozivi/",
    "zenica": "https://zenica.ba/javni-pozivi/",
    "maglaj": "https://www.maglaj.ba/ba/konkursi.php",
    "zepce": "https://www.opcina-zepce.com/javni-pozivi",
    "usora": "https://www.usora.com/sections/92-Javni-pozivi-opcine-Usora",
    "doboj_jug": "https://dobojjug.ba/pocetna/novosti/",
    "kakanj": "https://kakanj.gov.ba/v5/podsticajni-programi/",
    "visoko": "https://visoko.gov.ba/e-grad-visoko/javni-pozivi-konkursi-oglasi",
    "zdk_szz": "https://zdk-szz.ba/",
    "zdk_obrazovanje": "https://zdk.ba/ministarstvo-za-obrazovanje-nauku-kulturu-i-sport-javni-pozivi",
    "zdk_borci": "https://zdk.ba/ministarstvo-za-boracka-pitanja-javni-pozivi",
    "rbfbih": "https://rbfbih.ba/nove-kreditne-linije-strategija-razvoja-fbih-2021-2027/",
    "rbfbih_garancije": "https://rbfbih.ba/posebna-ponuda/garancijski-fond-federacije-bih/",
    "fmeri": "https://fmeri.gov.ba/javni-pozivi/",
    "fmoit": "https://fmoit.gov.ba/",
    "fmon": "https://fmon.gov.ba/#konkursi",
    "fmks": "https://fmks.gov.ba/bs/javni-pozivi/",
    "fmbi": "https://fmbi.gov.ba/javni-pozivi/",
    "pss_fbih": "https://savjetodavnafbih.ba/",
    "mcp": "https://mcp.gov.ba/bs/portal/konkurs",
    "vtk_bih": "https://komorabih.ba/",
    "irbrs": "https://grantovi.irbrs.org/",
    "rs_poljoprivreda": "https://vladars.rs/sr-SP-Cyrl/Vlada/Ministarstva/mps/Pages/default.aspx",
    "eeas": "https://www.eeas.europa.eu/eeas/grants_en?f%5B0%5D=grant_site%3ABosnia%20and%20Herzegovina&s=219",
    "eu_ft": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/",
    "erasmus": "https://www.erasmusbih.com/en/",
    "interreg_hrbame": "https://interreg-hr-ba-me.eu/",
    "adrion": "https://www.interreg-ipa-adrion.eu/calls/",
    "euromed": "https://interreg-euro-med.eu/en/",
    "wbf": "https://westernbalkansfund.org/our-programs/",
    "wbif": "https://wbif.eu/about/how-apply-wbif-grant",
    "ebrd_green": "https://www.ebrd.com/home/what-we-do/products-and-services/support-for-start-ups-and-msmes/our-programmes/sme-go-green-in-the-western-balkans.html",
    "spring": "https://spring.ba/bs",
    "swiss": "https://www.swissinbih.ba/ba",
    "us_embassy": "https://ba.usembassy.gov/",
    "mozaik": "https://ob.mozaik.ba/ob/calls",
    "bit": "https://www.bitcentar.com/usluge/konkursi",
    "f787": "https://f787.ba/",
    "euresurs": "https://euresurs.ba/javni-pozivi/",
}
# Uklonjeno: eu4agri.ba (domena sada vodi na firmu ARIS energy), javnipozivi.gov.ba (ne odgovara),
# www.ba.undp.org (preusmjerava na undp.org i vraća 403 automatskim klijentima).
```

---

## PRAVILA ZA BOTA

1. Svaki grant mora imati: naziv, iznos, rok, URL izvor, nivo pouzdanosti.
2. Nikad ne navoditi rokove bez provjere datuma.
3. BiH je kandidat za EU — NIJE punopravna članica.
4. GIZ je implementator (ne finansijer) — izvor je EU.
5. Lokalni pozivi (ZDK/Tešanj) imaju prioritet za korisnike iz tog kantona.
6. Oznake pouzdanosti: ✅ VISOKA | ⚠️ SREDNJA | ❌ NEPOTVRĐENO

---

## KONTAKTI — Brza referenca

```
Federalno ministarstvo poljoprivrede:
  📧 info@fmpvs.gov.ba
  ☎️ +387 33 726 550

Privredna komora ZDK (Zenica):
  🌐 www.pkzedo.ba
  ☎️ +387 32 465 851

Općina Tešanj:
  🌐 opcina-tesanj.ba
  ☎️ +387 32 650 022

TRA Tešanj:
  🌐 tra.ba
  ☎️ +387 32 650 608

UNDP BiH pozivi:
  🌐 javnipoziv.undp.ba

FMRPO grant pozivi:
  🌐 javnipozivi.fmrpo.gov.ba
```

---

## Struktura repozitorija (od jula 2026. — enterprise slojevi)

- `ai_core/` — AI sloj: embeddings/, vector_store/, rag_pipeline/ (+ ingestion/), agent/
- `backend/app/` — FastAPI: api/, core/, services/, main.py — start: `uvicorn backend.app.main:app`
- `frontend/src/` — index.html, auth.html, pitch.html (GitHub Pages)
- `infrastructure/` — docker-compose.yml, render/, k8s/, scripts/verify_sync.py
- `docs/` — architecture/BLUEPRINT.md, forensics/, regulatory/, PROJECT_REPORT.md
- `tests/` — backend_tests/ + ai_pipeline_tests/ (pokretanje: `make test`, `make ai-test`)

---

## Poznati bugovi (popravi kad dođeš)

1. `ai_core/rag_pipeline/ingestion/ingest_sample.py` — sadrži testne (izmišljene) podatke na engleskom; nije dio produkcijskog toka (guard: ALLOW_SAMPLE=1)

---

## Servisi koji nedostaju (TODO lista)

- [x] `.env.example` fajl (GEMINI_API_KEY template)
- [x] Graceful DB fallback na startupu
- [x] PostgreSQL / Supabase (za persistence korisnika) — projekat `poticaji-bih-eu`
      (eu-central-1), `users` tabela postoji. Treba samo postaviti
      `DATABASE_URL` u Render environment (vidi .env.example).
- [ ] Stripe integracija (pretplate)
- [ ] SMTP konfiguracija (notifikacije)
- [ ] Redis za caching API odgovora
- [ ] Integracijski testovi za RAG pipeline
