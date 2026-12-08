# Obiettivo

## Il problema
I progetti che Davide sviluppa sul PC aziendale restano chiusi lì: non si possono copiare file
né collegare il PC aziendale al GitHub personale. L'unico modo di portarli fuori è fotografare lo schermo.

## Cosa vuole ottenere
1. **Ricostruire** il progetto `knowledge-ingestion-index` (la pipeline di ingestion) in questa repo,
   uguale a quello sul PC aziendale, partendo dalle foto del codice più importante.
2. **Averlo in tre posti allineati:** PC aziendale (originale), PC personale
   (`C:\Davide\AI\Progetti Capgemini\knowledge-ingestion-index`) e GitHub personale (repo privata).
3. **Poterlo far evolvere:** una volta ricostruito, aggiornarlo e migliorarlo qui.
4. **Ripetere lo stesso metodo** per gli altri progetti aziendali, così che tutti esistano anche
   sul PC personale e su GitHub. Nella stessa cartella ci sono già `knowledge-index` e `cycle-validation-v2`.

## Quando il lavoro è finito
- Tutti i file importanti sono trascritti e segnati come fatti in `stato-ricostruzione.md`.
- Nessun `TODO(foto)` aperto.
- Il progetto si installa e gira sul PC personale, con le dipendenze del file originale.
- Nessun segreto o dato aziendale nella repo (vedi `riservatezza.md`).

## Tenere allineate le due copie nel tempo
Il PC aziendale e la repo personale non si parlano. Quando il progetto aziendale cambia:
1. Davide fotografa solo i file modificati (o il diff, se visibile).
2. Claude aggiorna quei file e annota in `stato-ricostruzione.md` la data e il motivo.
Le modifiche fatte solo qui vanno annotate in `decisioni.md`, per sapere cosa differisce dall'originale.
