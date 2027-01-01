# Ingestion i AI ekstrakcija

Novi i izmijenjeni pozivi iz monitora ne idu korisnicima. Pipeline ih sprema
kao `pending_review`.

## Tok

1. `url_monitor.py` detektuje nove i izmijenjene pozive (hash sadržaja, RSS/sitemap gdje postoji). Lista izvora je `data/monitor_urls.json`; isključeni izvori se ne dohvaćaju.
2. `ingest_calls.py` preuzima HTML/PDF/DOCX.
3. Dokument se sprema lokalno ili u Supabase Storage.
4. Tekst se vadi pdfplumberom, Gemini PDF čitanjem ako je dostupno, ili Tesseract OCR fallbackom.
5. Klasifikacija: funding vs noise, grant vs credit.
6. Svako polje mora imati citat: dokument, stranica, quoted text, confidence.
7. Embedding dedup spaja isti poziv s više stranica u jedan zapis s više izvora.
8. RAG koristi odobrene chunkove s brojem stranice kad postoje.

## Cost guard

- `INGEST_MAX_DOCS_PER_RUN` (default 20)
- `INGEST_MAX_TOKENS_PER_RUN` (default 200000)

## Pokretanje

```bash
PYTHONPATH=. python infrastructure/scripts/url_monitor.py --report-json /tmp/url-monitor-report.json
PYTHONPATH=. python infrastructure/scripts/ingest_calls.py --report-json /tmp/url-monitor-report.json
```
