# Secondo collaudo

Correzioni: autenticazione con segreto già configurato o derivazione HMAC dal token esistente; nessun nuovo segreto configurato. Replay journal per update autenticati, blocco locale, comandi sconosciuti ignorati, errori webhook/pubblicatore senza dettagli sensibili. Il journal riserva prima dell'azione: possibile perdita di un update in caso di arresto, non replay automatico. Richiede singolo worker e registrazione Telegram coordinata. Il helper register_webhook.py non va eseguito durante i test.

Scadenze serializzate col pubblicatore, main-only, timestamp legacy normalizzati; nessuna modifica agli invii incerti. Il gruppo concurrency GitHub può sostituire un job in attesa, non quello in esecuzione. Link diretti non scaricano HTML, short link risolti solo tramite redirect ammessi; titolo manuale quando necessario. Controlli di identità e titolo più severi.

Restano bloccanti per rilascio: accesso Render Sottocosto, verifica reali credenziali/backup, fonte autorizzata immagini/prezzi, compatibilità servizi live, migrazione coordinata e dati legacy. I test simulati non attestano questi requisiti. Nessun deploy/merge.
