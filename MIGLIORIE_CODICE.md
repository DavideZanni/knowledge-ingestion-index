# Migliorie del codice

Che cosa conviene fare adesso (sezioni 1, 2 e 7), quanto costa (sezione 4) e che cosa è già scritto nel codice (sezione 3). I percorsi partono da
`src/ingestion/`. **Analisi rifatta il 30-12-2026 a 0 $**, con documenti, S3 e modello finti; i numeri «veri» vengono dalle prove fatte sul PC.
L'analisi del 28-12 è nella versione `8f94303` di questo file. La validazione ha il suo documento nel suo repository (`cycle-validation-v2`).

**In breve (aggiornato il 31-12):** l'architettura va bene e non cambia. Il 31-12 sono entrate nel codice MI-13, MI-14, MI-16, MI-19, MI-22, `--limit` per il giro (MI-02) e
il controllo dei numeri di MI-15. **La prova vera del 31-12 si è fermata a 8 $ dopo 24 documenti su 60:** la colpa era delle domande rimaste **senza risposta** (135 su 665, contate 6,22 $ al prezzo massimo; forse non pagate). Con 8 documenti insieme e meno immagini
la prova piccola è tornata a 1,12 $, con 3 domande senza risposta su 326. **La prova intera, rifatta con 8 insieme:** 4,18 $, 0 errori, nessun
numero perso rispetto a prima; ma 48 letti bene e 12 da controllare, perché il controllo dei numeri era troppo severo. Corretto. **La prova RN e RI che è seguita:** 27 letti bene e 6 da controllare su 33, 0 errori, 0 numeri sbagliati su 2.111,
2,85 $. Gli ultimi dubbi venivano quasi tutti da **fogli girati di lato**: adesso il programma li raddrizza (MI-23). Lo conferma la prossima prova (sezione 5).

## 1. Che cosa fare adesso

| | Che cosa | Perché | Chi | Costo |
|:-:|---|---|---|--:|
| 1 | **MI-19** · La prova piccola | ✅ fatta il 31-12: la spesa è tornata giusta | – | 1,12 $ |
| 2 | **MI-23** · La prova, solo RN e RI | dice se i fogli raddrizzati tolgono gli ultimi dubbi | Davide: `docs/COPILOT.md`, passo 2 | circa 3 $, tetto 5 $ più 2 $ |
| 3 | **MI-12** · S3 in ordine | senza doppioni il giro grande costa meno | insieme | 0 $ |
| 4 | **MI-02** · Il giro vero, pochi documenti alla volta | rifà i documenti già letti | Davide, con `--limit` | circa 46 $ in tutto |
| 5 | **MI-08** · I disegni letti dalla validazione | le quote ci sono, la validazione non le riconosce ancora | Claude, quando si torna a `cycle` | 0 $ |

### Ci sono migliorie di architettura?

**No, quella di fondo va bene:** un giro lanciato a mano, un programma per ogni documento, risultati su S3, un indice con le versioni. Aggiungere database, code, servizi REST
o altri modelli non toglierebbe errori: aggiungerebbe pezzi che si possono rompere. Le cose «di struttura» che contavano sono queste:

| Punto della struttura | Stato |
|---|---|
| Un documento che fa cadere il suo programma non ferma gli altri | ✅ MI-13 |
| Un dato è buono solo se lo dicono due modelli diversi | ✅ nei disegni e nelle riletture (MI-15, MI-19). Nelle scansioni le prime due letture sono dello stesso modello, ma si confrontano con la lettura di prima, fatta da un altro |
| Più documenti insieme senza perdere domande e senza fermarsi per il tetto | ✅ MI-14 e MI-16. Si resta a 8: con 16 la prova vera è stata più lenta (MI-07) |
| Il giro si può fare a pezzi, e riprende da dove era arrivato | ✅ MI-02 |
| Una cartella ordinata su S3, un documento una volta sola | da decidere insieme (MI-12) |
| I disegni arrivano fino alla validazione | da fare in `cycle` (MI-08) |

## 2. Tutte le proposte

«Misurato» vuol dire provato qui con dati finti; «vero» vuol dire visto nelle prove sul PC; «stima» è un
conto. **Niente parte da solo:** nessun orario automatico. **Rilegge?** dice se la modifica fa rifare, e ripagare, i documenti già letti.
Un **token** è un pezzetto di testo o di immagine: Bedrock conta e fa pagare quelli.

### Che cosa costa e che cosa serve, oggi

Dalla prova vera del 30-12 (60 documenti, 562 pagine, 1.137 chiamate, 4,66 $, 362 secondi, 8 documenti insieme): 58 letti bene, 2 da controllare.

| Passaggio | Modello | Spesa | A che cosa serve | Giudizio |
|---|---|--:|---|---|
| Testo dal PDF | nessuno | 0 $ | 25 pagine su 365 di RN e RI | resta: gratis e sicuro |
| Prima lettura della pagina | Haiku | 0,47 $ | 310 pagine tenute così | resta |
| Seconda lettura delle scansioni | Haiku | 0,19 $ | trova gli errori, ma con lo stesso modello | **il punto debole** (MI-15) |
| Rilettura della pagina in dubbio | Sonnet | 0,82 $ | 30 pagine tenute così | resta |
| Dati in dubbio guardati da vicino | Haiku e Sonnet | 0,84 $ | ha tolto quasi tutte le pagine «da guardare» | resta |
| Disegni e foto | Haiku | 0,55 $ | 423 figure | resta |
| Disegni, controllo | Sonnet | 1,72 $ | conferma le quote; è il 37% della spesa | già ridotto nel codice, da rimisurare (MI-18) |
| RDR | Haiku e Sonnet | 0,08 $ | decisione e pagine scansionate | resta |

### Da fare

**MI-15 · Contare i numeri sbagliati nelle pagine «buone»** · priorità alta · il primo passo 0 $ · Rilegge? sì, solo se si cambia modello
- **Problema:** nelle pagine solo immagine (168 su 365 in RN e RI) non c'è un testo del PDF con cui confrontare. Le due letture le fa lo **stesso**
  modello (`verify/cross_read.py`, `CrossReader`): se sbaglia due volte allo stesso modo, il numero sbagliato passa per buono.
- **Quanto spesso succede non si sa.** Se le due letture sbagliano allo stesso modo e la pagina non ha altri dubbi, l'errore passa: si vede nel codice e in una prova con un
  modello finto che ripete l'errore apposta. Quella prova non dice quante volte capita davvero. Vale anche per le pagine scansionate delle RDR (`documents.py`, `_RdrPages`).
- **Primo passo, 0 $: il comando c'è** (`trial_numbers.py`, `prova -Numeri`; ogni prova lo fa anche da sola). Nelle pagine solo immagine «buone» confronta i numeri di adesso con quelli
  letti prima da un altro modello. A schermo vanno solo i conteggi; l'elenco, con la riga, sta su S3 accanto alla prova: `numeri-diversi.md`. Chi ha ragione lo dice il foglio.
  **Contato il 31-12:** su 2.287 numeri nessuno diverso per una cifra sola, 13 da guardare, 429 «solo adesso», quasi tutti della testata.
- **Secondo passo, al massimo 2 $: fatto** (`trial_check.py`, `prova -Numeri -Davvero`; ogni prova lo fa da sola alla fine). Haiku e Sonnet guardano il foglio ingrandito senza sapere che
  cosa era stato letto. Restano da guardare a mano solo i numeri su cui non dicono lo stesso o su cui la lettura di adesso ha torto. Provato con modelli finti, non ancora sui documenti veri.
  **Limite:** un numero sbagliato che nella stessa pagina c'è anche giusto da un'altra parte non si vede.
- **Il primo controllo vero (31-12, 24 documenti):** 298 numeri, 68 della testata, 4 guardati dai modelli per 0,01 $: 1 giusto adesso, **3 giusti prima**, persi tutti nella stessa pagina scansionata.
  Quindi l'errore esiste.
- **Terzo passo: fatto** (`documents.py` `_with_previous`, `extractors/repair_numbers.py`, `verify/page_numbers.py`). Durante il giro, una pagina buona perché due letture dicono lo stesso si confronta con la lettura in uso,
  se l'ha fatta un altro modello. Haiku e Sonnet guardano sul foglio i numeri diversi, senza sapere quali fossero: un numero letto male si cambia, una riga persa si rimette (senza modello, se le righe vicine
  sono uguali); se non si riesce la pagina diventa «da guardare»; se i due modelli non dicono lo stesso non cambia niente. È lo stesso confronto che si fa alla fine di ogni prova.
  La **prima versione non ha funzionato** nella prova piccola: guardava solo i dati «da provare» (misure e codici), non i numeri interi, e solo le scansioni. Costa solo per le pagine con un numero diverso. **Sui documenti veri** (31-12, 60 documenti): giusto prima 0, giusto adesso 28,
  nessuno dei due 2, non decisi 2. Se i due modelli non trovano il numero, la pagina è da guardare solo per una misura. Vale per RN e RI già letti prima (702 documenti con le RDR); un documento **nuovo** non ha una lettura di prima.
- **Soluzioni per i documenti nuovi:** a) la seconda lettura delle scansioni la fa Sonnet: circa +4 $ ogni 60 documenti e circa +50 $ su 702 (stima); b) Haiku legge la seconda volta la pagina
  divisa in pezzi ingranditi: circa +3 $ su 702, ma resta lo stesso modello; c) lasciare così, se il primo passo non trova errori. Sonnet su una pagina ogni cinque serve a
  misurare, non a correggere. **Si decide dopo il controllo sulla prova nuova.**
- **La a adesso si può provare:** `prova -Seconda sonnet`. Prima Sonnet avrebbe dato ragione a sé stesso; dal 31-12 conferma solo un modello diverso (`repair_reader.py`, `documents.py`).
- **Come si misura:** numeri sbagliati ogni 100 pagine buone, contati sul foglio. **Tornare indietro:** si rimette Haiku come secondo modello.

**MI-07 · Più documenti insieme** · priorità alta · impegno basso · Rilegge? no
- **Stima corretta.** I 349 minuti di prima erano sbagliati: contavano 4 **domande** insieme e 12 secondi l'una, dimenticando che ogni documento legge 4
  pagine insieme. Ripetendo i 60 tempi veri dei documenti, più il 15% visto nella prova per avvio e coda finale. I token sono milioni al minuto, stimati dalle 1.137
  domande vere contando circa una domanda su sei a Sonnet:

| Documenti insieme | 702 documenti | 2.900 documenti | Haiku, milioni di token al minuto (limite 10) | Sonnet (limite 3) |
|--:|--:|--:|--:|--:|
| 4 | 140 min | 580 min | 1,8 | 0,4 |
| 8 | 70 min | 285 min | 3,6 | 0,7 |
| 12 | 47 min | 190 min | 5,4 | 1,1 |
| **16** | **35 min** | **145 min** | **7,2** | **1,4** |
| 24 | 24 min | 97 min | 10,8: **troppi** | 2,1 |

- **Provato con 16 il 31-12: peggio.** 2,3 domande al secondo contro 3,1 con 8. Con 16 sono rimaste senza risposta 135 domande su 665, con 8 circa 20 su 1.100: probabilmente la rete del PC non ce la fa con tante immagini insieme. La prova
  torna a 8; si riprova con 12 quando la spesa è a posto.
- **Oggi** il giro ne legge 4 insieme, se non si dice altro; la prova del blocco 2.5 ne legge 8.
- **Che cosa limita davvero:** con 8 l'attesa del modello; da 24 in su il limite di Bedrock; in un contenitore piccolo il processore (MI-17). In una prova da
  60 documenti, oltre 16 non si guadagna: comanda il documento più lungo.
- **I limiti** sono quelli normali scritti da AWS [2][3] (per Sonnet il più basso trovato); quelli del vostro account possono essere diversi: si guardano in «Service Quotas», regione di Milano.
- **Soluzioni:** a) 16 documenti e 4 pagine (`INGESTION_RUN_WORKERS=16`); b) 12 documenti e 8 pagine: finisce dopo (46 minuti contro 40, in una simulazione a parte con tempi inventati), ma accorcia i
  documenti lunghi; c) restare a 8. **Consigliata c per ora**, poi 12. Non serve codice nuovo, solo il numero.
- **Come si misura:** rifiutate sotto l'1%, pagine non lette 0, minuti. **Tornare indietro:** si rimette 8.

**MI-17 · Un contenitore abbastanza grande** · priorità media, prima di un giro grande su AWS · impegno basso · Rilegge? no
- **Problema:** un giro non è solo attesa del modello. Misurato: circa mezzo secondo di processore a pagina, soprattutto per creare le
  immagini, e fino a 457 MB per ogni documento aperto. Con 702 documenti sono circa 58 minuti di un processore solo. Le pagine finte sono più sporche di quelle
  vere: il numero vero è probabilmente più basso.
- **Soluzioni:** a) per 16 documenti insieme 4 processori e 16 GB; b) con 2 processori e 8 GB non superare 8 documenti; c) non guardare: un contenitore piccolo
  può finire la memoria e far cadere i programmi (MI-13). **Consigliata a.** La grandezza di oggi non è nota.
- **Come si misura:** processore e memoria del compito durante un giro. **Rischi:** costa qualcosa in più, solo mentre gira.

**MI-18 · Meno Sonnet sui disegni** · priorità bassa · per ora niente da fare · Rilegge? sì, se cambia la domanda
- **Com'è oggi:** è la voce più grande, 1,72 $ su 4,66 $. Ma `figures.py` manda già a Sonnet solo i riquadri con un dato in dubbio, quando si sa quali sono, e dopo quella prova non gli fa
  più scrivere la descrizione: la prossima prova dovrebbe costare circa 0,4 $ in meno (stima: prima che la scrivesse, la voce era 1,27 $).
- **Soluzioni:** a) guardare la spesa della prossima prova; b) togliere Sonnet: si risparmia tutto, ma tante quote restano «da verificare»; c) controllare solo le
  quote che la validazione usa, quando si saprà quali (MI-08). **Consigliata a**, poi c.
- **Come si misura:** «disegni e foto, Sonnet» nella prova, con quote confermate non meno di 276.

**MI-20 · Le risposte pagate salvate prima** · priorità bassa · impegno medio · Rilegge? no
- **Problema:** `batch.py`: le risposte già pagate si salvano solo quando il documento finisce. Se il programma cade o il giro si interrompe, si ripagano.
- **Quanto pesa:** poco, circa 0,08 $ a documento; con 16 aperti circa 1,30 $ al massimo. **Soluzioni:** a) scriverle man mano in un file provvisorio; b) lasciare
  così. **Consigliata b**, finché i programmi non cadono davvero.

**MI-21 · Meno lavoro per il processore** · priorità bassa · impegno basso · Rilegge? no
- **Problema:** `extractors/rdr.py` `read_layout` e `documents.py` `_with_figures` analizzano due volte lo stesso PDF: circa 0,6 s a RDR, in tutto 3 minuti di processore.
- **Soluzione:** passare la prima analisi alla seconda. **Quando:** se il processore diventa il limite (MI-17).

**MI-02 e MI-04 · Il giro vero, che rifà i documenti già letti** · priorità alta · chi: decide Davide, **costa** · Rilegge? sì, è il suo scopo
- **Attenzione: sono la stessa spesa.** Il modo di leggere è cambiato, quindi il **primo** giro normale (`run`) rilegge da solo tutte le RN, RI e RDR: circa 54 $ per 702 documenti. Non
  serve toccare `CONVERTER_VERSION`; quella serve solo dopo, se cambiano ancora le regole. Il tetto, se non si scrive, è 300 $.
- **Si parte in piccolo:** `run --only RI` (7 documenti, circa 0,70 $), poi `run --only RDR --limit 20`, e così via: ogni giro va avanti da dove era arrivato quello prima. In tutto le RDR
  circa 19 $ e le RN circa 34 $, sempre con `INGESTION_MODEL_SPEND_CAP_USD` circa una volta e mezza la spesa prevista. Tutto subito: **no**.
- **Prima:** la prova intera e la risposta di MI-15. **Rischi:** un guasto a metà; il risultato buono di prima resta (`Run._worse`) e il giro dopo riprende da lì.
- **Come si misura:** esito, tempo e spesa in `ultimo.md`; pagine non lette e documenti ⚠️ in `documenti.md`; la validazione apre l'indice. **Tornare indietro:** `index --to`.
- **Prima di passare a 2.900 documenti:** togliere i doppioni e scegliere quali RN servono (MI-12). Ogni 100 documenti in meno sono circa 7,70 $.

**MI-08 · I disegni letti dalla validazione** · priorità media · impegno alto · Rilegge? no
- **Problema:** le quote sono nell'indice come righe `>`; la validazione le legge come testo qualunque. **Soluzione:** 1) una decina di disegni veri, contando le quote giuste;
  2) la validazione impara a riconoscere quelle righe. Un valore diverso letto in un disegno è un Warning, mai un Errore.
- **Rischi:** alti: una quota letta male può cambiare un esito; per questo una quota non confermata entra senza il numero. **Come si misura:** quote giuste su quote totali, contate a mano.

**MI-12 · Ordine su S3** · priorità media · impegno medio · si decide insieme · Rilegge? sì, se cambia il percorso dei documenti
- **Problema:** doppioni e cartelle vecchie, non si sa quali servono. L'elenco è fatto (`docs/MEMORIA.md`, «S3 in ordine»). **Già deciso:** si copia, non si sposta, con un filtro; gli originali (`raw/`) non si toccano. Serve prima della
  crescita a 2.900 documenti. **Rischi:** togliere qualcosa che un altro usa. **Come si misura:** cartelle senza lettori, contate prima.

**MI-05 · Togliere il codice mai usato** · priorità bassa · chi: decide Davide · Rilegge? no
- `publish/` e `report_page.py` (2.709 righe) non servono al giro, tranne pochi tipi. Contato sul PC: li usano 15 file, quasi tutti test di quel codice.
  I comandi `review`, `rollback` e `publish` si fermano sempre. **Rischi:** si perdono le correzioni a mano e il ritorno indietro del vecchio modo di pubblicare. Per ora resta.
- **Come si misura:** righe tolte, tutti i test del PC verdi.

**MI-03 · Controlli a ogni push** · priorità media · **serve un sì** · Rilegge? no
- Test, `ruff` e `mypy` a ogni push, come nella validazione. Sono solo controlli: non leggono documenti e non fanno partire la pipeline.
  **Rischi:** nessuno. **Come si misura:** ogni push ha il segno verde o rosso.

**MI-09 · Docling a confronto** · priorità bassa · Tabelle complicate: 10 documenti letti anche con Docling [6], senza cambiare niente. Pesante: da 2 a 6 secondi a
tabella. **Rischi:** librerie e modelli grandi. **Come si misura:** celle giuste, tempo, memoria.

**MI-10 · Le funzioni più intrecciate** · priorità bassa · `verify_evidence` (59 strade diverse, misurate con `radon`), `document_from_pages` (44), `extract_repair` (37),
`Run.execute` (32): si dividono quando ci si lavora, e dopo aver portato le correzioni sul PC, se no può fallire il blocco 2.1. **Come si misura:** stessi JSON e stesso Markdown.

**MI-11 · Lo stesso Python ovunque** · priorità bassa: dopo MI-13 il blocco non c'è più · impegno basso
- Il rilascio usa 3.12, il PC 3.13. MI-13 mostra che anche il numero piccolo conta: conviene scrivere la versione intera anche in `buildspec.yml`.
  **Rischi:** bassi. **Come si misura:** stessi test verdi sul PC e nel rilascio.

### Fatte o superate

| Voce | Stato |
|---|---|
| **MI-01** · Confronto prima e dopo sulle RN | ✅ fatto il 30-12: pagine bocciate da 1.213 a 403 |
| **MI-13** · Un programma che cade non blocca il giro | ✅ 31-12 (`pool.py`): quello caduto si tiene da parte fino alla fine. Provato anche con Python 3.12.3, dove prima si bloccava |
| **MI-14** · Aspettare di più quando Bedrock rifiuta | ✅ 31-12 (`llm.py`): 6 tentativi solo per «troppe richieste», 3 per il resto. Una domanda sempre rifiutata aspetta 4-8 minuti. Simulato: perse da 10,9% a 0,6% |
| **MI-16** · Prenotare la spesa giusta | ✅ 31-12 (`llm.py`): 4.000 token per disegni e dubbi; una risposta tagliata si richiede una volta con 16.000; senza rete non si conta niente. Le risposte pagate di documenti rimasti a metà non si riusano, una volta sola |
| **MI-19** · Le quote «da verificare» | ✅ 31-12 (`figures.py`): l'ultimo sguardo da vicino lo danno due modelli diversi. Sonnet riceveva fino a 12 pezzi ingranditi a pagina, circa 23.000 token: domande troppo pesanti, 53 su 105 senza risposta e contate 5,42 $. Corretto lo stesso giorno: al massimo 3 pezzi, solo dove Haiku vede il dato in dubbio. La spesa stimata ora conta la grandezza delle immagini |
| **MI-22** · Le istruzioni uguali, pagate meno | ✅ 31-12 (`llm.py`): Bedrock le ricorda, e il conto della spesa lo sa. Se un modello non lo accetta si richiede senza. Al massimo 5 $ su 54 (stima) |
| **MI-23** · I fogli girati di lato e gli ultimi dubbi | ✅ 31-12, 0 $: il foglio di lato si raddrizza (`readers/upright.py`); un dubbio che le altre pagine chiariscono cade (`repair_context.py`); la testata in una o due righe è la stessa (`page_numbers.py`); le sigle di un disegno valgono anche senza `[FIGURE]` (`repair_verify.py`). Prompt, firma dei risultati e `CONVERTER_VERSION` non cambiano |
| **MI-15**, protezione · **MI-02**, `--limit` | ✅ 31-12: un modello non conferma sé stesso; il giro si può fare pochi documenti alla volta |
| **MI-06** · Haiku al posto di Sonnet | ✅ misurato: Haiku legge, Sonnet guarda i dubbi. Resta solo la domanda di MI-15 |

**Sicurezza:** nessuna credenziale nel codice. **Questo repository è pubblico:** conviene renderlo privato.

## 3. Fatte il 28-12

Provate qui con documenti inventati, S3 e modello finti. Dal 30-12 sono sul PC, nel ramo di prova, e la lettura è provata su 60 documenti veri. **Il giro
che scrive nell'indice non ancora.**

| Voce | Stato | Che cosa fa adesso | Che cosa manca |
|---|:-:|---|---|
| ARC-01 | ✅ | un guasto o il tetto di spesa non tolgono il risultato buono; dopo 3 prove fallite un file non si ripaga | — |
| ARC-02 | ✅ | `run --only RDR` lavora solo le RDR e pubblica l'indice intero | gli orari: **niente di automatico, deciso da Davide** |
| ARC-03 | ✅ | il lucchetto ha un segno di vita: dopo 30 minuti di silenzio si libera. Uno stop salva il rapporto | — |
| ARC-04 | ✅ | 4 documenti e 4 pagine insieme, i lunghi per primi | i limiti veri di Bedrock |
| ARC-05 | 🟡 | disegni, foto e tabelle incollate letti da soli nel giro, o a mano (`figures`), ogni quota «confermato» o «da verificare» | contare a mano le quote giuste; poi MI-08 |
| Testo dal PDF | ✅ | le pagine semplici di RN e RI senza modello, da solo a ogni giro; un dubbio e la pagina va al modello | — (30-12: 25 pagine su 365) |
| ARC-06 | ✅ | un indice finto, provato qui e aperto dalla validazione | il test uguale nella repo della validazione |
| ARC-07 | 🟡 | `index`: mostra l'indice, torna a una versione, la ferma, accetta un calo | togliere il codice mai usato (`publish/`, `report_page.py`): prima serve la foto dei test del PC: alcuni lo usano |
| COD-01, 17 | ✅ | un file che fa cadere il programma fallisce da solo; il giro ha i suoi test | — |
| COD-02 | ✅ | una pagina non letta si vede nel testo | — |
| COD-03 | ✅ | gli errori di rete si riprovano | — |
| COD-04 | ✅ | le risposte pagate di un documento rimasto a metà si riusano; quando riesce, il file si svuota | — |
| COD-05 | ✅ | R0.5 letto R0.8 si vede; `R 0.5`, `Ø 12.5`, celle unite e testate ripetute non si bocciano | —, confrontato sulle RN vere il 30-12 |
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
- Lo stesso modello usato due volte non vale come conferma.

## 4. Tre configurazioni a confronto

Spesa partendo dalla prova vera (0,077 $ in media a documento, con i tipi in proporzione); per 2.900 documenti è un conto con gli stessi tipi, da rifare
quando si sa quali RN servono. Prezzi: quelli del codice per i profili `eu.` (Haiku 0,11 e 0,55 $, Sonnet 2,20 e 11 $ per milione di token). Tempi con 16 documenti insieme.

| | Più economica | **Consigliata** | Più precisa |
|---|---|---|---|
| Prima lettura | Haiku | **Haiku** | Haiku |
| Seconda lettura delle scansioni | Haiku | **Haiku** (da confermare con MI-15) | Sonnet |
| Pagine e dati in dubbio | Sonnet | **Sonnet** | Sonnet |
| Disegni | solo Haiku | **Haiku, poi Sonnet nei dubbi** | Haiku, poi Sonnet |
| 702 documenti (stima) | circa 34 $, 30 min | **circa 54 $, 35 min** | circa 104 $, 40 min |
| 2.900 documenti (stima) | circa 140 $, 125 min | **circa 222 $, 145 min** | circa 430 $, 165 min |
| A pagina corretta | circa 0,005 $ | **circa 0,008 $** | circa 0,016 $ |
| Che cosa si perde | più quote «da verificare» | **niente rispetto a oggi** | il doppio della spesa |

**Perché la consigliata:** è la catena già provata su documenti veri: 1 pagina «da guardare» su 365 in RN e RI. La più precisa conviene solo se il primo passo di MI-15
trova numeri sbagliati. I minuti della più economica e della più precisa sono stime a occhio. **Il disegno dell'architettura non cambia**, quindi non c'è un diagramma nuovo.

## 5. La prova a pagamento che conviene

**Le RDR sono a posto** (27 su 27). **Restano RN e RI** (`docs/COPILOT.md`, passo 2), 8 documenti insieme.

- **Documenti:** le stesse 26 RN e 7 RI. **Configurazione:** quella consigliata. **Spesa:** circa 3 $ (stima), **tetto 5 $**, più il controllo dei numeri, tetto 2 $.
- **Si confronta con l'ultima** (31-12, 12:20 UTC): 27 letti bene e 6 da controllare, 8 pagine da guardare su 365.
- **Sì** alle correzioni se: letti bene almeno 28 su 33; pagine da guardare non più di 6; «giusto prima» 0; numeri di prima ritrovati non meno di adesso; domande rifiutate sotto l'1%.
  I minuti qui dicono poco: con 60 documenti comanda il più lungo. **No** se una di queste manca: si guarda il motivo.

**Una seconda prova, solo se il primo passo di MI-15 trova almeno un numero sbagliato nelle pagine buone:** Sonnet come seconda lettura sulle stesse 26 RN e 7 RI
(`prova -Seconda sonnet`). Circa 7 $, tetto 14 $. **Sì** a Sonnet se trova altri numeri sbagliati che oggi passano per buoni; **no** se non ne trova.

## 6. Idee scartate, limiti

| Idea | Perché no |
|---|---|
| Docling al posto dei lettori di oggi | librerie e modelli pesanti, formato diverso, nessuna fonte su disegni CAD. Resta una prova a confronto (MI-09) |
| Togliere pdfplumber | serve per le celle delle tabelle e il testo evidenziato |
| Chiamate raggruppate (batch) | Haiku 5.5 su Bedrock non le ha [1] |
| Cache delle domande solo con Haiku | meno di 1 $ su 4.700 pagine (stimato). Con Sonnet il conto cambia: fatto, MI-22 |
| Leggere lo stesso PDF da più parti insieme | PDFium non lo permette. Si può aspettare insieme il modello (ARC-04) |
| Aggiornare l'indice a pezzi | rifarlo intero costa pochi secondi |
| Database, code, più servizi | troppi pezzi per 700 documenti |
| Cancellare le versioni vecchie dell'indice per età | quella in uso può essere vecchia |
| Passare a Sonnet 5.6 | stesso prezzo di Anthropic, ma su Bedrock non risulta un profilo europeo sicuro: le pagine di AWS si contraddicono [4][5]. I documenti EJ200 restano in Europa |
| Scrivere su S3 in parallelo | misurato: 0,2 s a documento; con 16 insieme ne finisce uno ogni 3 s circa. Non è lui il limite |
| Far partire un disegno prima che tutte le pagine siano lette | misurato: -9% di tempo, ma alla domanda sul disegno mancherebbero le righe delle altre pagine. Bastano più documenti insieme |
| Immagini più compresse (JPEG) | il processore lavora 10 volte meno, ma il modello vedrebbe un'altra immagine: rischio sui numeri piccoli |
| Immagini PNG meno compresse | misurato: solo il 17% in meno di lavoro |

**Limiti di questa analisi**

- Niente AWS vero: S3, Bedrock ed ECS sono finti. I tempi con più documenti ripetono quelli veri dei 60, e valgono se Bedrock risponde alla stessa velocità.
- Le pagine finte si somigliano troppo e finiscono più spesso a Sonnet di quelle vere: per questo le spese vengono solo dalle prove vere.
- Le scansioni finte sono molto sporche: il lavoro del processore è probabilmente più basso sui documenti veri.
- Quanto spesso Haiku sbaglia due volte allo stesso modo non si sa: è la domanda di MI-15.
- Non visti: grandezza del contenitore su AWS, limiti di Bedrock dell'account, versione precisa di Python sul PC e in CodeBuild, il notebook.
- Le pagine di AWS e Anthropic sono state lette dai risultati della ricerca, non aperte per intero. I prezzi europei di Bedrock non sono stati ritrovati lì.

## 7. In che ordine

1. **Subito:** portare le correzioni sul PC (blocco 2.1, 0 $).
2. **Si paga una volta:** la prova della sezione 5. Dice quanto resta di MI-18 e delle quote da verificare.
3. **Insieme, con calma:** MI-12 (S3) e quali documenti servono; MI-17 se il giro grande è su AWS.
4. **Il giro grande** (MI-02 e MI-04): prima le RI, poi le RDR, poi le RN, a pezzi con `--limit`; di giorno e lanciato da Davide.
5. **Dopo:** MI-08. **Con un sì di Davide:** MI-03 e MI-05. **Quando capita:** MI-09, MI-10, MI-11, MI-20, MI-21.

## 8. Fonti

Guardate il 30-12-2026. Regioni: profili `eu.` di Bedrock, chiamati da Milano (`eu-south-1`).

1. Haiku 5.5 su Bedrock (niente batch, solo livello Standard, cache da 512 token): <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html>
2. Come Bedrock conta i token (`max_tokens` all'inizio, uscita × 10 alla fine): <https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-token-burndown.html>
3. Limiti normali di Bedrock: <https://docs.aws.amazon.com/general/latest/gr/bedrock.html>
4. Sonnet 5.6 su Bedrock: <https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-6.html>
5. Modelli per regione: <https://docs.aws.amazon.com/bedrock/latest/userguide/models-region-compatibility.html>
6. Docling: <https://arxiv.org/html/2408.09869v5>
7. Prezzi di Anthropic: <https://platform.claude.com/docs/en/about-claude/pricing>
8. Il blocco di Python (MI-13), `weakref_cb`: <https://github.com/python/cpython/blob/v3.12.3/Lib/concurrent/futures/process.py>, confrontato con v3.12.15 e v3.13.0
