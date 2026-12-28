# Memoria del progetto

Per Claude: a che punto siamo, come si trascrive, che cosa non va mai caricato, le scelte prese. I passi per Davide sul PC aziendale
stanno in `COPILOT.md`.

## 1. A che punto siamo

**28-12-2026:** i passi per il PC sono pronti, nessun file ancora copiato. **Prossimo passo:** la mappa dei file (`COPILOT.md`, passo 1).

⬜ da fare · 🟡 in parte, con `TODO(foto)` · ✅ uguale al PC · 🔄 cambiato sul PC, da rifare

| N. | File | Righe | Impronta sul PC | Stato | Note |
|:-:|---|:-:|:-:|:-:|---|
| | _(si compila con la mappa)_ | | | | |

**Cambiati dopo sul PC:** data, file, che cosa è cambiato. _(nessuno)_

## 2. L'obiettivo

La pipeline di ingestion sta solo sul PC aziendale, nella cartella `ingestion_v2`. Il PC aziendale e questa repo non si parlano: si passa
dalle foto dello schermo.

1. **Copiarla identica** qui, dalle foto.
2. **Migliorarla** qui, in commit separati dalla copia.
3. **Riportarla sul PC**, su un ramo di prova.

Le copie da tenere allineate sono tre: PC aziendale (l'originale), PC personale e questa repo. Davide vuole usare lo stesso metodo per
gli altri suoi progetti aziendali.

**La copia è finita quando** tutti i file importanti sono ✅, non c'è nessun `TODO(foto)`, il progetto si installa e i test
passano con le dipendenze originali, e non ci sono segreti né dati aziendali.

**Quando il PC cambia:** Davide rimanda la mappa; dalle impronte si vede quali file rifare, e si fotografano solo quelli.

## 3. Come si trascrive

Le foto vengono dal blocco 2.1 di `COPILOT.md`: numero di riga, tre caratteri di controllo, testo. `↳` continua la riga sopra, `⇥` è un
tab, `§…§` è una parola nascosta. In alternativa va bene una foto dell'editor, con il nome del file e i numeri di riga visibili.

**Ordine:** dipendenze e configurazione, punto d'ingresso, moduli principali, test.

Per ogni file:

1. Trascrivere esattamente: stessi nomi, commenti e struttura. Niente correzioni né migliorie.
2. Controllare che i numeri di riga siano continui: se manca un pezzo, dirlo.
3. `python strumenti/controlla.py FILE IMPRONTA CONTROLLI`, con le parole `§…§` ancora al loro posto. Chiedere di nuovo solo le
   righe che non tornano.
4. Quello che non si legge: `# TODO(foto): illeggibile, riga N`. Mai inventare.
5. Mettere i segnaposto al posto delle parole nascoste (sezione 4). Da qui l'impronta non torna più: scriverlo nelle note.
6. Aggiornare la tabella della sezione 1 e fare un commit: `ricostruzione: percorso/del/file.py`.

Le risposte di Copilot servono a capire, mai come fonte del codice.

## 4. Che cosa non va mai caricato

- Password, chiavi, token, certificati, stringhe di connessione.
- Indirizzi, IP, server interni; nomi di bucket e numeri di account.
- Nomi dell'azienda, di clienti, di colleghi; email.
- Documenti e dati veri usati per l'ingestion; codici veri di manuali e documenti.
- Le foto.

**Al loro posto:** un valore segreto diventa una variabile d'ambiente, con una riga in `.env.example` e un valore finto; un nome o un
indirizzo diventa un segnaposto (`CLIENTE_X`, `https://esempio.interno`); i dati di prova sono inventati.

`.gitignore` esclude già `.env`, chiavi, credenziali, `data/` e le foto.

## 5. Scelte prese

| Data | Scelta | Perché |
|---|---|---|
| 08-12-2026 | Copia dalle foto, fedele; le migliorie dopo, in commit separati | si vede che cosa è cambiato |
| 08-12-2026 | Segreti e dati aziendali sostituiti da segnaposto | sezione 4 |
| 28-12-2026 | Si copia solo `ingestion_v2`, non `indexing` | è la pipeline che pubblica la conoscenza della validazione |
| 28-12-2026 | Il responsabile è d'accordo che il codice stia nella repo personale (detto da Davide). La domanda parlava di una repo **privata** | – |
| 28-12-2026 | Si carica su GitHub anche se la repo è pubblica (deciso da Davide): se lo è, dirglielo quando si carica codice | – |
| 28-12-2026 | Impronta per ogni file e controllo per ogni riga | si sa se la copia è identica |
| 28-12-2026 | In `docs/` solo `COPILOT.md` e `MEMORIA.md` (deciso da Davide). A copia finita, da `COPILOT.md` si tolgono blocco e domande e si mettono i passi per riportare le migliorie | un file per Davide, uno per Claude |
