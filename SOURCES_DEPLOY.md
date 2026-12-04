# Fase 10 - fonti indipendenti

Amazon Creators API: https://programma-affiliazione.amazon.it/creatorsapi/docs/en-us/introduction
Registrazione: https://programma-affiliazione.amazon.it/creatorsapi/docs/en-us/onboarding/register-for-creators-api
Politiche: https://programma-affiliazione.amazon.it/help/operating/policies

Non è stata collegata alcuna API o feed live. Non è stato verificato l'accesso dell'account Amazon né il diritto di usare contenuti su Telegram. Il bot non crea, acquisisce o aggiorna autonomamente i dati esterni: importa dati freschi forniti da un operatore o da un sistema autorizzato. La licenza deve consentire memorizzazione, elaborazione e uso su questo canale, incluse eventuali copie in chat e nello storico. Il flag authorized non dimostra una licenza.

Nel Config esistente, un sistema autorizzato può fornire source_offer_<id> con JSON: asin (Amazon IT), marketplace "IT", title, price, reference, checked_at, expires_at, source, permission_ref e authorized booleano true. Timestamp con fuso; durata massima 6 ore, soglia di sconto esistente. Nessun esempio reale o chiave segreta inseriti. Non inserire contenuti Creators API senza verificare specificamente le condizioni di utilizzo e conservazione. Il dato non viene passato all'AI.

Menu Fonti offerte: importazione indipendente disattivata per default; canali terzi attivi per default. Pausa monitor globale vale per entrambi. Il monitor legge il feed esistente e propone fino a 10 offerte per scansione, senza approvazione automatica; il proprietario riconferma prezzi e completa immagine autorizzata. Scadenza della fonte limita la durata del record in coda. In caso di invio incerto, marker reserved: non ritentare alla cieca. La schermata mostra riserve per record ancora validi. Gli indici restano nel Config; predisporre una politica di archiviazione conforme ai diritti prima di usare dati reali. Le proposte sono deduplicate contro storico e recenti, non una transazione distribuita.

Non distribuire ancora. Verificare accesso effettivo alla fonte, licenza Telegram, credenziale webhook esistente, test integrati, gestione concorrenza e migrazione coordinata. Nessun nuovo abbonamento o segreto.

Test offline: python -m unittest discover -s tests -v.
