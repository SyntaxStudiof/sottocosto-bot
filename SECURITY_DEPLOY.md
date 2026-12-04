# Rilascio sicurezza e webhook

Riutilizzare TELEGRAM_WEBHOOK_SECRET se già configurato. Se non esiste, il codice deriva un valore HMAC dal TELEGRAM_BOT_TOKEN esistente con separazione di dominio: nessuna nuova variabile segreta da creare. Non stampare il valore. Telegram deve comunque registrare lo stesso valore con setWebhook, sull'URL HTTPS esistente, senza drop_pending_updates, max_connections=1. Il helper register_webhook.py è da eseguire esclusivamente durante un rilascio coordinato, non è stato eseguito. Un segreto configurato non valido non permette l'accesso.

Render deve usare una sola istanza con un solo worker, ad esempio gunicorn --workers 1 --threads 1 --timeout 120 webhook_app:app. Verificare l'effettiva configurazione e il comportamento in fase di deploy. Il lock locale e il journal Config limitano replay entro due giorni, non offrono CAS distribuito. Un update riservato prima di un arresto non viene riapplicato; verificare e riprendere manualmente. Il journal non cancella gli ID ancora protetti per far spazio: restituisce 503 se pieno. Non esporre i token nei log.

Il ping / è ora solo health check. Prima del rilascio verificare ID proprietario, fonte autorizzata, backup, workflow e test di integrazione. Non distribuire senza accesso a Render Sottocosto e verifica del webhook. Test: python qa_offline.py.
