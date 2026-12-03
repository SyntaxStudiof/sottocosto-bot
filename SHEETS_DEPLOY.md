# Fase 2 - Google Sheets

- Nessuna nuova variabile d'ambiente, nessun cambio al formato delle colonne o al foglio attivo.
- Cache breve per lettura Config completa, riuso worksheet, scritture batch, retry 429 con backoff.
- Le cancellazioni Config svuotano il valore e mantengono la riga. Non ordinare, inserire o eliminare righe Config mentre il bot è attivo. Prima di distribuire, verificare che Config non contenga chiavi duplicate e che Foglio1 abbia tutte le intestazioni previste.
- Distribuire monitor e servizio web insieme per evitare che la vecchia versione sposti le righe Config. Salvare una copia del foglio prima del rilascio.
- Il monitor segnala errore al workflow se una scansione è incompleta, conserva il cursore dell'ultimo messaggio completato e riprende in ordine cronologico (fino a 100 per canale, 20 al primo avvio, scarta messaggi oltre 24 ore).
- Non è ancora una transazione distribuita: possibili gare tra processi o esito ambiguo di una richiesta di rete rimangono da affrontare nella fase anti-duplicati/pubblicazione.
- Test offline: python -m unittest discover -s tests -v. Non avviare test_immagine.py per questi test.
