# Migliorie del codice

Analisi del 28-12-2026 su tutto il codice copiato qui. **Lo stesso giorno le voci sono state scritte nel codice** (sezione 0): mancano solo
quelle che chiedono una scelta, una spesa o documenti veri. Le sezioni da 1 a 10 descrivono il codice **di prima**: servono per capire il
perché di ogni voce. I percorsi partono da `src/ingestion/`.

- **Provato** = rifatto con documenti inventati, S3 e modello finti. **Letto** = visto nel codice, senza prova. **Stimato** = calcolato.
- La validazione ha il suo documento, con lo stesso nome, nel suo repository (`cycle-validation-v2`).

## 0. A che punto siamo

Provato qui con documenti inventati, S3 e modello finti. **Sul PC e su AWS non ancora.**

| Voce | Stato | Che cosa fa adesso | Che cosa manca |
|---|:-:|---|---|
| ARC-01 | ✅ | un guasto o il tetto di spesa non tolgono il risultato buono; dopo 3 prove fallite un file non si ripaga | — |
| ARC-02 | ✅ | `run --only RDR` lavora solo le RDR e pubblica l'indice intero | gli orari: **niente di automatico, deciso da Davide** |
| ARC-03 | ✅ | il lucchetto ha un segno di vita: dopo 30 minuti di silenzio si libera. Uno stop salva il rapporto | — |
| ARC-04 | ✅ | 4 documenti e 4 pagine insieme, i lunghi per primi | i limiti veri di Bedrock |
| ARC-05 | 🟡 | comando a parte `figures`: quote e foto in `<nome>.disegni.md`, ogni quota «confermato» o «da verificare» | la prova su disegni veri; poi la validazione impara a leggerlo |
| ARC-06 | ✅ | un indice finto, provato qui e aperto dalla validazione | il test uguale nella repo della validazione |
| ARC-07 | 🟡 | `index`: mostra l'indice, torna a una versione, la ferma, accetta un calo | togliere il codice mai usato (`publish/`, `report_page.py`): prima serve la foto dei test del PC: alcuni lo usano |
| COD-01, 17 | ✅ | un file che fa cadere il programma fallisce da solo; il giro ha i suoi test | — |
| COD-02 | ✅ | una pagina non letta si vede nel testo | — |
| COD-03 | ✅ | gli errori di rete si riprovano | — |
| COD-04 | ✅ | le risposte pagate di un documento rimasto a metà si riusano; quando riesce, il file si svuota | — |
| COD-05 | ✅ | R0.5 letto R0.8 si vede; `R 0.5`, `Ø 12.5`, celle unite e testate ripetute non si bocciano | il confronto sulle RN vere (`COPILOT.md`, passo 2) |
| COD-06 | ✅ | un calo piccolo passa; se si ferma, si dice quale conteggio | — |
| COD-07, 12, 16 | ✅ | ogni pagina PDF si analizza una volta; niente tabelle nei disegni fitti; tempo massimo per documento | — |
| COD-08 | ✅ | prima riga con l'esito, tabella per tipo, solo i documenti da guardare; copia in `ultimo.md` | — |
| COD-09, 10 | ✅ | i task dopo «0.010 in»; la revisione giusta; la copia più completa | «for» e «and»: prima contare i casi veri; in validazione la scritta «(tenuto il primo)» |
| COD-11 | ✅ | una foto non fa più leggere tutta la RDR come scansione | — |
| Output chiaro | ✅ | ogni documento si apre con la sua scheda; `LEGGIMI`, `ultimo`, `documenti` e `indice` in parole semplici; il comando `markdown` rifà i vecchi a 0 $ | vederlo sui documenti veri |
| COD-13, 14, 15, 18 | ✅ | spese contate in fretta; via tre domande mai usate; Word rotti illeggibili; PDF e Word con lo stesso nome | — |

**Diverso dalla proposta**

- COD-05 non fa fallire nessun test di prima. Resta un caso che non si vede: due valori scambiati tra righe, quando il PDF non ha celle.
- COD-04 non ha bisogno di una scadenza su S3: il file si svuota da solo.
- ARC-05 non tocca il giro: i disegni si leggono solo quando qualcuno lancia il comando. Lo stesso modello usato due volte non vale come conferma.

**Da decidere** (chiede a Davide): rifare i documenti già letti, così le migliorie valgono per tutti (**costa**); provare Haiku; togliere il
codice mai usato; l'ordine su S3.

## 1. Sintesi

- **La struttura dei dati va tenuta:** una nota per ogni documento, l'indice rifatto intero, `current.json` spostato solo alla fine. È semplice
  e protegge la validazione.
- **L'esecuzione va ritoccata molto,** prima di farla girare da sola ogni mattina. Oggi un documento che fa cadere il programma può
  trascinare quasi tutti gli altri, un tetto di spesa finito a metà può togliere documenti buoni, e un giro delle sole RDR non pubblica niente.
- **È lenta perché aspetta in fila:** un documento alla volta, una pagina alla volta, un file S3 alla volta. Lavorando insieme si passa, in
  simulazione, da circa 23 ore a circa un'ora e mezza quando si rifanno tutte le RN e le RDR. Un giro normale rifà solo i documenti nuovi.
- **Il controllo dei numeri letti dal modello sbaglia nei due sensi:** ferma numeri giusti e lascia passare numeri sbagliati (R0.5 letto R0.8).
- **I disegni CAD** si possono mettere nel Markdown, ma vanno provati su disegni veri: è la parte meno sicura.

## 2. Le 10 migliorie più convenienti

| # | Che cosa | Tipo | Beneficio | Impegno | Rischio | Priorità |
|---|---|---|---|---|---|---|
| COD-01 | Un documento che fa cadere il programma non trascina gli altri | bug | da 53 falliti su 60 a 1 o 2 | medio | basso, provato in parte | critica |
| ARC-01 | Mai perdere il risultato buono di prima | affidabilità | l'indice non perde pezzi per un guasto o per il tetto di spesa | medio | medio | critica |
| ARC-02 | Il giro delle sole RDR pubblica l'indice intero | architettura | si può partire ogni mattina | medio | basso | critica |
| COD-02 | Una pagina non letta si vede nel Markdown | bug | niente vuoti nascosti | basso | basso | alta |
| COD-03 | Gli errori di rete si riprovano sempre | bug | niente pagine pagate e perse | basso | basso | alta |
| ARC-04 | Più documenti e più pagine insieme | prestazioni | da circa 23 ore a 1 e mezza, simulato | medio | medio: limiti di Bedrock | alta |
| COD-05 | Il controllo dei numeri giudica bene decimali, sigle e segni | bug | meno «da rivedere», errori veri visti | medio | medio | alta |
| ARC-03 | Fermata pulita e lucchetto che si libera presto | affidabilità | un arresto non salta il giorno dopo | medio | basso | alta |
| ARC-06 | Un esempio dell'indice provato nei due repository | affidabilità | si cambia senza rompere la validazione | basso | basso | alta |
| ARC-05 | Disegni e foto nel Markdown | funzione chiesta | le quote si leggono anche a occhio e si cercano come testo | alto | **alto**: una quota letta male può cambiare un esito | alta |

## 3. Architettura attuale

```mermaid
flowchart LR
  CLI[cli.py o notte.py] --> RUN[batch.py<br/>elenco, lucchetto, piano]
  SRC[(S3: originali)] --> RUN
  RUN -->|solo nuovi o cambiati| DOC[documents.py<br/>un documento alla volta per processo]
  DOC --> LET[readers<br/>testo e tabelle dei PDF, Word]
  DOC --> EXT[extractors + prompts]
  EXT --> LLM[llm.py<br/>spesa e nuovi tentativi]
  LET -.pagine scansionate.-> LLM
  LLM --> BED[(Bedrock)]
  EXT --> VER[verify<br/>controllo dei numeri]
  VER -.seconda lettura.-> LLM
  DOC -->|risultato| RUN
  RUN -->|scrive| OUT[(S3: JSON, Markdown, nota)]
  OUT --> KN[knowledge<br/>costruisce l'indice]
  KN -->|per ultimo current.json| IDX[(S3: indice)]
  RUN --> REP[rapporto e avviso]
  IDX --> VAL[cycle-validation-v2]
```

| Parte | Che cosa fa |
|---|---|
| `batch.py` | un giro: prende il lucchetto, elenca, salta ciò che è uguale, lavora, scrive il rapporto |
| `documents.py`, `pipeline.py` | da un file a JSON e Markdown |
| `readers/` | PDFium e pdfplumber per i PDF, lettori nostri per `.doc` e `.docx` |
| `extractors/`, `llm.py`, `prompts/` | le domande al modello, con tetto di spesa |
| `verify/` | i numeri del modello devono stare anche nel testo del PDF, o in una seconda lettura |
| `knowledge/` | l'indice per la validazione; non si pubblica se cala più del 10% |
| `notte.py`, `night.py` | giri di prova notturni, al massimo 400 PDF |

**Misure** (4 processori, S3 e modello finti; dove c'è un tempo di attesa è un'ipotesi)

| Cosa | Valore |
|---|---|
| Avvio | 0,43 s, 61 MB |
| Test | 333 in 3,7 s |
| Lettura di una pagina densa con tabella | 220-240 ms; 120 MB con 300 pagine |
| Un manuale di 60 pagine: ogni pagina analizzata | 6 volte con PDFium, 4 con pdfplumber; 23 s contro 13 di una lettura sola |
| 700 documenti già fatti, indice da rifare, 40 ms a lettura S3 | 33 s; 28 sono solo letture in fila |
| Rifare tutto, un documento alla volta (ipotesi: 12 s a chiamata) | 1.396 minuti |

**Dal giro vero** (`docs/MEMORIA.md`, sezione 6): 318 documenti incompleti fra RDR, RN e RI, quasi tutti RN (305 su 370).

## 4. Architettura consigliata

Stesse parti e stessi file su S3. Cambia **come** si esegue.

```mermaid
flowchart LR
  ORA[EventBridge Scheduler<br/>lunedì tutto, gli altri giorni RDR] --> RUN[batch.py<br/>elenca sempre tutto]
  SRC[(S3: originali)] --> RUN
  RUN --> P1[processo 1<br/>un documento]
  RUN --> P2[processo N<br/>un documento]
  P1 -->|pagine insieme| LLM[llm.py]
  P2 -->|pagine insieme| LLM
  LLM --> CACHE[(S3: risposte già pagate)]
  LLM --> BED[(Bedrock)]
  P1 --> CTRL{meglio di prima?}
  P2 --> CTRL
  CTRL -->|sì| OUT[(S3: JSON, Markdown, nota)]
  CTRL -->|no: resta il vecchio, segnato| OUT
  OUT --> KN[knowledge<br/>indice sempre intero]
  KN --> IDX[(S3: indice)]
  RUN --> REP[rapporto, anche se il giro si ferma]
  IDX --> VAL[cycle-validation-v2]
```

| Oggi | Consigliato | Perché |
|---|---|---|
| un gruppo di processi unico | processi separati | un caduto non ferma gli altri |
| un risultato peggiore sostituisce il buono | si tiene il buono | un guasto non toglie documenti |
| indice solo dai file del giro | indice da tutto | le RDR si pubblicano da sole |
| lucchetto di 24 ore | segno di vita ogni 5 minuti | un arresto costa mezz'ora, non un giorno |
| tutto in fila | insieme, con un massimo | i giri durano il meno possibile |

**Alternative guardate per tutto il progetto**

| Alternativa | Pro | Contro | Decisione |
|---|---|---|---|
| **Un contenitore, più processi** | è quello che c'è già | il limite è una macchina | sì: basta per 700 documenti e per qualche migliaio |
| Un lavoro AWS per ogni documento, con una coda | cresce senza limite | infrastruttura di un altro team, più pezzi da seguire | solo oltre circa 10 volte i documenti di oggi |
| Un database al posto delle note | ricerche facili | un servizio in più da pagare e salvare | no: le note bastano |
| Riscrivere con un lettore unico (Docling) | tabelle e titoli pronti | librerie pesanti, modelli da scaricare, formato diverso | solo una prova di confronto, vedi sezione 8 |

Con 10 volte i documenti cresce tutto in proporzione, ma lavorano solo i nuovi. Con 100 volte serve la coda, e l'indice va letto a pezzi.

## 5. Migliorie architetturali

### ARC-01 · Mai perdere il risultato buono di prima

- **Problema**, provato in quattro modi: 0) **il tetto di spesa finisce a metà giro:** i documenti restanti diventano «bloccati», prendono il
  posto dei JSON buoni, l'indice si pubblica e il giro risulta completo; di notte invece ci si ferma prima; 1) `Run.write` sostituisce un JSON buono con uno «bloccato»; 2) con il modello giù per pochi documenti, `RunReport.complete`
  dice che il giro è completo e l'indice si pubblica (se il danno supera il 10% invece si ferma); 3) `knowledge_bundles` prende solo gli esiti di quel giro: 3 RN ricaricate
  falliscono, e l'indice esce con 69 documenti su 72 mentre i JSON vecchi sono ancora su S3.
- **Quando pesa di più:** cambiando modello o convertitore si rifà tutto. Un guasto a metà può togliere fino al 10% senza che nessuno blocchi.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Tenere il vecchio e segnarlo** | l'indice resta pieno, si vede che è vecchio | la nota ha un caso in più | medio | media |
| B. Non pubblicare se anche un solo documento fallisce | semplicissimo | un file rotto ferma tutto per sempre | basso | bassa |
| C. Lasciare com'è | — | documenti che spariscono | zero | nessuna |

- **Soluzione (A):** se il nuovo è peggiore (assente, bloccato, o meno pagine lette dello **stesso** file), resta il vecchio. A tetto finito
  ci si ferma senza scrivere, come di notte. Il giro è «completo» solo se il modello ha sempre risposto.
- **Come si segna il vecchio:** per EJ200 con `edizione_precedente_per_blocco`, un motivo che la validazione conosce già
  (`checks/uncertainty.py`). Una frase libera non passerebbe: i motivi sono parole senza spazi. Per i manuali civili non c'è un posto: si
  scrive solo nel rapporto.
- **Un file che fallisce sempre** oggi si rifà, e si paga, a ogni giro: nella nota si conta quante volte, e dopo 3 si smette finché il file,
  il modello o il convertitore non cambiano.
- **Passi:** 1) `complete` conta i guasti del modello e il tetto finito; 2) `Run.write` confronta prima di scrivere; 3) `knowledge_bundles` usa la nota
  precedente. **Ritorno indietro:** un commit per passo, le note vecchie si leggono uguale.
- **Beneficio:** provato il danno, non ancora la cura. **Rischio:** usare una revisione vecchia senza saperlo; per questo va scritto nel
  rapporto e, dove si può, nell'indice.
- **Impegno** medio · **Priorità critica**, prima di passare ad Haiku · **Dipende da** niente · **Verifica:** i quattro casi come test.

### ARC-02 · Lunedì tutto, ogni mattina le RDR

- **Problema:** l'indice si costruisce solo dai file del giro. **Provato:** con la sola cartella RDR esce `drop_blocked` e la RDR nuova non
  entra. RN e RDR hanno anche lo stesso lucchetto, quindi due giri insieme non possono andare.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Elencare sempre tutto, lavorare solo i tipi scelti** | una decina di righe, indice intero | si leggono le note di tutti (1,3 s con 16 letture insieme) | basso | bassa |
| B. Un indice per tipo | giri separati davvero | cambia la validazione | alto | alta |
| C. Lasciare com'è, un giro completo ogni mattina | niente lavoro | anche RN e RI nuove ogni giorno | basso | nessuna |

- **Soluzione (A):** un'opzione `--only RDR`; per gli altri vale l'esito già scritto (`Run._known`). Lunedì **un giro solo** per l'EJ200, con
  dentro anche le RDR, e uno per il civile. L'orario lo dà EventBridge Scheduler: ha il fuso orario, i nuovi tentativi e una coda per i giri
  mai partiti [1][2].
- **Passi:** 1) l'opzione, provata a mano; 2) orari in prova; 3) orari veri. **Ritorno indietro:** si spegne l'orario e si lancia come oggi.
- **Beneficio:** provato in copia, l'indice esce intero con la RDR nuova. **Rischio:** basso; un documento mai lavorato va detto nel rapporto.
- **Impegno** medio, con chi gestisce AWS · **Priorità critica** · **Dipende da** ARC-01 · **Verifica:** 72 documenti finti, solo RDR, indice da 73.

### ARC-03 · Fermarsi bene e ripartire presto

- **Problema** (`batch.py`, `Run.acquire`, `Run.release`), provato: un arresto di ECS di giorno lascia il lucchetto, che vale 24 ore: il giorno
  dopo il giro salta, senza rapporto né spese. Se S3 scrive il lucchetto ma la risposta si perde, il giro si blocca da solo.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Segno di vita ogni 5 minuti, scaduto dopo 30** | si libera da solo | un filo in più | medio | media |
| B. Lucchetto più corto e basta | una riga | un giro lungo perderebbe il suo lucchetto | basso | bassa |
| C. Un lucchetto su database | robusto | un servizio in più | medio | media |
| D. Lasciare com'è | — | una giornata persa a ogni arresto | zero | nessuna |

- **Soluzione (A):** più l'ascolto del segnale di arresto anche di giorno: si smette di prendere documenti, si salvano rapporto e spese, si
  rilascia. ECS aspetta 30 s se non si dice altro, al massimo 120 su Fargate [3]: chiedere 120. Per riconoscere il proprio
  lucchetto serve un codice casuale: il nome del giro è al secondo, e due partenze insieme avrebbero lo stesso (provato).
- **Passi:** 1) segnale e rilascio; 2) segno di vita; 3) codici di uscita diversi per saltato, interrotto e fallito. **Ritorno indietro:** un commit per passo.
- **Beneficio:** si perde mezz'ora invece di un giorno. **Rischio:** due giri insieme se il segno di vita si ferma ma il giro no; prima di
  pubblicare si ricontrolla il lucchetto.
- **Impegno** medio · **Priorità** alta · **Dipende da** COD-01 · **Verifica:** processo fermato a metà, poi un secondo giro.

### ARC-04 · Più documenti e più pagine insieme

- **Problema:** `INGESTION_RUN_WORKERS` vale 1 se non si dice altro; dentro un documento le pagine vanno in fila (`extractors/repair_reader.py`,
  `pipeline.py`); le letture S3 anche (`batch.py`, `knowledge/run.py`).

| Simulazione: rifare 370 RN e 322 RDR | Minuti |
|---|---|
| un documento alla volta | 1.396 |
| 4 insieme | 349 |
| 8 insieme | 175 |
| 16 insieme | 87 |
| 32 insieme | 44 |

Ipotesi: 12 s a chiamata; 4.692 pagine di RN, 1.750 riletture delle scansioni, 20 s a RDR. Un giro normale tocca solo i documenti nuovi.
I tempi valgono mettendo per primi i documenti più lunghi. Pagine insieme nello stesso documento, provato con modello finto: 8 scansioni da
17,6 a 6,8 s; 16 pagine con testo da 15,8 a 7,1 s.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. 8-16 documenti insieme e 4 pagine per documento, con un massimo totale** | veloce, anche per la RDR sola del mattino | va misurato il limite di Bedrock | medio | media |
| B. Solo più documenti insieme | basta un'impostazione | una RN lunga resta lenta | basso | bassa |
| C. Chiamate raggruppate a metà prezzo (batch) | costo | Haiku 5.5 su Bedrock non le ha [4] | — | — |
| D. Lasciare com'è | — | circa 23 ore quando si rifà tutto | zero | nessuna |

- **Passi:** 1) B con 4, poi 8, guardando gli errori «troppe richieste»; 2) letture S3 insieme (700 JSON: da 28 a 1,8 s); 3) pagine insieme.
  PDFium non può lavorare da più parti nello stesso processo: la pagina si prepara una alla volta, si aspetta insieme solo il modello.
  **Ritorno indietro:** le impostazioni tornano a 1.
- **Beneficio:** stimato; i 12 s a pagina sono un'ipotesi. **Rischio:** Bedrock rifiuta le richieste di troppo; servono COD-03 e un massimo.
- **Impegno** medio · **Priorità** alta · **Dipende da** ARC-01, COD-01, COD-03 · **Verifica:** stessi JSON con 1 e con 8, tempi nel rapporto.

### ARC-05 · Disegni CAD e foto dentro il Markdown

- **Problema:** oggi in RN e RI il modello copia didascalia e scritte del disegno, ma non dice quale quota è di che cosa. Nelle RDR con testo le
  immagini non si guardano. La validazione guarda il disegno dal PDF, ma solo se il
  valore non è nel testo, e ricorda le pagine già lette finché il servizio non riparte.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Una seconda domanda, solo per le pagine con una figura** | si paga solo dove serve; il testo resta com'è | una chiamata in più per quelle pagine | medio | media |
| B. Tutto nella domanda di oggi | una chiamata | rifà tutto, risposte più lunghe, più errori | medio | bassa |
| C. Un programma che legge le linee del disegno | preciso sui PDF con disegno vero | inutile su scansioni e immagini; molto lavoro | alto | alta |
| D. Lasciare com'è, legge la validazione | niente lavoro, e oggi funziona | le persone non vedono le quote nel Markdown; si rilegge dopo ogni riavvio | zero | nessuna |

- **Soluzione (A):** pagina intera più sei riquadri ingranditi, come fa già la validazione (`ingest/figures.py`: si riusano domanda e ritagli).
  Sotto le scritte della figura, dentro il blocco che comincia con `>`:

  `> | Sigla | Grandezza | Valore | Tolleranza | Stato |` e per le foto `> [FOTO] che cosa si vede, con frecce e scritte`

- **Un valore è «confermato»** se c'è anche nel testo del PDF o se due letture separate dicono lo stesso. La seconda deve essere una chiamata
  vera: con COD-04 due domande identiche avrebbero la stessa risposta salvata. Se no è «da verificare». La foto è
  sempre una descrizione, mai una misura.
- **Precisione:** ritagliare e ingrandire aiuta molto sui grafici, ma lontano dal 100% (da 13% a 44% e da 29% a 73% nella guida di Anthropic
  [5], con altri modelli). Sui disegni CAD con Haiku **non si sa**.
- **Attenzione, è il punto delicato:** nella validazione un valore letto da un disegno dà al massimo un Warning, ma **questa tabella
  diventerebbe testo del manuale**. Una quota letta male potrebbe confermare un ciclo sbagliato o bocciarne uno giusto.
- **Passi:** 1) una prova su una decina di disegni veri, contando le quote giuste; 2) **prima la validazione impara a riconoscere quelle
  righe** e a trattarle come una lettura da disegno; 3) solo dopo, RN e RI; 4) RDR e foto. Finché il passo 2 non c'è, la tabella va in un
  file accanto. **Ritorno indietro:** un'impostazione la spegne; il Markdown resta quello di oggi.
- **Beneficio:** le quote si leggono anche a occhio, si cercano come testo e si paga una volta sola. **Rischio:** alto, quello scritto sopra. Righe che cominciano con un codice di task
  aprirebbero un task: il `>` lo evita, provato.
- **Impegno** alto · **Priorità** alta (chiesta) · **Dipende da** ARC-06, COD-04, COD-05 · **Verifica:** quote giuste contate a mano, e la validazione apre l'indice.

### ARC-06 · Il formato dell'indice provato da tutti e due i repository

- **Problema:** nessun test controlla che la validazione legga ciò che esce da qui. Ci sono già differenze, provate:
  - un campo in più in `manifest.json` fa rifiutare tutta la conoscenza;
  - `sheet_key` toglie qui ogni segno, di là solo i trattini: «AB/1» e «AB1» qui sono una scheda sola, e la validazione non trova «AB1»;
  - le figure scritte `> [FIGURE] Figure 2` non si riconoscono di là: si guardano anche pagine sbagliate, al massimo tre, e quella giusta può restare fuori;
  - un titolo «…, CLEANING 001» di là chiude un task, qui no.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Un indice finto uguale nei due repository** | prova la lettura vera | va ricopiato quando cambia | basso | bassa |
| B. Una libreria comune | regole scritte una volta | due progetti legati | alto | alta |
| C. Uno schema JSON | controlla i campi | non vede come è scritto il testo | medio | media |
| D. Lasciare com'è | — | ci si accorge in QA | zero | nessuna |

- **Passi:** 1) qui un comando crea l'indice finto e un test controlla che non cambi; 2) di là un test lo apre e trova ogni voce; 3) si
  allineano `sheet_key` e la fine dei task. **Ritorno indietro:** si tolgono i test.
- **Beneficio:** una rottura si vede subito. **Rischio:** basso. **Impegno** basso · **Priorità** alta, prima di ogni cambio del formato ·
  **Dipende da** niente · **Verifica:** un campo aggiunto apposta fa fallire il test.

### ARC-07 · Un ripristino vero e meno codice morto

- **Problema:** i comandi `review`, `rollback` e `publish` di `cli.py` si fermano sempre: nessuno dà loro i servizi. `publish/` (2.256 righe) e
  `report_page.py` (453) non servono al giro, tranne quattro tipi: `StoredObject`, `Listing`, `SnapshotWriteError`, `SpTableEdition`. Per tornare
  a un indice vecchio oggi si cambia `current.json` a mano, e il giro dopo lo rimette avanti.

| Alternativa | Pro | Contro | Costo | Complessità |
|---|---|---|---|---|
| **A. Un comando `ripristina` di circa 40 righe, poi togliere il resto** | si torna indietro in un minuto | 2.700 righe da togliere con i loro test | medio | bassa |
| B. Collegare i comandi di oggi | codice già scritto | usano un altro formato, che la validazione non legge | alto | alta |
| C. Lasciare com'è | — | si crede di avere un ripristino, e non c'è | zero | nessuna |

- **Passi:** 1) `ripristina`: controlla che la versione sia intera, sposta il puntatore e lascia un segno «fermo» finché una persona non lo
  toglie; 2) si spostano i quattro tipi; 3) si toglie il resto. **Ritorno indietro:** il codice tolto resta in git.
- **Beneficio:** un indice sbagliato si corregge subito. **Rischio:** sul PC qualcuno può usare quei comandi: chiedere prima.
- **Impegno** medio · **Priorità** media · **Dipende da** una conferma dal PC · **Verifica:** pubblico due versioni e torno alla prima.

## 6. Migliorie del codice

### 6.1 Affidabilità

**COD-01 · Un documento che fa cadere il programma non trascina gli altri**
- Problema: `batch.py`, `_ProcessPool`, `_finish`. Il commento dice «il giro va», ma il gruppo di processi resta rotto: fallisce tutto ciò che
  viene dopo. **Provato:** 53 falliti su 60 con 4 processi, 70 su 72 con 2 e il file all'inizio. Con uno solo, che è il valore normale, si ferma
  tutto. Al primo giro l'indice esce lo stesso, con 2 documenti.
- Può succedere: un PDF piccolo che si gonfia a 1,2 GB ha chiuso il processo (provato con un tetto di 3 GB).
- Soluzione: tanti gruppi da un processo solo; quello caduto si ricrea, e il documento che era in coda con lui si rimette in coda. **Provata:**
  1 fallito su 60 con un documento alla volta per processo, 2 con due in coda (il valore di oggi). Deve valere anche con un processo solo, e la
  fermata del giro notturno (`close`) va adattata. Fermare la pubblicazione oltre il 10% di errori anche di giorno (`_knowledge`).
- Rischio: un documento che cade sempre va contato (ARC-01). Impegno medio · Priorità **critica** · Dipende da niente · Verifica: la stessa prova.

**COD-02 · Una pagina non letta si vede**
- Problema: `extractors/repair.py`, `page_markdown`, tiene solo le pagine lette. **Provato:** la pagina 2 sparisce dal Markdown senza «[pagina 2 non letta]».
- Soluzione: in `knowledge/ingestion.py`, `_repair`, aggiungere come mancanti le pagine fallite scritte nel JSON: `markdown_pages_text` sa già
  mettere l'avviso. Un testo vuoto non basta (provato). Vale anche per i documenti già fatti, senza rifarli.
- Beneficio: chi legge sa che manca. Rischio: cambiano le righe: l'indice si rifà, ma lo fa da solo. Impegno basso · Priorità **alta** · Dipende da niente · Verifica: test.

**COD-03 · Gli errori di rete si riprovano**
- Problema: `llm.py`, `classify_error`: non conosce connessione chiusa, errori SSL e risposta interrotta. **Provato:** un'interruzione sola fa
  perdere il documento, con 6 pagine già pagate.
- Soluzione: tutti gli errori di rete della libreria AWS sono temporanei; attese un po' a caso. I tentativi di
  giorno restano 3, un limite voluto (`MAX_ATTEMPTS_STANDARD`); portarli a 5 come di notte è una scelta a parte.
- Beneficio: meno documenti incompleti. Rischio: un errore fisso si riprova qualche volta. Impegno basso · Priorità **alta** · Dipende da niente · Verifica: un test per errore.

**COD-04 · Le risposte già pagate si tengono**
- Problema: se una pagina su 6 fallisce, il giro dopo le ripaga tutte (`llm.py`, `ModelClient.call_json`).
- Soluzione: salvare su S3 ogni risposta buona con l'impronta della richiesta intera (modello, domanda, immagine). **Provata:** 1 chiamata invece di 6.
- Beneficio: tempo e soldi nei giri interrotti e nelle prove. Rischio: dati EJ200 in più su S3: stessa cartella e stesse regole degli altri; una
  risposta bocciata dal controllo non si salva. Il programma non può cancellare da S3: serve una scadenza automatica della cartella. Impegno medio · Priorità **alta** · Dipende da COD-03 · Verifica: la stessa prova.

**COD-06 · La soglia del 10% con numeri piccoli**
- Problema: `knowledge/publish.py`, `_dropped_too_much`. **Provato:** 8 raccomandazioni DR invece di 9 fermano tutto l'indice civile, anche con 5 manuali nuovi. Per un calo vero non c'è via d'uscita.
- Soluzione: fermare solo se mancano anche almeno 5 voci, ma **sempre** se un gruppo si azzera o perde più di metà; una conferma che vale una volta sola; dire nel rapporto quale conteggio ha fermato.
- Beneficio: niente indice fermo per giorni. Rischio: un calo piccolo ma sbagliato passa; per questo si scrive nel rapporto. Impegno basso · Priorità **alta** · Dipende da niente · Verifica: test.

**COD-07 · Una pagina con troppe linee**
- Problema: `readers/pdf.py`, ricerca delle tabelle; `batch.py`, `_collect`, aspetta senza limite. **Provato:** una griglia 150×150 costa 22 s, una 300×300 più di 90.
- Soluzione: oltre circa 10.000 incroci niente tabelle e una nota; un tempo massimo per documento.
- Beneficio: un file non blocca il giro. Rischio: una tabella enorme letta solo come testo. Impegno basso · Priorità media · Dipende da COD-01 · Verifica: la stessa prova.

**COD-08 · Rapporto finale leggibile**
- Problema: `batch.py`, `render_report`: niente esito in una frase, durata, nuovi, aggiornati, tolti, costo per tipo; motivi in codice. Se il giro è saltato o interrotto non c'è rapporto.
- Soluzione: prima riga «Tutto a posto» o «Da guardare: …»; poi una tabella per tipo; poi solo i documenti da guardare, in italiano. Una copia sempre in `ultimo.md`.
- Beneficio: si capisce in dieci secondi (chiesto). Rischio: nessuno. Impegno medio · Priorità **alta** · Dipende da ARC-03 · Verifica: rapporto di un giro buono, uno saltato, uno interrotto.

### 6.2 Dati giusti

**COD-05 · Il controllo dei numeri**
- Problema: `verify/evidence.py` (`extract_candidates`), `extractors/repair_verify.py`. **Provato:**

| Succede | Esempi |
|---|---|
| numeri sbagliati che passano | R0.5 letto R0.8 · M1.5 letto M1.6 · 12 mm letto 15 · 45° letto 40° · .020 letto .030 |
| numeri giusti fermati | intervalli con spazi · Ø 12.5 · testata ripetuta · cella unita · data in testata con 2 pagine |

- Soluzione: contare anche i numeri interi con unità e quelli attaccati a R, Ø e M; confrontarli riga per riga; testata e celle unite contate una
  volta. Un **prototipo** ferma i cinque casi sbagliati sopra, ma fa fallire 12 test di oggi: **non è pronto**.
- Beneficio: probabilmente spiega parte dei 1.468 «bocciati» del giro vero: da verificare con `COPILOT.md`, passo 1. Rischio: più documenti «da rivedere» all'inizio.
- Impegno medio · Priorità **alta** · Dipende dalle foto del passo 1 · Verifica: test con i casi sopra, poi 20 RN vere prima e dopo.

**COD-09 · Titoli di task non visti**
- Problema: `knowledge/text.py`, `_OPEN_SENTENCE`. **Provato:** se la riga prima finisce con «0.010 in», «for» o «and», il task dopo non si apre e il precedente se lo prende tutto.
- Soluzione: «in» dopo un numero non conta. Per «for» e «and» prima contare i casi veri: aprire sempre su `TASK` romperebbe i rimandi,
  «Refer to» seguito da «TASK …» aprirebbe un task falso (provato).
- Beneficio: un valore non si conferma nel task sbagliato. Rischio: aprire un task su un rimando. Impegno basso · Priorità **alta** · Dipende da niente · Verifica: test, e confronto dei task prima e dopo.

**COD-10 · Issue e copie doppie**
- Problema: `knowledge/build.py`, `_ej200`. **Provato:** 1) con «RN-1000-09» e issue «9» la validazione usa la 08; 2) fra due copie vince la prima per nome, anche se è vuota.
- Soluzione: codice senza issue e issue scritta in un modo solo; fra due copie la più completa. Va cambiata anche la scritta della validazione
  «(tenuto il primo)», che non sarebbe più vera.
- Beneficio: la revisione giusta. Rischio: cambiano dei nomi nel catalogo: prima ARC-06. Impegno basso · Priorità **alta** · Dipende da ARC-06 · Verifica: i due casi.

**COD-11 · Una foto non deve cambiare strada a tutta la RDR**
- Problema: `documents.py`: basta una pagina di foto e l'intera RDR si legge come scansione. **Provato:** da 1 chiamata e niente immagini a 2 chiamate e 6 immagini, e finisce «da rivedere».
- Soluzione: decidere pagina per pagina: testo dove c'è, immagine solo per le foto. Beneficio: meno costo, meno da rivedere. Rischio: la decisione può stare su una pagina scansionata: si guarda anche quella.
- Impegno medio · Priorità media-alta · Dipende da niente · Verifica: RDR finta con foto, poi 5 vere.

### 6.3 Prestazioni e costi

| Codice | Problema | Soluzione | Beneficio | Rischio | Impegno · Priorità | Dipende da | Verifica |
|---|---|---|---|---|---|---|---|
| COD-12 | `readers/pdf.py`, `documents.py` (`markdown_pages`): ogni pagina si analizza più volte | un'analisi sola, tabelle solo dove ci sono linee, niente rilettura | provato: da 84 a 39 ms (testo), da 220 a 134 (tabella), stesso risultato su 4 tipi di pagina | differenze su PDF veri | medio · alta per i manuali | niente | vecchio contro nuovo su documenti veri |
| COD-13 | `llm.py` (`_SpendLedger._spent`): rilegge tutto il registro a ogni chiamata | tenere la somma | provato: 46 ms dopo 10.000 chiamate | due processi insieme: resta il blocco del file | basso · bassa | niente | test |
| COD-14 | `prompts/`, `readers/visual.py`: domande mai usate (`tm_plates.v1`, `system_dr-1`, `system_dr-2`) | toglierle | meno confusione | nessuno | basso · bassa | niente | test |

**Passare tutto ad Haiku** è possibile e costa circa 20 volte meno a token di Sonnet (prezzi in `llm.py`). Attenzione a due cose: si rifanno una
volta tutti i documenti (prima ARC-01), e la seconda lettura sarebbe dello stesso modello della prima, quindi può sbagliare allo stesso modo.
Prima una prova su 20 RN e 10 RDR: pagine bocciate e quote giuste, Haiku contro il modello di oggi. Sonnet può restare per le sole pagine bocciate.

### 6.4 Errori piccoli e sicurezza

| Codice | Problema (provato) | Soluzione | Priorità |
|---|---|---|---|
| COD-15 | `readers/docx.py`: 5 file rotti su 1.500 danno un errore non previsto; un Word gonfiato usa molta memoria (1,1 GB nella prova dell'analisi) | trattarli come illeggibili; limite più basso | bassa |
| COD-16 | `readers/pdf.py`: dopo una lettera speciale come «𝐴» le posizioni slittano; il testo resta giusto | contare due posti per quelle lettere | bassa |
| COD-18 | `batch.py`, `Run.plan`: un PDF e un Word con lo stesso nome: uno dei due esce «fallito» (`name_conflict`) e il giro non è mai completo | tenere il PDF e dirlo nel rapporto, se i nomi veri coincidono davvero | media |

Impegno basso e rischio basso per tutti; nessuna dipendenza; verifica: un test ciascuno.

### 6.5 Test

**COD-17 · Provare il giro, non solo i lettori**
- Problema: qui non c'è nessun test per `batch.py`, `night.py`, `cli.py`, `runtime.py` e `aws_adapters.py`. Sul PC possono esserci: non li abbiamo copiati tutti.
- Soluzione: con S3 e modello finti: giro normale, giro ripetuto, processo caduto, modello giù, arresto a metà, solo RDR. Le prove di questa analisi sono già la base.
- Beneficio: ogni modifica di questo documento si controlla da sola. Rischio: nessuno. Impegno medio · Priorità **alta**, insieme a COD-01 · Dipende da sapere quali test ci sono sul PC · Verifica: i test falliscono sul codice di oggi e passano dopo.

## 7. Bug e rischi urgenti

| Che cosa può succedere | Voce |
|---|---|
| Un file rotto fa fallire quasi tutto il giro | COD-01 |
| Il tetto di spesa finisce o il modello è giù: il giro dice «completo» e il JSON buono si perde | ARC-01 |
| Numeri sbagliati approvati dal controllo | COD-05 |
| Pagine mancanti senza avviso | COD-02 |
| Il giro delle sole RDR non pubblica niente | ARC-02 |

**Non cambiare modello, domande o convertitore prima di ARC-01 e COD-01:** si rifà tutto, ed è il momento in cui un guasto fa più danni.

**Sicurezza:** nessuna credenziale nel codice. **Questo repository è pubblico** (controllato il 28-12): conviene renderlo privato.

## 8. Idee scartate

| Idea | Perché no |
|---|---|
| Docling al posto dei lettori di oggi | librerie e modelli pesanti, formato diverso, nessuna fonte su disegni CAD. Resta una prova su 10 documenti: dati giusti, tempo, memoria |
| Togliere pdfplumber | serve per le celle delle tabelle e il testo evidenziato |
| Chiamate raggruppate (batch) | Haiku 5.5 su Bedrock non le ha [4] |
| Cache delle domande | con Haiku meno di 1 $ su 4.700 pagine (stimato) |
| Leggere lo stesso PDF da più parti insieme | PDFium non lo permette. Si può aspettare insieme il modello (ARC-04) |
| Aggiornare l'indice a pezzi | rifarlo intero costa pochi secondi |
| Database, code, più servizi | troppi pezzi per 700 documenti |
| Cancellare le versioni vecchie dell'indice per età | quella in uso può essere vecchia |

## 9. Piano di implementazione

| Quando | Che cosa |
|---|---|
| **1. Rapidi** (un commit `miglioria:` ciascuno) | COD-17 con COD-01 · COD-02 · COD-03 · COD-06 · ARC-06 |
| **2. Prima degli orari automatici** | ARC-01 · ARC-02 · ARC-03 · COD-08 · ARC-04, passi 1 e 2 |
| **3. Indice, senza rifare i documenti** | COD-09 · COD-10 · COD-04 |
| **4. Un cambio grande, tutto insieme** | prova di Haiku · COD-05 · COD-11 · COD-12 · COD-16 · ARC-04, passo 3 · poi ARC-05 |
| **5. Dopo** | ARC-07 · COD-07 · COD-13, 14, 15, 18 · ordine su S3 |

**Perché la fase 4 è insieme:** un documento già fatto si rifà solo se cambia il file, il modello o la versione del convertitore. Queste
migliorie valgono per tutti solo rifacendo tutto, e si paga: meglio una volta sola. COD-05 si può provare prima gratis, rileggendo i JSON già
salvati, senza modello.

**Ordine su S3** (chiesto): non analizzato qui, perché serve sapere quali cartelle legge il programma. Regola già fissata: gli originali non si toccano.

**Prima di tutto servono**, da `docs/COPILOT.md`: passo 1 (i conteggi delle RN) e passo 2 (i file d'appoggio dei test).

## 10. Limiti dell'analisi

- Niente AWS vero: S3, Bedrock ed ECS sono finti. I 12 s a pagina e i 30-40 ms di S3 sono ipotesi.
- Nessun documento vero: non si sa quanto spesso capitino i casi di 6.2, né quanto Haiku legga bene i disegni.
- Non visti: orari, ruoli e memoria del contenitore su AWS, limiti di Bedrock dell'account, il notebook, i test rimasti sul PC.
- Tre file di test non partono qui, perché mancano i loro file d'appoggio.
- Oggi i giri partono da SageMaker. ARC-02 e ARC-03 parlano di ECS, dove si vuole arrivare: segno di vita e lucchetto servono comunque.
- Un altro agente, che non aveva partecipato, ha rifatto le prove principali; il testo è già corretto con le sue osservazioni.
- Le pagine AWS sono state lette dai risultati della ricerca, non aperte per intero.

### Fonti

1. <https://docs.aws.amazon.com/AmazonECS/latest/developerguide/tasks-scheduled-eventbridge-scheduler.html>
2. <https://docs.aws.amazon.com/scheduler/latest/UserGuide/getting-started.html>
3. <https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html>
4. <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html>
5. <https://platform.claude.com/cookbook/multimodal-crop-tool>
6. <https://arxiv.org/html/2408.09869v5> (Docling)
