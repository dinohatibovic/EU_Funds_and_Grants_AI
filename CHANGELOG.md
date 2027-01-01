# Changelog

All notable changes to the FinAssistBH platform.

The format follows [Keep a Changelog](https://keepachangelog.com/), and
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- Harvest više ne zapinje na jednom listingu s mnogo linkova. Već obrađeni
  pozivi se ne ponavljaju, po listingu se uzima ograničen broj novih linkova,
  a listingi se rotiraju. Forthcoming SEDIA teme ostaju `upcoming`, otkazane
  se preskaču, a generički naslovi dobijaju naziv poziva. Javni katalog se
  osvježava kad se baza promijeni ili istekne kratki TTL.
- SEDIA harvest više ne ruši cijeli posao kad dosegne limit stranica.
  Obrađuje dohvaćene zapise, pamti sljedeću stranicu i nastavlja u
  sljedećem pokretanju. Greška SEDIA dijela ne poništava listing nacrte.
  Upit je sužen na otvorene i forthcoming grant teme iz programa dostupnih
  za BiH.
- Harvest više ne pravi nacrte od navigacije, paginacije, starih objava i
  stavki koje nisu otvoreni finansijski poziv. Nacrt nastaje tek nakon
  stranice poziva, s budućim rokom ili jasno rolling statusom.
- Harvest više ne pada na startu jer SEDIA/`httpx` nije bio u workflow
  instalaciji. `httpx` je runtime zavisnost backenda. Neuspjeli harvest više
  ne sprječava spremanje stanja url monitora. `harvest_queue` i `job_runs`
  dobijaju RLS.

### Added

- Javni katalog i početna lista izdvajaju označeni poziv na vrh, zatim
  domaće pozive, pa EU i međunarodne. Unutar grupe ostaje izabrani sort,
  a pozivi u pripremi idu iza otvorenih. Izdvojeni poziv ima oznaku
  Izdvojeno.
- Početna stranica, asistent i stranica usluga prikazuju uživo broj
  potvrđenih otvorenih poziva i nekoliko najbližih rokova iz `/grants`.
  Ako se server budi, stranica ne izmišlja brojke.
- Harvest calls workflow radi i na push `data/harvest_trigger.txt`, dnevno
  u 05:30 UTC, i može sam pokrenuti sljedeće ograničeno pokretanje dok red
  čekanja ima pending stavke.
- Harvest listinga i SEDIA portala puni nacrte otvorenih poziva. Red čekanja
  je u bazi, pa se neobrađene stranice nastavljaju u sljedećem pokretanju.
  Admin može grupno odobriti ili odbiti nacrte. Dnevni workflowi rade jednom
  dnevno i kad GitHub cron kasni.
- Kalendar i obavijesti na uređaju: preuzimanje `.ics` s podsjetnicima 7 i 2
  dana prije roka, Google/Outlook linkovi, privatna ICS pretplata za
  prijavljene korisnike, serversko čuvanje omiljenih poziva i Web Push
  (PWA) za nove odobrene pozive i rokove sačuvanih poziva.
- Dnevni monitor sada iz izmjena službenih stranica pravi nacrte poziva
  (`pending` / `draft`). Administrator ih na `admin.html` odobrava ili
  odbija. Gemini izvlači samo citirana polja; nesigurna ostaju prazna.
- Javna stranica `pozivi.html` prikazuje potvrđene otvorene pozive u
  katalogu sa filterima, sortiranjem, izvozom u CSV i čuvanjem omiljenih
  poziva u pregledniku. AI pretraga i dalje zahtijeva registraciju.
- Monitor javnih poziva sada prati 206 uključenih službenih stranica.
  Dodano je 167 novih izvora s metapodacima; 22 izvora ostaju isključena
  dok se ručno ne provjere. Lista je u `data/monitor_urls.json`, a
  isključeni izvori su opisani u `docs/MONITOR_SOURCES.md`.
- SMTP poruke koriste prikazno ime pošiljaoca (`SMTP_FROM_NAME` /
  `EMAIL_FROM_NAME`, podrazumijevano `GrantAsistent`). Opcionalni
  `EMAIL_PROVIDER=brevo` šalje preko HTTPS API-ja.
- Besplatni registrovani korisnici imaju dnevni limit AI odgovora
  (`FREE_DAILY_AI_LIMIT`, podrazumijevano 3, dan po Europe/Sarajevo).
  Brojač je u bazi (`ai_daily_usage`). Preostali broj je na `GET /me/usage`.
- Dnevni GitHub Actions workflow šalje podsjetnike o roku (`send_reminders.py`)
  oko 08:00 Europe/Sarajevo i preskače pokretanje ako tajne nisu postavljene.
- Gemini embedding and generation clients now use an HTTP timeout
  (`GEMINI_TIMEOUT_MS`, default 60000). Search and AI-answer endpoints run
  blocking Gemini and database work in a thread pool.

### Changed

- Chat upiti (`/search` i `/ai-answer`) zahtijevaju besplatnu registraciju
  e-mailom. Anonimni demo pristup je uklonjen. `GET /grants` i `/health`
  ostaju javni.
- Početna stranica (`frontend/src/index.html`) u hero sekciji prikazuje kartu
  Bosne i Hercegovine u bojama zastave, umjesto dekorativnog obrisa.
- Javna stranica `pitch.html` je preuređena u „Usluge i cijene“ za građane
  i firme: neutralan FA branding, cijene u KM i kontakt bez investitorskog
  sadržaja.
- Web-stack dependencies now have upper bounds (`fastapi`, `uvicorn`,
  `pydantic`, `starlette`). Installs use a fully pinned `constraints.txt`
  so Render and CI resolve the same versions. Regenerate with
  `make constraints`. The Render `buildCommand` change applies on the next
  deploy.
- Retrieved grant context is passed to Gemini as delimited untrusted data;
  grounding rules travel in `system_instruction`.
- Missing `GEMINI_API_KEY` no longer aborts GenAI client construction.
  `/ai-answer` returns 503 while generation is unavailable.
- Production grant retrieval computes cosine distance in PostgreSQL/pgvector
  instead of transferring every embedding to Python.

### Fixed

- Search and AI answers now follow the live catalog after admin review.
  Rejected, unverified, closed and expired calls stay hidden even when
  stored embedding metadata is stale, and approve/reject/close refresh
  `call_embeddings` metadata without rebuilding unchanged vectors.
- Production Health no longer requires an exact grant count of 31. The
  catalogue can change through auto-close and admin review, so the check
  now requires `grants_total > 0` and `grants_in_vector_db == grants_total`.
- Removed the unused ChromaDB dependency. Production retrieval uses
  PostgreSQL/pgvector; local development and tests use the SQLite catalog.
- Render Python is pinned with committed `.python-version` (`3.12`).
  `runtime.txt` is unused by the native Render Python runtime.
- Restored broken `${...}` interpolations on the login page so sign-in
  requests reach the API again.
- Admin review page now offers a Prijava link when the visitor is logged
  out, and an Odjava action when the account is not in `ADMIN_EMAILS`.
  After login, a safe `next` parameter can return the user to `admin.html`.

### Security

- Replaced interpolated SQL in the catalog, ingestion, review and auth paths
  with dialect-static statements and bound parameters. The only dynamic
  `UPDATE` builds column names from a fixed allowlist.

### Added

- PostgreSQL catalog is the source of truth for calls, sources, documents,
  cited extracted fields, review decisions and persistent embeddings.
- SQLite remains the local and test fallback, including JSON-stored vectors.
- Existing `data/grants.json` records import with their original statuses.
- Calls close automatically after a dated deadline; APIs expose `last_checked_at`.
- Monitor detects changed calls via content hashes and RSS/sitemap when available.
- New and changed calls are downloaded, cited, deduplicated and stored as pending review.
- Admin review page can edit, approve or reject pending calls; only approved calls become visible.
- Client profiles can receive new-call notices and 7-day / 2-day deadline reminders.

### Security

- Restricted `POST /ingest` to admin accounts listed in `ADMIN_EMAILS`.
- Replaced single-round salted SHA-256 password hashes with Argon2id.
  Existing SHA-256 hashes remain valid and are upgraded on the next
  successful login.
- Stopped silent SQLite fallback in production. Missing or unreachable
  PostgreSQL now aborts startup; SQLite remains for local development
  and tests.
- Escaped quotes in frontend `escapeHtml`, including values inserted
  into HTML attributes.
- Set the default Gemini generation model to `gemini-3.5-flash-lite`
  after `gemini-2.5-flash` shutdown. `GEMINI_MODEL` remains an override.
  Embedding model stays `gemini-embedding-001` (supported until 2028).
- Revised `SECURITY.md` with private vulnerability reporting guidance,
  supported-version boundaries, coordinated disclosure expectations,
  responsible testing rules, and required report details.
- Clarified that suspected vulnerabilities must not be reported through
  public GitHub issues, discussions, pull requests, commit comments, or
  social media.
- Added guidance for manually validating automated and AI-assisted security
  findings before submission.
- Added a responsible testing policy covering user data, credentials,
  production services, denial-of-service testing, and unauthorized access.
- Documented the security response process, including acknowledgement within
  72 hours and weekly updates for accepted unresolved reports.
- Documented that FinAssistBH does not currently promise a bug-bounty payment
  or other financial reward.
- Retained email as the active private reporting channel until GitHub Private
  Vulnerability Reporting is enabled for the repository.

### Added

- Hide expired, closed and unverified grant calls from user-facing listings,
  grant details, search results and AI answers. History remains in
  `data/grants.json`; visibility is decided at request time from status,
  verification and the current deadline.
- Added `infrastructure/scripts/url_monitor.py` and a daily GitHub Actions
  workflow that checks the grant-call pages listed in `data/monitor_urls.json`.

### Changed

- Documented `DATABASE_URL`, `ADMIN_EMAILS`, `GEMINI_MODEL`, and
  `WEB_CONCURRENCY=1` in the Render blueprint.
- Refreshed grant source URLs, local call status, and monitoring contacts
  after the 31 December 2026 source audit. Added the open TRA Tešanj
  EXPERTNET digitalization call to `data/grants.json`.
- Hardened the CI/CD workflow and deployment validation contract.
- Updated the project README and repository presentation.
- Updated Python dependencies across the AI and backend layers:
  - `google-genai` from `2.24.0` to `2.25.0`;
  - `uvicorn` from `0.53.0` to `0.54.0`;
  - `PyJWT` from `2.14.0` to `2.15.0`.

### Validation

- Local pre-push validation passes:
  - Ruff critical checks;
  - 24 SEDIA tests;
  - 99 AI pipeline tests;
  - 191 tests in the full suite;
  - shell syntax checks;
  - secret-path checks;
  - whitespace checks.
- Local `main` and `origin/main` were verified at the same commit after branch
  synchronization.
- Historical development branches were synchronized with the current `main`
  content without deleting remote branches.

## [2.2.1] - 2026-08-25

### Added

- Expanded the production grant dataset to 30 structured records.
- Added shared release metadata to the public health endpoint:
  `version`, `git_commit`, `chroma_collection`, and `chroma_documents`.
- Added deterministic Chroma collection and write lifecycle contract tests.
- Added automated production health verification after deployment.
- Added versioned relevance judgments and production search benchmark
  evidence for 15 representative grant queries.
- Added FastAPI lifespan behavior tests for startup ordering, database
  fallback, and failure-safe AI initialization.

### Changed

- Centralized the Gemini embedding model contract.
- Standardized Gemini embeddings at 3072 dimensions.
- Centralized the ChromaDB collection contract as `eu_grants`.
- Unified structured metadata and embedding text generation across primary
  grant ingestion paths.
- Migrated FastAPI startup initialization from the deprecated
  `@app.on_event("startup")` mechanism to the lifespan context manager.
- Updated the application version contract to `2.2.1`.
- Improved quality-aware reranking for grant search results.

### Fixed

- Made production ChromaDB dataset synchronization failure-safe by upserting
  the new dataset before deleting stale records.
- Prevented failed embedding or upsert operations from deleting the existing
  production collection.
- Removed the FastAPI `on_event` deprecation warning.
- Preserved database fallback, grant cache loading, AI client initialization,
  and ChromaDB auto-ingestion during the lifespan migration.

### Production Validation

- Production release commit:
  `f8355363ef9ea16ce8fd4a376c57fd6144511c33`.
- Public health endpoint reports version `2.2.1` and the matching Git commit.
- PostgreSQL connection reports `connected`.
- AI engine reports `ready`.
- ChromaDB collection `eu_grants` reports 30 documents.
- Three Gemini embedding batches of 10 records completed successfully.
- Embedding vectors use 3072 dimensions.
- Full automated test suite: 87 passing tests.
- GitHub Release and GHCR image published with tags `2.2.1` and `latest`.

### Search Benchmark

Full 15-query production baseline:

- HitRate@5: `0.8667`
- MRR@10: `0.7622`
- NDCG@10: `0.6293`

Fourteen evaluable queries, excluding one documented dataset coverage gap:

- HitRate@5: `0.9286`
- MRR@10: `0.8167`
- NDCG@10: `0.6573`

Production processing time across 15 search requests:

- Mean: `0.2423` seconds
- Median: `0.2421` seconds
- Minimum: `0.2171` seconds
- Maximum: `0.2699` seconds
- P95 nearest rank: `0.2699` seconds

### Known Limitations

- The benchmark query `zapošljavanje mladih u FBiH` is recorded as a dataset
  coverage gap because the current judgment set has no document with binary
  relevance grade `>= 2`.
- The Render free instance can sleep during inactivity, so the first request
  after an idle period can have substantially higher latency.

## [2.2.0] - 2026-07-19

### Added

- Added the enterprise layered repository structure:
  - `ai_core/` for the AI layer;
  - `backend/app/` for API, core, and services;
  - `frontend/src/`;
  - `infrastructure/`;
  - `docs/`.
- Added the GitHub Actions CI/CD pipeline covering linting, tests, Render
  deployment, and GitHub Pages deployment.
- Added the security audit workflow with weekly and push-triggered
  `pip-audit`, Bandit, and gitleaks checks.
- Added a release workflow that creates a GitHub Release and publishes the
  Docker image to GHCR from a version tag.
- Added Docker Compose for local development.
- Added optional Kubernetes manifests.
- Added Makefile commands for development, testing, linting, ingestion, and
  local orchestration.
- Added Dependabot, issue and pull-request templates, funding configuration,
  contribution guidance, and onboarding documentation.
- Added the architecture blueprint and dependency matrix under
  `docs/architecture/BLUEPRINT.md`.
- Added GDPR and EU AI Act documentation under `docs/regulatory/`.
- Expanded the automated suite to 31 backend, AI pipeline, and data-integrity
  tests.

### Changed

- Changed the application entry point from `uvicorn main:app` to
  `uvicorn backend.app.main:app`.
- Made the ChromaDB path configurable through `CHROMA_DB_PATH`.
- Updated `data/grants.json` so unverified entries are explicitly labeled and
  expired deadlines use `null`.

### Fixed

- Updated `sdk/client.py` so JWT-protected `/search` requests use `login()` and
  the `Authorization` header.
- Updated `web_scraper.py` so missing deadlines fall back to an empty string
  because ChromaDB metadata does not accept `None`.
- Added a timeout to HTTP calls in `api_loader.py`.
- Annotated Bandit B608 false positives for parameterized queries.
- Removed duplicate and incorrect entries from `.gitignore`.

## [2.1.0] - 2026-06

### Added

- Added the `/ai-answer` endpoint with RAG and Gemini generation in Bosnian
  and English.
- Added the `/grants`, `/grants/local`, and `/grants/urgent` REST endpoints.
- Added rate limiting of 30 requests per 60 seconds per IP.
- Added email validation and JWT authentication.
- Added graceful PostgreSQL-to-SQLite database fallback during startup.
- Added the production CORS allowlist.

## [2.0.0] - 2026-03

### Added

- Released the first production version based on FastAPI, ChromaDB, Gemini
  embeddings, and retrieval-augmented generation.
- Added the frontend chat, authentication, and investor pitch interfaces on
  GitHub Pages.
- Added Render deployment with automatic grant ingestion during startup.
  
