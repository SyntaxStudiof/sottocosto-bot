# Sottocosto - piano di rilascio coordinato

Stato verificato l'8 dicembre 2026: Render sottocosto-bot, workspace Syntax Studio, piano Free, una istanza, gunicorn webhook_app:app, main con autoDeploy attivo. Deploy live cb016fac54e9a81d24d15f0c905499033a05c307. Branch di sviluppo af789849081768b083ffa5c9784ad96c96b06e89 prima del preflight; 92 test offline superati. Il ping HEAD / di UptimeRobot attiva ancora il vecchio publisher.

## Gate 1 - preflight in sola lettura

Il workflow dedicato sul branch di sviluppo usa soltanto i segreti GitHub esistenti. Verifica presenza, Telegram getMe/getChat/getChatMember/getWebhookInfo e intestazioni Google Sheets con scope readonly. Non esporta dati, valori, ID o log grezzi, non invia messaggi e non registra webhook. I check non provano che i valori Render siano uguali a GitHub; non dimostrano permessi di scrittura, funzionamento live Groq/Telethon o disponibilità fonte immagini. Non abilitare su main o PR. Disabilitare o rimuovere il preflight dopo la validazione definitiva.

## Gate 2 - preparazione ambiente e backup

- Conservare il commit live e identificativo deploy dep-dabc5j6q1p3s73fmltdg. Il backup codice può essere un branch dedicato sul commit attuale; non include dati/credenziali.
- Backup completo del foglio originale (Foglio1 e Config, tutte le schede e storico) in archivio privato controllato dal titolare. Non caricare dati o credenziali in artifact del repository pubblico. Verificare apertura e completezza, non soltanto il nome. Nessun backup dati effettuato da questo documento.
- Render: le sette chiavi dirette esistenti vanno preservate. TELEGRAM_OWNER_CHAT_ID non rilevato; recuperare il valore dal titolare o dalla configurazione originale in modo privato (GitHub non mostra il valore del secret). Impostarlo senza deploy soltanto dopo verifica. Non sostituirlo con l'ID canale. Verificare eventuali env group.
- TELEGRAM_WEBHOOK_SECRET non rilevato direttamente: se non presente in gruppi, riutilizzare HMAC derivato dal token esistente come da webhook_guard.py. Il segreto non deve comparire in chat, repository o log. Render e GitHub devono usare lo stesso token. getWebhookInfo non rivela il segreto già registrato.
- Impostare start command gunicorn --workers 1 --threads 1 --timeout 120 --bind 0.0.0.0:$PORT webhook_app:app (verificare comando compatibile sul servizio). Conservare piano Free, nessuna nuova risorsa. Health check / solo dopo separazione del publisher. Il connettore non offre modifica diretta del comando di avvio: usare dashboard se necessario.
- Fonte immagini e prezzi autorizzata: verifica licenza, disponibilità e scadenza. Senza fonte non si può promettere auto-approvazione; lasciare importatore indipendente disattivo e verificare flusso manuale. Rilascio con funzioni limitate richiede scelta esplicita.

## Gate 3 - finestra coordinata, solo dopo approvazione

1. Verificare stato main, branch QA, test e deploy live. Disattivare auto-deploy Render temporaneamente; sospendere workflow monitor/pubblica/scaduti e ping UptimeRobot o servizio vecchio per evitare invii e scritture concorrenti. Attendere conclusione dei job in corso. Ripetere backup privato a sistema fermo.
2. Salvare configurazione Render preservando chiavi. Registrare webhook sullo stesso URL con segreto derivato o esistente, max_connections=1 e drop_pending_updates=false, usando helper in ambiente fidato con credenziali già configurate. Non eseguire prima della finestra. Coordinare con deploy per limitare indisponibilità amministrativa.
3. Aggiornare main al commit approvato; distribuire esattamente quel commit (se auto-deploy disattivato, avviare una sola volta). Verificare stato live, health senza scritture, webhook rifiuta richieste non autenticate, /start e /statistiche nella chat privata, coda e schema. Non usare offerte reali per il test di pubblicazione.
4. Riattivare solo le automazioni previste e auto-deploy secondo scelta del titolare. Prima pubblicazione controllata; log senza credenziali, stato IN_PUBBLICAZIONE da verificare senza retry cieco. Ripristinare UptimeRobot come controllo senza effetti collaterali.
5. Se fallisce, non riattivare il vecchio publisher automaticamente. Ripristinare commit/config compatibile e coordinare webhook senza riaprire accessi non autenticati; i messaggi e le scritture già avvenute non vengono annullati dal rollback. Non ripristinare il foglio alla cieca.

Nessuna modifica a produzione, credenziali, Render o Telegram è autorizzata dal semplice preflight. Nessun nuovo abbonamento.
