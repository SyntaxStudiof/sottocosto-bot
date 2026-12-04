# Collaudo ciclo offerta

I test in tests/test_offer_lifecycle.py usano le funzioni effettive di webhook, monitor, parser, Google Sheets client, amministrazione, selezione coda, formattazione Telegram e report. Le worksheet sono in memoria e il trasporto Telegram è simulato; orario e guardia publisher sono controllati per rendere il test indipendente dal momento di esecuzione. I test non certificano la compatibilità delle API reali o i diritti delle fonti. I dati sono interamente fittizi. Nessuna chiamata a servizi reali.

Correzioni: mantenere l'attesa link dopo un input invalido; verificare conferma dei messaggi privati; non passare automaticamente alla proposta manuale in caso di append automatico dall'esito incerto. Il monitor si interrompe e il prossimo run rilegge il foglio. La consegna delle proposte da canali terzi rimane non transazionale; un esito ambiguo può ancora produrre una notifica ripetuta, distinto dalla pubblicazione sul canale.

Rilascio non autorizzato da questo test: accesso Render, verifica credenziali, autorizzazioni dei dati Amazon, backup e configurazione webhook restano da verificare.
