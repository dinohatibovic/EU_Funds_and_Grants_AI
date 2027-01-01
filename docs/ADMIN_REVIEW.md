# Admin pregled i notifikacije

Stranica `frontend/src/admin.html` prikazuje **Nacrti za provjeru**:
pozive sa `verification_status` `pending` ili `pending_review` i
`lifecycle_status` `draft` dok čekaju ljudski pregled.
Administrator iz `ADMIN_EMAILS` može urediti polja, odobriti ili odbiti nacrt.
Grupne akcije: odaberi sve, filter po izvoru/sektoru/roku, **Odobri odabrane**
i **Odbij odabrane**.
Samo odobreni pozivi postaju vidljivi na `pozivi.html` i u AI asistentu.

Dnevni workflow `url-monitor.yml` nakon detekcije izmjena pokreće
`infrastructure/scripts/draft_calls.py`. Ako nedostaju `DATABASE_URL` ili
`GEMINI_API_KEY`, korak se preskače i workflow izlazi uspješno.

Ako posjetilac nije prijavljen, stranica nudi dugme **Prijava** koje vodi na
`auth.html?next=admin.html`. Nakon uspješne prijave korisnik se vraća na
admin stranicu. Ako nalog nije u `ADMIN_EMAILS`, prikazuje se poruka i
dugme **Odjava**.

Klijentski profil (`djelatnost`, `općina`, `veličina firme`) koristi se za
obavijesti o novim odobrenim pozivima i podsjetnike 7 i 2 dana prije roka.

Ako `EMAIL_PROVIDER` nije postavljen, slanje se samo loguje.

```bash
PYTHONPATH=. python infrastructure/scripts/send_reminders.py
```
