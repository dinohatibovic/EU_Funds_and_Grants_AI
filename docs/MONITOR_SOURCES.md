# Praćeni izvori javnih poziva

Jedini izvor liste stranica za dnevni monitor je `data/monitor_urls.json`.
Monitor `infrastructure/scripts/url_monitor.py` dohvaća samo uključene izvore.

## Stanje 1. januara 2027.

| Skup | Broj |
| --- | ---: |
| Ranije praćene stranice | 61 |
| Novi zapisi iz službenih izdavača | 162 |
| Novi zapisi iz bilješki vlasnika | 5 |
| Ukupno zapisa u konfiguraciji | 228 |
| Uključeno za automatsko praćenje | 206 |
| Isključeno, potrebna ručna provjera | 22 |

Od 163 nova izdavača u ulaznoj listi, Star.study nije dodan jer je portal
koji prenosi tuđe pozive. Ostalih 162 zapisa je u konfiguraciji, s metapodacima
`institution`, `level`, `oblast` i `domestic`.

Iz bilješki vlasnika dodani su LIFE, Interreg, EIC, Single Market Programme i
Institut za intelektualno vlasništvo BiH. Preskočeni su duplikati:

- EU Funding & Tenders portal već je u monitoru (`eu_ft`)
- FMRPO već se prati preko `fmrpo.gov.ba` i `javnipozivi.fmrpo.gov.ba`
- Razvojna banka FBiH već se prati na `rbfbih.ba`. Ispravan domen je
  `rbfbih.ba` / `www.rbfbih.ba`. `rfbih.ba` nije službena stranica banke.

## Isključeni izvori

Ovi zapisi ostaju u listi radi ručne provjere. Dnevni monitor ih ne dohvaća,
da se ne ponavlja zahtjev prema stranicama koje su vratile 401/403/412, nisu
odgovorile, ili nemaju pouzdan službeni URL.

| id | razlog | URL |
| --- | --- | --- |
| `narodno_pozoriste_mostar` | nema pouzdanog službenog URL-a | |
| `unicredit_fondacija_unicredit_bank_banja_luka` | HTTP 403 | https://www.unicreditbank-bl.ba/bhs/o-nama/odrzivo-poslovanje/podrska_djetinjstvu/javni-poziv-za-dodjelu-sredstava.html |
| `udruzenje_gradana_centar_kreativnih_aktivnosti_tuzla` | nema pouzdanog službenog URL-a | |
| `gradski_djeciji_hor_slavuj_tuzla` | nema pouzdanog službenog URL-a | |
| `udruga_osmica_vitez` | nema pouzdanog službenog URL-a | |
| `udruzenje_standard` | nema pouzdanog službenog URL-a | |
| `eu4m_erasmus_mundus_konzorcij` | ERROR | https://www.eu4m.eu/support/eu4mprogramme |
| `policy_enlarge` | nema pouzdanog službenog URL-a | |
| `eureka_network` | HTTP 403 | https://www.eurekanetwork.org/calls/ |
| `british_council` | HTTP 403 | https://www.britishcouncil.org/ |
| `china_scholarship_council_csc` | HTTP 412 | https://www.campuschina.org/ |
| `roma_education_fund` | HTTP 401 | https://www.romaeducationfund.hu/kako-aplicirati-za-stipendiju-1 |
| `stipendium_hungaricum_vlada_madarske` | ERROR | https://stipendiumhungaricum.hu/ |
| `pandemic_fund_svjetska_banka` | HTTP 403 | https://thepandemicfund.org/call-for-proposals |
| `college_of_europe` | HTTP 403 | https://www.coleurope.eu/ |
| `vijece_evrope_intercultural_cities` | HTTP 403 | https://www.coe.int/en/web/interculturalcities |
| `medunarodni_olimpijski_komitet_centar_za_olimpijske_studije` | ERROR | https://www.olympics.com/ioc/olympic-studies-centre |
| `nih_national_institutes_of_health` | HTTP 403 | https://grants.nih.gov/funding |
| `administration_for_community_living_acl_nidilrr` | HTTP 403 | https://acl.gov/grants |
| `afosr_air_force_office_of_scientific_research` | HTTP 403 | https://www.afrl.af.mil/AFOSR/ |
| `u_s_department_of_state` | HTTP 403 | https://www.state.gov/grants/ |
| `veolia_environment_foundation` | HTTP 403 | https://fondation.veolia.com/en/supported-projects/submit-project |

Samuel H. Kress Foundation ostaje uključena, uz `tls_incomplete_chain`, jer je
provjera prijavila problem certifikata.

## Pravila

- Prate se službene stranice izdavača. Agregatori i posrednici se ne dodaju:
  bhgrant.ba, grantedai.com, mreza-mira.net, studomat.ba, eumogucnosti.rs,
  webalkans.eu, euresurs.ba, star.study.
- Opisi poziva iz tuđih baza se ne kopiraju.
- Monitor koristi vlastiti User-Agent, pauzu između zahtjeva, `robots.txt` i
  `Crawl-delay`. Odgovori 401, 403 i 412 se ne ponavljaju.
- Novi ili izmijenjeni poziv ide korisnicima tek nakon linka na izvor i ljudske
  provjere iznosa, roka i uslova.
- Sadržaj institucija EU koristi se uz navođenje izvora, u skladu s CC BY 4.0.
  FinAssistBH nije povezan s EU ni s vladinim institucijama.

Postojeći zapisi `webalkans.eu`, `euresurs.ba` i `eufondovikonkursi.com` ostaju
u monitoru jer su bili uključeni prije ovog proširenja. Novi agregatori nisu
dodani.
