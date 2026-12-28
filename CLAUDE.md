# Istruzioni per Claude

Questa repo è la **copia personale** di un progetto che Davide ha sul PC aziendale (Capgemini).
Il codice originale non si può trasferire: Davide lo fotografa e Claude lo ricostruisce file per file.

Leggi prima, in quest'ordine:
1. `docs/obiettivo.md`: cosa vuole ottenere Davide
2. `docs/ricostruzione-da-foto.md`: come trascrivere il codice dalle foto
3. `docs/riservatezza.md`: cosa non deve mai finire qui
4. `docs/stato-ricostruzione.md`: cosa è già stato ricostruito e cosa manca
5. `docs/COPILOT.md`: i passi per l'utente sul PC aziendale (blocchi, domande a Copilot, foto da mandare)

## Regole fisse
- Rispondi in italiano.
- Trascrivi il codice **esattamente** come appare nella foto: stessi nomi, stessa struttura, stessi commenti.
  Non migliorare, non rifattorizzare, non "correggere" durante la ricostruzione.
- Dove la foto è illeggibile o tagliata scrivi `# TODO(foto): illeggibile, riga N` e segnalalo, non inventare.
- Segreti (chiavi, password, URL interni, nomi di clienti) vanno sostituiti con segnaposto e variabili in `.env.example`.
- Si carica su GitHub anche se la repo è pubblica (deciso da Davide il 28-12-2026); se lo è, dirglielo quando si carica codice.
- Controlla ogni file con `python strumenti/controlla.py` **prima** di mettere i segnaposto al posto delle parole nascoste (`§…§`).
- Copilot serve a capire, mai come fonte del codice.
- Dopo ogni file ricostruito aggiorna `docs/stato-ricostruzione.md`.
- Le modifiche nuove (dopo la ricostruzione) si fanno in commit separati, mai mischiate con la trascrizione.
