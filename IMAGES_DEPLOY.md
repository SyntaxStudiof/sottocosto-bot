# Fase 3 - immagini

Il dominio di una foto non prova la licenza d'uso. Non estrarre automaticamente immagini dall'HTML o dalle risposte AI. Il percorso storico di estrazione titolo/prezzo resta da revisionare in fase 4.

## Fonte autorizzata opzionale
Nel foglio Config esistente, una voce authorized_image_<ASIN> può contenere un oggetto JSON con asin, authorized (booleano true), source (riferimento all'autorizzazione), url (CDN consentito), checked_at ed expires_at (ISO 8601 con fuso, intervallo massimo 24 ore). Non inserire dati senza avere verificato autorizzazione, prodotto e canale di distribuzione. Non sono state create voci reali. Il catalogo è un adattatore, non un servizio di reperimento. Non ci sono nuove credenziali. Il bot conserva l'URL senza riscriverlo.

## Recupero manuale
Le offerte senza foto restano proposte. Approva apre un flusso di completamento mantenendo titolo/prezzi noti; prezzi vecchi o mancanti vanno riconfermati. Il proprietario può fornire un link autorizzato, usare /annulla per uscire o /riprova per riprendere. L'immagine resta obbligatoria. Non si aggiungono immagini generiche o da terzi.

Prima del rilascio, verificare l'autorizzazione all'uso su Telegram (anche il comportamento di memorizzazione di sendPhoto), le immagini già in coda, la freschezza dei dati e la disponibilità effettiva di una fonte autorizzata. Se il catalogo è vuoto, l'auto-approvazione non può completare le offerte con immagini. Non distribuire senza valutare questa conseguenza operativa. Fonte ufficiale: https://programma-affiliazione.amazon.it/help/operating/policies ; https://affiliate-program.amazon.com/creatorsapi/docs/ .

Test offline: python -m unittest discover -s tests -v.
