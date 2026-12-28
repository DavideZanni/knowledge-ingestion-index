# Ricostruzione da foto

Dal 28-12-2026 le foto si fanno con il blocco 2.1 di `COPILOT.md`: mostra il codice a schermate, nasconde le parole riservate
e scrive un controllo per ogni riga. Le foto dell'editor, qui sotto, restano come alternativa.

## Strumento
Dal telefono usare **Claude Code** (nell'app Claude oppure su claude.ai/code), collegato a questa repo
GitHub (`DavideZanni/knowledge-ingestion-index`). Così Claude scrive i file e li salva direttamente su GitHub.
Sul PC personale poi basta `git pull`.

In alternativa le foto si possono mandare a Claude Code sul PC personale, che scrive i file in locale e fa il push.

## Ordine delle foto
1. **Struttura delle cartelle:** l'albero completo del progetto (es. pannello Explorer di VS Code tutto
   espanso, oppure l'output di `tree /F` o `dir /S /B`). Serve a creare subito tutti i file vuoti nel posto giusto.
2. **Dipendenze e configurazione:** `requirements.txt` / `pyproject.toml` / `package.json`, file di config,
   `README` originale, `.env.example` se c'è (solo i nomi delle variabili, mai i valori).
3. **Punto d'ingresso:** il file che avvia il programma (es. `main.py`, `app.py`, `cli.py`).
4. **Moduli principali,** dal più importante al meno: ingestion, parsing, chunking, embedding, indicizzazione, ecc.
5. **Test,** se ci sono: aiutano a verificare che la trascrizione sia giusta.

## Come fare le foto
- Una foto per schermata, senza tagliare le righe a destra (se serve, ridurre lo zoom o attivare il word wrap).
- Numeri di riga visibili: servono a capire se manca un pezzo tra una foto e l'altra.
- Nome del file visibile (la scheda dell'editor) in ogni foto.
- Per file lunghi: foto in sequenza con un po' di sovrapposizione (2-3 righe ripetute).
- Niente riflessi, schermo dritto, testo nitido. Tema chiaro o scuro va bene, purché leggibile.
- Prima di fotografare, controllare che a schermo non ci siano segreti (vedi `riservatezza.md`).

## Messaggio tipo da mandare a Claude insieme alle foto
> File `percorso/del/file.py`, foto 1-3 di 3, righe 1-140. Trascrivi esattamente.

## Cosa fa Claude per ogni file
1. Trascrive il codice esattamente, senza correzioni.
2. Controlla la continuità dei numeri di riga; se manca qualcosa lo dice.
3. Mette `# TODO(foto): ...` dove non legge.
4. Sostituisce eventuali segreti con segnaposto.
5. Aggiorna `stato-ricostruzione.md` e fa un commit: `ricostruzione: percorso/del/file.py`.

## Verifica finale
- Installare le dipendenze in un ambiente virtuale e avviare il progetto.
- Lanciare i test, se ricostruiti.
- Errori di sintassi o nomi sbagliati sono quasi sempre errori di lettura: confrontare con la foto.
