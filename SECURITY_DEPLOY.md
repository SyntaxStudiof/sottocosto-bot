# Fase 1 - rilascio sicurezza

Non unire o distribuire prima di avere preparato il segreto del webhook.
1. Generare localmente un valore casuale URL-safe di almeno 32 byte (ad esempio con secrets.token_urlsafe(32)). Non pubblicarlo nel repository o nei log.
2. Configurare TELEGRAM_WEBHOOK_SECRET nelle variabili d'ambiente del servizio Render. Verificare che TELEGRAM_OWNER_CHAT_ID sia l'ID numerico della chat privata del proprietario, uguale all'ID utente.
3. Coordinare il deploy con la registrazione del webhook Telegram usando setWebhook, lo stesso URL HTTPS attuale e il parametro secret_token uguale a TELEGRAM_WEBHOOK_SECRET. Non modificare la coda né usare drop_pending_updates.
4. Verificare che /start, aggiunta, coda e callback del proprietario funzionino e che richieste non autenticate siano respinte. Testare con dati di prova, senza pubblicare offerte reali.
5. In caso di rollback, ripristinare insieme configurazione webhook e versione applicativa; evitare di riaprire accessi non autenticati.

Scelta: limitare link prodotto ad Amazon.it e short link amzn.to/amzn.eu con destinazione Amazon.it; immagini ai CDN esistenti via HTTPS. I link esteri non vengono accettati. Non sono state modificate le regole commerciali, la frequenza di pubblicazione o le fonti.

Il ping pubblico / conserva il comportamento di produzione esistente. Separare health check e scheduler nella fase dedicata alla pubblicazione.

Test offline: python -m unittest discover -s tests -v
