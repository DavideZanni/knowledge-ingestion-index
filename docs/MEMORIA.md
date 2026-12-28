# Memoria del progetto

Questo file serve a Claude. Davide usa solo `COPILOT.md`.

## 1. A che punto siamo

**28-12-2026:** i passi per il PC sono pronti, nessun file ancora copiato. **Prossimo passo:** la mappa dei file (`COPILOT.md`, passo 1).

⬜ da fare · 🟡 manca un pezzo · ✅ uguale al PC · 🔄 cambiato sul PC, da rifare

**Impronta:** 8 caratteri che cambiano se cambia il file. Se è la stessa del PC, la copia è identica.

| N. | File | Righe | Impronta sul PC | Stato | Note |
|:-:|---|:-:|:-:|:-:|---|
| | _(si compila con la mappa)_ | | | | |

**Cambiati dopo sul PC:** data, file, che cosa è cambiato. _(nessuno)_

## 2. L'obiettivo

La pipeline di ingestion sta solo sul PC aziendale, nella cartella `ingestion_v2`. Da lì si possono solo fare foto dello schermo.

1. **Copiarla** qui, identica.
2. **Migliorarla** qui.
3. **Riportarla** sul PC, su un ramo di prova.

**La copia è finita quando:** tutti i file sono ✅, i test passano, e non ci sono segreti né dati aziendali.

**Se il codice cambia sul PC:** Davide rimanda l'elenco (passo 1) e si rifanno solo i file cambiati.

## 3. Come si trascrive

Nelle foto ogni riga ha: numero, 3 caratteri di controllo, testo.

| Segno | Vuol dire |
|:-:|---|
| `↳` | la riga sopra continua |
| `⇥` | un tab |
| `§…§` | una parola nascosta |

**Ordine:** impostazioni e librerie, file che fa partire il programma, moduli principali, test.

Per ogni file:

1. Scrivere il codice uguale alla foto, senza correggere niente.
2. Controllarlo: `python strumenti/controlla.py FILE IMPRONTA CONTROLLI`. Richiedere solo le righe sbagliate.
3. Se una riga non si legge: `# TODO(foto): illeggibile, riga N`. Mai inventare.
4. Dopo il controllo, cambiare le parole `§…§` con nomi finti e scriverlo nelle note: da qui l'impronta non è più uguale.
5. Aggiornare la tabella della sezione 1 e fare un commit: `ricostruzione: percorso/del/file.py`.

Copilot serve a capire. Il codice si prende solo dalle foto.

## 4. Che cosa non va mai caricato

- Password, chiavi, token, certificati, stringhe di connessione.
- Indirizzi, IP, server interni; nomi di bucket e numeri di account.
- Nomi dell'azienda, di clienti, di colleghi; email.
- Documenti e dati veri usati per l'ingestion; codici veri di manuali e documenti.
- Le foto.

**Al loro posto:**

| Invece di | Si mette |
|---|---|
| password o chiave | una variabile, con un valore finto in `.env.example` |
| nome o indirizzo | un nome finto: `CLIENTE_X`, `https://esempio.interno` |
| documento o codice vero | uno inventato |

## 5. Scelte prese

| Data | Scelta |
|---|---|
| 08-12-2026 | Prima la copia identica, poi le migliorie, in commit separati |
| 28-12-2026 | Si copia solo `ingestion_v2`, non `indexing` |
| 28-12-2026 | Il responsabile è d'accordo (detto da Davide). La domanda parlava di una repo **privata** |
| 28-12-2026 | Si carica anche se la repo è pubblica (deciso da Davide). Claude lo ricorda quando carica codice |
| 28-12-2026 | In `docs/` solo due file: `COPILOT.md` per Davide, `MEMORIA.md` per Claude |
| 28-12-2026 | Testi semplicissimi e facili da capire (chiesto da Davide) |
| dopo la copia | Da `COPILOT.md` si tolgono foto e domande, e si mettono i passi per riportare le migliorie sul PC |
