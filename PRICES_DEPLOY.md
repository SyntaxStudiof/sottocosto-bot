# Fase 4 - prezzi e sconti

- Importi EUR con precisione al centesimo, separatori italiani/internazionali non ambigui e calcolo percentuale per difetto.
- Non dedurre il prezzo precedente da una percentuale, non scambiare valori invertiti, non usare prezzi inventati dall'AI o un minimo/massimo generico.
- L'automatismo accetta soltanto due importi esplicitamente etichettati in euro, senza condizioni rilevate. Un'offerta manuale richiede conferma del proprietario di entrambi gli importi. Il controllo finale ricalcola lo sconto e accetta solo APPROVATO con scadenza valida.
- Il 20% predefinito resta invariato; una percentuale effettiva di 19,99% non supera la soglia. Il post indica che i prezzi sono segnalati, non verificati live; il riferimento non viene presentato come minimo storico.
- Il parser di prezzi parziali HTML non è più usato nei flussi attivi. Non aggiungiamo scraping. Il recupero storico del titolo/link resta da revisionare separatamente.
- Limiti: i prezzi segnalati non dimostrano l'effettivo prezzo Amazon o la correttezza legale del riferimento. Le condizioni non riconosciute possono sfuggire al filtro; validazione live e storico affidabile richiedono una fonte autorizzata. Non distribuire senza verificare tale fonte, la coda preesistente, il webhook e l'intero flusso. Il criterio più conservativo può aumentare le proposte manuali.

Test offline: python -m unittest discover -s tests -p test_price_rules.py -v
