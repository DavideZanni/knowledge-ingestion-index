# Riservatezza

Il codice nasce sul PC aziendale. Prima di copiarlo va verificato che la policy aziendale lo consenta;
in ogni caso questa repo resta **privata**.

## Mai nella repo (né nelle foto, se evitabile)
- Password, chiavi API, token, certificati, stringhe di connessione.
- URL, IP, nomi di server o endpoint interni.
- Nomi di clienti, dati di clienti, documenti di progetto del cliente.
- Dati reali usati per l'ingestion (documenti, export, database).
- Nomi e email di colleghi.

## Come sostituirli
- Valori segreti → variabile d'ambiente letta dal codice + riga in `.env.example` con un valore finto.
  Esempio: `OPENAI_API_KEY=inserisci-qui-la-chiave`.
- Nomi di cliente o URL interni → segnaposto generici (`CLIENTE_X`, `https://esempio.interno`).
- Dati di prova → file finti creati apposta, mai quelli reali.

## Protezioni già attive
- `.gitignore` esclude `.env`, chiavi, credenziali, cartella `data/` e le foto (`foto/`, `*.jpg`, `*.png`, `*.heic`).
- Il backup su Google Drive del PC personale esclude i file `.env`.
