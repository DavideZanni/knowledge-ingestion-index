# Memoria del progetto

Questo file serve a Claude. Davide usa solo `COPILOT.md`.

## 0. Le priorità (dette da Davide il 28-12-2026)

Valgono prima di ogni altra scelta.

1. **Compatibile con `cycle-validation-v2`.** La validazione legge quello che esce da qui: se cambia il formato, si ferma.
2. **I documenti diventano Markdown,** facile da leggere anche per le persone.
3. **Si leggono anche le immagini:** prima di tutto i disegni CAD, poi, se si riesce, le foto. È un passaggio fondamentale.
4. **Si riusa** quello che c'è già in `cycle-validation-v2`: memoria, regole, codice (tabella nella sezione 7).

### Che cosa non deve cambiare per la validazione

La forma completa è in `validazione/docs/DOCUMENTAZIONE.md`, sezione 10; qui la scrive `src/ingestion/knowledge/build.py`.

| Cosa | Regola |
|---|---|
| dove si legge | `current.json` con `version` e `path`; si sposta solo quando tutti i file sono scritti |
| file civili | `manifest.json`, `documents/*.md`, `tasks.json`, `machine_tags.json`, `process_sheets.json`, `dr_recommendations.json`, `uncertainty.json` |
| file EJ200 | `catalog.json`, `uncertainty.json`, `text/<document_id>/<content_hash>.md` |
| pagine | ogni pagina comincia con la riga `<!-- page N -->`, da sola |
| righe | `line_start` e `line_end` di `tasks.json` contano le righe del `.md`: se cambia il testo si rifà anche l'indice |
| titoli | `#` solo per i titoli veri: la validazione li usa per dire il punto del documento |
| inizio di un task | la riga comincia con il codice, da solo o dopo `TASK`. Una didascalia o una quota non deve mai cominciare così |
| tabelle | `| cella | cella |`, una riga del documento per riga |
| `uncertainty.json` | nessun campo in più: la validazione ignorerebbe tutto il file |
| file nuovi | si possono aggiungere accanto; la validazione non li legge finché non glielo si insegna |

**Provato il 28-12** con dati finti: l'indice civile fatto qui si apre nella validazione senza problemi, e il catalogo EJ200 anche. Con le
quote di un disegno scritte in Markdown sotto «Figure …», i task restano al loro posto e della quota si trovano pagina e titolo. La prova va
rifatta a ogni cambio del formato.

### Disegni e foto: com'è oggi e un'idea

- **Dal 30-12, da solo:** un giro legge disegni, foto e tabelle incollate di RN, RI e RDR (sezione 1, «Testo dal PDF e disegni
  nel giro»). Con `INGESTION_FIGURES=0`, in RN e RI resta solo didascalia e scritte (`> [FIGURE]`, `> Labels:`) e le RDR passano come testo. Manuali: le figure non si leggono.
- **La validazione** guarda già i disegni dal PDF (`ingest/figures.py`, `ingest/originals.py`: pagina intera più sei riquadri ingranditi),
  solo se il valore non è nel testo, e ricorda le pagine già lette. Se le quote sono già nel Markdown, non serve più guardarli.
- **A mano:** il comando `figures` fa lo stesso su pochi documenti, in un file suo fuori dall'indice.
- **Controllo:** un numero vale se le sue cifre sono anche nel testo del PDF, o se due modelli diversi leggono lo stesso. Se no è `da verificare`:
  nel Markdown del documento si vede, nell'indice c'è la quota senza il numero. Mai inventato.
- **Legami:** la sigla nel disegno, la riga della tabella e il passo («Refer to Fig. 2») parlano dello stesso punto: vanno uniti.
- **Foto:** leggere scritte, frecce e didascalie (diametro, profondità, spessore) e dire in breve il difetto, segnato come descrizione.
- **Attenzione:** per la validazione un valore diverso letto in un disegno è un Warning, mai un Errore. Se le quote entrano nel testo deve
  poterle riconoscere: vanno sempre scritte sotto la loro figura, con un segno fisso. Prima di farlo si guarda che cosa cambia di là.

### Come sono fatti i documenti (esempi visti il 28-12, senza codici)

| Tipo | Com'è fatto | Attenzione a |
|---|---|---|
| DR | 3 pagine; testata a coppie «etichetta: valore»; richiesta, stato, raccomandazione, motivazione | «Condition 1, 2, 3» si ritrova in ogni sezione; testo legale ripetuto; può rimandare a un file a parte |
| SPM | testo a molti livelli (1., A., (1), (a)…) | righe «Subtask» sopra il paragrafo; WARNING, CAUTION, NOTE; tabelle senza bordi |
| RM | limiti «Maximum repairable limit» per ogni difetto; poi le figure | barre di modifica a margine; doppia numerazione; disegni con lettere e frecce |
| Schede (SP) | griglia fitta, orizzontale: una scheda per riga, un motore per colonna | righe unite «Annullata e sostituita da…»; più codici in una cella; l'ultima pagina è solo storia |
| Targhe (TM) | per reparto: targa, quando si usa, descrizioni ammesse; una tabella con le X | intestazioni verticali; pagine con nomi ed email da scartare |
| RI | testata, parti, note generali, passi, 4 disegni CAD | la prima pagina c'è due volte (digitale e firmata); tolleranze generali valide per tutti i disegni |
| RN | copertina firmata; limiti usabili e riparabili; tabella delle dimensioni; disegni | tabelle senza bordi su più pagine; sigle D1, F1, A1… legate alla figura; simboli di tolleranza dentro il testo |
| RDR | modulo, descrizione con foto, decisione «n of 4» con i passi, disegni | foto con frecce e riquadri; disegni incollati come immagini; valori minimi in rosso |

## 1. A che punto siamo

**28-12-2026: qui c'è tutto il codice del programma**, i test principali, `Dockerfile` e `buildspec.yml`: uguali al PC, controllati con le
impronte. L'elenco del PC è di 349 file, 60.587 righe, ramo `develop`, versione `753ee9f`.

**Prossimi passi:** `COPILOT.md`, tabella «Da fare». **Dal 31-12 sera ha solo i blocchi che servono adesso** (chiesto dall'utente): la prova è il **2.5** (prima 2.8; Blocco 1 `prova` e
`perche`, Blocco 2 il lancio, Blocco 3 i numeri a mano, prima Blocco 6), le foto del codice sono il **2.4** (prima 2.5). Tolti: confronto prima e dopo (era 2.4), chi usa il codice vecchio (2.6),
elenco di S3 (2.7: servirà per S3 in ordine). Nelle note più vecchie i numeri sono quelli di prima; i blocchi tolti sono in git, `docs/COPILOT.md` della versione `f08e69c`.

**Più veloci possibile** (chiesto da Davide il 30-12, vale anche per la validazione): nei blocchi e nel lavoro di Claude, le cose che non dipendono
una dall'altra vanno in parallelo. Dal 30-12 il 2.1 lancia i test in più processi (`pytest-xdist`; fino a 8 insieme, e chi finisce prima prende i test degli altri) e
riprova da soli quelli che non passano: nessun test è stato tolto.

**Migliorie fatte qui, non ancora sul PC:** i 33 commit che iniziano con `miglioria:` (92 file). L'elenco, voce per voce, è in
`MIGLIORIE_CODICE.md`, sezione 3. `CONVERTER_VERSION` è rimasto `local-1`: i documenti già fatti non si rifanno da soli.

**Provato qui il 28-12**, con le librerie di `pyproject.toml`: 510 test passano, 1 saltato (vuole i documenti veri), 1 fallisce come
previsto dal test stesso; `mypy` e `ruff` non segnalano niente. Cinque giri di fila con S3 e modello finti, anche con il modello fermo: la
validazione apre l'indice pubblicato. I blocchi 2.1, 2.2, 2.3 e 2.4 provati su un PC finto. `test_documents.py`,
`test_rdr.py` e `test_local_model_handlers.py` non partono ancora: mancano i file d'appoggio della tabella «Che cosa manca».
**Riprovato il 30-12** su un PC finto con PowerShell 7, finto S3, a capo di Windows sul disco e dentro il repository, processi avviati come su
Windows. Con i file d'appoggio finti partono anche quei tre test: uno cercava una nota in inglese (corretto); il test dell'impronta del prompt
RDR qui fallisce per i segnaposto, sul PC no. Se sul PC fallisce un test che qui non c'è, prima cosa da guardare: cerca una frase vecchia di
`document_markdown.py`, `documents.py`, `batch.py` o `report.py`.
**Non provato:** un giro vero, che ha bisogno di AWS, e i test che stanno solo sul PC.

**Primo lancio di 2.1 sul PC, 30-12:** le correzioni entrano; 2.075 test passano, 37 falliscono, 21 non partono.

| Quanti | Perché | Che cosa si fa |
|:-:|---|---|
| 21 non partono, 3 falliti | mancavano le librerie dei test (`yaml` e il gruppo `esperimenti`): il blocco non le installava | corretto in 2.1, da rivedere sul PC |
| 1 | `test_experiment_layout`: manca un grafico di `eval/` | non dipende dalle correzioni |
| 1 | la domanda `system_dr-1.md` deve restare in archivio | sbaglio nostro: rimessa |
| 3 | `publish_knowledge` si chiamava con un dato in più | sbaglio nostro: torna con cinque |
| 29 | frasi riscritte, 4 documenti insieme invece di 1, calo piccolo ammesso, uscita 4 se il giro è già in corso, rapporto salvato anche se fermato, un nome interno cambiato | aggiornati, vedi sotto |

**Secondo lancio, lo stesso giorno (33 correzioni):** 2.312 passano, 31 falliscono, nessuno resta fuori. Le librerie e i due sbagli sono a
posto. Resta fuori un grafico di `eval/`: di `.png` lì non ce n'è nessuno, né in git né sul disco (2.6). Il 2.7 dice che non sono
mai stati salvati in git, mentre il test è su `develop` dall'8-11: quindi lì fallisce anche senza le nostre correzioni. Da sistemare prima di `develop`.
Il motivo (30-12): `eval/.gitignore` esclude di proposito tutto quello che sta in `grafici/`, tranne il `README.md`; sul PC le immagini non ci sono.
Quindi in una copia pulita, e nel rilascio, il test non può passare. **Deciso dall'utente il 30-12: i grafici si rifanno.** Lo fa
`eval/esperimenti/genera_grafici_sintesi.py`, visto il 31-12: disegna 6 PNG di sintesi con i numeri scritti nel codice, in `esperimento_0N_…/grafici/`. **Non basta:** il test vuole un PNG nella
sottocartella di ogni esperimento (`esperimento_01_lettura_pdf/esperimento_01_schede_processo/grafici`). Per decidere servono il test e l'elenco delle cartelle (`COPILOT.md` 2.4). Poi `git add -f`, se no il rilascio non li vede.

**Chi usa il codice vecchio, contato sul PC il 30-12 (2.6):** `publish/` 15 file, `report_page.py` 1: tutti test, più qualche strumento. Nessuno
usa `STOP_NIGHT_CAP`, `REASON_NOT_INHERITED` e `REASON_NOT_APPLICABLE`. Nei test non è rimasta nessuna frase di prima. Togliere `publish/` vuol
dire togliere anche i suoi test: decide l'utente (consiglio: per ora resta).

**Il giro di notte non c'è più** (deciso dall'utente il 30-12: «lo farò sempre di giorno e sotto il mio controllo»). Tolti `notte.py`, `night.py`, il
tetto di spesa della notte, i suoi file di avanzamento e il suo test `test_night_run.py`. Il giro di giorno fa le stesse cose di prima: tetto di
300 $, stop pulito (`stop.py`, con il suo test), niente pubblicazione con più del 10% di errori. Sul PC li toglie il blocco 2.1, leggendo
`strumenti/da-togliere-sul-pc.txt`. Il 2.1 toglie anche `tests/guardiano_notte/`,
le ultime 4 celle su 19 di `avvio_sagemaker.ipynb` (8 · Notte, 9 · Stato) e 2 righe di `.gitignore`, con `strumenti/togli-la-notte.py`. Resta una riga
di `metodo/stato.yaml`: è la storia di una decisione, non fa niente.

**I 23 test visti nelle foto, 30-12:** copiati con l'impronta di ogni riga, tutte giuste.
- 21 aggiornati alle frasi e alle regole nuove in `strumenti/test-del-pc.patch`: 2.1 la mette dopo le correzioni. Non ha righe di contorno
  (`--unidiff-zero`), perché quei file qui non ci sono. Provati con i pezzi finti intorno: 28 casi falliti prima, tutti giusti dopo.
- 2 lasciati com'erano, è tornato indietro il programma: il giro di giorno fermato a mano solleva `KeyboardInterrupt`, come Interrupt nel
  notebook, e un giro già in corso esce con 1.
- 2.1, dal 31-12, mette le correzioni tutte insieme (un programma solo e non 70: 0,1 secondi). Se una non entra, `git apply` lascia il lavoro a metà: il blocco
  rimette i file com'erano e le mette una per una, come prima. La toppa dei test va sempre da sola, per ultima. Provato su un PC finto
  anche con gli a capo di Windows dentro il repository e con una toppa che non entra: il PC torna com'era.
- **Terzo lancio sul PC (34 correzioni e la toppa dei test, 101 file):** 2.344 passano, fallisce solo `test_experiment_layout`.
- **Quarto lancio, 30-12 (37 correzioni, 104 file, senza la notte):** 2.306 passano, fallisce solo lo stesso. Test uno alla volta: 3 minuti e 51.
- **Quinto lancio, 30-12 (39 correzioni, 104 file):** la notte è tolta anche dal notebook e da `.gitignore`. 2.308 passano, fallisce solo lo stesso
  (i grafici). Test 8 alla volta: 61 secondi.
- **Sesto lancio, 30-12 (40 correzioni, 104 file):** 2.309 passano, fallisce solo lo stesso, 66 secondi.
- **Lancio del 30-12 con 42 correzioni, 107 file** (dentro quella delle linee oblique): 2.327 passano, fallisce solo lo stesso, 41 secondi.
- Il calo ammesso resta di meno di 5 voci: i due test ora tolgono 5 documenti su 10.

I test che stanno solo sul PC si aggiornano, non si tolgono e non si indeboliscono. `buildspec.yml` lancia tutti i test: se uno fallisce il
rilascio si ferma, quindi niente `develop` prima.

**Pulizia del 28-12:** letti tutti i moduli in uso, le regole ripetute scritte una volta sola. Il risultato non cambia: 1.500 pagine a caso e le
domande al modello delle RDR sono uguali prima e dopo. `publish/` non è stata toccata: quasi tutta è codice mai usato (MI-05).

La tabella dice com'è il file **sul PC**: le impronte sono quelle di prima delle migliorie.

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
| 188 | `src/ingestion/knowledge/__init__.py` | 5 | `6493236b` | ✅ | preso da `knowledge-index`: stessa impronta |
| 156 | `prompts/dr/system_dr-1.md` | 16 | `2c8d010f` | ✅ | gruppo D |
| 157 | `prompts/dr/system_dr-2.md` | 16 | `812c8e00` | ✅ | gruppo D |
| 158 | `prompts/dr/system_dr-3.md` | 16 | `6661d624` | ✅ | gruppo D |
| 159 | `prompts/rdr/decision.v1.intro.md` | 2 | `7faaa5ab` | ✅ | gruppo D |
| 160 | `prompts/rdr/decision.v1.retry_rdr_no.md` | 1 | `ab5feb0d` | ✅ | gruppo D; cambiata la riga 1 (sezione 4) |
| 161 | `prompts/rdr/decision.v1.system.md` | 28 | `c3353e65` | ✅ | gruppo D; cambiate le righe 14 e 15 (sezione 4) |
| 162 | `prompts/rdr/decision_text.v1.intro.md` | 2 | `867f86ce` | ✅ | gruppo D |
| 163 | `prompts/rdr/decision_text.v1.retry_rdr_no.md` | 1 | `6d532c53` | ✅ | gruppo D; cambiata la riga 1 (sezione 4) |
| 164 | `prompts/rdr/decision_text.v1.system.md` | 32 | `3321c4bf` | ✅ | gruppo D; cambiate le righe 16 e 17 (sezione 4) |
| 166 | `prompts/repair/repair_page_text.v1.md` | 59 | `7770256b` | ✅ | gruppo D |
| 177 | `src/ingestion/extractors/dr.py` | 610 | `e3e176e1` | ✅ | gruppo D |
| 178 | `src/ingestion/extractors/manual.py` | 52 | `c583048b` | ✅ | gruppo D |
| 179 | `src/ingestion/extractors/rdr.py` | 904 | `aadf7a3b` | ✅ | gruppo D; cambiate le righe 90 e 628 (sezione 4) |
| 191 | `src/ingestion/knowledge/codes.py` | 65 | `1d39855f` | ✅ | gruppo E |
| 192 | `src/ingestion/knowledge/entries.py` | 156 | `31d42440` | ✅ | gruppo E |
| 194 | `src/ingestion/knowledge/publish.py` | 174 | `fe9f8199` | ✅ | gruppo E |
| 195 | `src/ingestion/knowledge/regole.json` | 6 | `381be1ff` | ✅ | gruppo E |
| 198 | `src/ingestion/knowledge/sources.py` | 321 | `0f3f7640` | ✅ | gruppo E |
| 199 | `src/ingestion/knowledge/stores.py` | 228 | `4bb48e79` | ✅ | gruppo E |
| 200 | `src/ingestion/knowledge/text.py` | 259 | `e7e2cf78` | ✅ | gruppo E |
| 155 | `notte.py` | 695 | `019f9899` | tolto il 30-12 | gruppo F |
| 212 | `src/ingestion/publish/corrections.py` | 534 | `e5d305cb` | ✅ | gruppo F |
| 213 | `src/ingestion/publish/policy_civil.py` | 247 | `1687cc04` | ✅ | gruppo F |
| 214 | `src/ingestion/publish/policy_ej200.py` | 344 | `8273aeb3` | ✅ | gruppo F; cambiata la riga 49 (sezione 4) |
| 215 | `src/ingestion/publish/rollback.py` | 269 | `6af9087d` | ✅ | gruppo F |
| 216 | `src/ingestion/publish/sheet.py` | 223 | `b80084b8` | ✅ | gruppo F |
| 226 | `src/ingestion/report_page.py` | 453 | `09cfbf7d` | ✅ | gruppo F |
| 184 | `src/ingestion/extractors/sp.py` | 499 | `efd1dea8` | ✅ | gruppo D |
| 185 | `src/ingestion/extractors/tm.py` | 223 | `62c2e0ef` | ✅ | gruppo D |
| 203 | `src/ingestion/night.py` | 362 | `c72e09f2` | tolto il 30-12 | gruppo D |
| 204 | `src/ingestion/notify.py` | 107 | `69589b68` | ✅ | gruppo D |
| 205 | `src/ingestion/notify_sns.py` | 58 | `c1096de1` | ✅ | gruppo D |
| 208 | `src/ingestion/prompts/sp/sp_rows.v1.txt` | 19 | `b2653317` | ✅ | gruppo D |
| 209 | `src/ingestion/prompts/tm/tm_plates.v1.txt` | 16 | `84880caf` | ✅ | gruppo D |
| 210 | `src/ingestion/prompts/tm/tm_plates.v2.txt` | 21 | `aea8b532` | ✅ | gruppo D |
| 217 | `src/ingestion/publish/snapshot.py` | 639 | `c4e3fe92` | ✅ | gruppo D |
| 220 | `src/ingestion/readers/doc.py` | 337 | `2fe852c2` | ✅ | gruppo D |
| 221 | `src/ingestion/readers/docx.py` | 287 | `bd1cfe1b` | ✅ | gruppo D |
| 225 | `src/ingestion/report.py` | 55 | `c5e4db48` | ✅ | gruppo D |
| 193 | `src/ingestion/knowledge/ingestion.py` | 453 | `111f19f9` | ✅ | gruppo E |
| 197 | `src/ingestion/knowledge/run.py` | 158 | `b66a931f` | ✅ | gruppo E |
| 196 | `src/ingestion/knowledge/report.py` | 119 | `093573b7` | ✅ | gruppo E |
| 190 | `src/ingestion/knowledge/cli.py` | 219 | `93535107` | ✅ | gruppo E |
| 189 | `src/ingestion/knowledge/build.py` | 588 | `3d9e88c7` | ✅ | gruppo E |
| 276 | `tests/extractors/test_repair.py` | 602 | `eed431ef` | ✅ | gruppo G; cambiate le righe 129 e 183 e 188 e 192 e 196 e 200 e 403 e 406 e 407 e 409 e 418 e 419 e 420 e 422 e 427 e 428 (sezione 4) |
| 279 | `tests/fakes/builders.py` | 127 | `78b37cf0` | ✅ | gruppo G; cambiate le righe 40 e 44 (sezione 4) |
| 280 | `tests/fakes/fake_reader.py` | 73 | `2adbfc34` | ✅ | gruppo G |
| 281 | `tests/fakes/no_network.py` | 20 | `6b902aa9` | ✅ | gruppo G |
| 282 | `tests/fakes/spy_store.py` | 20 | `7158881a` | ✅ | gruppo G |
| 283 | `tests/fixtures/sintetici/pdf/builder.py` | 128 | `4b852e14` | ✅ | gruppo G |
| 335 | `tests/test_documents.py` | 177 | `0493b839` | ✅ | gruppo G; cambiate le righe 45 e 63 e 72 e 117 e 118 e 166 e 167 (sezione 4) |
| 345 | `tests/verify/builders.py` | 28 | `e14dc904` | ✅ | gruppo G |
| 346 | `tests/verify/test_cross_read.py` | 282 | `263f9b6b` | 🟡 | gruppo G; cambiate le righe 34 e 79 e 89 e 207 e 220 e 253 e 254 (sezione 4). Riga 253: un codice di esempio non riletto con certezza, qui è inventato |
| 347 | `tests/verify/test_evidence.py` | 819 | `9fb56b9a` | ✅ | gruppo G; cambiate le righe 415 e 443 (sezione 4) |
| 3 | `Dockerfile` | 32 | `88f11a8c` | ✅ | letto dall'editor, senza controlli per riga: torna l'impronta |
| 6 | `buildspec.yml` | 42 | `432c8ca2` | ✅ | come sopra |
| 275 | `tests/extractors/test_rdr.py` | 903 | `00646999` | ✅ | gruppo G; cambiate le righe 338 e 344 e 350 e 351 e 352 e 675 e 677 e 678 e 679 (sezione 4) |
| 300 | `tests/integrazione/test_local_model_handlers.py` | 308 | `8ddba274` | ✅ | gruppo G; cambiate le righe 26 e 126 e 148 e 160 e 242 e 284 (sezione 4) |
| 331 | `tests/readers/test_pdf.py` | 703 | `96420941` | ✅ | gruppo G; cambiate le righe 292 e 294 e 303 e 306 e 307 e 308 e 321 e 351 e 355 e 546 e 551 (sezione 4) |
| 333 | `tests/readers/test_visual_pdf.py` | 190 | `47ff41e1` | ✅ | gruppo G |

**Che cosa manca** (⬜, circa 132 righe per foto): solo i test.

| Quando | File: numero, righe, impronta |
|:-:|---|
| dopo | i test degli altri file, quando li cambiamo |

Le impronte sono lette dalla foto dell'elenco: vale quella scritta sopra ogni file nelle foto nuove. `tests/fakes/__init__.py` (278) è vuoto.

**Non si copiano:** `eval/`, `metodo/`, `docs/`, il notebook, i file `README.md`, i loro test, le prove a mano di `tests/integrazione/` che non servono ai test
copiati.

`buildspec.yml` parte dalla cartella madre della repo aziendale (`cd ingestion_v2`): qui serve solo da copia. Rilascia con Python 3.12, sul PC
c'è 3.13.

**Lanciare `ingestion_v2` sul PC:** sempre `uv run --frozen --no-dev`. Senza `--no-dev` si ferma su `librt`, che serve solo a `mypy`: sul PC
non si può compilare.

**Cambiati dopo sul PC:** data, file, che cosa è cambiato. _(nessuno)_

**Come le migliorie arrivano sul PC** (blocchi 2.1, 2.2 e 2.3 di `COPILOT.md`, provati il 28-12 su una copia finta del repository aziendale;
sul PC non ancora). 2.1 scarica questa repo, prende i commit che iniziano con `miglioria:` e li applica come modifiche al codice di `develop`,
sul ramo `feature/ingestion-improvements`: le righe con i segnaposto (sezione 4) restano quelle vere del PC. A ogni consegna Claude:

- fa una `miglioria:` per commit, solo in `src/`, `prompts/` e `tests/`, mai insieme a una `ricostruzione:`;
- non tocca le righe con i segnaposto né le 3 righe sopra e sotto: lì la modifica non entra, e il blocco si ferma;
- aggiorna in `COPILOT.md` il messaggio del commit (2.2: che cosa cambia, mai questa repo), il numero di correzioni e di file (2.1, che lancia
  tutti i test);
- dopo il passaggio su `develop`, cambia il blocco 2.1: deve prendere solo le migliorie nuove.

`COPILOT.md` ha la stessa forma di quello di `cycle-validation-v2`: «Da fare», passi spiegati, blocchi, «Se qualcosa non va». I passi fatti si
tolgono.

## 2. L'obiettivo

La pipeline di ingestion sta solo sul PC aziendale, nella cartella `ingestion_v2`. Da lì si possono solo fare foto dello schermo.

1. **Copiarla** qui, identica.
2. **Migliorarla** qui.
3. **Riportarla** sul PC, su un ramo di prova.

**La copia è finita quando:** tutti i file sono ✅, i test passano, e non ci sono segreti né dati aziendali.

**Se il codice cambia sul PC:** Davide rimanda l'elenco (nel blocco, solo Invio al posto dei numeri) e si rifanno solo i file cambiati.

### Com'è fatto, con le migliorie

```mermaid
flowchart LR
  CLI[cli.py] --> RUN[batch.py<br/>elenco, lucchetto, piano]
  SRC[(S3: originali)] --> RUN
  RUN -->|solo nuovi o cambiati| DOC[documents.py<br/>4 documenti e 4 pagine insieme]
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
  RUN --> REP[ultimo, documenti, indice e avviso]
  A1[comando index] -.torna a una versione di prima.-> IDX
  A2[comando figures] -.a mano.-> DIS[(S3: disegni e foto,<br/>fuori dall'indice)]
  IDX --> VAL[cycle-validation-v2]
```

**Programma deciso dall'utente il 30-12:** sistemare tutto, fare piccole prove di ingestion, poi S3 insieme (filtri e pulizia), poi la grande
ingestion. Un giro normale salta i documenti già letti (stesso file, modello e `CONVERTER_VERSION`): per provarli di nuovo c'è il comando
`trial` (`trial_run.py`, blocco 2.8): scrive solo in `prove/<data>/` e confronta con il risultato in uso. La grande ingestion li rifà tutti solo se `CONVERTER_VERSION` cambia. Il giro grande del 10-12 (700 file) è costato 104,8 $: circa
0,15 $ a documento.

**Il 2.4 rifatto il 30-12, con le tabelle cercate anche accanto ai loghi:** 329 documenti su 377 (il tempo è finito), 2.273 pagine. Bocciate
prima 1.213 (53%), dopo 403 (18%); documenti senza pagine bocciate da 132 a 173; tornate a posto 811, bocciata solo ora 1. Le 402 che restano:
`token_not_in_proof` 272, saltato 94, `header_out_of_place` 84, `row_missing` 10, `field_misplaced` 4. In una sessantina il modello ha ricopiato la
testata nel testo (codice del documento, data, foglio): la regola la segnala apposta, resta così. Le altre sono scritte che il testo del PDF non ha,
probabilmente dentro un'immagine (non verificato). Prima di toccare altre regole si guarda la prova vera, che rilegge le pagine da capo.

**Prima si finisce l'ingestion, poi si torna a cycle-validation** (deciso dall'utente il 30-12). L'elenco di S3 è il blocco 2.7: solo lettura.

**S3, primo elenco (30-12, 2.7):** originali 2.861 PDF; copia di prova 745 file, 743 uguali a un originale (676 MB); risultati circa 4.800 file. I
documenti nei risultati sono tutti nominati dagli ultimi 3 giri. Indice EJ200: 6 versioni, 5 non in uso (1.875 file, 15,5 MB); civile: 2 versioni, 1
non in uso. **La copia di prova non si cancella adesso:** è quella che l'ingestion legge, e i rapporti puntano lì. Prima si decide se passare agli
originali: la grande ingestion sarebbe su circa 2.900 file e non su 700, quindi va deciso prima anche per il costo.

**La grande ingestion, preparata l'1-1-2027** (`COPILOT.md` 2.6, comando `giro`): 8 blocchi, prima RI, poi RDR, poi RN. Non ancora lanciata.
- **Costo:** circa 51 $, non 46. Il conto per documento dà 45,5 $, ma le RN della prova avevano 11,6 pagine l'una e in tutto sono circa 13,6 (stima da due conteggi: 3.341 pagine con testo, 1.749 solo immagine).
- **S3 prima del blocco 2:** la cartella di uscita di una RDR dipende dalla sua cartella di partenza (`source_subpath`), quindi spostata si ripaga. RN e RI si riconoscono dal contenuto, se il nome resta uguale.
- **Ogni blocco pubblica l'indice**, che la validazione legge entro 5 minuti: `giro -Torna` lo tiene fermo, `giro -Riparti` lo sblocca. I modelli devono restare gli stessi tra un blocco e l'altro, se no si ripaga tutto.
- **Provato qui** con PowerShell 7 su Linux, S3 e modello finti, 9 documenti inventati. Non su Windows né su AWS vero; `Ctrl` e `C` non provato.

**S3 in ordine, chiesto dall'utente il 30-12 («con calma, quando abbiamo tempo»; da decidere insieme, niente codice prima):** la cartella di prova
era già ordinata per tipo e documento e va bene come modello. Quando si lancia l'ingestion, i documenti passano da `raw/`, o da dove vengono
caricati, a una cartella ordinata, e si leggono da lì. Parte solo quando la lancia l'utente. Proposta:
- `<cartella>/<programma>/<tipo>/<codice del documento>/<revisione>/<file>`; quello che non si riconosce va in `da-controllare/`, mai perso;
- **copiare, non spostare** (deciso dall'utente il 30-12): gli originali non si toccano, e altri programmi possono leggere `raw/`;
- **un filtro** (chiesto dall'utente il 30-12): si copiano solo i documenti che servono, per esempio solo alcune RN. La regola si decide insieme;
- un file già copiato e non cambiato si salta; un doppione si riconosce dal contenuto e non si copia due volte.
Da chiedere: quali RN servono e come si riconoscono; tutte le revisioni o solo l'ultima; dove si caricano i documenti nuovi.

**Anteprima della prova (30-12):** 702 documenti disponibili, scelti 60 (RDR 27, RN 26, RI 7), 562 pagine.

**La prova vera, fatta il 30-12 con Haiku (60 documenti, 562 pagine):** 0,66 $, 189 secondi, 528 chiamate, nessuna rifiutata.

| Tipo | Documenti | $ a documento | $ a pagina | Letti bene prima → adesso | Numeri di prima ritrovati | Rifarli tutti |
|---|--:|--:|--:|:-:|:-:|--:|
| RDR | 27 | 0,0017 | 0,0002 | 25 → 25 | 99,6% di 1.317 | 324: 0,55 $ |
| RI | 7 | 0,0165 | 0,0018 | 0 → 1 | 97,1% di 342 | 7: 0,12 $ |
| RN | 26 | 0,0192 | 0,0017 | 7 → 7 | 98,6% di 1.453 | 371: 7,14 $ |

Prima 32 letti bene e 28 da controllare; adesso 33 letti bene, 18 da controllare, 1 incompleto e **8 senza risultato**. I numeri ritrovati si contano
solo dove c'è un risultato: gli 8 non ci sono.

**Gli 8 senza risultato (7 RN, 1 RI), causa trovata il 30-12.** Il 2.8 Blocco 3 dice `ValueError`, 8 volte. Era un errore nostro, della correzione
sulle tabelle accanto ai loghi: `_crossings` passava a pdfplumber anche le linee oblique, e `merge_edges` si ferma con `ValueError`. La pagina restava
senza profilo, nessuno lo diceva, e `extract_repair` trovava un buco nelle pagine e buttava il documento, già pagato. Un PDF finto con una sola linea
obliqua dà lo stesso errore; la prova rifatta lo conferma (0 errori su 60). Adesso: le linee oblique non contano; una pagina che non si
analizza è «non letta» e le altre restano; se fallisce solo la lettura del testo, la pagina si legge dall'immagine; un avviso dice pagina e tipo
di errore. Test: `tests/test_pagine_con_linee_oblique.py`. **Il 2.4 del 30-12 ne era toccato:** le pagine con linee oblique non erano nel conto
(2.273 pagine, 403 bocciate), quindi quei numeri vanno presi come indicativi, e nel rapporto con i grafici non vanno usati senza rifarlo.

**La prova rifatta il 30-12, dopo la correzione (stessi 60 documenti, Haiku):** 0 errori, 0,71 $, 166 secondi, 569 chiamate, nessuna rifiutata.

| Tipo | Documenti | Pagine | $ a documento | Letti bene prima → adesso | Numeri di prima ritrovati | Rifarli tutti |
|---|--:|--:|--:|:-:|:-:|--:|
| RDR | 27 | 197 | 0,0017 | 25 → 25 | 99,8% di 1.317 | 324: 0,56 $ |
| RI | 7 | 63 | 0,0166 | 0 → 0 | 97,6% di 456 | 7: 0,12 $ |
| RN | 26 | 302 | 0,0209 | 7 → 8 | 99,2% di 2.156 | 371: 7,77 $ |

Prima 32 letti bene e 28 da controllare; adesso 33 letti bene, 25 da controllare, 2 incompleti. Rifare tutti i 702: circa 8,45 $. Dal diario: circa 107
pagine da guardare sulle 365 di RN e RI (29%), 3 nelle RDR; 6 documenti ne hanno una sola. «Prima» è Sonnet con il codice vecchio. Il motivo delle
pagine lo conta il 2.8 Blocco 3, che rifà il controllo sul testo salvato dalla prova: solo tipi e forme dei valori.

**I motivi, contati il 30-12 (2.8 Blocco 3):** 365 pagine RN e RI, 168 solo immagine; 107 da guardare, di cui 28 solo immagine. Pagine per motivo, e
tra parentesi quelle che hanno solo quello: `header_out_of_place` 59 (42), le due letture diverse 28 (28), dato ripetuto o staccato 19 (4), non
nel testo del PDF e senza immagini 9 (0), `row_missing` 8 (4), non nel testo ma con immagini 5 (0), saltato 4 (0), `field_misplaced` 4 (2), saltato ma
scritto in un altro modo 2 (1), non letta (`model_request_rejected`) 1. Documenti senza pagine da guardare: 8 su 33.

**La testata del foglio (deciso dall'utente il 30-12: si può saltare, non è importante; il logo non è una chiamata in più, è dentro l'immagine della
pagina).** `without_running_header` toglie dal Markdown la riga identica alla testata stampata; la prima pagina la tiene, perché dice che documento è;
se la riga è anche nel corpo, resta. Una testata letta con una cifra diversa è ancora un errore. Sulle scansioni il poco testo scritto sopra (`stamped`)
serve solo a riconoscerla. Test: `tests/extractors/test_testata_ricopiata.py`. Vale anche se
sul foglio la testata è una riga sola o sta in un riquadro. **Ancora da capire:** la pagina non letta (forse la risposta è troppo lunga e viene
tagliata: solo un'ipotesi).

**La rilettura delle pagine in dubbio (30-12).** Misurato sulla prova già pagata: tolta la testata, da 107 a 68 pagine da guardare, ma i documenti
senza pagine da guardare restano 8 su 33. Sulle 28 pagine solo immagine, Haiku riletto conferma la prima lettura in 18 (0,02 $), Sonnet in 21
(0,46 $). Per questo c'è un terzo modello, che rilegge solo le pagine RN e RI in dubbio o non lette: `INGESTION_THIRD_MODEL_ID`, facoltativa,
**spenta se manca** (in QA non cambia niente). Pagina con il testo nel PDF: la rilettura vale se passa lo stesso controllo. Pagina solo immagine: vale
se dice lo stesso di una delle altre due letture. Se resta in dubbio si tiene la lettura con meno errori e la pagina resta da guardare. Il controllo
non è diventato più largo. Accenderla fa rileggere una volta RN e RI (cambia la firma del risultato). Test: `test_rilettura_dei_dubbi.py`.
**Misurato sul PC il 30-12** (la prova delle 13:49, stessi 60 documenti, prima e seconda lettura Haiku, rilettura Sonnet): 0 errori, 1,99 $ (prima
0,71), 187 s, 622 chiamate. Pagine da guardare 40 (11 solo immagine); documenti: 35 letti bene, 24 da controllare, 1 incompleto; RN e RI a posto 10 su
33, e 17 hanno una pagina sola da guardare. **Sonnet salva solo 12 pagine e costa circa 1,28 $**: da rivedere quando i motivi sono corretti. $ a
documento: RDR 0,0018, RI 0,0524, RN 0,0607; tutti i 702 circa 23,48 $ (senza rilettura 8,45; il giro del 10-12 con Sonnet 104,8).

**Un dato vale se lo leggono due modelli diversi (30-12).** Dopo la rilettura: (1) pagina solo immagine: ogni dato della terza lettura deve stare in una
delle altre due, e non deve mancarle un dato che le altre hanno tutte (`majority`); prima serviva un'intera lettura uguale; (2) pagina con il testo: un
dato che nel testo del PDF non c'è (quota disegnata, tabella incollata come immagine) è confermato se l'altro modello lo legge altrettante volte; un
dato del PDF saltato resta sempre un errore. (3) Una riga di tabella del PDF i cui dati stanno insieme altrove (titolo, scritte di un disegno, riga
andata a capo) non è persa; due righe con più dati unite in una restano un errore. Le letture non si salvano: (1) e (2) si misurano solo con una prova
nuova, (3) con il 2.8 Blocco 3. Test: `test_rilettura_dei_dubbi.py`, `test_righe_di_tabella_altrove.py`.
**Le 40 pagine da guardare, una per una (30-12, 2.8 Blocco 3).** Le copertine firmate sono una parte: 11 su 40 sono la prima pagina.

| Pagine | Che cos'è | Che cosa si è fatto |
|:-:|---|---|
| 11 | scansioni lette in modo diverso | regola dei due modelli diversi: si misura con la prova nuova |
| 7 | un documento solo, 5-6 numeri di passo per pagina che nel PDF non si trovano | la stessa regola; il Blocco 3 ora dice che cosa scrive lì il PDF |
| 6 | scansione con sopra timbri o testo riconosciuto male | corretto: se il testo del PDF ha meno di metà delle parole lette non è una prova, e si controlla come scansione (`text_is_no_proof`) |
| 6 | le sigle di un disegno viste dal PDF come tabella | corretto: una riga di sole sigle che sta tra le scritte del disegno non è persa (`_drawing_letters`) |
| 3 | «mm²» e «mm2» | corretto (`plain_numbers`); «10²» e «102» restano diversi |
| 1 | saltato il nome del motore in testata | corretto (forse: dalla forma del valore) |
| 6 | casi singoli (moduli, date, celle ripetute) | si riguardano dopo la prova |

Controllo: su 26 pagine finte, 209 numeri cambiati apposta su 210 e 49 righe tolte su 49 si vedono ancora; l'unico no è una scritta dentro un
disegno, che si controlla con le figure. Test: `test_pagine_da_guardare.py`.

**Il secondo sguardo (30-12; l'utente: i «da controllare» «devono tendere a 0»).** `extractors/repair_doubts.py`, prompt `doubts.v1` e `complete.v1`.
Dopo la rilettura, se una pagina RN o RI ha ancora un dubbio:

1. il valore in dubbio si nasconde nella sua riga e si chiede che cosa c'è scritto lì, con la pagina a riquadri ingranditi. Non si dice che cosa era
   stato letto. Prima Haiku, poi Sonnet solo sui riquadri dove Haiku l'ha trovato;
2. se due modelli diversi dicono lo stesso, il valore è confermato, o corretto; se dicono cose diverse il dubbio resta;
3. un dato saltato si rimette con una correzione di riga. Si butta se perde un dato o una parola di prima, o se scrive due volte la stessa riga;
4. decide sempre il controllo di prima (`judge_page`): un numero che il testo del PDF ha non si può togliere, neanche se due modelli insistono.

Su una scansione riletta si guarda anche un dato che ha **una sola** delle altre letture: prima veniva ignorato. «2.9» non è più trovato dentro
«12.96» (`cross_read._missing`): era un buco vecchio. Serve un modello diverso dal primo (`ModelBackend.different`); senza, non cambia niente.
**Misurato solo con pagine e modelli finti** (800 pagine, errori messi a caso, non sono i nostri documenti): pagine in dubbio da 190 a 16; pagine
date per buone con un numero sbagliato 1 prima e 1 dopo (4 con il codice vecchio). Costo stimato: 0,01-0,03 $ per pagina in dubbio. I numeri veri li dice la prova. Le
RDR non ce l'hanno: 3 pagine da guardare su 197. Test: `test_secondo_sguardo.py`.

**Misurato sul PC il 30-12, 12 documenti** (4 RDR, 4 RI, 4 RN; prova delle 18:02 UTC): 8 letti bene e 4 da controllare (prima 5 e 7), 0 errori, 112 s,
295 chiamate, 1,13 $. Pagine RN e RI da guardare **4 su 114**, tutte la prima pagina con scritte a mano. Numeri di prima ritrovati: RDR 100%, RI 99,0%,
RN 99,5%. Il costo però è salito: $ a documento RDR 0,0296, RI 0,1044, RN 0,1487; tutti i 702 circa 65 $ (prima dei disegni 23,48). Stima, non
misura: quasi tutto l'aumento sono le figure rilette da Sonnet (sette immagini a pagina).

**Le copertine e il costo delle figure (30-12, dopo quella prova).** Test: `test_copertine_in_dubbio.py`, `test_che_cosa_resta.py`.

- Dove i due modelli non sono d'accordo, Haiku guarda di nuovo, solo quel riquadro e senza sapere che cosa ha detto Sonnet. Vale solo se dicono lo stesso.
- Un numero scritto a mano per tutti e due, ma letto in due modi, non si trascrive (la regola: la scrittura a mano non si copia).
- Una riga della testata i cui dati sono stati visti da due modelli non è più un errore.
- Una data che nel testo del PDF ha una cifra di troppo o fuori posto («12/031 /1999») diventa quella vista da due modelli, solo se le cifre
  tornano (`_dates_as_printed`). È un'ipotesi presa dalla forma dei valori nella foto: lo conferma la prova.
- Su una scansione le parole lette da un solo modello (nomi, ruoli) si chiedono come i numeri. Prima nessun passo poteva chiarirle.
- Quello che resta in dubbio è scritto nel JSON della pagina (`in_doubt`), mai nel Markdown; il Blocco 3 ne mostra la forma.
- Figure: un testo incollato in dubbio si rilegge solo nel riquadro dove sta; le stesse cifre con un nome diverso sono una quota sola, confermata, con
  il nome dato da Sonnet. La prova dice la spesa per tipo di domanda e modello (`spent_on`).

Simulazione sulle stesse 800 pagine finte: in dubbio da 16 a 9, buone ma sbagliate 1 come prima.

**La stessa prova rifatta il 30-12** (18:23 UTC, stessi 12 documenti): 10 letti bene e 2 da controllare, pagine da guardare **2 su 114**, 0 errori, 105 s,
1,14 $. Per che cosa: pagine intere rilette da Sonnet 0,447 $, figure Sonnet 0,304, pagine Haiku 0,157, dati in dubbio Sonnet 0,098, figure Haiku 0,078,
seconda lettura 0,042, dati in dubbio Haiku 0,014, RDR 0,005. Quindi **la stima di prima era sbagliata**: la voce più grande è la rilettura, non le figure.
Tutti i 702: circa 63 $. Le due pagine rimaste, dal Blocco 3:

- una aveva solo due righe di testata che il testo di quella pagina ha rovinate: **corretto** (`header_of_the_document` in `judge_page`: va bene una riga della
  testata delle altre pagine senza cifre, o con il solo numero di questa pagina);
- una ha date che nel testo del PDF sono «99/999 /9999» e sul foglio «99/99/9999», e quattro righe di tabella che non tornano. `_dates_as_printed` **non
  è bastata**: il motivo non si sa ancora. Il Blocco 3 adesso mostra dove stanno le lettere (`LETTERE`).

**Costo: prima il dato, poi la pagina.** Una pagina RN o RI con il testo nel PDF e pochi dubbi (`QUICK_GAPS` 15, `QUICK_VIEWS` 3) passa subito al secondo
sguardo; Sonnet rilegge la pagina intera solo se non basta. **Le scansioni si rileggono sempre**: provato anche lì, ma i numeri sbagliati passati per buoni
raddoppiavano (due letture di Haiku con lo stesso errore). Simulazione, 800 pagine: in dubbio 7 (prima 9), buone ma sbagliate 1 come prima. Il risparmio
vero lo dice la prova intera. Figure: «4x Ø5,5» e «Ø5,5» sono la stessa quota; il Blocco 3 conta le quote da verificare per tipo di numero.

**La prova intera del 30-12** (18:36 UTC, 60 documenti: 27 RDR, 7 RI, 26 RN): 46 letti bene, 13 da controllare, 1 incompleto (la mattina 35, 24, 1; i
risultati in uso 32 e 28), 0 errori, 371 s, 1.180 chiamate, 4,12 $. $ a documento: RDR 0,0475, RI 0,1196, RN 0,0768; tutti i 702 circa 45 $. Numeri di
prima ritrovati: RDR 99,2%, RI 97,8%, RN 99,0%. Pagine RN e RI da guardare 14 su 365; quote confermate 80, da verificare 72. Spesa: figure Sonnet 1,27,
pagine Sonnet 0,85, dati in dubbio Sonnet 0,62, figure Haiku 0,59, pagine Haiku 0,47.

**Che cosa si è corretto dopo** (dalle forme del Blocco 3; provato solo con pagine finte, lo conferma la prossima prova). Test: `test_ultimi_dubbi.py`,
`test_testo_e_figure.py`, `test_rdr_in_dubbio.py`.

- **Il testo aiuta a descrivere le immagini** (chiesto dall'utente il 30-12), prompt `figures.v4`: chi descrive riceve il testo della pagina e le righe
  delle altre pagine che nominano la stessa figura. I numeri sono nascosti (`[n]`): se no il modello li copierebbe e una quota sembrerebbe letta. Chi
  controlla le quote (Sonnet, e Haiku la seconda volta) vede solo il disegno. Una frase della descrizione con una misura si toglie.
- **Pagine:** il numero di pagina giusto non è un errore; un ultimo sguardo ingrandito dove i due modelli non sono d'accordo (al massimo 8 dati); una riga
  di tabella che non torna è buona se due modelli vedono ogni dato al suo posto; una data senza l'ultima cifra è quella vista da due modelli; una sigla
  di un disegno che c'è nel PDF si aggiunge da sola; un elenco chiuso male dal modello si aggiusta.
- **Testo sotto una fotografia di tutto il foglio:** l'ha scritto un programma che riconosce le lettere. Se la pagina resta in dubbio decidono le letture di
  due modelli diversi, come per una scansione.
- **Quote:** un numero intero con la stessa unità o la stessa sigla è la stessa quota; una nota senza numeri vale se le parole sono uguali. Una quota
  in dubbio **non si butta mai**, neanche se nessuno la rivede: provato e tolto, si perderebbe un dato senza dirlo.
- **RDR:** le ancore si cercano anche senza spazi e punteggiatura; se il testo non si trova lo si chiede a Sonnet; una pagina che Haiku non legge, o
  su cui le due letture non sono d'accordo, la rilegge Sonnet. Il motivo vero delle due RDR segnalate non si sa: adesso lo dice il Blocco 3.
- **La firma dei risultati** (`model_tag`) non ha più `doubts.v1`: faceva fallire due test del PC, e il secondo sguardo c'è solo con
  `INGESTION_THIRD_MODEL_ID`. Per rifare i documenti dopo un cambio delle regole si cambia `CONVERTER_VERSION`.
- **Velocità:** l'immagine di una pagina in grigio si scrive in 0,2 s invece di 1,6 (una pagina di prova), una pagina già disegnata non si ridisegna, le due
  letture di una scansione partono insieme. Quanto si guadagna in tutto lo dice la prova.

Simulazione, le stesse 800 pagine finte: in dubbio 5 (prima 7), buone ma sbagliate 1 come prima.

**La prova intera rifatta** (30-12, 19:03 UTC, stessi 60 documenti, dopo quelle correzioni): **58 letti bene, 2 da controllare**, 0 incompleti, 0 errori,
362 s, 1.137 chiamate, 4,66 $. $ a documento: RDR 0,0581, RI 0,0990, RN 0,0922; tutti i 702 circa 54 $. Numeri di prima ritrovati: RDR 99,8%,
RI 99,1%, RN 99,1%. Pagine RN e RI da guardare 1 su 365. Quote: confermate 276, da verificare 119. Spesa: figure Sonnet 1,72 (prima 1,27: descriveva
anche lui), pagine Sonnet 0,82, dati in dubbio Sonnet 0,71, figure Haiku 0,55, pagine Haiku 0,47. Test del PC: resta solo `test_experiment_layout`.

**Che cosa si è corretto dopo** (provato solo con documenti finti; test `test_due_rimasti.py`, `test_connessioni.py`):

- **RI, l'ultima pagina:** restavano due righe della copertina con la forma di una sigla e del nome del motore. Una riga che non torna solo per il nome
  del motore è buona; con due dati veri deve tornare tutta. Che sia proprio il nome del motore si è capito dalla forma, non dal testo.
- **RDR n. 1:** due foto lette in tre modi. Vale la lettura di Sonnet se ogni dato l'ha visto anche Haiku, in una delle sue due letture; se no, resta
  scritto in `in_doubt`.
- **Quote:** le stesse cifre viste **lo stesso numero di volte** da due modelli con nomi diversi: il numero è confermato e il nome diventa «altro». Se uno
  le vede una volta in più resta tutto da verificare. L'ultimo sguardo di Haiku è ingrandito quando i riquadri sono pochi (3).
- **Costo:** chi controlla le quote non scrive più la descrizione.
- **Velocità:** boto3 tiene aperte 10 connessioni e le chiamate insieme sono fino a 48: ora ne tiene 64. La prova legge 8 documenti insieme (provato anche 12 e 16: vedi MI-07);
  nelle due prove da 60 Bedrock non ha rifiutato nessuna chiamata.
- **Blocco 3:** diceva «RDR lette: 0» perché le RDR stanno in sottocartelle (la fonte): il comando guardava solo il primo livello.

**Il tetto di spesa** (30-12): ogni chiamata prenota il costo massimo possibile, e con un tetto basso le chiamate in corso fermavano tutto. Adesso si
aspetta fino a un minuto che finiscano; se il tetto è pieno di spesa vera si ferma subito, come prima. Test: `test_tetto_con_attesa.py`.

**Le migliorie del 31-12** (chieste dall'utente: «fai tutte le migliorie»; il dettaglio è in `MIGLIORIE_CODICE.md`). Provate qui con dati e modelli finti, **non ancora sui documenti veri**.

- **Il giro non si blocca più** se cade il programma che legge un documento o se il documento supera il tempo massimo (`pool.py`). Prima succedeva con Python
  3.12.3, 3.12.4 e 3.13.0.
- **«Troppe richieste»:** 6 tentativi invece di 3, solo per questo errore, che non si paga (`llm.py`). Una domanda sempre rifiutata aspetta 4-8 minuti.
- **Spesa prenotata:** 4.000 token per disegni e dubbi, non 16.000; una risposta tagliata si richiede una volta con 16.000. Se la rete non parte, 0 $.
- **Istruzioni ricordate da Bedrock:** si pagano un decimo. Se un modello non lo accetta, la domanda si rifà senza.
- **Un modello non conferma sé stesso:** se la seconda lettura è già di Sonnet, la rilettura di Sonnet vale solo se le dà ragione Haiku.
- **Quote dei disegni ancora in dubbio:** da vicino guardano tutti e due i modelli; Sonnet riceve al massimo 3 pezzi, solo dove Haiku vede il dato in dubbio.
- **`run --limit N`:** legge al massimo N documenti, i più lunghi per primi; il giro dopo va avanti da lì.
- **Numeri diversi:** ogni prova confronta le pagine buone solo immagine con la lettura di prima e scrive `prove/<data>/numeri-diversi.md` (numeri veri: solo su S3, mai in foto).
  `prova -Numeri` lo rifà a 0 $ sull'ultima prova.
- **Chi ha ragione lo dicono due modelli** (chiesto dall'utente il 31-12: 442 righe a mano sono giorni). `trial_check.py`, comando `numbers --check --yes`: toglie i numeri della testata, nasconde
  ogni altro numero nella sua riga e fa guardare il foglio ingrandito a Haiku e a Sonnet, che non sanno che cosa era stato letto. Se dicono lo stesso è deciso; se no resta da guardare a
  mano. Tetto 2 $. Parte da solo alla fine di ogni `prova -Davvero`; `numeri-verificati.md` tiene tutti gli esiti, `numeri-diversi.md` solo quelli rimasti. **Copilot non si può usare:** non legge EJ200.
- **Il conteggio del 31-12 sul PC** (prova del 30-12, 171 pagine confrontate): 2.287 numeri. Con una cifra sola diversa 0, altro numero 3, solo prima 10, solo adesso 429, quasi tutti
  della testata. In quella prova era rimasta una RDR da controllare, letta prima della correzione delle RDR: lo dirà la prova nuova.
- **La prova intera del 31-12 si è fermata a 8 $** (292 secondi, 665 domande): 23 letti bene, 1 da controllare, 36 non letti per il tetto, 0 errori. Disegni con Sonnet 6,15 $ (il 30-12: 1,72 $), ma 5,42 $
  sono 53 domande **senza risposta**, contate al prezzo massimo (visto con `prova -Spesa`): troppe immagini per domanda e 16 documenti insieme. Una domanda con risposta costa come prima, 0,014 $. In tutto 135 senza risposta, 6,22 $.
  RDR non a posto 0 su 17. RN e RI: 1 pagina da guardare su 84, una copertina.
- **La prova piccola del 31-12, dopo la correzione** (12 documenti, 141 pagine, 110 secondi): 10 letti bene, 2 RI con una pagina da guardare, 0 errori, 1,12 $, 3 domande senza risposta su 326. Quote
  confermate 78, da verificare 27. Numeri diversi: 4 in 2 pagine di RN, **3 giusti prima** e 1 che i modelli non trovano: la prima versione della correzione non li prendeva.
- **I numeri diversi si correggono durante il giro** (`repair_numbers.py`): la pagina si confronta con la lettura in uso di un altro modello, se il numero di pagine è lo stesso. `Job.previous` porta il JSON; nella
  prova viene dall'archivio vero (`RunServices.previous`). È lo stesso confronto di `trial_check.py`: se alla fine di una prova resta un «giusto prima», la correzione non è riuscita.
  Non serve cambiare `CONVERTER_VERSION`: il primo giro rilegge già tutto.
- **La prova intera del 31-12, 8 insieme** (11:55 UTC, gli stessi 60 documenti, 562 pagine): 48 letti bene, 12 da controllare (il 30-12: 58 e 2), 0 errori, 4,18 $, 376 s, 1.235 domande, 32 senza risposta
  (0,24 $). $ a documento: RDR 0,0444, RI 0,1227, RN 0,0815; tutti i 702 circa 46 $. Letti bene: RDR 27 su 27, RI 3 su 7, RN 18 su 26. Numeri di prima ritrovati: RDR 99,8%, RI 97,8%, RN 99,0%. Quote
  confermate 339, da verificare 110. **«Giusto prima» 0**: i numeri persi si correggono da soli. Restano 4 numeri su 2.188.
- **Perché 12 da controllare e non 2:** 13 pagine. Circa 7 le bocciava il controllo nuovo: `non confermato` su numeri di paragrafo o interi (dalle forme del `RESTA`; i valori non si vedono). Un modello
  risponde `null` anche quando **non trova** la riga (lo dice `doubts.v1.md`), e per il controllo voleva dire «sbagliato». Adesso boccia solo se il numero è una misura (un decimale o un intero con l'unità); gli altri
  finiscono in «non deciso», nell'elenco da guardare a mano. **Il rischio:** un numero di paragrafo o intero inventato due volte da Haiku passa per buono. Lo dice il 2.5 Blocco 3, guardando il foglio. Corretti
  insieme anche due numeri sbagliati della stessa riga: prima solo il primo. Le altre 6 pagine hanno dubbi veri: scritte a mano, copertine, righe di tabella.
- **Copertine fotografate:** `in_doubt` elencava le scritte rovinate sotto la foto (11 voci); adesso dice il dubbio vero, se è più corto. La prossima prova dirà che cosa resta.
- **La prova RN e RI del 31-12, dopo quella correzione** (12:20 UTC, 33 documenti, 365 pagine): **27 letti bene, 6 da controllare**, 0 errori, 2,85 $, 220 s, 906 domande, 0 rifiutate. RI 7 su 7, RN 20 su 26.
  Giusto prima 0, giusto adesso 28. Restavano 7 numeri che i modelli non trovano, su 2.111: **guardati sui fogli, ci sono tutti e 7 e sono giusti.** Quindi 0 numeri sbagliati.
- **La causa dei dubbi rimasti: le scritte di lato.** 6 di quei 7 numeri stanno su una scritta girata: 3 nella testata di un foglio scansionato di lato, 3 in una scritta verticale sul margine. Il programma mandava al
  modello il foglio così com'era. Adesso (`readers/upright.py`, 0 $, circa 35 ms a pagina) lo **raddrizza**, ma solo se è sicuro: guarda l'inchiostro, senza modello. Su 600 pagine finte dritte, 59 caratteri diversi: nessuna girata per sbaglio.
  Di quelle girate con testo normale ne riconosce circa 8 su 10. Restano com'erano: testo tutto maiuscolo, poco testo, fogli capovolti. `perche` dice quanti ne ha raddrizzati e scrive «lato» accanto alla pagina.
- **Le altre pagine aiutano** (`extractors/repair_context.py`, 0 $): un dubbio cade se è un codice che da solo fa una riga in almeno due altre pagine buone (scritta del margine), o un numero di paragrafo che sta giusto in fila
  (4.1.2, **4.1.3**, 4.1.4). Una misura mai: la dice solo il foglio.
- **Restano dubbi veri** (atteso, da vedere nella prossima prova): 2 copertine e una pagina con scritte a mano.
- **«Fai come leggi tu le immagini»** (idea di Davide, 31-12). Chi legge bene un foglio lo raddrizza, lo guarda intero, ingrandisce i pezzi, riguarda dove ha un dubbio e confronta con le altre pagine. La pipeline adesso fa
  tutti e cinque i passi. Che cosa succede *dentro* il modello non si può copiare: si può solo dargli il foglio nel modo migliore.
- **Tempi del 2.1 sul PC:** il 31-12 sera scaricare 7 s, correzioni 8 s, test 43 s (prima 92). Con 12 test insieme erano più lenti che con 8: si resta a 8. Se non passa solo il test dei grafici non si riprova: circa 9 s in meno (stima).

**I comandi del programma.** Si lanciano **a mano**, dove oggi si lancia il giro (`run`), con le stesse impostazioni. Servono per la grande ingestion. Davanti a
tutti va `python -m ingestion.cli`.

| Che cosa vuoi | Comando |
|---|---|
| lavorare solo le RDR; l'indice resta intero | `run --program ej200 --only RDR` |
| leggere al massimo 20 documenti; il giro dopo va avanti da lì | `run --program ej200 --only RDR --limit 20` |
| contare i numeri diversi nell'ultima prova (0 $) | `numbers --program ej200` |
| farli controllare sul foglio da due modelli (**costa**; la prova lo fa da sola) | `numbers --program ej200 --check --cap 2 --yes` |
| vedere l'indice in uso | `index --program ej200` |
| tornare a un indice di prima, e fermarlo lì | `index --program ej200 --to VERSIONE --yes` |
| togliere il fermo | `index --program ej200 --release --yes` |
| rileggere pochi documenti in una cartella a parte (**costa**; sul PC c'è il 2.5) | `trial --program ej200 --only RN --limit 6 --cap 5 --yes` |
| lasciar passare un indice più piccolo, una volta | `index --program ej200 --accept-drop --yes` |
| leggere disegni e foto di pochi documenti (**costa**) | `figures --program ej200 --only RN --limit 10 --yes` |
| dare la forma nuova ai documenti già letti (0 $) | `markdown --program ej200 --yes` |

- Senza `--yes` i comandi che ce l'hanno dicono solo che cosa farebbero.
- Quanti documenti e quante pagine insieme: `INGESTION_RUN_WORKERS` e `INGESTION_PAGE_WORKERS`. Se non ci sono, 4 e 4.

**Che cosa aprire su S3 dopo un giro** (i nomi sono sempre gli stessi)

| File | Che cosa dice |
|---|---|
| `LEGGIMI.md` | dove trovare ogni cosa: si parte da qui |
| `reports/ej200/ultimo.md` | com'è andato il giro, che cosa guardare e che cosa fare |
| `reports/ej200/documenti.md` | tutti i documenti: ✅ letto, ⚠️ da controllare, ⛔ incompleto, con le pagine |
| `reports/ej200/indice.md` | che cosa legge la validazione |

Per i motori civili c'è `civil` al posto di `ej200`.

**Da sapere, dall'analisi del 30-12 sera:**

- **Tempi per 702 documenti** (stima): circa 70 minuti con 8 documenti insieme, 47 con 12, 35 con 16. Da 24 in su si supera il limite normale di Bedrock per
  Haiku (10 milioni di token al minuto).
- **Sonnet 5.6 non si usa:** su Bedrock non risulta un profilo europeo sicuro, e i documenti EJ200 restano in Europa.
- **Il primo `run` rilegge da solo tutte le RN, RI e RDR** (è cambiata la firma): circa 54 $. Si parte da `run --only RI` (0,70 $), poi a pezzi con `--limit`.
- **Nell'ultima prova intera:** 423 figure lette; pagine di RN e RI tenute da Haiku 310, da Sonnet 30, dal testo del PDF 25.
- **Architettura:** quella di fondo resta. Niente database, code o servizi REST. Restano da fare S3 in ordine (insieme) e i disegni letti dalla validazione.
- **Servono un sì:** i controlli a ogni push (MI-03) e togliere il codice mai usato (MI-05).

**Testo dal PDF e disegni nel giro (chiesto dall'utente il 30-12: leggere il 100% del documento, spendendo il modello solo dove serve).** **Tutto in
automatico a ogni giro** (chiesto dall'utente il 30-12): non c'è niente da accendere; solo `INGESTION_PDF_FIRST=0` e `INGESTION_FIGURES=0` lo spengono.
Quindi, quando questo codice arriverà su `develop`, il primo giro rileggerà una volta RN, RI e RDR (cambia la firma del risultato): prima si decide il
costo con l'utente. La rilettura dei dubbi resta legata a `INGESTION_THIRD_MODEL_ID`, perché i modelli non hanno un valore nel codice.

- **Testo dal PDF** (solo RN e RI): `readers/page_layout.py` guarda com'è fatta la pagina, `extractors/repair_native.py` scrive il Markdown. Si
  decide pagina per pagina: basta un dubbio e la pagina va al modello, con il motivo (`why_model`). Motivi: copertina, solo immagine, colonne o
  tabelle senza bordi, bordi che mancano, più righe in una cella, linee fuori dalle tabelle, immagine senza didascalia, simboli, apici, testo
  barrato, girato, sovrapposto o nascosto, firme e note, part number, segni sul foglio che il testo non spiega, i due lettori (pdfplumber e
  PDFium) che non dicono lo stesso, controllo finale non passato. La pagina con un disegno e la sua didascalia prende il testo dal PDF: il
  modello guarda solo il disegno.
- **Disegni e foto** (RN, RI, RDR): `figures.py`, prompt `figures.v4`. Se si sa dov'è il disegno si manda solo quella zona (circa 600-1.000 token
  invece di 10.000 per la pagina intera); i fogli più grandi di A3 si dividono in più riquadri. La seconda lettura si chiede solo per i
  riquadri con dati in dubbio, e a un modello diverso; se il dubbio resta, guardano da vicino prima il primo e poi l'altro: la quota vale se due modelli diversi dicono lo stesso. Se il
  primo non riesce a leggere, legge l'altro. Ogni figura ha una descrizione breve; una foto è solo quella, mai una misura. Se i disegni non si leggono, il
  testo vale, il documento è «incompleto» e al giro dopo si riprovano solo quelli (al massimo tre volte).
- **Provato solo con documenti e modello finti:** 29 pagine fatte apposta, ognuna finita dove doveva; 4 documenti fatti con Word, 16 pagine su 16
  dal PDF e nessuna parola persa su 3.770; la validazione apre l'indice con i disegni. Quante pagine vere non hanno bisogno del modello lo dice il
  2.8 Blocco 1 (0 $). **Il costo dei disegni non è misurato:** su una pagina scansionata la conferma di Sonnet può costare 0,02-0,04 $ (stimato),
  perciò prima 12 documenti con il tetto di 2 $.
- **Contato sui documenti veri il 30-12** (60 documenti, 365 pagine RN e RI): 25 pagine senza modello (7%). Le altre: solo immagine o testo
  rovinato 150, colonne o tabelle senza bordi 68, copertine 33, simboli 32, linee fuori dalle tabelle 30, tabella in un disegno 12, altro 15.
  **Non si allargano le regole:** con Haiku una pagina costa circa 0,002 $, quindi il risparmio possibile su tutte le RN e RI è di 3-4 $ in tutto
  (stimato), e si rischierebbero tabelle senza bordi lette male. Il guadagno di quelle 25 è che sono esatte.
- **Resta fuori:** scritte a mano e firme (si segnalano, non si trascrivono), figure dei manuali civili, dei DR e dei Word, file `.dwg` e `.step`.
- Test: `test_testo_dal_pdf.py`, `test_disegni_nel_giro.py`.

**Il diario in diretta, chiesto dall'utente il 30-12:** `live_log.py`, opzione `--log` di `run` e `trial`. Una riga per documento (OK, AVVISO, ERRORE),
`in corso` ogni 15 secondi se non finisce niente, e in fondo gli errori contati. Mai nomi di documenti. Ogni prova scrive anche `numeri.json`.

**I grafici, chiesti dall'utente il 30-12:** a lavoro finito, un piccolo rapporto in `docs/` con grafici semplici: qualità, tempi e costi rispetto a
prima. È l'eccezione, chiesta da lui, alla regola «in `docs/` solo COPILOT e MEMORIA». Si fanno dai `numeri.json`, non a mano.

**La prova vera, decisa dall'utente il 30-12:** 50-60 documenti, spesa bassa, quasi sempre Haiku. Quindi 2.8 legge 60 documenti EJ200 (RN, RI e RDR,
un po' per tipo), 8 insieme, tetto 5 $. Haiku fa la prima **e** la seconda lettura: con Sonnet come seconda le scansioni costerebbero di più, e
prenota circa 0,20 $ a chiamata, che con un tetto basso ferma tutto prima. Il controllo indipendente è il confronto con i risultati in uso, fatti
da Sonnet: stati e numeri ritrovati per tipo. Il modello della grande ingestion si sceglie da lì. Dice anche quanto costa
un documento e una pagina, tipo per tipo, e quanto costerebbe rifarli tutti. Prima della prova si sa solo la media del 10-12: 0,15 $ a documento;
Haiku ha prezzi 20 volte più bassi, quindi meno di 1 centesimo (stimato).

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

**Che cosa scrive su S3, oltre a documenti e indice** (con le migliorie)

| Dove | Che cosa |
|---|---|
| `state/<programma>/run.lock` | il lucchetto, con il segno di vita ogni 5 minuti. Non si cancella mai |
| `state/<programma>/documents.json` | l'elenco dell'ultimo giro: serve a dire quali file sono stati tolti |
| `state/<programma>/answers/<impronta>.json` | le risposte pagate di un documento rimasto a metà; vuoto quando riesce |
| `LEGGIMI.md` | dove trovare ogni cosa (cartella principale) |
| `prove/<data>/` | una piccola prova: documenti, `report.md` con «prima e adesso», spesa. Non la legge nessuno: si può cancellare |
| `reports/<programma>/ultimo.md` | com'è andato l'ultimo giro: i problemi messi insieme, con che cosa fare |
| `reports/<programma>/documenti.md` | tutti i documenti con stato, codice, revisione e pagine da controllare |
| `reports/<programma>/indice.md` | che cosa c'è nell'indice in uso; se l'indice non cambia, non cambia neanche lei |
| `knowledge/<programma>/hold.json` | l'indice è fermo a una versione scelta da una persona |
| `knowledge/<programma>/accept_drop.json` | un calo può passare, una volta |
| `<documento>/<nome>.disegni.md` | disegni e foto letti a mano con il comando `figures`. Indice e validazione non lo leggono |

**File nuovi in `src/ingestion/`:** `pool.py` (processi), `lock.py` (lucchetto), `stop.py` (stop pulito), `pages.py` (pagine insieme), `answers.py` (risposte pagate),
`run_summary.py` (rapporto), `figures.py`, `figure_text.py` e `figures_run.py` (disegni), `readers/page_layout.py` ed `extractors/repair_native.py` (testo dal PDF), `trial_run.py` (piccole prove),
`run_pages.py` (elenco e LEGGIMI), `document_card.py` (scheda in cima ai documenti), `markdown_run.py` (comando `markdown`), `readers/page_views.py` (riquadri), `verify/numbers.py` (numeri),
`knowledge/restore.py` (ritorno a una versione), `checks.py` (dai controlli allo stato del documento).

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
| civile e EJ200 | `cli`, `runtime`, `batch`, `aws_adapters`, `notify`, `notify_sns`, `stop`, `documents`, `document_markdown`, `pipeline`, `llm`, `models`, `config`, `source`, `store`; `readers/` `pdf`, `cross_check`, `visual`, `visual_pdf`; `verify/`; `extractors/repair_completeness`; `publish/snapshot`; `knowledge/` |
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
| `src/ingestion/extractors/rdr.py` | 90 | `CONSORZIO` | lo stesso nome: **cambia che cosa trova** |
| `src/ingestion/extractors/rdr.py` | 628 | un numero di RDR inventato | un numero vero (è solo un commento) |
| `src/ingestion/publish/policy_ej200.py` | 49 | un codice di RN inventato | un codice vero (è solo un commento) |
| `prompts/rdr/decision.v1.system.md` | 14, 15 | numeri inventati | numeri veri di RDR e submission: **esempi per il modello** |
| `prompts/rdr/decision_text.v1.system.md` | 16, 17 | numeri inventati | come sopra |
| `prompts/rdr/decision.v1.retry_rdr_no.md` | 1 | un numero inventato | come sopra |
| `prompts/rdr/decision_text.v1.retry_rdr_no.md` | 1 | un numero inventato | come sopra |
| `tests/extractors/test_repair.py`, `tests/verify/test_cross_read.py` | varie | codici di RN, EF e pezzi inventati | codici veri, solo di esempio |
| `tests/fakes/builders.py` | 40, 44 | `ABC…` | la sigla dei manuali GE |
| `tests/test_documents.py` | 45, 63, 72, 117, 118, 166, 167 | sigla, cartella e nomi di file inventati | quelli veri |
| `tests/verify/test_evidence.py` | 415, 443 | un codice senza trattini | lo stesso, nascosto dal blocco perché ha 12 cifre |

## 5. Scelte prese

| Data | Scelta |
|---|---|
| 08-12-2026 | Prima la copia identica, poi le migliorie, in commit separati |
| 28-12-2026 | Si copia solo `ingestion_v2`, non `indexing` |
| 28-12-2026 | Il responsabile è d'accordo (detto da Davide). La domanda parlava di una repo **privata** |
| 28-12-2026 | Si carica anche se la repo è pubblica (deciso da Davide). Claude lo ricorda quando carica codice |
| 28-12-2026 | In `docs/` solo due file: `COPILOT.md` per Davide, `MEMORIA.md` per Claude |
| 28-12-2026 | Testi semplicissimi e facili da capire (chiesto da Davide) |
| 28-12-2026 | Prima: si copia solo quello che serve. Poi, lo stesso giorno: qui tutto il codice del programma (chiesto da Davide) |
| 28-12-2026 | I file stanno qui con gli stessi percorsi di `ingestion_v2` (`src/`, `prompts/`, `pyproject.toml`) |
| 28-12-2026 | Output più ordinato e intuitivo (chiesto da Davide): le cartelle **non** si spostano, perché la validazione cerca i testi con quei nomi e i documenti spostati si ripagherebbero |
| 28-12-2026 | Tutte le migliorie scritte in autonomia; per ora nessun lavoro automatico (chiesto da Davide) |
| 28-12-2026 | `COPILOT.md` come quello di cycle-validation: tutti i passi, anche come aggiornare il codice, solo le cose necessarie (chiesto da Davide) |

## 6. I documenti incompleti

Contati il 28-12 sui rapporti dei giri EJ200:

| Tipo | Documenti | Incompleti | Pagine da rivedere, nei documenti da rivedere |
|---|:-:|:-:|---|
| RDR | 322 | 5 (e 25 da rivedere) | 7 su 149. Motivo più comune: `anchors_not_found`, 17 |
| RI | 7 | 7 | 24 su 63 |
| RN | 370 | 305 | 1.803 su 4.692 |

- Nelle RN incomplete: 61 hanno una sola pagina da rivedere, 65 ne hanno 2 o 3, 179 di più. Il motivo è sempre `fidelity_check_failed`.

**Perché le pagine RN sono bocciate** (passo 1 del 28-12: 312 documenti su 312, 4.755 pagine, 1.827 bocciate)

| Gruppo | Bocciate | Buone |
|---|:-:|:-:|
| scansioni senza testo | 258 | 1.491 |
| scansioni con poco testo sopra | 100 (70 con un'immagine grande) | 137 |
| pagine con testo | 1.468 | 1.300 |

| Nelle pagine con testo | Pagine |
|---|:-:|
| solo dati saltati | 564 |
| inventati e saltati | 224 |
| solo inventati | 159 |
| solo ripetuti | 107 |
| ripetuti, inventati e saltati | 95 |
| riga di tabella mancante | 94 |
| ripetuti e saltati | 87 |
| intestazione nel corpo | 56 |
| inventati e ripetuti | 22 |

- Delle pagine con dati saltati, **817 ne hanno uno solo**; 624 dei dati saltati sono una **data** (`99/99/9999`).
- Forme dei saltati: codici lunghi `A9-A-99-…` 297, gli stessi con un carattere strano al posto di un trattino 72, codice del documento 45,
  `9/99` 39, `99/99` 29. Forme degli inventati: `9.9` 731, `99.9` 527, codici lunghi 517, date 39.

**Difetti trovati e corretti qui** (rifatti con PDF finti, ognuno con i suoi test)

| Difetto | Correzione |
|---|---|
| Un codice va a capo dopo una lettera e un trattino: PDFium mette `U+FFFE` al posto del trattino e unisce le righe. Il codice giusto risulta inventato e saltato | `readers/pdf.py`, `_restore_hyphens` |
| Un codice va a capo dopo una cifra e un trattino: resta su due righe, e quello intero risulta inventato | `verify/evidence.py`, `_split_at_hyphen` |
| I numeri attaccati a una sigla (R0.5, Ø12.5), gli intervalli e i numeri interi con l'unità non si confrontavano bene: passavano errori e si bocciavano valori giusti | `verify/numbers.py`, `repair_verify.py` |
| La testata del documento uguale su ogni pagina, il valore di una cella unita e la testata di una tabella ripetuta sembravano dati saltati o ripetuti | `repair_verify.py`, `page_frame` e `_without_copies` |
| Una scansione con sopra solo una firma digitale: la firma valeva come prova, e la seconda lettura non partiva | `repair_verify.py`, `text_only_over_scan`; `documents.py`, `_repair_record` |

L'ultimo vale solo quando il documento si rilegge: fa partire una seconda lettura, che costa.

**Misurato il 30-12** (blocco 2.4, senza modello: 377 documenti su 377, 3.341 pagine con testo)

| | Prima | Dopo |
|---|:-:|:-:|
| pagine bocciate | 1.998 | 1.072 |
| documenti senza pagine bocciate | 148 | 161 |

- Tornano a posto 928 pagine (dati saltati 812, inventati 387, righe mancanti 26). Bocciate solo ora: 2, un `999°` e un `9,99`.
- Restano: inventati 398, saltati 134, intestazione nel corpo 120, righe mancanti 78, spostati 4. Almeno 336 delle 1.070 non hanno motivo:
  hanno solo la testata, e nel giro vero le controlla la seconda lettura, che il blocco non può fare. Dal 30-12 il blocco le conta a parte.
- Su circa 270 pagine il codice nuovo non cercava le tabelle («too many lines»): contava anche i trattini di loghi e tratteggi, e bastavano
  per saltare una tabella vera. Corretto in `readers/pdf.py`, `_crossings`: conta gli incroci veri. Quindi il 1.072 può cambiare: **si rifà**.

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

**Quando si rifà un file:** manca la nota, è cambiato il convertitore o il modello, oppure il documento era bloccato (al massimo
3 volte con lo stesso file). Cambiare il convertitore rifà tutto, e costa: provare prima su pochi file.

**Quando non si pubblica:** elenco dei file incompleto, più del 10% di errori, note non lette, lucchetto perso, indice vuoto o più piccolo di
oltre il 10% (e almeno 5 voci), indice fermato da una persona. Con il tetto di spesa finito si pubblica quello che c'è: i documenti non
lavorati tengono il risultato di prima.

**Migliorie candidate**

1. Le regole che restano troppo severe, dopo i numeri del passo 2.
2. Salvare nel JSON il motivo preciso di ogni pagina (solo conteggi, mai i valori).

## 7. Dove si vuole arrivare

Detto da Davide il 28-12-2026. **Per ora niente parte da solo** (deciso da Davide lo stesso giorno): nessun orario, nessun lavoro
automatico. Ripetuto il 30-12: il giro del lunedì e quello di ogni giorno per le RDR si creano solo più avanti, quando lo dice Davide, con tutto
provato. Il codice è pronto per i punti 2, 3 e quasi tutto il 4.

1. **Ogni lunedì mattina, tutto il resto:** civile (manuali, targhe, schede, DR) e militare (RN, RI). Solo i documenti nuovi o cambiati.
2. **Ogni mattina, solo le RDR** nuove o cambiate.
3. **Alla fine di ogni lavoro un rapporto** di che cosa è stato fatto.
4. **Ottimizzare:** affidabilità alta, veloce, costo basso. Claude è libero di cambiare architettura e codice e di scegliere i lettori di PDF
   (PDFium, Docling o altri). Va bene anche tutto con Haiku. Davide manderà un prompt.
5. **Ordinare S3:** un filtro che tiene solo i documenti utili, cartelle ordinate, indice e rapporti facili da leggere. Gli originali non si
   toccano.

I lavori girano su AWS e possono usare i modelli. Partono da SageMaker; più avanti ne escono. **Devono durare il meno possibile.** Quanti file
arrivano ogni giorno non si sa ancora: si conta più avanti.

**L'ottimizzazione parte da quello che Davide ha già passato** (detto da Davide il 28-12): le foto e le spiegazioni della settimana dal 21 al
24-12 su RN, RI, RDR e documenti civili. Quando arriva il prompt, prima di toccare il codice, si rilegge in `cycle-validation-v2`:

| Che cosa | Dove |
|---|---|
| come sono fatte RN e RI, figure, marcatura nelle RDR, giri già fatti | `validazione/docs/MEMORIA.md`, sezione 4 |
| che cosa si cerca in una RN | `validazione/docs/REGOLE_CARTELLINI_OPERATIVI.md`, parti C e D |
| manuali, schede, targhe, DR: come li usa la validazione, e il formato dell'indice | `validazione/docs/DOCUMENTAZIONE.md`, sezioni 6 e 10 |
| lettura di RN, RI e RDR caricate a mano | `validazione/src/cycle_validation/`, `ingest/uploaded.py` e `kb/uploaded.py` |
| i passi di una RDR | `generazione/docs/DOCUMENTAZIONE.md` |

L'indice deve contenere quello che la validazione e la generazione cercano davvero. Le foto non stanno in nessuna repo: se serve un dettaglio
che non è scritto, si chiede di nuovo a Davide.

**L'analisi è fatta e le voci sono scritte** (28-12): `MIGLIORIE_CODICE.md`, sezione 3. Che cosa conviene fare adesso: sezioni 1 e 2.

**Idee, da provare prima di scegliere**

- Lunedì un solo giro EJ200 con anche le RDR; gli altri giorni si elenca tutto ma si lavorano solo le RDR. Così l'indice resta intero e non
  ci sono due giri EJ200 insieme.
- Prima il testo del PDF, che non costa; il modello solo dove serve; Sonnet, se serve, solo sulle pagine che non passano con Haiku.
- Docling gira sulla macchina, senza modello a pagamento, ma porta librerie pesanti e modelli suoi da scaricare: controllare che la rete
  dell'azienda lo permetta. Va confrontato con PDFium e pdfplumber sugli stessi documenti: dati giusti, tempo, costo.

**Da chiedere ancora:** da quali cartelle S3 si legge (copia di prova o originali); chi crea l'orario su AWS; a che ora, e
quale ruolo riceve il rapporto.

**Da sapere per i lavori** (controllato il 28-12)

- Il giro delle sole RDR c'è: `run --program ej200 --only RDR`. L'indice resta intero.
- Il civile legge già tutta `landing_area`: va bene così. DR, schede e targhe usano il modello, i manuali no.
- RN e RDR hanno lo stesso lucchetto (`state/ej200/run.lock`): se partono insieme, il secondo salta.
- Nei file copiati non c'è nessun orario: l'infrastruttura è di un altro team, il notebook non è copiato.
- Il nome del modello è nella nota di ogni documento: passare a Haiku rifà una volta tutti i documenti letti con il modello.
- La seconda lettura delle scansioni è già pensata per Haiku: con Haiku anche nella prima, le due letture possono sbagliare allo stesso modo.
