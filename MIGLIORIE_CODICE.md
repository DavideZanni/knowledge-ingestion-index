# Migliorie del codice

Che cosa conviene fare adesso (sezioni 1, 2 e 7), quanto costa (sezione 4) e che cosa è già scritto nel codice (sezione 3). I percorsi partono da
`src/ingestion/`. **Analisi rifatta il 30-12-2026 a 0 $**, con documenti, S3 e modello finti; i numeri «veri» vengono dalle prove fatte sul PC.
L'analisi del 28-12 è nella versione `8f94303` di questo file. La validazione ha il suo documento nel suo repository (`cycle-validation-v2`).

**In breve:** l'architettura va bene e non cambia. Vanno corretti un blocco che può fermare tutto il giro (MI-13) e il modo di aspettare quando
Bedrock dice «troppe richieste» (MI-14). Poi si lavora su più documenti insieme. Resta un dubbio da misurare: le pagine solo immagine (MI-15).

## 1. Le 5 da cui partire

| | Che cosa | Perché prima | Impegno | Rischio |
|:-:|---|---|:-:|:-:|
| 1 | **MI-13** · Un programma che cade non deve bloccare il giro | con alcune versioni di Python il giro si ferma per sempre | basso, due righe | basso |
| 2 | **MI-14** · Aspettare di più quando Bedrock rifiuta | se si supera il limite di Bedrock, si perdono letture senza riprovarle | basso | basso |
| 3 | **MI-15** · Contare i numeri sbagliati nelle pagine «buone» | è l'obiettivo numero 1, e il primo passo costa 0 $ | basso, poi medio | nessuno il primo passo |
| 4 | **MI-16** · Prenotare la spesa giusta | il giro può fermarsi per il tetto con soldi ancora da spendere | basso | basso |
| 5 | **MI-07** · 16 documenti insieme | 702 documenti in circa 35 minuti e non 70, alla stessa spesa | basso | medio: serve MI-14 |

## 2. Tutte le proposte

**Nessuna di quelle aperte è nel codice.** «Misurato» vuol dire provato qui con dati finti; «vero» vuol dire visto nelle prove sul PC; «stima» è un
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

**MI-13 · Un programma che cade non deve bloccare il giro** · priorità **urgente** · impegno basso · Rilegge? no
- **Problema:** `pool.py` `WorkerPool._finished`. Quando il programma che legge un documento cade, la riga `slot.executor = None` butta via
  l'oggetto mentre Python lo sta ancora chiudendo. In alcune versioni di Python i due si aspettano a vicenda: il giro si ferma **per sempre**, e
  nemmeno il tempo massimo per documento lo sblocca: anzi, un documento che supera il tempo massimo passa dalla stessa riga e può causare il blocco.
  **Non è ancora corretto.**
- **Misurato:** si blocca subito con Python 3.12.3. La stessa riga di Python che lo causa c'è in 3.12.4 e in 3.13.0. A posto: da 3.12.10 in su, provato con 3.12.13, e
  3.13.18. Non guardate: da 3.12.5 a 3.12.9 e da 3.13.1 a 3.13.17. Il contenitore usa 3.12.15, che è a posto; la versione precisa del PC e di CodeBuild (`buildspec.yml` dice solo 3.12) non è nota.
- **Soluzioni:** a) tenere da parte l'oggetto rotto fino alla fine del giro: due righe; provata con 3.12.3, 6 giri con programmi che cadono, tutti
  finiti; b) pretendere un Python recente: non basta se qualcuno ne usa un altro; c) lasciare così: il rischio resta. **Consigliata a.**
- **Effetto:** nessuno su errori, pagine e spesa. **Rischi:** un po' di memoria in più, solo se un programma cade.
- **Come si misura:** un test che fa cadere un programma e pretende la fine entro 20 secondi. **Tornare indietro:** si tolgono le due righe.

**MI-14 · Aspettare di più quando Bedrock rifiuta** · priorità alta · impegno basso · Rilegge? no
- **Problema:** `llm.py` (`MAX_ATTEMPTS = 3`): dopo 3 «troppe richieste» la domanda è persa. Se era la prima lettura, la pagina resta non letta e il giro dopo la
  richiede. Se era un controllo, la pagina resta «da guardare» e **nessun giro la riprova** (`batch.py` `_skip_reason`). Finora nessuna domanda è stata rifiutata, con 8
  documenti insieme. Una domanda rifiutata non si paga.
- **Misurato** (simulazione che conta le domande, non i token): quando se ne fanno 3 volte quelle permesse, perse 10,9% con 3 tentativi e 0,6% con 6.
- **Soluzioni:** a) 6 tentativi, solo per «troppe richieste»; b) in più, un numero di domande insieme che scende dopo un rifiuto e poi risale: i rifiuti scendono a circa un
  terzo, ma non si perdono meno domande e non si finisce prima; c) lasciare così: va bene finché si sta sotto il limite. **Consigliata a**; la b solo se nelle prove
  vere i rifiuti superano l'1%.
- **Effetto:** meno pagine perse o da guardare. **Rischi:** una domanda sempre rifiutata aspetta da 4 a 8 minuti prima di arrendersi. Il massimo di 3 era una scelta scritta nel
  codice (D-41): si cambia solo per questo errore.
- **Come si misura:** «rifiutate e ripetute» nella prova, e nel diario nessuna domanda persa per «troppe richieste». **Tornare indietro:** si rimette 3.

**MI-15 · Contare i numeri sbagliati nelle pagine «buone»** · priorità alta · il primo passo 0 $ · Rilegge? sì, solo se si cambia modello
- **Problema:** nelle pagine solo immagine (168 su 365 in RN e RI) non c'è un testo del PDF con cui confrontare. Le due letture le fa lo **stesso**
  modello (`verify/cross_read.py`, `CrossReader`): se sbaglia due volte allo stesso modo, il numero sbagliato passa per buono.
- **Quanto spesso succede non si sa.** Se le due letture sbagliano allo stesso modo e la pagina non ha altri dubbi, l'errore passa: si vede nel codice e in una prova con un
  modello finto che ripete l'errore apposta. Quella prova non dice quante volte capita davvero. Vale anche per le pagine scansionate delle RDR (`documents.py`, `_RdrPages`).
- **Primo passo, 0 $** (chi: Claude scrive il comando, Davide lo lancia): nelle prove già fatte, pagina per pagina, contare i numeri delle pagine solo immagine «buone» diversi
  dalla vecchia lettura di Sonnet: quelli mancanti e quelli nuovi. Per ognuno si guarda il foglio, senza sapere prima chi dei due ha ragione. Oggi si sa solo il totale per tipo: 99,1%
  dei numeri di prima ritrovati in RN e RI, 99,8% nelle RDR.
- **Soluzioni dopo:** a) la seconda lettura delle scansioni la fa Sonnet: circa +4 $ ogni 60 documenti e circa +50 $ su 702 (stima); b) Haiku legge la seconda volta la pagina
  divisa in pezzi ingranditi: circa +3 $ su 702, ma resta lo stesso modello; c) lasciare così, se il primo passo non trova errori. Sonnet su una pagina ogni cinque serve a
  misurare, non a correggere. **Si decide dopo il primo passo.**
- **La a chiede prima una modifica al codice, con un test.** Oggi la rilettura dei dubbi è di Sonnet e vale se è d'accordo con una lettura di prima (`extractors/repair_reader.py`
  `_second_opinion`, e lo stesso nelle RDR): Sonnet darebbe ragione a Sonnet. Due letture dello stesso modello non devono contare come conferma.
- **Come si misura:** numeri sbagliati ogni 100 pagine buone, contati sul foglio. **Tornare indietro:** si rimette Haiku come secondo modello.

**MI-16 · Prenotare la spesa giusta** · priorità alta · impegno basso · Rilegge? no
- **Problema 1:** `llm.py` prenota ogni domanda come se la risposta fosse di 16.000 token, ma disegni e dubbi ne usano poche centinaia. Con tante domande
  insieme il tetto sembra raggiunto e il giro si ferma. Le prenotazioni pesano anche sul limite di Bedrock, che all'inizio conta `max_tokens` [2].
- **Misurato:** con 8 documenti aperti le domande insieme sono 37 in media all'inizio, e fino a 53, perché le scansioni ne fanno due alla volta. Quindi con 16 documenti
  sono circa 75. Simulazione della prova da 4,66 $ con 75 domande insieme: tetto 5 $, si ferma sempre (dopo circa 2,50 $ spesi); 7 $, si ferma 20 volte su 100; 8 $, mai.
  Con le prenotazioni più basse e 7 $, mai; con 5 $ si ferma ancora 76 volte su 100: **serve comunque un tetto più alto della spesa prevista**, circa una volta e mezza.
- **Problema 2:** se la rete cade prima di arrivare a Bedrock, la domanda conta lo stesso come pagata per intero. Misurato: senza rete bastano 14 domande
  a Sonnet per «finire» un tetto di 7 $ con 0 $ spesi davvero.
- **Soluzioni:** a) 4.000 token per i disegni e 2.000 per i dubbi; se una risposta esce tagliata si richiede una volta con 16.000; e 0 $ quando il
  collegamento non è mai partito; b) alzare solo il tetto: semplice, ma nasconde il problema; c) lasciare così. **Consigliata a; fino ad allora b.**
- **Rischi:** una risposta lunga si paga due volte. Le risposte pagate e messe da parte per i documenti rimasti a metà non si riusano più, una volta sola.
- **Come si misura:** risposte tagliate = 0 o quasi; «Fermata prima della fine: no». **Tornare indietro:** si rimette 16.000.

**MI-07 · Più documenti insieme** · priorità alta · impegno basso · dopo MI-13, MI-14 e MI-16 · Rilegge? no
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

- **Oggi** il giro ne legge 4 insieme, se non si dice altro; la prova del blocco 2.8 ne legge 12.
- **Che cosa limita davvero:** con 8 l'attesa del modello; da 24 in su il limite di Bedrock; in un contenitore piccolo il processore (MI-17). In una prova da
  60 documenti, oltre 16 non si guadagna: comanda il documento più lungo.
- **I limiti** sono quelli normali scritti da AWS [2][3] (per Sonnet il più basso trovato); quelli del vostro account possono essere diversi: si guardano in «Service Quotas», regione di Milano.
- **Soluzioni:** a) 16 documenti e 4 pagine (`INGESTION_RUN_WORKERS=16`); b) 12 documenti e 8 pagine: finisce dopo (46 minuti contro 40, in una simulazione a parte con tempi inventati), ma accorcia i
  documenti lunghi; c) restare a 12. **Consigliata a.** Non serve codice nuovo, solo il numero.
- **Come si misura:** rifiutate sotto l'1%, pagine non lette 0, minuti. **Tornare indietro:** si rimette 12.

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

**MI-19 · Le quote ancora «da verificare»** · priorità media · impegno medio · Rilegge? sì
- **Problema:** nell'ultima prova 119 quote su 395 non sono confermate (`figures.py`). Nell'indice entrano senza il numero: niente di sbagliato, ma l'informazione manca. Una parte
  è già corretta nel codice dopo quella prova (stesse cifre con nomi diversi): la prossima dice quante ne restano.
- **Soluzioni:** a) l'ultimo sguardo ingrandito, che oggi fa solo Haiku, lo fa anche Sonnet: vale se due modelli diversi dicono lo stesso; circa +1 $ ogni 60
  documenti (stima); b) accettare anche un modello solo: **no**, può far passare un numero sbagliato; c) lasciare così. **Consigliata c per ora**, poi a insieme a MI-08.
- **Come si misura:** quote da verificare, e quote confermate giuste contate su 10 disegni.

**MI-20 · Le risposte pagate salvate prima** · priorità bassa · impegno medio · Rilegge? no
- **Problema:** `batch.py`: le risposte già pagate si salvano solo quando il documento finisce. Se il programma cade o il giro si interrompe, si ripagano.
- **Quanto pesa:** poco, circa 0,08 $ a documento; con 16 aperti circa 1,30 $ al massimo. **Soluzioni:** a) scriverle man mano in un file provvisorio; b) lasciare
  così. **Consigliata b**, finché i programmi non cadono davvero.

**MI-21 · Meno lavoro per il processore** · priorità bassa · impegno basso · Rilegge? no
- **Problema:** `extractors/rdr.py` `read_layout` e `documents.py` `_with_figures` analizzano due volte lo stesso PDF: circa 0,6 s a RDR, in tutto 3 minuti di processore.
- **Soluzione:** passare la prima analisi alla seconda. **Quando:** se il processore diventa il limite (MI-17).

**MI-22 · Le istruzioni uguali, pagate meno** · priorità bassa · impegno basso · Rilegge? no, le domande restano le stesse
- **Fatto nuovo:** la cache era scartata guardando solo Haiku. Adesso metà e più della spesa è di Sonnet, e bastano 512 token uguali [1]. **Problema:** ogni domanda ripaga le istruzioni e
  la forma della risposta, da 550 a 1.460 token (stima).
- **Soluzioni:** a) dire a Bedrock di ricordarle (`llm.py`, `_build`): al massimo 5 $ su 54 (stima, non misurata); in più quei token non contano nel limite al minuto [2]; b) lasciare così.
  **Consigliata b** finché non si fa il giro grande, poi a se la prova conferma almeno 3 $.
- **Rischi:** `_cost_usd` deve contare bene i token ricordati, se no il tetto sbaglia. **Come si misura:** token letti dalla cache nella risposta di Bedrock.

**MI-02 e MI-04 · Il giro vero, che rifà i documenti già letti** · priorità alta · chi: decide Davide, **costa** · Rilegge? sì, è il suo scopo
- **Attenzione: sono la stessa spesa.** Il modo di leggere è cambiato, quindi il **primo** giro normale (`run`) rilegge da solo tutte le RN, RI e RDR: circa 54 $ per 702 documenti. Non
  serve toccare `CONVERTER_VERSION`; quella serve solo dopo, se cambiano ancora le regole. Il tetto, se non si scrive, è 300 $.
- **Non esiste un giro da 20 documenti:** `--limit` c'è solo nella prova. Per partire in piccolo: a) `run --only RI`, 7 documenti, circa 0,70 $: si può già fare; b) aggiungere `--limit`
  al giro: poco codice; c) lanciare tutto subito: **no**. **Consigliata a**, poi le RDR (circa 19 $), poi le RN (circa 34 $), sempre con `INGESTION_MODEL_SPEND_CAP_USD` circa una volta e mezza.
- **Prima:** MI-13, MI-14, MI-16 e la risposta di MI-15. **Rischi:** un guasto a metà; il risultato buono di prima resta (`Run._worse`) e il giro dopo riprende da lì.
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

**MI-11 · Lo stesso Python ovunque** · priorità media, dopo MI-13 · impegno basso
- Il rilascio usa 3.12, il PC 3.13. MI-13 mostra che anche il numero piccolo conta: conviene scrivere la versione intera anche in `buildspec.yml`.
  **Rischi:** bassi. **Come si misura:** stessi test verdi sul PC e nel rilascio.

### Fatte o superate

| Voce | Stato |
|---|---|
| **MI-01** · Confronto prima e dopo sulle RN | ✅ fatto il 30-12: pagine bocciate da 1.213 a 403 |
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
| COD-01, 17 | ✅ | un file che fa cadere il programma fallisce da solo; il giro ha i suoi test | con alcune versioni di Python il giro si blocca: **MI-13** |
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

**La prova intera già prevista (`docs/COPILOT.md`, passo 6), ma dopo MI-13, MI-14 e MI-16 e con 16 documenti insieme:** così si paga una volta sola.

- **Documenti:** gli stessi 60 (27 RDR, 26 RN, 7 RI). **Configurazione:** quella consigliata. **Spesa:** circa 4,50 $, **tetto 8 $**.
- **Si confronta con l'ultima:** 58 letti bene e 2 da controllare, 1 pagina da guardare su 365, 276 quote confermate e 119 da verificare, 4,66 $, 362 secondi.
- **Sì** alle correzioni e a 16 documenti insieme se: letti bene almeno 58; pagine da guardare non più di 1; numeri di prima ritrovati non meno di adesso; domande rifiutate sotto l'1%.
  I minuti qui dicono poco: con 60 documenti comanda il più lungo. **No** se una di queste manca: si guarda il motivo; per i rifiuti si torna a 12.

**Una seconda prova, solo se il primo passo di MI-15 trova almeno un numero sbagliato nelle pagine buone:** Sonnet come seconda lettura sulle stesse 26 RN e 7 RI, dopo la
modifica al codice scritta in MI-15. Circa 7 $, tetto 14 $. **Sì** a Sonnet se trova altri numeri sbagliati che oggi passano per buoni; **no** se non ne trova.

## 6. Idee scartate, limiti

| Idea | Perché no |
|---|---|
| Docling al posto dei lettori di oggi | librerie e modelli pesanti, formato diverso, nessuna fonte su disegni CAD. Resta una prova a confronto (MI-09) |
| Togliere pdfplumber | serve per le celle delle tabelle e il testo evidenziato |
| Chiamate raggruppate (batch) | Haiku 5.5 su Bedrock non le ha [1] |
| Cache delle domande solo con Haiku | meno di 1 $ su 4.700 pagine (stimato). Con Sonnet il conto cambia: MI-22 |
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

1. **Subito, 0 $:** la versione di Python sul PC e in CodeBuild (MI-13), i limiti dell'account in «Service Quotas» (MI-07), il primo passo di MI-15.
2. **Il codice:** MI-13, MI-14, MI-16, con un test ciascuno; poi si riportano sul PC (blocco 2.1).
3. **Si paga una volta:** la prova della sezione 5, circa 4,50 $, tetto 8 $. Decide MI-07 e dice quanto restano MI-18 e MI-19.
4. **Insieme, con calma:** MI-12 (S3) e quali documenti servono; MI-17 se il giro grande è su AWS.
5. **Il giro grande** (MI-02 e MI-04): prima le RI, poi le RDR, poi le RN; di giorno e lanciato da Davide.
6. **Dopo:** MI-08, poi MI-19. **Quando capita:** MI-03 (serve un sì), MI-05, MI-09, MI-10, MI-11, MI-20, MI-21, MI-22.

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
