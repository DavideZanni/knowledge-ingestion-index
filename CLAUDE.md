# Istruzioni per Claude

Questa repo è la **copia personale** della pipeline di ingestion che Davide ha sul PC aziendale. Davide fotografa lo schermo e Claude
la ricostruisce file per file.

Leggi prima `docs/MEMORIA.md`: a che punto siamo, come si trascrive, che cosa non va mai caricato, le scelte prese.
`docs/COPILOT.md` sono i passi per Davide sul PC aziendale.

## Prima di tutto

Quello che esce da qui deve restare **compatibile con `cycle-validation-v2`**: formato e regole in `docs/MEMORIA.md`, sezione 0. A ogni
cambio del formato si prova che la validazione lo legge ancora. I documenti diventano Markdown leggibile anche dalle persone, con dentro
anche i disegni CAD e, se si riesce, le foto.

## Regole fisse

- Rispondi e scrivi in italiano, in modo semplicissimo: frasi corte, un passo alla volta, niente parole tecniche inutili.
- Trascrivi il codice **esattamente** come appare nella foto. Le migliorie si fanno dopo, in commit separati.
- Quello che non si legge: `# TODO(foto): illeggibile, riga N`, e segnalalo. Mai inventare.
- Un file riscritto dalle spiegazioni di Copilot si segna 🧩, in cima al file e in `docs/MEMORIA.md`, e non torna mai sul PC.
- Controlla ogni file con `python strumenti/controlla.py` **prima** di mettere i segnaposto al posto delle parole nascoste (`§…§`).
- Segreti, indirizzi interni, nomi di azienda, clienti e persone: mai qui. Segnaposto, e variabili in `.env.example`.
- Dopo ogni file aggiorna la tabella in `docs/MEMORIA.md`.
- Si carica su GitHub anche se la repo è pubblica (deciso da Davide il 28-12-2026); se lo è, dirglielo quando si carica codice.
- In `docs/` solo `COPILOT.md` e `MEMORIA.md`: niente file nuovi. Ogni comando per il PC sta in `COPILOT.md`, con *Deve uscire* e
  *Mandami*.
