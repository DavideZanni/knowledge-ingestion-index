# Copiare l'ingestion: che cosa fare sul PC aziendale

Tu mandi le foto, Claude riscrive il codice qui. Sul PC non cambia niente: si guarda e basta.

**Fatto:** i 12 file del gruppo A sono copiati, identici al PC. Le due domande a Copilot hanno avuto risposta.

| Passo | Che cosa fai | Quando |
|:-:|---|---|
| 1 | Le foto del gruppo B | **adesso** |
| 2 | Le foto del gruppo C | dopo il gruppo B |

---

## Passo 1: le foto del gruppo B

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**.
2. Premi `Ctrl` e `B`: nasconde l'elenco delle cartelle a sinistra, così c'è più spazio.
3. Incolla il **blocco** in fondo a questa pagina. Se chiede le parole da nascondere, scrivile divise da `;` e premi Invio.
4. Quando chiede i **numeri dei file**, scrivi `219, 202, 201, 174, 173, 176`.
5. Fai una foto per ogni schermata, come le ultime: telefono **in orizzontale**, fermo, lo schermo che riempie la foto.

| Gruppo | Numeri da scrivere | Che cosa c'è dentro | Righe |
|:-:|---|---|:-:|
| B | `219, 202, 201, 174, 173, 176` | i dati, le chiamate al modello, i documenti | 2.991 |
| C | `170, 171, 169, 206, 186, 227-229` | il giro completo, dall'inizio alla fine | 2.170 |

| Tasto | Che cosa fa |
|:-:|---|
| Invio | va avanti |
| `b` + Invio | torna indietro |
| `q` + Invio | finisce |

**Deve uscire:** il codice su **due colonne**. Se la colonna è una sola: `q`, `Ctrl` e `-`, e incolla di nuovo il blocco.

**Mandami:** tutte le foto del gruppo B, anche in più messaggi.

- Attento al **dito** davanti alla fotocamera. Deve vedersi anche l'ultima riga, `foto 1 di …`.
- **Se ti fermi,** scrivimi il numero dell'ultima foto: la volta dopo il blocco ti chiede da quale ripartire.
- **Non aggiornare** `ingestion_v2` (niente `git pull`) finché non hai finito: i numeri dei file cambierebbero.

---

## Passo 2: le foto del gruppo C

Come il passo 1, ma al punto 4 scrivi `170, 171, 169, 206, 186, 227-229`.

**Deve uscire:** il codice su due colonne.

**Mandami:** tutte le foto del gruppo C.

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
    $finestra = [Math]::Max($Host.UI.RawUI.WindowSize.Width, 80)
    $colonne = if ($scelta -and $finestra -ge 180) { 2 } else { 1 }; $colonna = [Math]::Floor($finestra / $colonne) - 3; $largo = $colonna - 9
    $alto = [Math]::Max($Host.UI.RawUI.WindowSize.Height, 20) - 4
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
          if ($r[$i] -eq "") { continue }
          $testo = $r[$i].Replace("`t", "⇥"); if ($testo.Length -gt 2000) { $testo = "[riga di " + $testo.Length + " caratteri]" }
          $prima = "{0,4} {1} " -f ($i + 1), (Impronta $r[$i] 3)
          do { $k = [Math]::Min($testo.Length, $largo); $schermo.Add($prima + $testo.Substring(0, $k)); $testo = $testo.Substring($k); $prima = "       ↳ " } while ($testo)
        }
      }
    }
    $pagina = $alto * $colonne; $foto = [Math]::Ceiling($schermo.Count / $pagina); $f = 1
    if (-not $foto) { "FERMO: nessun file con questi numeri." }
    if ($foto -gt 1) { $da = Read-Host "$foto foto. Da quale parto? (solo Invio = dalla prima)"; if ($da -match '^\d+$') { $f = [Math]::Min([Math]::Max([int]$da, 1), $foto) } }
    while ($f -le $foto) {
      Clear-Host; $parte = $schermo.GetRange(($f - 1) * $pagina, [Math]::Min($pagina, $schermo.Count - ($f - 1) * $pagina))
      for ($i = 0; $i -lt [Math]::Min($alto, $parte.Count); $i++) { if ($i + $alto -lt $parte.Count) { $parte[$i].PadRight($colonna) + "| " + $parte[$i + $alto] | Out-Host } else { $parte[$i] | Out-Host } }
      $tasto = Read-Host "--- foto $f di $foto (Invio = avanti, b = indietro, q = fine)"
      if ($tasto -eq "q") { break }; if ($tasto -eq "b") { $f = [Math]::Max($f - 1, 1) } else { $f++ }
    }
    Pop-Location
  }
}
```
