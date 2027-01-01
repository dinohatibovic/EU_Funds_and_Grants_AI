# Katalog poziva — migracije i izvor istine

Od ovog izdanja relacijski katalog u PostgreSQL-u (Supabase) je izvor istine
za javne pozive. `data/grants.json` ostaje sjeme za prvi uvoz.

## Tabele

- `sources` — izvori poziva i `last_checked_at`
- `calls` — pozivi s odvojenim `verification_status` i `lifecycle_status`,
  tipom `grant`/`credit`, ukupnim budžetom i iznosom po korisniku, rokom i
  datumom zadnje provjere
- `call_sources` — isti poziv može imati više izvora
- `documents` — preuzeti PDF/DOCX i izvučeni tekst
- `extracted_fields` — izvučena polja s citatom (dokument, stranica, citat, pouzdanost)
- `review_decisions` — odluke pregleda
- `call_embeddings` — vektori (`vector(3072)` na PostgreSQL-u)
- `document_chunks` — odlomci dokumenata za RAG s citatom stranice
- `schema_migrations` — primijenjene migracije
- `client_profiles` — djelatnost, općina, veličina firme
- `notification_log` — poslane ili logovane obavijesti
- `ai_daily_usage` — dnevni brojač AI odgovora po korisniku (Europe/Sarajevo)
- `saved_calls` — omiljeni pozivi prijavljenog korisnika
- `calendar_tokens` — privatni token za ICS pretplatu
- `push_subscriptions` — Web Push pretplate po uređaju
- `harvest_queue` — listing i pozivi koji čekaju harvest
- `job_runs` — dnevni trag da se scheduled posao ne ponovi isti dan
- `harvest_state` — kursor SEDIA paginacije između harvest pokretanja

## Lokalni razvoj i testovi

Bez `DATABASE_URL` katalog koristi SQLite (`DB_PATH`). Embedding vektori se
spremaju kao JSON, a sličnost se računa u procesu. Živi Supabase nije potreban.

## Produkcija (Supabase)

1. Uključi ekstenziju **pgvector** (`vector`) u Supabase projektu.
2. Postavi `DATABASE_URL` na connection pooler URI.
3. Pokreni aplikaciju ili migraciju; startup primjenjuje `001_grant_catalog`,
   `002_profiles_notifications`, `003_ai_daily_usage`, `004_calendar_push`,
   `005_harvest_queue`, `006_harvest_rls` i `007_harvest_state`.
6. `harvest_queue`, `job_runs` i `harvest_state` imaju uključen RLS. Backend se spaja kao
   vlasnik tabela (`postgres` preko `DATABASE_URL`), a vlasnik zaobilazi RLS
   dok nije uključen `FORCE ROW LEVEL SECURITY`. Zato politike nisu potrebne.
4. Prvi start uvozi `data/grants.json` i čuva postojeće statuse.
5. Pozivi s isteklim rokom automatski prelaze u `closed` / `zatvoren`.

Ručni uvoz:

```bash
PYTHONPATH=. python -c "from backend.app.db.migrate import migrate_catalog; from backend.app.services.catalog import import_grants_from_file; from backend.app.core.config import GRANTS_FILE; migrate_catalog(); print(import_grants_from_file(GRANTS_FILE))"
```

Embedding dimenzija ostaje 3072 (`gemini-embedding-001`). pgvector HNSW indeks
nije kreiran jer 3072 prelazi limit od 2000 dimenzija za `vector` HNSW; za
trenutni obim dovoljan je tačan cosine scan.
