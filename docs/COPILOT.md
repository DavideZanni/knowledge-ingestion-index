# Copiare l'ingestion dal PC aziendale

**Tu** lanci il blocco o fai la domanda, e mandi le foto. **Claude** trascrive e dice il passo dopo. **Copilot** sempre su
**Ask**. Un passo alla volta, nell'ordine.

Lo scopo: una copia **identica** della cartella `ingestion_v2` in questo repository. Prima si copia senza cambiare niente, poi si
migliora qui, poi si riporta sul PC su un ramo di prova. Sul PC i passi da 1 a 3 **leggono soltanto**.

## 1. Da fare

| | Che cosa | Dove | Quando |
|:-:|---|:-:|---|
| 1 | La mappa dei file | 2.1 | **adesso** |
| 2 | Tre domande a Copilot | 2.2 | dopo il 1 |
| 3 | Le foto del codice | 2.1 | quando Claude ti dà i numeri dei file |
| 4 | Controllo e test della copia | – | lo fa Claude |
| 5 | Le migliorie, e il ritorno sul PC | – | dopo il 4: Claude aggiunge qui i blocchi |

**1. La mappa.** Apri il terminale di VS Code (PowerShell 7) e allargalo a tutto lo schermo: tasto destro sulla barra del
pannello, «Maximize Panel Size». Rimpicciolisci con `Ctrl` e `-`, finché in foto si legge ancora bene. Poi il blocco 2.1. Alla prima
domanda scrivi le parole da nascondere, alla seconda premi solo Invio.
- **Deve uscire:** l'elenco dei file, ognuno con numero, righe e impronta; in fondo `Totale: …`.
- **Mandami:** una foto per ogni schermata. Io ti dico quali file fotografare e in che ordine.

**2. Le domande.** 2.2, una alla volta, con Copilot su **Ask** e VS Code aperto sulla cartella `ingestion_v2`.
- **Deve uscire:** una risposta con nomi di file e righe.
- **Mandami:** le foto delle tre risposte. Servono a capire: il codice si prende solo dalle foto dei file, perché Copilot può
  sbagliare o riassumere.

**3. Il codice.** Lo stesso blocco 2.1; alla seconda domanda scrivi i numeri che ti ho dato (per esempio `3-7, 12`).
- **Deve uscire:** il codice a schermate. Invio va avanti, `b` torna indietro, `q` finisce.
- **Mandami:** una foto per schermata, con dentro anche la riga in fondo, `foto 1 di …`. Se ti fermi, dimmi l'ultima: il blocco
  chiede da quale foto ripartire.
- I tre caratteri dopo il numero di riga sono un controllo: se leggo male una riga me ne accorgo, e ti chiedo solo quella.

## 2. I blocchi e le domande

### 2.1 La mappa e il codice

Da qualunque cartella. Le parole da nascondere sono il nome del bucket, quello dell'azienda, quelli dei clienti e delle persone,
separate da `;`. Mentre scrivi non si vedono. Email, numeri di account, chiavi AWS, utente Windows e nomi di chi ha fatto i commit li
nasconde da solo.

```powershell
if ($true) {
  [Console]::OutputEncoding = [Text.Encoding]::UTF8
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1) { "FERMO: cartelle ingestion_v2 trovate: " + $c.Count } else {
    $qui = $c[0].FullName; Push-Location $qui
    function Impronta($testo, $n) { [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([byte[]][Text.Encoding]::UTF8.GetBytes($testo))).ToLower().Substring(0, $n) }
    if (-not $env:CV_NASCONDI) { $env:CV_NASCONDI = (Read-Host "Parole da nascondere, separate da ; (non si vedono)" -MaskInput) + ";" }
    $autori = @(git log --format="%an;%ae" -- . | Sort-Object -Unique) -join ";"
    $org = ((git remote get-url origin 2>$null) -replace '\.git$', '' -split '[/:]')[-2]
    $parole = @("$env:CV_NASCONDI;$autori;$org;$env:USERNAME" -split ";" | ForEach-Object { $_.Trim() } | Where-Object { $_.Length -ge 4 } | Sort-Object { -$_.Length }, { $_ } -Unique)
    function Nascondi($x) {
      foreach ($p in $parole) { $x = $x -replace [regex]::Escape($p), ("§" + (Impronta $p.ToLower() 4) + "§") }
      $x -replace '[\w.+-]+@[\w-]+\.[\w.-]+', '§mail§' -replace '(?<!\d)\d{12}(?!\d)', '§account§' -replace '(AKIA|ASIA)[A-Z0-9]{16}', '§chiave§'
    }
    function Righe($file) { , ((Nascondi ([IO.File]::ReadAllText((Join-Path $qui $file)).Replace("`r`n", "`n"))) -replace '\n\z', '' -split "`n") }
    function Leggibile($file) { $file -notmatch '\.(pdf|png|jpe?g|gif|ico|xlsx?|docx?|pptx?|zip|whl|gz|parquet|pkl|bin)$|(^|/)uv\.lock$' }
    $file = @(git -c core.quotepath=off ls-files | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    $scelta = (Read-Host "Numeri dei file, per esempio 3-7, 12 (solo Invio = la mappa)").Trim()
    $largo = [Math]::Max($Host.UI.RawUI.WindowSize.Width, 80) - 12; $alto = [Math]::Max($Host.UI.RawUI.WindowSize.Height, 20) - 4
    $schermo = [Collections.Generic.List[string]]::new()
    if (-not $scelta) {
      $tutte = 0; $elenco = @(for ($i = 0; $i -lt $file.Count; $i++) {
        if (Leggibile $file[$i]) { $r = Righe $file[$i]; $tutte += $r.Count; "{0,3} {1,5} {2} {3}" -f ($i + 1), $r.Count, (Impronta ($r -join "`n") 8), (Nascondi $file[$i]) } else { "{0,3}     - -------- {1}" -f ($i + 1), (Nascondi $file[$i]) }
      })
      $schermo.AddRange([string[]]$elenco)
      $schermo.Add("Totale: " + $file.Count + " file, " + $tutte + " righe; ramo " + (git branch --show-current) + ", versione " + (git rev-parse --short HEAD) + ", file cambiati " + @(git status --short .).Count + ", impronta " + (Impronta ($elenco -join "`n") 8))
    } else {
      $numeri = foreach ($pezzo in $scelta -split '[,\s]+' | Where-Object { $_ -match '^\d+(-\d+)?$' }) { $a, $b = $pezzo -split '-'; if (-not $b) { $b = $a }; [int]$a..[int]$b }
      foreach ($n in $numeri | Where-Object { $_ -ge 1 -and $_ -le $file.Count }) {
        if (-not (Leggibile $file[$n - 1])) { $schermo.Add("=== $n non si mostra: non è testo"); continue }
        $r = Righe $file[$n - 1]; $schermo.Add("=== $n " + (Nascondi $file[$n - 1]) + " · righe " + $r.Count + " · impronta " + (Impronta ($r -join "`n") 8))
        for ($i = 0; $i -lt $r.Count; $i++) {
          $testo = $r[$i].Replace("`t", "⇥"); if ($testo.Length -gt 2000) { $testo = "[riga di " + $testo.Length + " caratteri]" }
          $prima = "{0,4} {1} " -f ($i + 1), (Impronta $r[$i] 3)
          do { $k = [Math]::Min($testo.Length, $largo); $schermo.Add($prima + $testo.Substring(0, $k)); $testo = $testo.Substring($k); $prima = "       ↳ " } while ($testo)
        }
      }
    }
    $foto = [Math]::Ceiling($schermo.Count / $alto); $f = 1
    if (-not $foto) { "FERMO: nessun file con questi numeri." }
    if ($foto -gt 1) { $da = Read-Host "$foto foto. Da quale parto? (solo Invio = dalla prima)"; if ($da -match '^\d+$') { $f = [Math]::Min([Math]::Max([int]$da, 1), $foto) } }
    while ($f -le $foto) {
      Clear-Host; $schermo.GetRange(($f - 1) * $alto, [Math]::Min($alto, $schermo.Count - ($f - 1) * $alto)) | Out-Host
      $tasto = Read-Host "--- foto $f di $foto (Invio = avanti, b = indietro, q = fine)"
      if ($tasto -eq "q") { break }; if ($tasto -eq "b") { $f = [Math]::Max($f - 1, 1) } else { $f++ }
    }
    Pop-Location
  }
}
```

- **Prima di ogni foto** guarda lo schermo: se vedi una password, il bucket, l'azienda, un cliente o un nome, **niente foto**.
  Scrivi `Remove-Item Env:CV_NASCONDI`, rilancia il blocco e aggiungi quella parola.
- Usa sempre le **stesse** parole da nascondere, e non cambiare la larghezza della finestra a metà di un file.

### 2.2 Domande a Copilot

Domanda 1, il percorso:

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Per ogni passaggio, da quando il programma parte a quando pubblica la
conoscenza, scrivi: file e funzione con il numero di riga, che cosa riceve, che cosa produce, che cosa chiama dopo.
Dividi i documenti civili da quelli EJ200 e dimmi dove le due strade si separano. Per ogni tipo di documento (SPM, manuale motore, DR,
targhe, schede, RDR, RN, RI) dimmi come viene letto: solo testo, immagine al modello, o tutti e due.
Niente valori veri di bucket, account, utenti o codici. Se una cosa non la trovi nel codice scrivi «non trovato», non supporre.
```

Domanda 2, le impostazioni:

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Fammi tre elenchi, con file e riga:
1. le variabili d'ambiente e le opzioni dei comandi: nome, a che cosa serve, se è obbligatoria, valore di base (senza valori veri di
bucket, account o utenti);
2. i servizi esterni chiamati (S3, Bedrock, altri): quale operazione, quale modello, tempi massimi, nuovi tentativi, quante insieme;
3. come si lancia: comandi, notebook, Dockerfile, pipeline, e la versione di Python.
Aggiungi gli import che arrivano da fuori della cartella ingestion_v2. Se una cosa non la trovi scrivi «non trovato», non supporre.
```

Domanda 3, i controlli e i documenti incompleti:

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Con file e riga, dimmi:
1. tutti i motivi per cui un documento diventa «da rivedere», incompleto (partial) o bloccato, e la condizione esatta di ognuno;
2. come funziona fidelity_check_failed: quali valori confronta, con quale testo, e quando fallisce;
3. come decide se un file è già fatto o va rifatto (convertitore, modello, impronta del PDF, nota);
4. quando la pubblicazione si ferma, e come si torna alla versione prima;
5. quali parti hanno test e quali no.
Niente valori veri di bucket, account, utenti o codici. Se una cosa non la trovi scrivi «non trovato», non supporre.
```

## 3. Se qualcosa non va

| Cosa vedi | Cosa fare |
|---|---|
| `FERMO: cartelle ingestion_v2 trovate: 0` | la variabile `CV_PROGETTI` manca o la cartella è altrove: foto a Claude |
| `file cambiati` diverso da 0 nella mappa | va bene lo stesso: dillo a Claude, che ne tiene conto |
| la mappa cambia `versione` tra un giorno e l'altro | rimanda la mappa: Claude vede quali file rifare |
| Copilot è su **Agent** | rimettilo su **Ask** |
| Copilot non trova la cartella | apri VS Code direttamente su `ingestion_v2` |
