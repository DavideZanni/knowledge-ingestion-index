# Migliorie del codice

Che cosa conviene fare adesso (sezioni 1, 2 e 6) e che cosa è già scritto nel codice (sezione 3). I percorsi partono da `src/ingestion/`.
L'analisi completa del 28-12 (problema, alternative e prove di ogni voce fatta) è nella versione `8f94303` di questo file.
La validazione ha il suo documento, con lo stesso nome, nel suo repository (`cycle-validation-v2`).

## 1. Le 5 da cui partire

| | Che cosa | Perché prima | Impegno | Rischio |
|:-:|---|---|:-:|:-:|
| 1 | **MI-01** · Confronto prima e dopo sulle RN vere | dice se i controlli nuovi bocciano meno documenti buoni | basso | nessuno, 0 $ |
| 2 | **MI-02** · Un giro vero di prova | finora S3 e modello erano finti | basso | basso, costa |
| 3 | **MI-03** · Controlli automatici a ogni push su GitHub | un errore si vede subito, come nella validazione | basso | nessuno |
| 4 | **MI-04** · Rifare i documenti già letti, una volta sola | le migliorie valgono per tutti, non solo per i nuovi | medio | medio, costa |
| 5 | **MI-05** · Togliere il codice mai usato | circa 2.700 righe in meno da leggere | basso | basso, ma si tolgono anche i suoi test: decide Davide |

## 2. Tutte le proposte

**Nessuna è nel codice.** Le stime sono segnate; il resto è misurato o letto nel codice. **Niente parte da solo:** nessun orario automatico.

**MI-01 · Confronto prima e dopo** · priorità alta · chi: Davide (`docs/COPILOT.md`, passi 1 e 2)
- **Problema:** nel giro vero 318 documenti sono risultati incompleti, quasi tutti RN (305 su 370). Le regole nuove (`verify/evidence.py`,
  `verify/numbers.py`) sono provate solo con esempi inventati.
- **Soluzione:** rifare il controllo sulle letture già salvate, senza modello. **Beneficio:** meno documenti da guardare a mano. **Rischi:** nessuno.
- **Come si misura:** quante RN bocciate prima e dopo, e per quale motivo.

**MI-02 · Un giro vero di prova** · priorità alta · chi: Davide, con un blocco scritto da Claude (passo 6)
- **Problema:** `batch.py` (`Run`, `run`) è provato con S3 e modello finti. **Soluzione:** prima una piccola
  prova che non tocca niente (comando `trial`, blocco 2.8, fatto il 30-12), poi il giro vero con un tetto di spesa.
- **Rischi:** basso, le letture buone non si perdono. **Come si misura:** esito, tempo e spesa in `ultimo.md`; la validazione apre l'indice.

**MI-03 · Controlli a ogni push** · priorità alta · chi: Claude
- **Problema:** qui non c'è nessun controllo automatico. Sul PC i test partono solo al rilascio (`buildspec.yml`).
- **Soluzione:** un file come `controlli.yml` della validazione: test, `ruff` e `mypy`. Niente rilascio. **Rischi:** nessuno.
- **Come si misura:** ogni push ha il segno verde o rosso, in un paio di minuti (stima).

**MI-04 · Rifare i documenti già letti** · priorità alta · chi: decide Davide, **costa**
- **Problema:** un documento si rilegge solo se cambia il file, il modello o la versione del convertitore. Quelli già letti hanno i difetti di prima.
- **Soluzione:** una volta sola, dopo MI-01, MI-02 e la scelta del modello (MI-06). Prima 20 documenti, poi il resto.
- **Beneficio:** indice tutto uguale. **Rischi:** medi: un guasto a metà; per questo il risultato buono di prima resta (`Run._worse`).
- **Come si misura:** pagine non lette e documenti ⚠️ in `documenti.md`, prima e dopo; spesa del giro.

**MI-05 · Togliere il codice mai usato** · priorità media · chi: Claude, dopo il conteggio sul PC (`docs/COPILOT.md`, passo 7)
- **Problema:** `publish/` e `report_page.py` (2.709 righe) non servono al giro, tranne pochi tipi. I comandi `review`, `rollback` e `publish` di
  `cli.py` si fermano sempre. Ci sono anche nomi isolati, come `knowledge/stores.py` `MemoryStore` e `extractors/tm.py` `pick_tm_current`.
- **Contato sul PC il 30-12:** li usano 15 file, quasi tutti test di quel codice. **Soluzione:** spostare i tipi, togliere il resto **con i suoi test**.
  **Rischi:** si perdono correzioni a mano e ritorno indietro del vecchio modo di pubblicare. Decide Davide; per ora resta.
- **Come si misura:** righe tolte, tutti i test del PC verdi.

**MI-06 · Haiku al posto del modello di oggi** · priorità media · impegno medio · **costa** la prova
- **Problema:** non si sa se un modello più piccolo legge altrettanto bene (`llm.py`, `prompts/`).
- **Soluzione:** 30 documenti letti due volte, contando a mano numeri giusti, pagine non lette e spesa. Su Bedrock Haiku 5.5 non ha le chiamate
  raggruppate né il livello «Flex» scontato [1]: il risparmio è solo il prezzo del modello.
- **Rischi:** la seconda lettura è già pensata per Haiku: con lo stesso modello due volte gli errori possono essere uguali.
- **Come si misura:** numeri sbagliati ogni 100 pagine e spesa a pagina.

**MI-07 · Più documenti insieme** · priorità media · impegno basso
- **Problema:** oggi 4 documenti e 4 pagine (`INGESTION_RUN_WORKERS`, `INGESTION_PAGE_WORKERS`). Rifare tutto: circa 349 minuti con 4, 175 con 8
  (simulato, con 12 s a chiamata).
- **Soluzione:** salire a 8 solo dopo MI-02, guardando gli errori «troppe richieste». **Rischi:** Bedrock rifiuta le richieste di troppo.
- **Come si misura:** durata e richieste rifiutate nel rapporto.

**MI-08 · I disegni letti dalla validazione** · priorità media · impegno alto
- **Problema:** con `INGESTION_FIGURES=1` le quote sono nell'indice come righe `>`; la validazione le legge come testo qualunque, non come «lette da un
  disegno».
- **Soluzione:** 1) una decina di disegni veri, contando le quote giuste; 2) la validazione impara a riconoscere quelle righe. **Rischi:** alti: una
  quota letta male può cambiare un esito. Per questo l'interruttore è spento e una quota non confermata entra senza il numero.
- **Come si misura:** quote giuste su quote totali, contate a mano.

**MI-09 · Docling a confronto** · priorità bassa · impegno medio
- **Problema:** le tabelle complicate dei PDF passano da `readers/pdf.py`, scritto a mano. **Soluzione:** Docling [2] su 10 documenti, senza cambiare niente.
- **Rischi:** librerie e modelli pesanti. Il rapporto tecnico dice da 2 a 6 secondi a tabella. **Come si misura:** celle giuste, tempo, memoria.

**MI-10 · Le funzioni più intrecciate** · priorità bassa · impegno medio
- **Problema:** `verify/evidence.py` `verify_evidence` (59 strade diverse, misurate con `radon`), `document_markdown.py` `document_from_pages` (44),
  `extractors/repair.py` `extract_repair` (37), `batch.py` `Run.execute` (32).
- **Soluzione:** dividerle quando ci si lavora, dopo aver portato le correzioni sul PC: prima, ogni riga spostata può far fallire il blocco 2.1.
- **Rischi:** medi se fatte insieme. **Come si misura:** stessi JSON e stesso Markdown.

**MI-11 · Lo stesso Python ovunque** · priorità bassa · impegno basso
- **Problema:** il rilascio usa Python 3.12 (`Dockerfile`, `buildspec.yml`), il PC 3.13. **Soluzione:** uno solo. **Rischi:** bassi.
- **Come si misura:** stessi test verdi sul PC e nel rilascio.

**MI-12 · Ordine su S3** · priorità bassa · impegno medio · chi: Davide sceglie
- **Problema:** non si sa quali cartelle vecchie servono ancora. **Soluzione:** prima un elenco, poi si decide insieme. Gli originali (`raw/`) non si toccano.
- **Rischi:** togliere qualcosa che un altro usa. **Come si misura:** cartelle senza lettori, contate prima.

**Sicurezza:** nessuna credenziale nel codice. **Questo repository è pubblico:** conviene renderlo privato.

## 3. Fatte il 28-12

Provate qui con documenti inventati, S3 e modello finti. **Sul PC e su AWS non ancora.**

| Voce | Stato | Che cosa fa adesso | Che cosa manca |
|---|:-:|---|---|
| ARC-01 | ✅ | un guasto o il tetto di spesa non tolgono il risultato buono; dopo 3 prove fallite un file non si ripaga | — |
| ARC-02 | ✅ | `run --only RDR` lavora solo le RDR e pubblica l'indice intero | gli orari: **niente di automatico, deciso da Davide** |
| ARC-03 | ✅ | il lucchetto ha un segno di vita: dopo 30 minuti di silenzio si libera. Uno stop salva il rapporto | — |
| ARC-04 | ✅ | 4 documenti e 4 pagine insieme, i lunghi per primi | i limiti veri di Bedrock |
| ARC-05 | 🟡 | disegni, foto e tabelle incollate letti nel giro (`INGESTION_FIGURES=1`) o a mano (`figures`), ogni quota «confermato» o «da verificare» | la prova su disegni veri; poi MI-08 |
| Testo dal PDF | 🟡 | le pagine semplici di RN e RI senza modello (`INGESTION_PDF_FIRST=1`); un dubbio e la pagina va al modello | la prova sui documenti veri |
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
| Pulizia | ✅ | letti tutti i moduli in uso; regole ripetute (pagine, intestazioni, trattini, stato del documento, domanda delle RDR) scritte una volta sola | `publish/`: prima la foto dei test del PC (MI-05) |

**Diverso dalla proposta**

- COD-05 non fa fallire nessun test di prima. Resta un caso che non si vede: due valori scambiati tra righe, quando il PDF non ha celle.
- COD-04 non ha bisogno di una scadenza su S3: il file si svuota da solo.
- ARC-05 nel giro è spento finché non si accende. Lo stesso modello usato due volte non vale come conferma.

## 4. Idee scartate

| Idea | Perché no |
|---|---|
| Docling al posto dei lettori di oggi | librerie e modelli pesanti, formato diverso, nessuna fonte su disegni CAD. Resta una prova a confronto (MI-09) |
| Togliere pdfplumber | serve per le celle delle tabelle e il testo evidenziato |
| Chiamate raggruppate (batch) | Haiku 5.5 su Bedrock non le ha [1] |
| Cache delle domande | con Haiku meno di 1 $ su 4.700 pagine (stimato) |
| Leggere lo stesso PDF da più parti insieme | PDFium non lo permette. Si può aspettare insieme il modello (ARC-04) |
| Aggiornare l'indice a pezzi | rifarlo intero costa pochi secondi |
| Database, code, più servizi | troppi pezzi per 700 documenti |
| Cancellare le versioni vecchie dell'indice per età | quella in uso può essere vecchia |

## 5. Limiti

- Niente AWS vero: S3, Bedrock ed ECS sono finti. I 12 s a pagina e i 30-40 ms di S3 sono ipotesi.
- Nessun documento vero: non si sa quanto spesso capitino i difetti trovati, né quanto Haiku legga bene i disegni.
- Non visti: ruoli e memoria del contenitore su AWS, limiti di Bedrock dell'account, il notebook, i test rimasti sul PC.
- Le pagine citate sono state lette dai risultati della ricerca, non aperte per intero.

## 6. In che ordine

1. **Subito, 0 $:** MI-01, MI-03.
2. **Poi:** MI-05 (il conteggio si fa insieme al passo 1), MI-02.
3. **Una volta sola, si paga:** MI-06 e, con il modello scelto, MI-04; dentro, MI-07.
4. **Dopo:** MI-08, MI-12.
5. **Quando capita:** MI-09, MI-10, MI-11.

## 7. Fonti

1. <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html>
2. <https://arxiv.org/html/2408.09869v5> (Docling)
