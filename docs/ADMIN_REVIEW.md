# Admin pregled i notifikacije

Stranica `frontend/src/admin.html` prikazuje pozive sa statusom `pending_review`.
Administrator iz `ADMIN_EMAILS` može urediti polja, odobriti ili odbaciti poziv.
Samo odobreni pozivi postaju vidljivi korisnicima.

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
