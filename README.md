# FinAssistBH

**AI-powered EU and domestic grant discovery for Bosnia and Herzegovina.**

Discover funding opportunities. Understand eligibility. Make informed decisions.

FinAssistBH helps businesses, startups, researchers and organisations find and understand funding opportunities relevant to Bosnia and Herzegovina. It combines structured grant data, hybrid retrieval and AI-assisted explanations, and every answer points back to its source.

Regional focus: Zenica-Doboj Canton and Tešanj. Primary market: Bosnia and Herzegovina.

[![CI/CD](https://img.shields.io/github/actions/workflow/status/dinohatibovic/EU_Funds_and_Grants_AI/ci-cd-pipeline.yml?branch=main&label=CI%2FCD)](https://github.com/dinohatibovic/EU_Funds_and_Grants_AI/actions)
[![Release](https://img.shields.io/github/v/release/dinohatibovic/EU_Funds_and_Grants_AI)](https://github.com/dinohatibovic/EU_Funds_and_Grants_AI/releases)
[![License: Proprietary](https://img.shields.io/badge/License-Proprietary-red.svg)](./LICENSE)

**Live:** [Web application](https://dinohatibovic.github.io/EU_Funds_and_Grants_AI/) ·
[Backend health](https://eu-funds-and-grants-ai.onrender.com/health) ·
[Pitch](https://dinohatibovic.github.io/EU_Funds_and_Grants_AI/pitch.html)

Live availability should be verified independently of this document. The Render free instance may sleep; the first request can take up to about 60 seconds.

## Vision

Accessing funding opportunities should not require navigating dozens of disconnected websites, interpreting complex eligibility rules or reviewing long documents by hand.

FinAssistBH gives users one place to:

- Discover relevant grant opportunities.
- Search in natural language (Bosnian or English).
- Understand funding requirements.
- Review deadlines and supporting information.
- Follow references to the original funding sources.

## Who it is for

| User | What they get today |
|---|---|
| SMEs, crafts, startups | Natural-language query → ranked grants with sources |
| Consultants | Fast search instead of manual portal browsing |
| Municipalities and development agencies | Local and cantonal calls alongside EU programmes |

BiH is an **EU candidate country, not a member state**. The platform does not blur that distinction.

## What it does now

```text
Query in Bosnian
  → hybrid search (BM25 + dense embeddings + RRF)
  → reranking
  → structured results with source URLs
  → AI answer grounded only in verified data
```

The AI must not invent deadlines, budgets, eligibility conditions or URLs. If a detail is not confirmed, the answer says so. The `next_expected` field is not an active deadline.

Under development, not yet in production: company-profile matching, deadline alerts, document preparation workflows and status tracking.

## Quick start

Requirements: Python 3.12 (pinned in `.python-version`; or Docker) and a [Gemini API key](https://aistudio.google.com/app/apikey).

```bash
git clone https://github.com/dinohatibovic/EU_Funds_and_Grants_AI.git
cd EU_Funds_and_Grants_AI
cp .env.example .env
# Fill in the values in .env. Never commit it.
make up          # backend :8000, frontend :3000
# or, without Docker:
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -c constraints.txt && make dev
```

Configuration lives in `.env`. The variables are listed in [`.env.example`](.env.example). Do not commit real credentials.

## Testing

```bash
make lint && make test && make ai-test
```

The full test suite is `python -m pytest -q`. Test counts change with the codebase, so check the latest CI run for the current number.

Prebuilt backend image:

```bash
docker pull ghcr.io/dinohatibovic/finassistbh-backend:2.2.1
```

## API

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /health` | none | status, git commit, vector store, database |
| `GET /grants` | none | list with filters |
| `GET /grants/local` | none | Zenica-Doboj and Tešanj |
| `GET /grants/urgent` | none | deadlines approaching |
| `POST /auth/register`, `POST /auth/login` | none | JWT |
| `POST /search` | JWT | hybrid search |
| `POST /ai-answer` | JWT | RAG answer (bs/en); free users: 3/day |
| `GET /me/usage` | JWT | remaining free AI answers today |
| `POST /demo/ai-answer` | none | 3 guest queries |
| `POST /ingest` | admin JWT | manual re-ingest |

Python client: [`sdk/client.py`](sdk/client.py).

## Grant sources

Priority: Općina Tešanj, ZDK, ZEDA, FMRPO, FBiH public calls, DEI BiH, Funding & Tenders / SEDIA, IPA, WBIF. TED is public procurement and is kept separate from the grant catalogue.

Each record should contain: title, amount if known, deadline or `null`, URL and a reliability level. An unknown deadline stays unknown.

## Limitations

- 30 grants: a production catalogue, not the whole EU funding space.
- Render free tier: cold starts; embeddings persist in PostgreSQL/pgvector.
- Rate limiting is in-memory, single worker (`WEB_CONCURRENCY=1`).
- Stripe subscriptions and SMTP alerts are not yet a production flow.
- AI answers are informational. They are not legal advice or an application to a fund.

Security findings are assessed against the deployed architecture. A dismissed advisory does not mean the underlying vulnerability has been fixed.

## Documentation

- [Architecture blueprint](docs/architecture/BLUEPRINT.md)
- [Onboarding](docs/onboarding.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

## License and commercial use

Proprietary. Viewing this repository is permitted for educational purposes. For commercial use, see [LICENSE](LICENSE).

| Plan | Price |
|---|---|
| Starter | €29 / month |
| Pro | €149 / month |
| Agency | €299 / month |
| Enterprise | €799 / month |

Prices should be verified and dated before publication.

## Contact

**Dino Hatibović**, Tešanj, Zenica-Doboj Canton, Bosnia and Herzegovina
holdin.genesis@gmail.com · [GitHub](https://github.com/dinohatibovic) · [LinkedIn](https://linkedin.com/in/dinohatibovic)

Copyright © 2026 Dino Hatibović. All rights reserved.
