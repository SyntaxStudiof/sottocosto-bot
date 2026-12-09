# Sottocosto - piano di rilascio coordinato

Stato verificato l'8 dicembre 2026: Render sottocosto-bot, workspace Syntax Studio, piano Free, una istanza, gunicorn webhook_app:app, main con autoDeploy attivo. Deploy live cb016fac54e9a81d24d15f0c905499033a05c307. Branch di sviluppo af789849081768b083ffa5c9784ad96c96b06e89 prima del preflight; 92 test offline superati. Il ping HEAD / di UptimeRobot attiva ancora il vecchio publisher.

## Gate 1 - preflight in sola lettura

Il workflow dedicato sul branch di sviluppo usa soltanto i segreti GitHub esistenti. Verifica presenza, Telegram getMe/getChat/getChatMember/getWebhookInfo e intestazioni Google Sheets con scope readonly. Non esporta dati, valori, ID o log grezzi, non invia messaggi e non registra webhook. I check non provano che i valori Render siano uguali a GitHub; non dimostrano permessi di scrittura, funzionamento live Groq/Telethon o disponibilità fonte immagini. Non abilitare su main o PR. Disabilitare o rimuovere il preflight dopo la validazione definitiva.

## Gate 2 - preparazione ambiente e backup

- Conservare il commit live e identificativo deploy dep-dabc5j6q1p3s73fmltdg. Il backup codice può essere un branch dedicato sul commit attuale; non include dati/credenziali.
- Backup completo del foglio originale (Foglio1 e Config, tutte le schede e storico) in archivio privato controllato dal titolare. Non caricare dati o credenziali in artifact del repository pubblico. Verificare apertura e completezza, non soltanto il nome. Nessun backup dati effettuato da questo documento.
- Render: le sette chiavi dirette esistenti vanno preservate. TELEGRAM_OWNER_CHAT_ID non rilevato; recuperare il valore dal titolare o dalla configurazione originale in modo privato (GitHub non mostra il valore del secret). Impostarlo senza deploy soltanto dopo verifica. Non sostituirlo con l'ID canale. Verificare eventuali env group.
- TELEGRAM_WEBHOOK_SECRET non rilevato direttamente: se non presente in gruppi, riutilizzare HMAC derivato dal token esistente come da webhook_guard.py. Il segreto non deve comparire in chat, repository o log. Render e GitHub devono usare lo stesso token. getWebhookInfo non rivela il segreto già registrato.
- Il branch di sviluppo contiene gunicorn.conf.py, caricato dal comando esistente gunicorn webhook_app:app. Impone un worker sync, un thread e timeout 120s; il test verifica i default Render documentati. Verificare l'assenza di override effettivi a rilascio; conservare il piano Free. Nessun cambiamento Render necessario per questa configurazione se il comando e i default restano quelli rilevati. Health check / solo dopo separazione del publisher.
- Fonte immagini e prezzi autorizzata: verifica licenza, disponibilità e scadenza. Senza fonte non si può promettere auto-approvazione; lasciare importatore indipendente disattivo e verificare flusso manuale. Rilascio con funzioni limitate richiede scelta esplicita.

## Gate 3 - finestra coordinata, solo dopo approvazione

1. Verificare stato main, branch QA, test e deploy live. Disattivare auto-deploy Render temporaneamente; sospendere workflow monitor/pubblica/scaduti e ping UptimeRobot o servizio vecchio per evitare invii e scritture concorrenti. Attendere conclusione dei job in corso. Ripetere backup privato a sistema fermo.
2. Salvare configurazione Render preservando chiavi. Registrare webhook sullo stesso URL con segreto derivato o esistente, max_connections=1 e drop_pending_updates=false, usando helper in ambiente fidato con credenziali già configurate. Non eseguire prima della finestra. Coordinare con deploy per limitare indisponibilità amministrativa.
3. Aggiornare main al commit approvato; distribuire esattamente quel commit (se auto-deploy disattivato, avviare una sola volta). Verificare stato live, health senza scritture, webhook rifiuta richieste non autenticate, /start e /statistiche nella chat privata, coda e schema. Non usare offerte reali per il test di pubblicazione.
4. Riattivare solo le automazioni previste e auto-deploy secondo scelta del titolare. Prima pubblicazione controllata; log senza credenziali, stato IN_PUBBLICAZIONE da verificare senza retry cieco. Ripristinare UptimeRobot come controllo senza effetti collaterali.
5. Se fallisce, non riattivare il vecchio publisher automaticamente. Ripristinare commit/config compatibile e coordinare webhook senza riaprire accessi non autenticati; i messaggi e le scritture già avvenute non vengono annullati dal rollback. Non ripristinare il foglio alla cieca.

Nessuna modifica a produzione, credenziali, Render o Telegram è autorizzata dal semplice preflight. Nessun nuovo abbonamento.

## Aggiornamento preparazione ambiente

Backup del codice verificato sul branch backup/production-before-hardening-2026-12-08. Preflight reale run 48119002983 con zero errori bloccanti, owner ID già presente in GitHub e chat privata valida, URL Render corretto, zero update pendenti al momento del controllo. Da coordinare max_connections=1. I valori dei segreti non sono stati esportati. Non è stato creato un backup dei dati: occorre accesso a Google Drive del titolare oppure una copia privata effettuata dal titolare. Non esportare il foglio tramite log, artifact pubblico o chat non autorizzata. Nessuna modifica al servizio Render.

## Controllo backup e ultimo blocco

Copia nativa privata Drive completata e verificata tramite confronto dei valori/formule di tutte le righe delle due schede. Nessun dato o ID Drive viene riportato nel repository. Il preflight confronta l'impronta del foglio live con quella della fonte del backup. Ripetere backup in finestra di rilascio se i dati cambiano. Nessuna fonte autorizzata immagini/prezzi attiva al controllo; non promettere automazione fino a collegamento autorizzato. Il connettore GitHub non consente di leggere il valore TELEGRAM_OWNER_CHAT_ID; il proprietario deve fornire l'ID numerico della propria chat o inserirlo in Render. Non utilizzare l'ID del canale o valori ipotizzati. Nessuna registrazione webhook o modifica Render effettuata.

## Stage 1 - attivazione automatica predisposta

ID amministratore salvato su Render senza deploy, otto chiavi dirette confermate. Backup privato verificato confrontando 10.551 righe, nessuna differenza; preflight ha confermato che il foglio live corrisponde alla fonte del backup. Nessun dato o ID viene registrato qui.

Il primo rilascio proposto è manuale/sicurezza: i tre workflow operativi monitor, pubblicazione e scadenze sono esplicitamente disabilitati nel branch di sviluppo (job if false). Il workflow release-stage1 parte soltanto al push su main che aggiunge la sua configurazione; aspetta la risposta autenticata della nuova versione Render, verifica corrispondenza di token derivato, owner, sheet ID e channel tramite HMAC e rifiuto di webhook non autenticati. Solo allora registra il webhook esistente con max_connections=1, senza scartare aggiornamenti, e rilegge la configurazione. Non registra se le verifiche falliscono. Il job non pubblica né invia messaggi. Non è un test di uguaglianza dei valori delle credenziali Google, né di effettiva consegna Telegram: /start e /statistiche vanno ancora verificati dopo deploy. Il workflow può esaurire il tempo massimo; in tal caso niente conferma e diagnosi prima di ripetere. Nessun token stampato.

Prima del push su main: conferma esplicita del rilascio limitato (automazione Amazon non ancora disponibile), verificare che i job precedenti siano terminati e aggiornare backup se necessario. Il deploy automatico Render resta attivo; non invocare trigger_deploy dopo il push. Il vecchio health endpoint può ancora pubblicare durante la transizione: verificare coda vuota e assenza di operazioni concorrenti. La nuova versione non pubblica su health. Dopo il rilascio verificare deploy live, log, autenticazione e comandi privati. Per riattivare i tre workflow occorre una modifica deliberata al codice e successivo collaudo, non basta un toggle Telegram. Non consentire pubblicazioni automatiche senza fonte autorizzata.

## Attivazione manuale: identificativi canale

Al primo deploy in produzione l'attivazione si è fermata (HTTP 409), al secondo la diagnostica autenticata ha confermato token, owner e sheet coincidenti, ma differenza letterale del channel. La versione v2 risolve gli identificativi tramite getChat per confrontare il canale canonico senza esporre dati. Il controllo del canale rimane informativo nella sola fase 1: Render non pubblica e tutti e tre i workflow operativi sono disabilitati. Se i canali differiscono o non sono verificabili, la pubblicazione resta bloccata e non si modifica nessun identificativo. Token, amministratore, foglio, URL webhook e rifiuto richieste non autenticate restano condizioni obbligatorie. La nuova versione è riconosciuta da un marker distinto. Non riattivare la pubblicazione senza verifica esplicita del canale e delle fonti.

## Correzione menu fase 1

Il comando reale /start è stato verificato dall'amministratore e nei log Render. Il menu precedente mostrava preferenze interne anziché stato del deployment. MANUAL_STAGE rende esplicita la modalità, nasconde i controlli di riattivazione e rifiuta callback dei vecchi pulsanti senza scritture. I workflow restano disabilitati; nessuna nuova registrazione webhook richiesta per questo aggiornamento. Vedi AMAZON_SOURCE_GATE.md per le condizioni di fase 2.

## Modalità provvisoria pre-Creators API

Archivio editoriale privato /bozza e /bozze, con data pianificata, dedup per ASIN e anteprima senza immagini, prezzi o disponibilità. Nessun nuovo servizio, token, tab o colonna; record separati da pubblicazione nel Config esistente. Disattivata anteprima URL nei messaggi del bot per evitare immagini automatiche. Non è pubblicazione programmata attiva: occorrono destinazione autorizzata e verifica delle regole. Nessun cambio al webhook e alle automazioni operative.

## Ricerca limitata da canali autorizzati

Nuovo workflow separato con gate di autorizzazione individuale, identità canonica, checkpoint e archivio ASIN limitato. Non riattiva il monitor legacy e non consente pubblicazione, copia di contenuti o uso di AI sui messaggi. Nessuna autorizzazione concreta disponibile: la configurazione resta vuota finché verificata. Vedi AMAZON_SOURCE_GATE.md.

## Pilota ricerca pubblica minima

Il monitor limitato permette ora la sola identificazione da canali pubblici selezionati dal titolare, senza dichiarare autorizzazioni non verificate. Protezioni contenuti, identità canonica, limite, sospensione e divieto di copia/AI restano. I job commerciali sono ancora disabilitati. Vedi AMAZON_SOURCE_GATE.md per limiti e condizioni.

## Anteprime dei candidati (8 dicembre 2026)

/prepara e Fonti offerte > Prodotti individuati mostrano schede derivate dagli ASIN correnti e dai riscontri indipendenti di review_catalog.json. Catalogo iniziale compilato da ricerca web puntuale, non è un feed aggiornato automaticamente, non dimostra il prezzo o la disponibilità attuale né garantisce la variante; i record scadono dopo 30 giorni. Descrizioni originali, link neutri, nessuna foto. Mancando il riscontro non viene inventato alcun testo. Nessuna scrittura nel foglio prodotti, nessuna pubblicazione, nessuna nuova chiave. Per rendere automatica anche la ricerca delle caratteristiche occorre una fonte dati lecita e accessibile dal bot. Il workflow discovery rimane quello del pilota precedente; publisher disabilitato.

## Consolidamento preparazione automatica (9 dicembre 2026)

La scansione notturna ha salvato 30 candidati (26 iniziali + 4); 7 fonti note, nessuna offerta con dati commerciali autorizzati, nessuna immagine autorizzata. Il nuovo adapter open_catalog.py consulta il servizio SPARQL Wikidata (https://www.wikidata.org/wiki/Wikidata:Data_access, proprietà P5749) su un solo batch di massimo 30 ASIN ignoti per giorno UTC, senza credenziali aggiuntive, con User-Agent identificabile, timeout, nessun retry, cache di 7 giorni. Un match richiede una sola entità e un'etichetta non ambigua; la copertura non è garantita. Nessuna foto, prezzo, disponibilità o dato copiato dai canali. La schermata privata distingue riscontri preliminari e match CC0. Il promemoria mattutino include ora lo stato dei candidati senza link o pubblicazioni. Gli aggiornamenti usano lo stesso foglio e workflow di ricerca. 

Gate commerciale: https://programma-affiliazione.amazon.it/help/operating/linking limita prezzi/disponibilità; https://programma-affiliazione.amazon.it/help/node/topic/G8TW5AE9XL2VX9VM non include Telegram fra i social ammessi alla candidatura. https://telegram.org/tos/content-licensing limita l'accesso al contenuto di terzi e l'uso AI. Creators API non disponibile all'account prima dell'accettazione definitiva. Non si sostituisce la fonte ufficiale dei prezzi con un dato non autorizzato. I workflow commerciali restano disabilitati; il collaudo del flusso privato non equivale alla monetizzazione automatica. Nessun nuovo servizio a pagamento, nessuna iscrizione o chiave. Il servizio pubblico Wikidata può limitare/rifiutare richieste. Non presentare un risultato senza riscontro come offerta pubblicabile.

## Priorità freschezza (9 dicembre 2026)

Scansione programmata ogni 30 minuti, massimo 10 messaggi per canale, newest-first, filtro data effettiva del messaggio di 45 minuti, nessun recupero arretrati. I candidati scadono 45 minuti dopo la pubblicazione e sono mostrati dal più recente. I vecchi record privi di data del messaggio vengono esclusi (non vengono riclassificati come freschi), pur mantenendo deduplica recente. Registro separato degli ASIN per 48 ore, massimo 400 (limite di memoria); coda massimo 100, più recenti prioritari. Rimangono possibili ritardi GitHub e offerte perse in caso di picchi, link abbreviati oltre il budget o interruzioni. Frequenza scelta per bilanciare freschezza e quota gratuita, non garanzia di budget GitHub. Ricerca limitata agli identificativi, senza riutilizzare testi, prezzi e immagini; pubblicazione commerciale non riattivata. Nessun sito o nuovo abbonamento.

## Espansione controllata delle fonti (9 dicembre 2026)

Aggiunti sette canali candidati (14 complessivi), individuati nelle anteprime pubbliche https://t.me/s/scontiamolo, https://t.me/s/scontiofferteita, https://t.me/s/tecnofferte, https://t.me/s/amazontechoffers, https://t.me/s/offertepuntotech, https://t.me/s/giutech, https://t.me/s/offerteamazonsconti. Verifica operativa via Telethon già configurato: identità pubblica, nessuna protezione/restrizione, finestra 45 minuti, dedup globale. Log aggregati per fonte senza testi o URL, distinguono fonte raggiungibile, messaggi freschi, nuovi ASIN e duplicati. Frequenza 30 minuti invariata, limite 10 messaggi per fonte, nessuna apertura di nuovi redirect non autorizzati. Più fonti aumentano le richieste e possono ridurre la copertura durante picchi o rate limit; non si modificano le quote e non si attivano nuove spese o pubblicazioni commerciali. Le anteprime web da sole non confermano l'attività di oggi. Raggiungibilità non implica autorizzazione commerciale.

Esito reale run 48291466714: 13 fonti accessibili su 14, 28 messaggi esaminati, 15 nuovi ASIN, 1 fonte respinta. scontiamolo 10, tecnofferte 3, giutech 2; offertepuntotech 1 messaggio fresco, 0 ASIN. Rimossi scontiofferteita (controllo identità/protezione non superato), amazontechoffers (ultimo messaggio circa 367 giorni prima), offerteamazonsconti (ultimo messaggio circa 1797 giorni prima). 11 fonti finali, tutte raggiunte con successo nel primo run. Nessuna inferenza di autorizzazione commerciale.

## Deduplicazione globale rafforzata

ASIN canonico indipendente da fonte, titolo e tag affiliato. Registro condiviso per 48 ore con capacità 800, compatibile con il registro precedente; quando pieno non elimina identificativi ancora validi e rinuncia a nuovi candidati fino alla scadenza. Contatore capacity_skips. Il publisher verifica tutti gli ASIN/prezzi già pubblicati nello storico, comprese righe SCADUTO con timestamp di pubblicazione; lo stesso ASIN/prezzo è escluso anche dopo 48 ore, un miglioramento recente deve essere almeno 1 EUR e 5%, invii incerti bloccano tutti i prezzi. Seconda verifica fresca della riga, identità, prezzo, contenuto, scadenza, pausa e storico prima dell'invio. Non modifica offerte già registrate, non riattiva il publisher. Vincoli: ASIN diversi per varianti, storico incompleto o modifiche manuali concorrenti al foglio possono limitare la garanzia; evitare modifiche strutturali concorrenti. Nessun costo aggiuntivo.
