# Memoria del progetto

Questo file serve a Claude. Davide usa solo `COPILOT.md`.

## 1. A che punto siamo

**28-12-2026:** l'elenco del PC è di 349 file, 60.587 righe, ramo `develop`, versione `753ee9f`. **Gruppi A, B e C finiti:** 26 file su
26 uguali al PC. **Prossimo passo:** il conto dei motivi (`COPILOT.md`, passo 1). Da lì si decide quali altri file copiare.

**Provato qui il 28-12**, con le librerie di `pyproject.toml`: i file si compilano, `mypy` non segnala niente, `judge_page` gira. `ruff`
segnala solo l'ordine degli import, finché mancano dei file. **Non si carica ancora** chi usa `extractors/` `dr`, `rdr`, `sp`, `tm` e
`manual`, `readers/` `doc` e `docx`, `publish/snapshot`, `night`, `notify`, `notify_sns`, `knowledge/run`: tra questi `documents`,
`pipeline`, `batch`, `cli`, `runtime`, `adapters`, `identify`, `aws_adapters`.

⬜ da fare · 🟡 manca un pezzo · ✅ uguale al PC · 🔄 cambiato sul PC, da rifare · 🧩 riscritto da noi, non uguale

**Impronta:** 8 caratteri che cambiano se cambia il file. Se è la stessa del PC, la copia è identica.

| N. | File | Righe | Impronta sul PC | Stato | Note |
|:-:|---|:-:|:-:|:-:|---|
| 167 | `pyproject.toml` | 57 | `fa4d6c31` | ✅ | gruppo A |
| 172 | `src/ingestion/config.py` | 47 | `c773b325` | ✅ | gruppo A; cambiata la riga 29 (sezione 4) |
| 165 | `prompts/repair/repair_page.v1.md` | 60 | `9a8d3a5f` | ✅ | gruppo A |
| 180 | `src/ingestion/extractors/repair.py` | 244 | `adc3899e` | ✅ | gruppo A |
| 181 | `src/ingestion/extractors/repair_completeness.py` | 107 | `4f5e751c` | ✅ | gruppo A |
| 182 | `src/ingestion/extractors/repair_reader.py` | 257 | `71908d10` | ✅ | gruppo A |
| 183 | `src/ingestion/extractors/repair_verify.py` | 280 | `1bea0033` | ✅ | gruppo A |
| 222 | `src/ingestion/readers/pdf.py` | 585 | `79ca2864` | ✅ | gruppo A |
| 223 | `src/ingestion/readers/visual.py` | 441 | `08de7dd7` | ✅ | gruppo A; cambiata la riga 61 (sezione 4) |
| 224 | `src/ingestion/readers/visual_pdf.py` | 111 | `7028a32f` | ✅ | gruppo A |
| 231 | `src/ingestion/verify/cross_read.py` | 245 | `703461e0` | ✅ | gruppo A; cambiata la riga 138 (sezione 4) |
| 232 | `src/ingestion/verify/evidence.py` | 570 | `de2e7552` | ✅ | gruppo A |
| 219 | `src/ingestion/readers/cross_check.py` | 126 | `be845e2a` | ✅ | gruppo B |
| 202 | `src/ingestion/models.py` | 1035 | `8c757c0b` | ✅ | gruppo B |
| 201 | `src/ingestion/llm.py` | 768 | `5b1a4889` | ✅ | gruppo B |
| 174 | `src/ingestion/documents.py` | 716 | `02d0db85` | ✅ | gruppo B |
| 173 | `src/ingestion/document_markdown.py` | 222 | `00e669bf` | ✅ | gruppo B |
| 176 | `src/ingestion/extractors/adapters.py` | 124 | `0ea99337` | ✅ | gruppo B |
| 170 | `src/ingestion/batch.py` | 1001 | `7ecaf6ac` | ✅ | gruppo C; cambiata la riga 302 (sezione 4) |
| 171 | `src/ingestion/cli.py` | 343 | `18b1aa58` | ✅ | gruppo C |
| 169 | `src/ingestion/aws_adapters.py` | 170 | `99b07a6f` | ✅ | gruppo C |
| 206 | `src/ingestion/pipeline.py` | 286 | `7e138ab4` | ✅ | gruppo C |
| 186 | `src/ingestion/identify.py` | 142 | `d06f1737` | ✅ | gruppo C |
| 227 | `src/ingestion/runtime.py` | 88 | `c835e9e3` | ✅ | gruppo C |
| 228 | `src/ingestion/source.py` | 53 | `38cfc622` | ✅ | gruppo C |
| 229 | `src/ingestion/store.py` | 87 | `50586d1c` | ✅ | gruppo C |

**Dopo i gruppi A, B e C**

| File | Che cosa si fa |
|---|---|
| 188-200, `src/ingestion/knowledge/` (2.751 righe) | 🧩 per ora: costruisce solo l'indice. Nasce da `knowledge-index`, un altro repository personale di Davide, ma nessuna versione è uguale (provate tutte, anche cambiando il nome del pacchetto) |
| 156-164, 177-179, 184, 185, 208-210, 220, 221: RDR, DR, schede, targhe (3.082 righe) | da decidere: copia dalle foto se si migliorano, altrimenti 🧩 |
| 155, 203-205, 225, 226: giro di notte, avvisi, rapporti (1.730 righe) | 🧩, dalle spiegazioni di Copilot |
| test | solo quelli dei file che cambiamo |
| 217, `publish/snapshot.py` (639 righe, `c4e3fe92`) | 🧩: `aws_adapters.py` ne usa solo `StoredObject`, `Listing`, `SnapshotWriteError` |

**Non si copiano:** `eval/`, `metodo/`, `docs/`, il notebook, i loro test, le prove a mano di `tests/integrazione/`, il resto di
`publish/`, `knowledge/cli.py`, `knowledge/regole.json`.

**Cambiati dopo sul PC:** data, file, che cosa è cambiato. _(nessuno)_

## 2. L'obiettivo

La pipeline di ingestion sta solo sul PC aziendale, nella cartella `ingestion_v2`. Da lì si possono solo fare foto dello schermo.

1. **Copiarla** qui, identica.
2. **Migliorarla** qui.
3. **Riportarla** sul PC, su un ramo di prova.

**La copia è finita quando:** tutti i file sono ✅, i test passano, e non ci sono segreti né dati aziendali.

**Se il codice cambia sul PC:** Davide rimanda l'elenco (nel blocco, solo Invio al posto dei numeri) e si rifanno solo i file cambiati.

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

Il codice ✅ si prende solo dalle foto. Nelle foto i numeri di riga che mancano sono righe vuote. Se una riga con `↳` non torna, spesso manca uno
spazio nel punto in cui va a capo: provarlo prima di chiedere un'altra foto. `batch.py` finisce con due righe vuote: non toglierle.

**File riscritti da noi (🧩):** servono solo a far girare il resto qui. Si fanno dalle spiegazioni di Copilot, lo si scrive in cima al
file, e **non tornano mai sul PC**: lì resta l'originale. Un file che si vuole migliorare va prima copiato dalle foto.

**Come funziona la pipeline** (detto da Copilot il 28-12, da controllare sul codice)

1. `cli.py` legge il programma (`civil` o `ej200`) e le impostazioni, poi chiama `batch.run`.
2. `batch.py` prende il lucchetto, elenca i file, sceglie la revisione più alta e salta quelli già fatti.
3. `documents.py` legge ogni file: i civili passano da `pipeline.py`, le RDR da `rdr.py`, le RN e le RI da `repair*.py`.
4. Ogni documento diventa `<nome>.json`, `<nome>.md` e, per ultima, la nota `<nome>.source.json`.
5. `knowledge/` costruisce l'indice, controlla che sia completo e cambia `current.json`: da lì è pubblicato.

| Tipo | Come si legge |
|---|---|
| SPM, manuali | solo testo, senza modello. Una pagina scansionata risulta fallita |
| DR in PDF, schede | testo; immagine solo per le pagine senza testo |
| DR in Word | solo testo, senza modello |
| Targhe | testo e immagine |
| RDR | solo testo; se è una scansione, testo e immagine |
| RN, RI | immagine di ogni pagina, più il testo se c'è; seconda lettura per le pagine senza testo |

**Che cosa usa il comando `run`** (detto da Copilot il 28-12)

| Chi | File |
|---|---|
| civile e EJ200 | `cli`, `runtime`, `batch`, `aws_adapters`, `notify`, `notify_sns`, `night`, `documents`, `document_markdown`, `pipeline`, `llm`, `models`, `config`, `source`, `store`; `readers/` `pdf`, `cross_check`, `visual`, `visual_pdf`; `verify/`; `extractors/repair_completeness`; `publish/snapshot`; `knowledge/` |
| solo civile | `identify`, `report`; `extractors/` `manual`, `adapters`, `sp`, `tm`, `dr`; `readers/` `doc`, `docx`; prompt `sp_rows.v1`, `tm_plates.v2`, `system_dr-3` |
| solo EJ200 | `extractors/` `rdr`, `repair`, `repair_reader`, `repair_verify`; prompt `decision_text.v1.*`, `decision.v1.*` (RDR scansionate), `repair_page.v1` |
| caricati ma non usati | `report_page`, `publish/` tranne `snapshot` |

- `prompts/` si cerca partendo dalla posizione del file (`parents[3]`): `src/` e `prompts/` non si spostano.
- Prompt della lettura visiva: v1 per DR, targhe e RDR scansionate; v3 per schede e `fpi`; v4 per `cleaning_swab_etch`; v2 mai.
- Niente arriva da `eval/`, `metodo/`, `tests/` o da fuori.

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

**Parole cambiate nei file ✅.** Queste righe non si riportano sul PC: lì resta l'originale.

| File | Riga | Qui c'è | Sul PC c'è |
|---|:-:|---|---|
| `src/ingestion/config.py` | 29 | `SIGLA_GENX` | la sigla con cui iniziano i manuali GEnx |
| `src/ingestion/batch.py` | 302 | `FONTE_1/RDR CODICE_1 - HS/` | una cartella vera di RDR (è solo un commento) |
| `src/ingestion/readers/visual.py` | 61 | `MANUALE_1 Rev 1` | un manuale vero (è solo un commento) |
| `src/ingestion/verify/cross_read.py` | 138 | `CONSORZIO` | il nome sul logo del programma EJ200 |

## 5. Scelte prese

| Data | Scelta |
|---|---|
| 08-12-2026 | Prima la copia identica, poi le migliorie, in commit separati |
| 28-12-2026 | Si copia solo `ingestion_v2`, non `indexing` |
| 28-12-2026 | Il responsabile è d'accordo (detto da Davide). La domanda parlava di una repo **privata** |
| 28-12-2026 | Si carica anche se la repo è pubblica (deciso da Davide). Claude lo ricorda quando carica codice |
| 28-12-2026 | In `docs/` solo due file: `COPILOT.md` per Davide, `MEMORIA.md` per Claude |
| 28-12-2026 | Testi semplicissimi e facili da capire (chiesto da Davide) |
| 28-12-2026 | Si copia solo quello che serve; il resto si salta o si riscrive (chiesto da Davide) |
| 28-12-2026 | I file stanno qui con gli stessi percorsi di `ingestion_v2` (`src/`, `prompts/`, `pyproject.toml`) |
| dopo la copia | Da `COPILOT.md` si tolgono foto e domande, e si mettono i passi per riportare le migliorie sul PC |

## 6. I documenti incompleti

Sul PC 318 documenti su 693 erano incompleti. È la prima cosa da migliorare.

**Lo stato di un documento** è il peggiore tra i suoi controlli e le sue pagine.

| Stato | Quando |
|---|---|
| bloccato | un controllo `block`, o una pagina fallita |
| da rivedere | un controllo o una pagina `needs_review` |
| ok | il resto. Un `warning` non cambia lo stato |

Da rivedere o bloccato, ma con contenuto: esce con `partial: true`. Senza contenuto: non si pubblica.

**Perché una pagina RN o RI va da rivedere** (controllato sul codice, `repair_verify.py:215`). Basta una pagina per segnare tutto il
documento:

- un dato letto dal modello non è nel testo del PDF, oppure è nel testo ma il modello non l'ha riportato;
- una riga d'intestazione è finita nel corpo, o il testo della pagina è vuoto;
- nelle pagine senza testo, la seconda lettura non concorda: dati critici diversi, o meno dell'85% di parole in comune.

I dati confrontati: codici, numeri decimali, numeri di 4 o più cifre, parole con una cifra e una lettera o un segno.

**Il motivo preciso oggi si perde** (controllato sul codice): `judge_page` lo scrive in `detail`, ma nel JSON salvato resta solo
`fidelity_check_failed`.

**Si può rifare gratis:** il JSON ha la trascrizione di ogni pagina (`page_markdown`) e il PDF ha il suo testo. `judge_page` si rilancia su
questi due, senza modello. Quindi una regola nuova si prova sui 318 a costo zero, prima di rifare un documento. Solo la seconda lettura
delle scansioni ha bisogno del modello.

**Altri motivi** (detto da Copilot, da controllare sul codice)

| Documento | Motivo |
|---|---|
| Targhe (TM) | **sempre** da rivedere, per regola fissa |
| SPM, manuali | una pagina scansionata è fallita: non c'è lettura visiva |
| RDR | completezza, decisione, numero RDR o submission; le scansioni sempre `scan_reading` |
| DR | serial, frasi citate, task, decisione mancante; i `.doc` da convertire |

**Quando si rifà un file:** manca la nota, è cambiato il convertitore o il modello, oppure il documento era bloccato (**rifatto a ogni
giro**). Cambiare il convertitore rifà tutto, e costa: provare prima su pochi file.

**Quando non si pubblica:** elenco dei file incompleto, limite di spesa, più del 10% di errori, indice vuoto o più piccolo di oltre il 10%.

**Migliorie candidate**

1. Capire quali motivi pesano di più nei 318, e correggere le regole troppo severe.
2. Salvare nel JSON il motivo preciso di ogni pagina (solo conteggi, mai i valori).
3. Un comando per tornare all'indice di prima: oggi non c'è, anche se le versioni vecchie restano.
4. Test che mancano: rifare i bloccati, cambio del convertitore, ritorno alla versione prima.
5. I bloccati rifatti a ogni giro: spesa ripetuta.
