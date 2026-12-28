# Copiare l'ingestion: che cosa fare sul PC aziendale

Tu mandi le foto, Claude riscrive il codice qui. Sul PC non cambia niente: si guarda e basta.

**Fai un passo alla volta.** Dopo ogni passo manda le foto e aspetta la risposta.

| Passo | Che cosa fai | Quando |
|:-:|---|---|
| 1 | Foto dell'elenco dei file | **adesso** |
| 2 | Tre domande a Copilot | dopo il passo 1 |
| 3 | Foto del codice | quando Claude ti dà i numeri |

Poi tocca a Claude: controlla la copia, la migliora e scrive qui i passi per riportarla sul PC.

---

## Passo 1: l'elenco dei file

1. Apri VS Code e il terminale.
2. Allarga il terminale: tasto destro sulla sua barra in alto, **Maximize Panel Size**.
3. Copia e incolla il **blocco** in fondo a questa pagina. Premi Invio.
4. Ti chiede le **parole da nascondere**. Scrivi il nome del bucket, dell'azienda, dei clienti e dei colleghi, divisi da `;`.
   Mentre scrivi non vedi niente: è normale. Premi Invio.
5. Ti chiede i **numeri dei file**. Non scrivere niente, premi Invio.

**Deve uscire:** un elenco di file. In fondo c'è `Totale: …`.

**Mandami:** una foto per ogni schermata. Invio passa a quella dopo.

---

## Passo 2: tre domande a Copilot

1. In VS Code apri la cartella `ingestion_v2`.
2. Apri Copilot e mettilo su **Ask**.
3. Copia le domande una alla volta.

**Deve uscire:** risposte con nomi di file e numeri di riga.

**Mandami:** le foto delle risposte.

**Domanda 1: come funziona**

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Per ogni passaggio, da quando il programma parte a quando pubblica la
conoscenza, scrivi: file e funzione con il numero di riga, che cosa riceve, che cosa produce, che cosa chiama dopo.
Dividi i documenti civili da quelli EJ200 e dimmi dove le due strade si separano. Per ogni tipo di documento (SPM, manuale motore, DR,
targhe, schede, RDR, RN, RI) dimmi come viene letto: solo testo, immagine al modello, o tutti e due.
Niente valori veri di bucket, account, utenti o codici. Se una cosa non la trovi nel codice scrivi «non trovato», non supporre.
```

**Domanda 2: le impostazioni**

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Fammi tre elenchi, con file e riga:
1. le variabili d'ambiente e le opzioni dei comandi: nome, a che cosa serve, se è obbligatoria, valore di base (senza valori veri di
bucket, account o utenti);
2. i servizi esterni chiamati (S3, Bedrock, altri): quale operazione, quale modello, tempi massimi, nuovi tentativi, quante insieme;
3. come si lancia: comandi, notebook, Dockerfile, pipeline, e la versione di Python.
Aggiungi gli import che arrivano da fuori della cartella ingestion_v2. Se una cosa non la trovi scrivi «non trovato», non supporre.
```

**Domanda 3: i documenti incompleti**

```text
Guarda solo il codice di ingestion_v2, non modificare niente. Con file e riga, dimmi:
1. tutti i motivi per cui un documento diventa «da rivedere», incompleto (partial) o bloccato, e la condizione esatta di ognuno;
2. come funziona fidelity_check_failed: quali valori confronta, con quale testo, e quando fallisce;
3. come decide se un file è già fatto o va rifatto (convertitore, modello, impronta del PDF, nota);
4. quando la pubblicazione si ferma, e come si torna alla versione prima;
5. quali parti hanno test e quali no.
Niente valori veri di bucket, account, utenti o codici. Se una cosa non la trovi scrivi «non trovato», non supporre.
```

---

## Passo 3: le foto del codice

1. Incolla di nuovo il **blocco**. Se chiede le parole da nascondere, scrivi le stesse del passo 1.
2. Quando chiede i **numeri dei file**, scrivi quelli che ti ha dato Claude. Per esempio: `3-7, 12`.
3. Fai una foto a ogni schermata. Deve vedersi anche l'ultima riga, `foto 1 di …`.

| Tasto | Che cosa fa |
|:-:|---|
| Invio | va avanti |
| `b` + Invio | torna indietro |
| `q` + Invio | finisce |

**Deve uscire:** il codice, con i numeri di riga.

**Mandami:** tutte le foto. Se ti fermi a metà, scrivimi il numero dell'ultima: la volta dopo il blocco ti chiede da quale ripartire.

---

## Prima di ogni foto

Guarda lo schermo. Se vedi una password, il bucket, l'azienda o il nome di una persona, **non fare la foto**. Invece:

1. scrivi `q` e premi Invio;
2. scrivi `Remove-Item Env:CV_NASCONDI` e premi Invio;
3. incolla di nuovo il blocco e aggiungi quella parola a quelle da nascondere.

Email, numeri di account e il tuo utente Windows li nasconde già da solo.

---

## Se qualcosa non va

| Che cosa vedi | Che cosa fai |
|---|---|
| Il testo è troppo piccolo o troppo grande | `Ctrl` e `+`, oppure `Ctrl` e `-`, poi incolla di nuovo il blocco |
| `FERMO: …` o una scritta rossa | manda la foto a Claude |
| Copilot è su **Agent** | rimettilo su **Ask** |
| Copilot non trova i file | apri in VS Code solo la cartella `ingestion_v2` |

---

## Il blocco

Copialo tutto, dalla prima all'ultima riga.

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
