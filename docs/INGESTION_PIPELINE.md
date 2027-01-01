# Ingestion i AI ekstrakcija

Novi i izmijenjeni pozivi iz monitora ne idu korisnicima. Pipeline ih sprema
kao `pending_review`.

## Tok

1. `url_monitor.py` detektuje nove i izmijenjene pozive (hash sadržaja, RSS/sitemap gdje postoji). Lista izvora je `data/monitor_urls.json`; isključeni izvori se ne dohvaćaju.
2. `draft_calls.py` dohvaća izmijenjene službene stranice, izvlači polja Gemini modelom i sprema nacrte (`pending` / `draft`). Korisnici ih ne vide dok ih administrator ne odobri.
   `harvest_calls.py` prolazi listing stranice iz reda čekanja i, ako je uključeno, SEDIA portal.
   SEDIA upit je sužen na otvorene/forthcoming grant teme iz BiH-relevantnih programa.
   Ako se dosegne limit stranica, harvest sprema kursor i nastavlja sljedeći put.
   Workflow `harvest-calls.yml` radi na ručni dispatch, na izmjenu `data/harvest_trigger.txt`
   i dnevno u 05:30 UTC. Ako red još ima pending stavke i `chain_runs` nije 0,
   isti workflow se ponovo pokreće s manjim brojačem lanca.
   Nacrt se pravi samo za stvarni otvoreni poziv s originalnim URL-om.
   Postojeći junk nacrti: `python infrastructure/scripts/reject_junk_drafts.py` (dry-run), zatim `--apply`.
3. `ingest_calls.py` preuzima HTML/PDF/DOCX.
4. Dokument se sprema lokalno ili u Supabase Storage.
5. Tekst se vadi pdfplumberom, Gemini PDF čitanjem ako je dostupno, ili Tesseract OCR fallbackom.
6. Klasifikacija: funding vs noise, grant vs credit.
7. Svako polje mora imati citat: dokument, stranica, quoted text, confidence.
8. Embedding dedup spaja isti poziv s više stranica u jedan zapis s više izvora.
9. RAG koristi odobrene chunkove s brojem stranice kad postoje.

## Cost guard

- `INGEST_MAX_DOCS_PER_RUN` (default 20)
- `INGEST_MAX_TOKENS_PER_RUN` (default 200000)

## Pokretanje

```bash
PYTHONPATH=. python infrastructure/scripts/url_monitor.py --report-json /tmp/url-monitor-report.json
PYTHONPATH=. python infrastructure/scripts/draft_calls.py --report-json /tmp/url-monitor-report.json
PYTHONPATH=. python infrastructure/scripts/harvest_calls.py --report-json /tmp/harvest-report.json
PYTHONPATH=. python infrastructure/scripts/reject_junk_drafts.py
PYTHONPATH=. python infrastructure/scripts/ingest_calls.py --report-json /tmp/url-monitor-report.json
```
