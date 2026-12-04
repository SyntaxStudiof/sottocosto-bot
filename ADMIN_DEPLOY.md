# Fase 8 - gestionale Telegram

/start e /menu aprono il pannello proprietario autenticato. Coda paginata, dettaglio, anteprima privata testuale, esclusione/reinclusione reversibile, pausa/ripresa monitor e pubblicazione, elenco invii incerti. Nessun invio diretto dal pannello e nessun cambio di credenziali. Le preferenze non segrete sono memorizzate in Config. L'esclusione non cancella righe o modifica lo storico. Una conferma di invio incerto viene applicata dall'unico publisher al prossimo avvio (anche in pausa), senza inviare nuovamente. Non si consente il retry automatico di un invio incerto.

Pausa/esclusione non interrompono una chiamata Telegram già partita; il publisher ricontrolla prima di inviare, il monitor tra canali. Google Sheets non offre CAS distribuito: evitare modifiche strutturali del foglio in esecuzione, e collaudare concorrenza e doppio click. Identificatori stabili ASIN+timestamp: righe prive di tali dati o ambigue non sono modificabili dal pannello. Anteprima privata solo testo, nessun nuovo invio sul canale. Non è ancora disponibile la modifica dei prezzi delle offerte già in coda né la pubblicazione immediata: intenzionalmente rimandate per non aggirare validazione e unico publisher.

Test offline: python -m unittest discover -s tests -v. Prima del rilascio verificare webhook, fonti autorizzate, collaudo mock e rilascio coordinato.
