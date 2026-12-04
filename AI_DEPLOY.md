# Fase 7 - ottimizzazione AI

- Groq mantiene modello e credenziali esistenti. Può soltanto scegliere l'indice di una riga già presente nel testo. Non determina prezzo, ASIN, immagine o link.
- Nessuna chiamata AI per titolo univoco, offerta senza immagine autorizzata, prezzo non confrontabile o sconto sotto soglia. Titoli ambigui possono richiedere intervento manuale.
- Massimo 12 chiamate per esecuzione, timeout 15 secondi, nessun retry SDK, stop dopo errore, massimo 512 token di completamento per chiamata. Non è un tetto mensile di spesa.
- Classificazione locale per parole chiave: categoria Altro se incerta. Visibile nelle proposte e nella coda; nessuna nuova colonna.
- Log ai_stats per misurare il consumo. La riduzione reale delle chiamate va misurata dopo il collaudo.
- Limiti: estrazione prudenziale, possibili falsi negativi e scelta della riga sbagliata. Verificare compatibilità del modello Groq con JSON mode. Nessun nuovo servizio o credenziale. Test offline: python -m unittest discover -s tests -v.
