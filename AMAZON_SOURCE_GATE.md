# Fonti Amazon - condizioni di attivazione (8 dicembre 2026)

La fase 1 resta manuale. Nessuna nuova chiave, abbonamento, scraping, richiesta API reale o fonte non autorizzata attivata.

- Documentazione ufficiale Creators API: https://affiliate-program.amazon.com/creatorsapi/docs/
- Registrazione: https://affiliate-program.amazon.com/creatorsapi/docs/en-us/onboarding/register-for-creators-api
- Licenza: https://affiliate-program.amazon.com/help/operating/policies

Creators API richiede account Associates approvato per il marketplace, requisiti di vendite qualificate (la documentazione indica 10 nei precedenti 30 giorni), registrazione e credenziali dedicate. L'accesso dell'account italiano non è stato verificato. Non basta il tag affiliato. Prima di usare contenuti su Telegram verificare espressamente canale approvato e permessi per quel formato di distribuzione; Telegram sendPhoto può memorizzare/copiare l'immagine, mentre la licenza API limita la memorizzazione di immagini e URL. Non presumere che l'accesso API autorizzi tale uso. Non attivare il monitor fino a verifica della provenienza e dei diritti dei dati. Il catalogo Config esistente consente record autorizzati espliciti ma non costituisce un feed live né una prova di licenza.

Possibile alternativa: dati/immagini concessi direttamente dal commerciante o titolare dei diritti, con prezzi verificati, scadenza e autorizzazione per Telegram; nessuna fonte concreta verificata. Non generare prezzi o immagini di prodotti con AI come se fossero verificati.

Gate successivo: verificare accesso all'account affiliato italiano, registrazione del sito/canale e autorizzazioni, modalità consentita di visualizzazione, limiti e credenziali eventualmente già esistenti. Solo dopo implementare e collaudare un adapter per il servizio realmente autorizzato. Conservare i workflow disabilitati fino a rilascio esplicito.

## Modalità editoriale senza API

Le condizioni italiane ufficiali (https://programma-affiliazione.amazon.it/help/operating/policies) limitano l'esposizione di prezzi e disponibilità ai link forniti da Amazon con tali dati o ai dati autorizzati tramite API. Il disclaimer non costituisce un'eccezione. Fino a verifica dell'account, della destinazione e delle licenze, nessuna pubblicazione automatica. /bozza accetta esclusivamente un link completo Amazon.it con il tag configurato (da SiteStripe, che il proprietario deve generare), titolo e descrizione originali, data facoltativa in ora italiana entro 30 giorni. Non recupera pagine, immagini o prezzi. Le bozze sono in Config con chiave per ASIN, separate da Foglio1; non sono offerte approvate e non vengono selezionate dal publisher. La data è pianificazione editoriale privata, non promessa di consegna; /bozze ordina per data. Il filtro testuale blocca affermazioni comuni ma non certifica veridicità o licenza. Il titolare rivede e usa il testo solo su una destinazione consentita. Nessun accesso alla candidatura Amazon verificato. Le vecchie proposte monitorate non sono approvabili in fase manuale. I tre workflow restano disabilitati.

## Ricerca alternative e promemoria privato

Documentazione verificata: https://keepa.com/api-docs/plans-tokens.html (API con abbonamento), https://programma-affiliazione.amazon.it/help/operating/policies (feed con approvazione scritta), https://partnernetwork.ebay.com/page/network-agreement (restrizioni specifiche anche per messaggistica). Nessun feed gratuito autorizzato concreto individuato. Non iscrivere ad altri programmi automaticamente.
Promemoria bozze private: workflow separato, due trigger UTC per la fascia mattutina italiana, massimo un tentativo per data locale e solo se ci sono bozze da rivedere. Verifica chat privata prima di inviare, nessun link affiliato, nessun invio al canale. In caso di risposta incerta non ripete il tentativo lo stesso giorno; l'archivio resta consultabile. Le schedulazioni GitHub possono subire ritardi o essere saltate. Nessuna riattivazione delle tre automazioni commerciali e nessuna fonte esterna collegata. Nessuna nuova chiave o abbonamento.

## Recupero dell'architettura originale: ricerca limitata

I sette canali già configurati sono candidati a partnership, non fonti già autorizzate. Le condizioni Telegram https://telegram.org/tos/content-licensing e https://core.telegram.org/api/terms limitano accesso, raccolta e AI; la sola visibilità pubblica non concede permesso. Il nuovo workflow separato non apre una sessione Telegram senza una registrazione di autorizzazione verificata. Il titolare deve verificare le condizioni della piattaforma e l'autorizzazione esplicita del titolare dei contenuti, documentandole privatamente. Nessuna prova inventata o inserita automaticamente.

Registro Config: chiave channel_permission_<username minuscolo>, valore JSON con authorized:true, scope:"product_identifier_discovery", channel (nome esatto presente in CHANNELS), channel_id (ID positivo canonico Telethon, non il prefisso Bot API -100), permission_ref, platform_review_ref (riferimenti documentali privati, 8-300 caratteri), checked_at, expires_at (ISO con fuso; massimo 90 giorni). Inserire soltanto dopo verifica; cancellare il valore per revocare. Il codice verifica formato, scadenza e identità, non l'autenticità giuridica dei documenti. Nessun comando che concede permessi senza verifica.

Il nuovo workflow limitato ricerca fino a 20 messaggi recenti per fonte ogni 30 minuti, senza join automatico, AI, estrazione di pagine Amazon o invio di post. Conserva solo ASIN, fonte e data in un archivio limitato a 100 candidati con TTL di 48 ore, separato dalle offerte. Usa le credenziali preesistenti; se nessun permesso è valido non contatta Telegram. Fonti offerte mostra stato e candidati. Vecchi monitor, pubblicazione e scadenze restano disabilitati. Non sostituisce i diritti per pubblicare prezzi/immagini o i requisiti di destinazione Amazon. Nessuna automazione di vendita è stata attivata.
