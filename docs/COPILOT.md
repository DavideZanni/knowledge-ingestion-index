# Lavorare sul PC aziendale: l'ingestion

**Tu** lanci i blocchi e mandi le foto; **Claude** corregge il codice qui e dice il passo dopo; **Copilot** sempre su **Ask**.

## 1. Da fare

**Adesso, in ordine:**

| | Che cosa | Blocco | Tempo | Costo |
|:-:|---|:-:|:-:|:-:|
| 1 | Portare le correzioni sul PC | 2.1 | 1 minuto | 0 $ |
| 2 | Rifare la prova, solo RN e RI (33 documenti) | 2.5 Blocchi 1 e 2 | 5 minuti | circa 3 $, **al massimo 7 $** |
| 3 | Le foto del test dei grafici: è l'ultimo che non passa | 2.4 | 2 minuti | 0 $ |

Il 3 si può fare **in un altro terminale mentre va il 2**.

**Dopo, quando lo dice Claude:** salvare nel repository aziendale (2.2), tornare su `develop` (2.3), S3 in ordine, il rapporto con i grafici, la grande
ingestion (2.6: 8 blocchi, circa 51 $, di giorno, lanciata da te). S3 e il rapporto arrivano quando servono.

**1. Portare le correzioni.** Entra in `ingestion_v2` (primo blocco della parte 2), poi 2.1.
- **Deve uscire:** `Correzioni messe: 80, file: 155` e `Non passa solo il test dei grafici: va bene così.`
- **Mandami:** la foto da `Correzioni messe` in giù. **Se fallisce un altro test, fermati.**

**2. La prova.** Se l'accesso è scaduto, prima 2.0. Poi 2.5 Blocco 1 (prepara i comandi) e Blocco 2 (legge, controlla i numeri e dice perché una pagina resta da guardare).
- **Deve uscire:** `Fermata prima della fine: no`, `giusto prima` a 0, al massimo 5 documenti da controllare (`Adesso:`), `Fogli girati di lato, raddrizzati:` con più di 0.
- **Mandami:** la foto da `Prima:` in giù, fino all'ultima riga. Se dice `Restano da guardare a mano:` con più di 0, il Blocco 3 non lanciarlo: aspetta la mia risposta.

**3. Le foto del test.** Blocco 2.4: prima l'elenco delle cartelle, poi un file solo.
- **Deve uscire:** l'elenco degli esperimenti con `grafici: sì` o `no`, poi il codice di `test_experiment_layout.py`.
- **Mandami:** la foto dell'elenco e quelle del codice.

**Niente va in QA** con i passi 1, 2 e 3: le correzioni stanno solo sul ramo `feature/ingestion-improvements`. **Niente parte da solo:** nessun orario e nessun lavoro automatico. La grande ingestion (2.6) invece cambia l'indice che legge la validazione.

---

## 2. I blocchi (terminale di VS Code)

Ogni blocco si copia tutto, si incolla e si preme Invio.

**Entrare in `ingestion_v2`** (se il terminale è nuovo, prima di 2.1, 2.2 e 2.3):

```powershell
$c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
function prompt { "PS " + (Split-Path -Leaf (Get-Location).ProviderPath) + "> " }
if ($c.Count -eq 1) { Set-Location $c[0].FullName; "Sei in ingestion_v2, ramo " + (git branch --show-current) } else { "FERMO: cartelle ingestion_v2 trovate: " + $c.Count }
```

- **Deve uscire:** `Sei in ingestion_v2, ramo …`.

### 2.0 Accesso ad AWS

```powershell
aws sso login
```

- **Deve uscire:** `Successfully logged into Start URL: …`. Niente foto: c'è il link dell'azienda.

### 2.1 Aggiornare il codice sul PC

Va sul ramo di prova, mette le correzioni di Claude al posto di quelle di prima, toglie i file che non servono più e lancia tutti i test, 8 alla volta.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"; $tmp = Join-Path ([IO.Path]::GetTempPath()) "ingestion-aggiornamento"; $qui = (Get-Location).ProviderPath; $ora = [Diagnostics.Stopwatch]::StartNew()
  if ((git branch --show-current) -eq $ramo -and -not (git diff --name-only) -and (git diff --cached --name-only)) { git stash push --quiet -m "correzioni di prima"; "Le correzioni di prima, non salvate, sono messe da parte: ora entrano quelle nuove." }
  if ((Split-Path -Leaf $qui) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2). Niente cambiato." }
  elseif ($sporchi = git status --short --untracked-files=no) { "FERMO: file cambiati e non salvati (foto a Claude). Niente cambiato:"; $sporchi } else {
    $da = git branch --show-current; $radice = git rev-parse --show-toplevel; $dentro = git rev-parse --show-prefix
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    $rete = Start-ThreadJob { git -C $using:qui fetch --quiet origin; $LASTEXITCODE -eq 0 }
    git clone --quiet -c core.autocrlf=false https://DavideZanni@github.com/DavideZanni/knowledge-ingestion-index.git $tmp
    $commit = @(if (Test-Path "$tmp/src") { git -C $tmp log --reverse --format=%H --grep="^miglioria:" })
    $commit | ForEach-Object -ThrottleLimit 8 -Parallel { git -C $using:tmp show --format= --binary "--output=$using:tmp/$_.patch" $_ -- src prompts tests }
    $toppe = @($commit | ForEach-Object { "$tmp/$_.patch" })
    $file = @(if ($commit) { git -C $tmp log --format= --name-only --grep="^miglioria:" -- src prompts tests }) | Where-Object { $_ } | Sort-Object -Unique
    $soli = "$tmp/strumenti/test-del-pc.patch"; $ultime = @(); if ($toppe -and (Test-Path $soli)) { $ultime = @($soli); $file += @(Select-String -LiteralPath $soli -Pattern '^\+\+\+ b/(.+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value }) }
    $via_file = @(if (Test-Path "$tmp/strumenti/da-togliere-sul-pc.txt") { Get-Content "$tmp/strumenti/da-togliere-sul-pc.txt" | Where-Object { $_ } })
    $rete = @(Receive-Job $rete -Wait -AutoRemoveJob)[-1]; $t_rete = [int]$ora.Elapsed.TotalSeconds; $ora.Restart()
    if (-not $toppe -or -not $rete) { "FERMO: download non riuscito (foto a Claude). Niente cambiato." } else {
      if (git rev-parse --quiet --verify "refs/heads/$ramo") { git checkout --quiet $ramo } elseif (git rev-parse --quiet --verify "refs/remotes/origin/$ramo") { git checkout --quiet --track "origin/$ramo" } else { git checkout --quiet --no-track -b $ramo origin/develop }
      $ok = (git branch --show-current) -eq $ramo
      if ($ok) { git merge --quiet --no-edit origin/develop; $ok = $LASTEXITCODE -eq 0; if (-not $ok) { git merge --abort } }
      if ($ok) {
        $vecchi = @(git ls-tree -r --name-only origin/develop -- $file); $nuovi = @($file | Where-Object { $_ -notin $vecchi })
        if ($vecchi) { git checkout --quiet origin/develop -- $vecchi }; if ($nuovi) { git rm --quiet --force --ignore-unmatch -- $nuovi }
        git -C $radice apply --index --unidiff-zero --whitespace=nowarn "--directory=$dentro" $toppe 2>$null
        if ($LASTEXITCODE) { git checkout --quiet -- .; $nuovi | Where-Object { Test-Path -LiteralPath $_ } | Remove-Item -Force; $ultime = $toppe + $ultime }
        foreach ($t in $ultime) {
          git -C $radice apply --index --unidiff-zero --whitespace=nowarn "--directory=$dentro" $t 2>$null; $ok = $LASTEXITCODE -eq 0
          if (-not $ok) { git -C $radice apply --index --unidiff-zero --ignore-whitespace --whitespace=nowarn "--directory=$dentro" $t; $ok = $LASTEXITCODE -eq 0 }
          if (-not $ok) { break }
        }
        if ($ok) { $tolti = @(if ($via_file) { git ls-files -- $via_file; git rm -r --quiet --force --ignore-unmatch -- $via_file }) }
        if (-not $ok) { git reset --quiet --hard HEAD }
      }
      if (-not $ok) { git checkout --quiet $da; "FERMO: le correzioni non entrano nel codice del PC (foto a Claude). Niente cambiato, sei su " + (git branch --show-current) } else {
        "Correzioni messe: " + $commit.Count + ", file: " + $file.Count + ", ramo " + (git branch --show-current)
        "Tolti perché non servono più: " + $(if ($tolti) { $tolti -join ", " } else { "niente" })
        [Console]::OutputEncoding = [Text.Encoding]::UTF8; uv run --frozen --no-dev python "$tmp/strumenti/togli-la-notte.py"; git add avvio_sagemaker.ipynb .gitignore
        $env:PYTHONIOENCODING = "utf-8"; $env:PYTHONUNBUFFERED = "1"; $env:COLUMNS = [Math]::Max($Host.UI.RawUI.WindowSize.Width, 80)
        $via = @($qui.Replace("\", "\\"), $qui, $radice, (Split-Path -Leaf $radice), $env:USERNAME) | Where-Object { $_ }
        $pulisci = { foreach ($p in $via) { $_ = $_.Replace($p, "…") }; $_ -replace "[A-Za-z]:\\+Users\\\S*", "…" }
        $prove = -split "run --frozen --no-dev --group esperimenti --with pytest==9.2.0 --with pytest-xdist==3.8.0 --with pyyaml==6.0.3 pytest -q --tb=no --continue-on-collection-errors"
        $insieme = [Math]::Max(2, [Math]::Min(8, [Environment]::ProcessorCount - 1)); $t_codice = [int]$ora.Elapsed.TotalSeconds; $ora.Restart(); "Test, $insieme alla volta:"
        uv @prove -n $insieme --dist worksteal tests | ForEach-Object $pulisci | Tee-Object -Variable detto; $esito = $LASTEXITCODE
        $falliti = @($detto | Where-Object { $_ -match "^(FAILED|ERROR) " }); $altri = @($falliti | Where-Object { $_ -notmatch "test_experiment_layout" })
        if ($esito -eq 1 -and $falliti -and -not $altri) { "Non passa solo il test dei grafici: va bene così." }
        elseif ($esito) { "Quelli non passati, di nuovo uno alla volta:"; uv @prove --lf -rfE tests | ForEach-Object $pulisci }
        "Tempi: scaricare $t_rete s, correzioni $t_codice s, test $([int]$ora.Elapsed.TotalSeconds) s"
      }
    }
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
}
```

### 2.2 Salvare nel repository aziendale

**Solo quando lo dice Claude.** Commit e push, solo sul ramo di prova.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2" -or (git branch --show-current) -ne $ramo) { "FERMO: non sei in ingestion_v2 sul ramo $ramo (prima 2.1). Niente salvato." } else {
    git status --short --untracked-files=no
    git commit --quiet -m "Ingestion: disegni e foto letti durante il giro, modello economico con il controllo del più bravo, dati in dubbio riguardati sul foglio, meno pagine da controllare, un guasto non ferma il giro, documenti e rapporti più chiari, tolto il giro di notte, fogli girati raddrizzati"
    $dentro = git rev-parse --show-prefix
    $fuori = git diff --name-only origin/develop...HEAD | Where-Object { $_ -notmatch ("^" + [regex]::Escape($dentro) + "((src|prompts|tests)/|(notte\.py|avvio_sagemaker\.ipynb|\.gitignore)$)") }
    if ($fuori) { "FERMO: ci sono file che non dovevano cambiare. Niente push:"; $fuori } else { git push --quiet -u origin $ramo; git log --oneline -1; git status -sb | Select-Object -First 1 }
  }
}
```

- **Deve uscire:** `## feature/ingestion-improvements...origin/feature/ingestion-improvements`, senza `[ahead ...]`. `nothing to commit` va bene.
- **Mandami:** la foto delle ultime righe.

### 2.3 Tornare su `develop`

```powershell
if ($true) {
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2)." }
  elseif ($sporchi = git status --short --untracked-files=no) { "FERMO: file cambiati e non salvati (prima 2.2). Niente cambiato:"; $sporchi } else { git checkout --quiet develop; "Sei in ingestion_v2, ramo " + (git branch --show-current) }
}
```

- **Deve uscire:** `Sei in ingestion_v2, ramo develop`. Le correzioni non si perdono: restano sul loro ramo.

### 2.4 Le foto del codice

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**. Poi `Ctrl` e `B`.
2. Incolla il blocco. Se chiede le parole da nascondere, scrivile divise da `;`.
3. Una foto per ogni schermata. Invio = avanti, `b` = indietro, `q` = fine.

**Prima di ogni foto guarda lo schermo.** Se vedi una password, il bucket, l'azienda o il nome di una persona, non farla: `q`, poi
`Remove-Item Env:CV_NASCONDI`, incolla di nuovo il blocco e aggiungi quella parola. Email, account e il tuo utente li nasconde da solo.

**Prima, l'elenco degli esperimenti** (dentro `ingestion_v2`):

```powershell
Get-ChildItem eval/esperimenti -Directory -Recurse -Depth 1 | Where-Object { $_.Name -like "esperimento_*" } | ForEach-Object {
  $png = @(Get-ChildItem (Join-Path $_.FullName "grafici") -Filter *.png -ErrorAction SilentlyContinue).Count
  $_.Parent.Name + "/" + $_.Name + " | grafici: " + $(if ($png) { "sì" } else { "no" }) + " | " + (@(Get-ChildItem $_.FullName -File | Where-Object Extension -in ".py", ".md" | ForEach-Object Name) -join ", ")
}
```

**Poi il test:**

```powershell
$cosa = "test_experiment_layout.py"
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
    $file = @(git -c core.quotepath=off ls-files | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf }); $solo = @{}
    function Pezzi($r, $nomi) {
      for ($i = 0; $i -lt $r.Count; $i++) {
        if ($r[$i] -notmatch '^(async )?def (\w+)' -or $nomi -notcontains $Matches[2]) { continue }
        $a = $i; while ($a -gt 0 -and $r[$a - 1] -match '^[@ )]') { $a-- }; $b = $i + 1; while ($b -lt $r.Count -and $r[$b] -match '^([ )]|$)') { $b++ }; $a..($b - 1)
      }
    }
    $scelta = if ($cosa) { $cosa } else { (Read-Host "Numeri o nomi dei file, divisi da una virgola (solo Invio = la mappa)").Trim() }; $cosa = $null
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
      $numeri = foreach ($pezzo in $scelta -split '[,\s]+' | Where-Object { $_ }) {
        $pezzo, $quali = $pezzo -split '::'
        if ($pezzo -match '^\d+(-\d+)?$') { $a, $b = $pezzo -split '-'; if (-not $b) { $b = $a }; [int]$a..[int]$b }
        else { $trovati = @(1..$file.Count | Where-Object { ("/" + $file[$_ - 1]).EndsWith("/" + $pezzo) }); if ($trovati) { if ($quali) { foreach ($n in $trovati) { $solo[$n] = $quali -split '\+' } }; $trovati } else { $schermo.Add("=== $pezzo non trovato") } }
      }
      foreach ($n in $numeri | Where-Object { $_ -ge 1 -and $_ -le $file.Count }) {
        if (-not (Leggibile $file[$n - 1])) { $schermo.Add("=== $n non si mostra: non è testo"); continue }
        $r = Righe $file[$n - 1]; $schermo.Add("=== $n " + (Nascondi $file[$n - 1]) + " · righe " + $r.Count + " · impronta " + (Impronta ($r -join "`n") 8))
        foreach ($i in $(if ($solo[$n]) { Pezzi $r $solo[$n] } else { 0..($r.Count - 1) })) {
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

### 2.5 La prova

Rilegge documenti veri con il codice nuovo e scrive in una cartella a parte su S3, `prove/<data>/`. **Non cambia né i documenti né l'indice**, e sul PC non resta niente.

**Blocco 1** – prepara i comandi `prova` e `perche` (0 $, subito). Una volta per terminale, e di nuovo dopo ogni 2.1.

```powershell
function prova([string]$Tipi = "", [int]$Quanti = 60, [double]$Tetto = 5, [string]$Motore = "ej200", [string]$Modello = "haiku", [string]$Dubbi = "sonnet", [string]$Seconda = "", [int]$Insieme = 8, [switch]$TuttoModello, [switch]$Numeri, [switch]$Spesa, [switch]$Davvero) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  if (-not (Test-Path (Join-Path $i[0].FullName "src/ingestion/extractors/repair_numbers.py"))) { return "FERMO: il codice nuovo non c'è ancora (prima 2.1)." }
  Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
  $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim(); $env:PYTHONPATH = Join-Path $i[0].FullName "src"
  $f = Join-Path ([IO.Path]::GetTempPath()) "prova-ingestion.py"
  @'
import inspect, io, json, logging, os, re, sys

RADICE, REGIONE = "Manufacturing AI/ingestion-v2-test-qa-output/", "eu-south-1"


def ambiente(programma):
    import boto3
    from ingestion import batch

    s3, dove = boto3.client("s3", region_name=REGIONE), os.environ["CV_SECCHIO"]
    leggi = lambda chiave: json.loads(s3.get_object(Bucket=dove, Key=RADICE + chiave)["Body"].read())
    pagine = s3.get_paginator("list_objects_v2").paginate(Bucket=dove, Prefix=f"{RADICE}reports/{programma}/runs/")
    ultimo = max((o["Key"] for p in pagine for o in p.get("Contents", []) if o["Key"].endswith("/report.json")), default=None)
    if ultimo is None:
        sys.exit(f"FERMO: non c'e' ancora nessun giro {programma} da cui prendere le impostazioni.")
    esiti = [e for e in leggi(ultimo[len(RADICE):])["outcomes"] if e["bundle"] and e["json"] == "complete" and e["doc_type"] in ("RN", "RI", "RDR", "DR", "SP", "TM")]
    for e in reversed(esiti):
        modelli = re.findall(r"eu\.anthropic\.[\w.:-]+", leggi(f"{e['bundle']}/{e['bundle'].split('/')[-1]}.source.json").get("model") or "")
        if len(set(modelli)) >= 2:
            break
    else:
        sys.exit("FERMO: non trovo i modelli dell'ultimo giro (foto a Claude).")
    voluti = [m for m in modelli if os.environ["CV_MODELLO"] in m] if os.environ["CV_MODELLO"] else modelli
    if not voluti:
        sys.exit("FERMO: nell'ultimo giro non c'e' il modello " + os.environ["CV_MODELLO"] + " (foto a Claude).")
    seconda = [m for m in modelli if os.environ["CV_SECONDA"] and os.environ["CV_SECONDA"] in m][:1] or voluti[-1:]
    dubbi = [m for m in modelli if os.environ["CV_DUBBI"] and os.environ["CV_DUBBI"] in m and m != voluti[0]][:1]
    copia = any(e["source"].startswith(batch.SAMPLE_ROOT) for e in esiti)
    cartelle = {("civil", True): batch.CIVIL_SAMPLE_PREFIXES, ("civil", False): (batch.CIVIL_PREFIX,),
                ("ej200", True): batch.EJ200_SAMPLE_PREFIXES, ("ej200", False): tuple(batch.EJ200_FOLDERS)}[programma, copia]
    return {"INGESTION_SOURCE_BUCKET": dove, "INGESTION_STORE_BUCKET": dove, "INGESTION_STORE_PREFIX": RADICE,
            "INGESTION_SOURCE_PREFIXES": ",".join(cartelle), "INGESTION_MODEL_ID": voluti[0],
            "INGESTION_CROSS_MODEL_ID": seconda[0], "INGESTION_THIRD_MODEL_ID": "".join(dubbi), "INGESTION_MODEL_REGION": REGIONE, "INGESTION_RUN_WORKERS": os.environ["CV_INSIEME"],
            "INGESTION_PDF_FIRST": os.environ["CV_PDF"], "INGESTION_FIGURES": os.environ["CV_PDF"]}


PERCHE = {"cover": "copertina (dice che documento è)", "no_text": "solo immagine o testo rovinato", "columns": "colonne o tabella senza bordi",
          "columns_in_cell": "tabella con dei bordi che mancano", "rows_in_cell": "tabella con più righe in una cella", "free_rules": "linee o caselle fuori dalle tabelle",
          "figure_without_caption": "immagine senza didascalia: può essere una tabella", "symbols": "simboli o segni disegnati", "raised_text": "apici o caratteri più piccoli",
          "struck_text": "testo barrato", "rotated_text": "testo girato", "annotations": "note o firme sopra la pagina", "part_numbers": "elenco dei part number",
          "hidden_text": "testo che sul foglio non si vede", "unread_marks": "segni che il PDF non spiega", "two_readers_differ": "i due lettori del PDF non dicono lo stesso",
          "overlapping_lines": "righe una sopra l'altra", "table_in_drawing": "tabella dentro un disegno", "self_check": "il controllo non torna", "not_analysed": "pagina che non si apre"}


SCOPI = {"repair_page": "pagine RN e RI", "page_numbers": "numeri diversi da prima, guardati sul foglio", "cross_read": "seconda lettura delle scansioni", "repair_doubts": "dati in dubbio guardati da vicino",
         "figures": "disegni e foto", "rdr_decision": "RDR, la decisione", "visual_read": "RDR scansionati"}


def conta(numeri):
    nomi = {"ok": "letti bene", "to_check": "da controllare", "incomplete": "incompleti", "missing": "senza risultato", "duplicate": "uguali a un altro"}
    return ", ".join(f"{n} {nomi.get(k, k)}" for k, n in sorted(numeri.items())) or "niente"


def scansioni(tipi):
    if tipi:
        print("Pagine buone che sono solo immagine: i numeri di adesso e quelli di prima, letti da un altro modello")
        print("Tipo  pagine  con gli stessi numeri  numeri  una cifra diversa  altro numero  solo prima  solo adesso  stesso modello")
    for tipo, k in sorted(tipi.items()):
        print(f"{tipo:<5} {k['pages']:>6}  {k['equal']:>21}  {k['numbers']:>6}  {k['one_digit']:>17}  {k['changed']:>12}  {k['lost']:>10}  {k['added']:>11}  {k['same_model']:>14}")


def controlla(cli, programma, env, davvero):
    """Due modelli guardano sul foglio i numeri diversi, senza sapere che cosa era stato letto."""
    detto = io.StringIO()
    codice = cli.main(["numbers", "--program", programma, "--check", "--cap", "2", *(["--yes"] if davvero else [])], environ={**os.environ, **env}, stdout=detto)
    r = json.loads(detto.getvalue() or "{}")
    if not r.get("folder"):
        return print(f"Il controllo dei numeri non e' riuscito, codice {codice} (foto a Claude).")
    print(f"Numeri diversi da controllare: {r['numbers']} in {r['pages']} pagine. Della testata, tolti da soli: {r['heading']}")
    if not davvero:
        return print("Per farli controllare da due modelli (si paga, al massimo 2 $): prova -Numeri -Davvero")
    print("Chi ha ragione, guardando il foglio:")
    print("Tipo  giusto adesso  giusto prima  tutti e due  nessuno dei due  non deciso")
    for tipo, k in sorted(r["kinds"].items()):
        print(f"{tipo:<5} {k['now']:>13}  {k['before']:>12}  {k['both']:>11}  {k['neither']:>15}  {k['unsure']:>10}")
    print(f"Restano da guardare a mano: {sum(n for k in r['kinds'].values() for che, n in k.items() if che != 'now')} su {r['read']} numeri letti. Controllo: {r['cost_usd']:.2f} $, {r['calls']} domande, pagine non riuscite {r['failed']}")


def senza_risposta(quante, usd):
    if quante:
        print(f"Di cui senza risposta (di solito la rete), contate al prezzo massimo e forse non pagate: {quante} chiamate, {usd:.2f} $")


def spese():
    """Dove sono andati i soldi delle ultime tre prove: solo conteggi, 0 $."""
    import boto3
    from ingestion.llm import ledger_entries

    s3, dove = boto3.client("s3", region_name=REGIONE), os.environ["CV_SECCHIO"]
    pagine = s3.get_paginator("list_objects_v2").paginate(Bucket=dove, Prefix=RADICE + "prove/")
    for chiave in sorted(o["Key"] for p in pagine for o in p.get("Contents", []) if o["Key"].endswith("/spesa.jsonl"))[-3:]:
        prese, chiuse, voci = {}, {}, {}
        for e in ledger_entries(s3.get_object(Bucket=dove, Key=chiave)["Body"].read().decode()):
            (prese if e["type"] == "reserve" else chiuse)[e["id"]] = e
        for rid, e in prese.items():
            v, usd = voci.setdefault(e.get("purpose", "?"), [0, 0.0, 0, 0.0, 0]), chiuse.get(rid, e)["usd"]
            v[0], v[1] = v[0] + 1, v[1] + usd
            if usd and usd == e["usd"]:
                v[2], v[3] = v[2] + 1, v[3] + usd
            v[4] += not usd
        ore = sorted(e["ts"] for e in [*prese.values(), *chiuse.values()])
        print(f"\nProva {chiave.split('/')[-2]}, {len(prese)} chiamate, {sum(v[1] for v in voci.values()):.2f} $, dalle {ore[0][11:19]} alle {ore[-1][11:19]}" if ore else f"\nProva {chiave.split('/')[-2]}: niente")
        print("chiamate       $  $ l'una  senza risposta  contate $  rifiutate  per che cosa")
        for scopo, v in sorted(voci.items(), key=lambda x: -x[1][1]):
            domanda, _, modello = scopo.partition(" ")
            print(f"{v[0]:>8}  {v[1]:>6.2f}  {(v[1] - v[3]) / max(1, v[0] - v[2] - v[4]):>7.4f}  {v[2]:>14}  {v[3]:>9.2f}  {v[4]:>9}  {SCOPI.get(domanda, domanda)}, {modello}")


def main(programma, tipi, quanti, tetto, davvero):
    from ingestion import cli

    os.environ["AWS_DEFAULT_REGION"] = REGIONE
    logging.disable(logging.ERROR)  # gli errori li dice il diario
    if davvero == "Spesa":
        return spese()
    try:
        env = ambiente(programma)
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: aws sso login e rilancia.")
    print("Modelli:", ", ".join(m.rpartition(".")[2] for m in (env["INGESTION_MODEL_ID"], env["INGESTION_CROSS_MODEL_ID"])),
          "| pagine in dubbio:", env["INGESTION_THIRD_MODEL_ID"].rpartition(".")[2] or "nessuna rilettura", flush=True)
    detto = io.StringIO()
    if davvero.startswith("Numeri"):
        codice = cli.main(["numbers", "--program", programma], environ={**os.environ, **env}, stdout=detto)
        r = json.loads(detto.getvalue() or "{}")
        if not r.get("folder"):
            sys.exit(f"FERMO: non trovo una prova da guardare, codice {codice} (foto a Claude).")
        scansioni(r["scans"])
        controlla(cli, programma, env, davvero.endswith("True"))
        return print("Su S3, sotto ingestion-v2-test-qa-output:", r["folder"] + "numeri-diversi.md")
    diario = ["--log"] if "--log" in inspect.getsource(cli) else []
    codice = cli.main(["trial", *diario, "--program", programma, "--limit", quanti, "--cap", tetto, *(["--only", tipi] if tipi else []),
                       *(["--yes"] if davvero == "True" else [])], environ={**os.environ, **env}, stdout=detto)
    if not detto.getvalue():
        sys.exit(f"FERMO: la prova non e' riuscita, codice {codice} (foto a Claude).")
    r = json.loads(detto.getvalue())
    scelti = sum(r["chosen"].values())
    print(f"Documenti che si possono provare: {r['found']}. Scelti: {scelti} ({', '.join(f'{k} {n}' for k, n in sorted(r['chosen'].items()))})")
    print("Pagine, contate nei risultati di prima:", sum(k["pages"] for k in r["kinds"].values()))
    if not r["folder"]:
        chi = r.get("readers") or {}
        if chi:
            tutte = sum(chi.values())
            print(f"Pagine RN e RI: {tutte}. Senza modello, dal testo del PDF: {chi.get('pdf', 0)} ({100 * chi.get('pdf', 0) / tutte:.0f}%). Le altre al modello:")
            for m, n in sorted(chi.items(), key=lambda v: -v[1]):
                if m != "pdf":
                    print(f"  {n:>4}  {PERCHE.get(m, m)}")
        return print("Finora il modello non ha letto niente: 0 $. Per leggerli davvero: prova -Davvero")
    print("Prima: ", conta(r["before"]))
    print("Adesso:", conta(r["now"]))
    print("Tipo  documenti  $ a documento  $ a pagina  quanti sono in tutto  per rifarli tutti")
    tutti = 0
    for tipo, k in sorted(r["kinds"].items()):
        medio = k["cost_usd"] / k["documents"] if k["documents"] else 0
        tutti += medio * k["found"]
        print(f"{tipo:<5} {k['documents']:>9}  {medio:>13.4f}  {k['cost_usd'] / (k['pages'] or 1):>10.4f}  {k['found']:>20}  {medio * k['found']:>13.2f} $")
    print(f"Rifare tutti i {r['found']} documenti con questo modello: circa {tutti:.2f} $")
    print("Tipo  documenti  pagine  letti bene prima -> adesso  numeri di prima ritrovati  numeri nuovi")
    for tipo, k in sorted(r["kinds"].items()):
        parte = f"{100 * k['kept'] / k['numbers']:.1f}% di {k['numbers']}" if k["numbers"] else "-"
        print(f"{tipo:<5} {k['documents']:>9}  {k['pages']:>6}  {k['ok_before']:>16} -> {k['ok_now']:<7} {parte:>26}  {k['added']:>12}")
    print("Tipo  pagine adesso  senza modello  figure lette  quote confermate  da verificare  pagine con disegni non letti")
    for tipo, k in sorted(r["kinds"].items()):
        if tipo in ("RN", "RI", "RDR"):
            print(f"{tipo:<5} {k['pages_now']:>13}  {k['from_pdf']:>13}  {k['figures']:>12}  {k['confirmed']:>16}  {k['unsure']:>13}  {k['figures_unread']:>28}")
    scansioni(r.get("scans"))
    print(f"Chiamate al modello: {r['calls']}, rifiutate e ripetute: {r['refused']}")
    print(f"Spesa: {r['cost_usd']:.2f} $ ({r['cost_usd'] / scelti:.3f} $ a documento). Tempo: {r['seconds']} secondi ({r['seconds'] / scelti:.0f} a documento)")
    senza_risposta(r.get("guessed", 0), r.get("guessed_usd", 0))
    for scopo, usd in sorted(r.get("spent_on", {}).items(), key=lambda v: -v[1]):
        domanda, _, modello = scopo.partition(" ")
        print(f"  {usd:>7.3f} $  {SCOPI.get(domanda, domanda)}, {modello}")
    print("Fermata prima della fine:", r["stopped"] or "no")
    if r.get("scans"):
        controlla(cli, programma, env, True)
    print("Su S3, sotto ingestion-v2-test-qa-output:", r["folder"] + "report.md")


if __name__ == "__main__":
    main(*sys.argv[1:])
'@ | Set-Content $f -Encoding utf8
  $env:CV_MODELLO = $Modello; $env:CV_DUBBI = $Dubbi; $env:CV_SECONDA = $Seconda; $env:CV_INSIEME = "$Insieme"; $env:CV_PDF = if ($TuttoModello) { "0" } else { "1" }
  $dati = @($f, $Motore, $Tipi, "$Quanti", $Tetto.ToString([Globalization.CultureInfo]::InvariantCulture), $(if ($Spesa) { "Spesa" } elseif ($Numeri) { "Numeri$Davvero" } else { "$Davvero" }))
  uv sync --frozen --no-dev --quiet 2>$null
  $(if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 --with python-docx==1.2.0 python @dati 2>&1 } else { uv run --frozen --no-dev python @dati 2>&1 }) | ForEach-Object { "$_" } | Where-Object { $_ -notmatch '^model ' }
  Remove-Item $f; $env:CV_SECCHIO = $null; $env:CV_MODELLO = $null; $env:CV_DUBBI = $null; $env:CV_SECONDA = $null; $env:CV_INSIEME = $null; $env:CV_PDF = $null; $env:PYTHONPATH = $null; Pop-Location
}
function perche {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  if (-not (Select-String -Quiet "def left_over_readings" (Join-Path $i[0].FullName "src/ingestion/extractors/repair_doubts.py"))) { return "FERMO: il codice nuovo non c'è ancora (prima 2.1)." }
  Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
  $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim(); $env:PYTHONPATH = Join-Path $i[0].FullName "src"
  $f = Join-Path ([IO.Path]::GetTempPath()) "perche.py"
  @'
import json, logging, os, re, sys, unicodedata
from collections import Counter
from multiprocessing import Pool

RADICE, DOVE = "Manufacturing AI/ingestion-v2-test-qa-output/prove/", os.environ["CV_SECCHIO"]
MOTIVI = {"L": "solo immagine, le letture non dicono lo stesso", "R": "riga di tabella che non si trova", "C": "valori di una riga finiti in righe diverse",
          "T": "testata sbagliata", "N": "valore che nel testo del PDF non c'e'", "D": "valore ripetuto piu' volte che nel PDF", "A": "valore che nel PDF e' attaccato ad altro",
          "S": "valore del PDF saltato", "s": "valore del PDF scritto in un altro modo", "X": "pagina non letta"}
_s3 = None


def s3():
    global _s3
    if _s3 is None:
        import boto3
        _s3 = boto3.client("s3", region_name="eu-south-1")
    return _s3


def leggi(chiave):
    return s3().get_object(Bucket=DOVE, Key=chiave)["Body"].read()


def forma(valore):
    return re.sub(r"[^\W\d_]", lambda m: "A" if m[0].isupper() else "a", re.sub(r"\d", "9", valore or ""))[:14]


def stretto(testo):
    return "".join(c for c in unicodedata.normalize("NFKC", testo).casefold() if c.isalnum())


def vicino(testo, valore):
    """La riga del testo in cui sta il valore, senza parole: 9 = cifra, a = parola."""
    for riga in testo.splitlines():
        dove = riga.find(valore.split(" | ")[0])
        if dove >= 0:
            pezzo = re.sub(r"[^\W\d_]+", "a", re.sub(r"\d", "9", riga[max(0, dove - 18):dove + len(valore) + 12]))
            return ("|" if riga.lstrip().startswith("|") else ">" if riga.lstrip().startswith(">") else "") + "<" + " ".join(pezzo.split())[:26] + ">"
    return ""


def accanto(testo, scritti, valore):
    """Che cosa scrive il PDF prima della parola che nel testo segue il valore, senza parole."""
    dopo = re.search(re.escape(valore) + r"(?:\s|<br>|[|*).:-])*([^\W\d_]{3,}(?: [^\W\d_]{2,})?)", testo)
    riga = next((s for s in scritti if dopo and dopo[1] in s), None)
    if riga is None:
        return " pdf:?"
    n = scritti.index(riga)
    pezzo = " ".join(scritti[max(0, n - 1):n])[-12:] + "/" + riga[max(0, riga.find(dopo[1]) - 12):riga.find(dopo[1]) + 3]
    return " pdf:" + "".join("9" if c.isdigit() else "a" if c.isalpha() else c for c in pezzo.replace("\n", "/"))


def esamina(chiave):
    logging.disable(logging.CRITICAL)
    try:
        return _esamina(json.loads(leggi(chiave)))
    except Exception as errore:
        return type(errore).__name__


def resta(dubbi):
    """Che cosa resta in dubbio davvero, solo la forma: delle parole quante sono."""
    voci = [d.partition(": ")[::2] for d in dubbi]
    return "  RESTA " + "; ".join(f"{perche} {len(valore.split()) if perche.startswith('parole') else forma(valore)}" for perche, valore in voci[:6]) + f" ({len(voci)})" if voci else ""


def _parole(testo):
    return {p for p in re.findall(r"\w{3,}", testo.casefold())}


def quote(pagine):
    """Le quote dei disegni ancora da verificare, contate per com'è scritto il numero."""
    conti = Counter()
    for pagina in pagine:
        tutte = [q for f in pagina.get("figures", []) for q in f["dimensions"]]
        cifre = Counter(tuple(re.findall(r"\d+", q["value"])) for q in tutte)
        for q in tutte:
            if q["confirmed"]:
                conti["confermate"] += 1
                continue
            scritto = q["value"] + (q["tolerance"] or "")
            conti["da verificare"] += 1
            conti["- non leggibile [?]" if "[?]" in scritto else "- senza numeri" if not re.search(r"\d", scritto) else "- con decimali" if re.search(r"\d[.,]\d", scritto) else "- numero intero"] += 1
            conti["- stesse cifre anche in un'altra quota della pagina"] += cifre[tuple(re.findall(r"\d+", q["value"]))] > 1
    return conti


def _annotazioni(pdf, n):
    try:
        return len(pdf._plumber.pages[n - 1].annots)
    except Exception:
        return -1


def _esamina(dati):
    from ingestion.extractors import repair_verify as v
    from ingestion.models import StepVersion
    from ingestion.readers.cross_check import normalize_token
    from ingestion.readers.pdf import PdfReader
    from ingestion.verify.evidence import extract_candidates

    passo, fuori = StepVersion(name="conto", version="1"), []
    esiti = {p["page_number"]: p for p in dati["extraction"]["pages"]}
    testi = dati["extraction"]["page_markdown"]
    with PdfReader().open(leggi(dati["document"]["source"]["key"])) as pdf:
        fogli = []
        for p in pdf.analyze_pages():
            prova = None
            try:
                prova = pdf.read_native(p.page_number)
            except Exception:
                pass
            if prova is not None and (not p.has_text or not (prova.lines or prova.cells) or v.text_only_over_scan(prova, p)):
                prova = None
            fogli.append((p, prova))
        frame = v.page_frame([t for _, t in fogli])
        dove = {p.page_number: _annotazioni(pdf, p.page_number) for p, _ in fogli}
        girati = {p.page_number for p, _ in fogli if pdf._turn(p.page_number)}
    nativi = {p.page_number: _parole(" ".join([*(r.text for r in prova.lines), *(c.text for c in prova.cells)])) for p, prova in fogli if prova}
    for p, prova in fogli:
        esito, testo = esiti.pop(p.page_number), testi.get(str(p.page_number)) or ""
        voci = []
        if esito["outcome"] == "failed":
            voci = [("X", "", ", ".join(esito["reasons"]))]
        elif esito["outcome"] == "needs_review" and prova is None:
            voci = [("L", "", "")]
        elif esito["outcome"] == "needs_review":
            g = v.judge_page(p.page_number, p, prova, prova, testo, step=passo, model="m", prompt_version="v", frame=frame, pages=len(fogli))
            scritti = [*(r.text for r in prova.lines), *(c.text for c in prova.cells), *prova.header_footer]
            nel_pdf, nel_testo = stretto(" ".join(scritti)), stretto(testo)
            interi = {normalize_token(x) for t in scritti for x in extract_candidates(t, claim=True)}
            voci = [("s" if stretto(t) in nel_testo else "S", forma(t), vicino("\n".join(scritti), t)) for t in g.omitted]
            for r in g.findings:
                k = {"row_missing": "R", "field_misplaced": "C", "header_out_of_place": "T"}.get(r.kind.value, "N")
                if k == "N" and normalize_token(r.value) in interi:
                    k = "D"
                elif k == "N" and len(stretto(r.value)) > 3 and stretto(r.value) in nel_pdf:
                    k = "A"
                voci.append((k, forma(r.value), vicino(testo, r.value) + (accanto(testo, scritti, r.value) if k == "N" else "")))
            voci = voci or [("ok", "", "")]
        motivi = sorted({k for k, _, _ in voci})
        riga = ""
        if voci and voci[0][0] != "ok":
            parole = _parole(testo)
            uguali = max(((len(parole & altre) / (len(parole) or 1), n) for n, altre in nativi.items() if n != p.page_number), default=(0, 0))
            conti = Counter(k for k, _, _ in voci)
            esempi = [f"{k} {f} {d}".strip() for k, f, d in dict.fromkeys(voci) if f or d][:3]
            riga = (f"{p.page_number:>3}/{len(fogli):<3} {'solo immagine' if prova is None else 'testo':<13} {100 * p.image_cover:>4.0f}% {dove[p.page_number]:>4} {len(testo):>5} "
                    f"{'lato' if p.page_number in girati else 'mano' if p.page_number in dati['extraction']['handwriting_pages'] else '':<4} {uguali[1]:>3} {100 * uguali[0]:>3.0f}%  "
                    + " ".join(f"{k}{n}" for k, n in sorted(conti.items())) + "  " + "  ".join(esempi) + resta(esito.get("in_doubt", [])))
        fuori.append((prova is None, motivi, riga))
    fuori += [(True, ["X"], "pagina persa") for e in esiti.values()]
    chi = Counter((((e.get("text") or {}).get("model") or "nessuno").rpartition(".")[2], e["outcome"] in ("needs_review", "failed"))
                  for e in dati["extraction"]["pages"])
    return fuori, chi, quote(dati["extraction"]["pages"]), len(girati)


def rdr(chiave):
    """Una RDR che non e' a posto: quante pagine, quali non lette o in dubbio, e i motivi. Mai il testo."""
    dati = json.loads(leggi(chiave))
    if dati["status"] == "ok":
        return ""
    e = dati["extraction"]
    pagine = [f"{p['page_number']} {p['outcome']} ({', '.join(p['reasons'])}{resta(p.get('in_doubt', []))})" for p in e["pages"] if p["outcome"] in ("failed", "needs_review")]
    return (f"RDR {dati['status']}: {len(e['pages'])} pagine, decisione {e['decision_pages']}, testo {len(e.get('decision_text') or '')} caratteri, "
            f"motivi {', '.join(dati['reasons']) or '-'}; pagine: {'; '.join(pagine) or 'tutte lette'}")


def main():
    pagine = s3().get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=RADICE)
    file = [o["Key"] for p in pagine for o in p.get("Contents", [])]
    prove = sorted(k.split("/")[-2] for k in file if re.fullmatch(re.escape(RADICE) + r"[^/]+/report\.md", k))
    if not prove:
        sys.exit("FERMO: non c'e' ancora nessuna prova.")
    docs = [k for k in file if re.fullmatch(re.escape(RADICE + prove[-1]) + r"/file_ingestion/ej200/r[ni]/([^/]+)/\1\.json", k)]
    esiti = []
    with Pool(max(1, min(8, (os.cpu_count() or 2) // 2))) as gruppo:
        for n, r in enumerate(gruppo.imap_unordered(esamina, docs), 1):
            print(f"  {n} su {len(docs)}...", end="\r", file=sys.stderr, flush=True)
            esiti.append(r)
    letti = [d[0] for d in esiti if isinstance(d, tuple)]
    fogli = [f for d in letti for f in d]
    male = [f for f in fogli if f[1]]
    print(f"\nProva {prove[-1]} | documenti RN e RI: {len(letti)} su {len(docs)}, non letti: {dict(Counter(e for e in esiti if isinstance(e, str)))}")
    print(f"Pagine: {len(fogli)}, di cui solo immagine {sum(f[0] for f in fogli)}. Da guardare: {len(male)}, di cui solo immagine {sum(f[0] for f in male)}")
    print(f"Fogli girati di lato, raddrizzati: {sum(d[3] for d in esiti if isinstance(d, tuple))}")
    chi = sum((d[1] for d in esiti if isinstance(d, tuple)), Counter())
    for m in sorted({m for m, _ in chi}):
        print(f"Pagine {'prese dal testo del PDF' if m == 'nessuno' else 'tenute come le ha lette ' + m}: {chi[m, False]} buone, {chi[m, True]} da guardare")
    disegni = sum((d[2] for d in esiti if isinstance(d, tuple)), Counter())
    print("Quote dei disegni:", ", ".join(f"{k} {n}" for k, n in disegni.items()) or "nessuna")
    restano = [[f for f in d if f[1] and f[1] != ["ok"]] for d in letti]
    print(f"Con il codice di adesso ne restano {sum(map(len, restano))}. Documenti senza pagine da guardare: prima {sum(not any(f[1] for f in d) for d in letti)}, adesso {sum(not d for d in restano)}")
    con, solo = Counter(m for d in restano for f in d for m in f[1]), Counter(f[1][0] for d in restano for f in d if len(f[1]) == 1)
    for m, n in con.most_common():
        print(f"  {n:>3} pagine, {solo[m]:>3} solo per questo: {m} = {MOTIVI[m]}")
    altre = [k for k in file if re.fullmatch(re.escape(RADICE + prove[-1]) + r"/file_ingestion/ej200/rdr/(?:.+/)?([^/]+)/\1\.json", k)]
    male = [r for r in map(rdr, altre) if r]
    print(f"RDR lette: {len(altre)}, non a posto: {len(male)}")
    for r in male:
        print("  " + r)
    print("doc pagina  che cos'e'   immagini note lettere mano  simile a  motivi ed esempi (9 = cifra, a = parola)")
    for n, d in enumerate(sorted((d for d in restano if d), key=len), 1):
        for f in d:
            print(f"{n:>3} {f[2]}")


if __name__ == "__main__":
    try:
        main()
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: 2.0 e rilancia, se no foto a Claude.")
'@ | Set-Content $f -Encoding utf8
  uv sync --frozen --no-dev --quiet 2>$null
  if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 python $f } else { uv run --frozen --no-dev python $f }
  Remove-Item $f; $env:CV_SECCHIO = $null; $env:PYTHONPATH = $null; Pop-Location
}
"Pronto: adesso il Blocco 2."
```

**Blocco 2** – legge le RN e le RI, 8 documenti insieme, poi dice perché una pagina resta da guardare. **Si paga:** circa 3 $, si ferma da solo a 5 $; il
controllo dei numeri al massimo 2 $.

```powershell
prova -Tipi "RN,RI" -Quanti 33 -Tetto 5 -Davvero; perche
```

- **Mentre va:** una riga per documento, `OK`, `AVVISO` o `ERRORE`. Se si ferma per la spesa dice `Fermata prima della fine: spend_cap`.
- **Le righe in fondo** sono le pagine da guardare: 9 = cifra, a = parola, `RESTA` = che cosa non è chiaro. Nessun nome e nessun testo: puoi fare la foto.
- **Altre prove:** tutti i tipi, 60 documenti, `prova -Tetto 8 -Davvero`; senza `-Davvero` dice solo che cosa leggerebbe (0 $).

**Blocco 3** – apre nel browser i numeri rimasti: «apri il foglio» mostra il PDF alla pagina giusta, tu premi il numero che c'è; alla fine «Ho finito» (0 $, sola lettura).

```powershell
function confronta {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
  $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim()
  $f = Join-Path ([IO.Path]::GetTempPath()) "confronta.py"
  @'
import html, json, os, re, secrets, sys, threading, webbrowser
from collections import Counter
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RADICE, DOVE, SEGRETO = "Manufacturing AI/ingestion-v2-test-qa-output/prove/", os.environ["CV_SECCHIO"], secrets.token_urlsafe(12)
SCELTE = {"prima": "Prima", "adesso": "Adesso", "due": "Tutti e due", "nessuno": "Nessuno", "boh": "Non si capisce"}
righe, chiavi, risposte, fine = [], {}, {}, threading.Event()
PAGINA = """<!doctype html><html lang=it><meta charset=utf-8><title>Numeri diversi</title><style>
body{font:15px system-ui;margin:24px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ccc;padding:7px;text-align:left}
th{position:sticky;top:0;background:#fff}b{font-size:17px}button{margin:2px;padding:6px 9px;cursor:pointer}.si{background:#1a6b3c;color:#fff}#fine{font-size:16px;padding:9px 16px}</style>
<h1>Quale numero c'è sul foglio?</h1><p>Premi «apri il foglio», cerca il numero nella pagina e premi il pulsante giusto. <b>Niente foto di questa pagina.</b></p><p><button id=fine>Ho finito</button> <span id=n></span></p>
<h2>Da guardare: QUANTE</h2>RIGHE<script>
const conta=()=>document.getElementById("n").textContent="Risposte: "+document.querySelectorAll(".si").length+" su QUANTE";conta();
document.querySelectorAll("button[data-r]").forEach(b=>b.onclick=async()=>{const r=await fetch("r/"+b.dataset.r,{method:"POST"});if(!r.ok)return;
b.parentNode.querySelectorAll("button").forEach(x=>x.classList.toggle("si",x===b));conta()});
document.getElementById("fine").onclick=async()=>{await fetch("fine",{method:"POST"});document.body.innerHTML="<h1>Fatto: torna al terminale, i conteggi sono lì.</h1>"};</script></html>"""


def s3():
    import boto3
    return boto3.client("s3", region_name="eu-south-1")


@lru_cache(8)
def foglio(nome):
    amazon = s3()
    dati = json.loads(amazon.get_object(Bucket=DOVE, Key=chiavi[nome])["Body"].read())
    return amazon.get_object(Bucket=DOVE, Key=dati["document"]["source"]["key"])["Body"].read()


def tipo(riga):
    prima, adesso = riga[2], riga[3]
    if "-" in (prima, adesso):
        return "solo adesso" if prima == "-" else "solo prima"
    lungo, corto = sorted((prima, adesso), key=len, reverse=True)
    if len(lungo) == len(corto) + 1 and any(lungo[:i] + lungo[i + 1:] == corto for i in range(len(lungo))):
        return "una cifra in piu' o in meno"
    return "una cifra diversa" if len(prima) == len(adesso) and sum(a != b for a, b in zip(prima, adesso)) == 1 else "altro numero"


def tabella(parte):
    fuori = ["<table><tr><th>N.<th>Documento<th>Pagina<th>Prima<th>Adesso<th>Riga<th>Foglio<th>Sul foglio c'e'</tr>"]
    for n, (nome, foglio_n, prima, adesso, testo) in parte:
        celle = "".join(f"<td>{html.escape(v)}" for v in (str(n + 1), nome, foglio_n)) + f"<td><b>{html.escape(prima)}</b><td><b>{html.escape(adesso)}</b><td>{html.escape(testo)}"
        bottoni = "".join(f'<button data-r="{n}/{k}" class="{"si" if risposte.get(n) == k else ""}">{v}</button>' for k, v in
                          (SCELTE.items() if "-" not in (prima, adesso) else ((("prima", "adesso")[prima == "-"], "Si', c'e'"), (("adesso", "prima")[prima == "-"], "No, non c'e'"), ("boh", SCELTE["boh"]))))
        fuori.append(f'<tr>{celle}<td><a href="pdf/{n}#page={foglio_n}" target="foglio">apri il foglio</a><td>{bottoni}</tr>')
    return "".join(fuori) + "</table>"


def pagina():
    pezzi = {"QUANTE": str(len(righe)), "RIGHE": tabella(enumerate(righe))}
    return re.sub("|".join(pezzi), lambda m: pezzi[m[0]], PAGINA)


class Porta(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def manda(self, corpo, che="text/html; charset=utf-8", codice=200):
        self.send_response(codice)
        for nome, valore in (("Content-Type", che), ("Content-Length", str(len(corpo))), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer")):
            self.send_header(nome, valore)
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        trovato = re.fullmatch(f"/{SEGRETO}/(?:pdf/(\\d+))?", self.path)
        if not trovato or trovato[1] and int(trovato[1]) >= len(righe):
            return self.manda(b"", codice=404)
        if not trovato[1]:
            return self.manda(pagina().encode())
        try:
            self.manda(foglio(righe[int(trovato[1])][0]), "application/pdf")
        except Exception as errore:
            self.manda(f"Il foglio non si apre ({type(errore).__name__}). Se e' scaduto l'accesso: 2.0, poi rilancia.".encode(), codice=502)

    def do_POST(self):
        trovato = re.fullmatch(f"/{SEGRETO}/(?:r/(\\d+)/({'|'.join(SCELTE)})|fine)", self.path)
        if not trovato or trovato[1] and int(trovato[1]) >= len(righe):
            return self.manda(b"", codice=404)
        if trovato[1]:
            risposte[int(trovato[1])] = trovato[2]
        self.manda(b"")
        if not trovato[1]:
            fine.set()


def main():
    file = [o["Key"] for p in s3().get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=RADICE) for o in p.get("Contents", [])]
    elenchi = sorted(k for k in file if re.fullmatch(re.escape(RADICE) + r"[^/]+/numeri-diversi\.md", k))
    if not elenchi:
        sys.exit("FERMO: manca numeri-diversi.md (prima il Blocco 2).")
    cartella = elenchi[-1].rpartition("/")[0] + "/file_ingestion/"
    chiavi.update({k.split("/")[-2]: k for k in file if k.startswith(cartella) and k.endswith(f"/{k.split('/')[-2]}.json")})
    testo = s3().get_object(Bucket=DOVE, Key=elenchi[-1])["Body"].read().decode()
    righe.extend(v for v in ([c.strip() for c in r.strip().strip("|").split(" | ", 4)] for r in testo.splitlines() if r.startswith("| ")) if len(v) == 5 and v[1].isdigit())
    ordine = ["una cifra diversa", "una cifra in piu' o in meno", "altro numero", "solo prima", "solo adesso"]
    righe.sort(key=lambda r: ordine.index(tipo(r)))
    if not righe:
        return print("Nessun numero da guardare: hanno deciso tutto i due modelli. Mandami questa foto.")
    porta = ThreadingHTTPServer(("127.0.0.1", 0), Porta)
    threading.Thread(target=porta.serve_forever, daemon=True).start()
    indirizzo = f"http://127.0.0.1:{porta.server_address[1]}/{SEGRETO}/"
    print(f"Da guardare: {len(righe)}. Si apre il browser; se non si apre, copia questo indirizzo:\n{indirizzo}\nQuando hai finito premi «Ho finito» nella pagina. Non chiudere questo terminale.", flush=True)
    webbrowser.open(indirizzo)
    while not fine.wait(1):
        pass
    print(f"\nRisposte: {len(risposte)} su {len(righe)} | prova {elenchi[-1].split('/')[-2]}")
    print("Tipo di documento e di differenza       sul foglio:  prima  adesso  tutti e due  nessuno  non si capisce  non guardate")
    gruppi = {}
    for n, riga in enumerate(righe):
        cartella_tipo = chiavi.get(riga[0], "").partition("/file_ingestion/")[2].split("/")
        gruppi.setdefault((cartella_tipo[1].upper() if len(cartella_tipo) > 1 else "?", tipo(riga)), Counter())[risposte.get(n, "")] += 1
    for (doc, che), conti in sorted(gruppi.items()):
        print(f"{doc:<5} {che:<45} {conti['prima']:>6}  {conti['adesso']:>6}  {conti['due']:>11}  {conti['nessuno']:>7}  {conti['boh']:>14}  {conti['']:>12}")
    forma = lambda v: re.sub(r"\d", "9", v)
    male = Counter(f"{forma(righe[n][2])} letto {forma(righe[n][3])}" for n, r in risposte.items() if r in ("prima", "due", "nessuno"))
    print("Come sono fatti i numeri persi o sbagliati adesso (9 = cifra):", ", ".join(f"{k} x{n}" for k, n in male.most_common(12)) or "nessuno")


if __name__ == "__main__":
    try:
        main()
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: 2.0 e rilancia, se no foto a Claude.")
'@ | Set-Content $f -Encoding utf8
  uv sync --frozen --no-dev --quiet 2>$null
  if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with boto3==1.43.123 python $f } else { uv run --frozen --no-dev python $f }
  Remove-Item $f; $env:CV_SECCHIO = $null; Pop-Location
}
confronta
```

- **Deve uscire** nel terminale: `Risposte: … su …` e una riga per tipo, solo conteggi.

### 2.6 La grande ingestion

**Solo quando lo dice Claude**, dopo il passo 2. Rilegge i 702 documenti EJ200 (324 RDR, 7 RI, 371 RN) a blocchi. **Si paga:** circa 51 $ in tutto, tra 46 e 55 (stima).
**Questa cambia i documenti e l'indice**, non è una prova. Prima del blocco 2 si decide S3: una RDR spostata di cartella si ripaga. 🔶 = stima, non misurata.

| Blocco | Che cosa | Documenti | Costo | Tetto | Tempo 🔶 |
|:-:|---|:-:|:-:|:-:|:-:|
| 1 | RI | 7 | 0,9 $ | 2 $ | 2 min |
| 2 | RDR, le più grandi | 20 | 2,7 $ 🔶 | 5 $ | 3 min |
| 3 | RDR | 100 | 6,7 $ 🔶 | 10 $ | 11 min |
| 4 | RDR, il resto | 204 | 5,0 $ 🔶 | 8 $ | 14 min |
| 5 | RN, le più grandi | 20 | 5,7 $ 🔶 | 9 $ | 5 min |
| 6 | RN | 80 | 11,4 $ 🔶 | 17 $ | 12 min |
| 7 | RN | 120 | 10,3 $ 🔶 | 16 $ | 14 min |
| 8 | RN, il resto | 151 | 7,9 $ 🔶 | 12 $ | 14 min |
| | **Tutto** | **702** | **circa 51 $** | 79 $ | **circa 75 min** |

Il programma comincia dai file più pesanti. Le stime vere le dà `giro` senza `-Davvero`, a 0 $, prima di ogni blocco.

#### Preparare il comando `giro`

1. Accesso scaduto? `aws sso login` (2.0). Fallo comunque prima dei blocchi lunghi.
2. Il PC attaccato alla corrente e senza sospensione.
3. Incolla tutto questo blocco. Prepara il comando `giro`. Una volta per terminale.

```powershell
function giro([string]$Tipi = "", [int]$Quanti = 0, [double]$Tetto = 0, [string]$Torna = "", [switch]$Riparti, [int]$Insieme = 8, [switch]$Davvero) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  if (-not (Test-Path (Join-Path $i[0].FullName "src/ingestion/readers/upright.py"))) { return "FERMO: il codice nuovo non c'è ancora (prima 2.1)." }
  if ($Davvero -and -not $Torna -and -not $Riparti -and (-not $Tipi -or $Quanti -lt 1 -or $Tetto -le 0)) { return "FERMO: con -Davvero servono -Tipi, -Quanti e -Tetto. Niente letto, 0 $." }
  $f = Join-Path ([IO.Path]::GetTempPath()) "giro-ingestion.py"
  try {
    Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
    $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim(); $env:PYTHONPATH = Join-Path $i[0].FullName "src"
    @'
import io, json, logging, os, re, sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

RADICE, REGIONE = "Manufacturing AI/ingestion-v2-test-qa-output/", "eu-south-1"
A_PAGINA = {"RI": 0.0136, "RDR": 0.0061, "RN": 0.0070}  # $ misurati nella prova del 31-12, 11:55 UTC


def ambiente(insieme, tetto):
    import boto3
    from ingestion import batch

    s3, dove = boto3.client("s3", region_name=REGIONE), os.environ["CV_SECCHIO"]
    leggi = lambda chiave: json.loads(s3.get_object(Bucket=dove, Key=RADICE + chiave)["Body"].read())
    pagine = s3.get_paginator("list_objects_v2").paginate(Bucket=dove, Prefix=f"{RADICE}reports/ej200/runs/")
    rapporti = sorted((o["Key"] for p in pagine for o in p.get("Contents", []) if o["Key"].endswith("/report.json")), reverse=True)
    for chiave in rapporti[:5]:  # un giro fermato subito puo' non avere documenti: si guarda quello prima
        esiti = [e for e in leggi(chiave[len(RADICE):])["outcomes"] if e["bundle"] and e["json"] == "complete"]
        for e in reversed(esiti):
            nota = leggi(f"{e['bundle']}/{e['bundle'].split('/')[-1]}.source.json").get("model") or ""
            modelli = re.findall(r"eu\.anthropic\.[\w.:-]+", nota)
            haiku, sonnet = ([m for m in modelli if nome in m][:1] for nome in ("haiku", "sonnet"))
            if haiku and sonnet:
                copia = any(x["source"].startswith(batch.SAMPLE_ROOT) for x in esiti)
                return {"INGESTION_SOURCE_BUCKET": dove, "INGESTION_STORE_BUCKET": dove, "INGESTION_STORE_PREFIX": RADICE,
                        "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_SAMPLE_PREFIXES if copia else tuple(batch.EJ200_FOLDERS)),
                        "INGESTION_MODEL_ID": haiku[0], "INGESTION_CROSS_MODEL_ID": haiku[0], "INGESTION_THIRD_MODEL_ID": sonnet[0],
                        "INGESTION_MODEL_REGION": REGIONE, "INGESTION_RUN_WORKERS": insieme, "INGESTION_PAGE_WORKERS": "4",
                        "INGESTION_PDF_FIRST": "1", "INGESTION_FIGURES": "1", **({"INGESTION_MODEL_SPEND_CAP_USD": tetto} if float(tetto) > 0 else {})}
    sys.exit("FERMO: non trovo i modelli dell'ultimo giro (foto a Claude).")


def chiama(env, *che):
    from ingestion import cli

    detto = io.StringIO()
    codice = cli.main([*che], environ={**os.environ, **env}, stdout=detto)
    return codice, json.loads(detto.getvalue() or "{}")


def indice(env, *che):
    codice, r = chiama(env, "index", "--program", "ej200", *che)
    if not r:
        sys.exit(f"FERMO: l'indice non e' cambiato o non si legge, codice {codice} (foto a Claude).")
    print(f"Indice in uso: {r['version']}, {r['documents']} documenti{', FERMO a questa versione' if r['held'] else ''}")
    return codice


def conta(env, tipi, quanti):
    """Che cosa leggerebbe un giro adesso: solo letture, niente modello e niente scritto."""
    from ingestion import batch, runtime
    from ingestion.document_card import card_of
    from ingestion.models import Program

    config = batch.RunConfig.from_env(Program.ej200, env)
    job = batch.Run(config, runtime.aws_run_factory(env)(config, "conta", ""), "conta")
    documenti, intero = job.list_sources()
    if not intero:
        sys.exit("FERMO: l'elenco dei file si e' interrotto. Rilancia.")
    piani = sorted(job.plan(documenti), key=lambda p: -(p.document.info.size or 0))

    def guarda(p):
        p.note = job._read_note(p.folder, p.name)
        motivo, pagine = job._skip_reason(p, by_etag=True), 0
        if motivo is None:
            try:
                pagine = card_of(json.loads(job.store.get(f"{p.folder}/{p.name}.json").data)).pages or 0
            except Exception:
                pass
        return p.document.doc_type.value, motivo, pagine

    with ThreadPoolExecutor(10) as gruppo:
        visti = list(gruppo.map(guarda, piani))
    print("Tipo  in tutto  gia' letti  provati 3 volte  da leggere  pagine  senza conto  $ stimati")
    for tipo in ("RI", "RDR", "RN"):
        suoi = [v for v in visti if v[0] == tipo]
        resta = [p for _, m, p in suoi if m is None]
        perche = Counter(m for _, m, _ in suoi if m)
        print(f"{tipo:<5} {len(suoi):>8}  {perche['unchanged']:>10}  {perche['failed_before']:>15}  {len(resta):>10}  {sum(resta):>6}  {resta.count(0):>11}  {sum(resta) * A_PAGINA[tipo]:>9.2f}")
    if tipi and quanti > 0:
        blocco = [v for v in visti if v[0] in tipi.upper().split(",") and v[1] is None][:quanti]
        stima = sum(p * A_PAGINA[t] for t, _, p in blocco)
        print(f"Questo blocco: {len(blocco)} documenti, {sum(p for _, _, p in blocco)} pagine, circa {stima:.2f} $. Tetto consigliato: {max(2, round(stima * 1.5 + 0.5))} $")
    print("Finora il modello non ha letto niente: 0 $.")


def leggi_davvero(env, tipi, quanti, tetto):
    import boto3

    codice, r = chiama(env, "run", "--program", "ej200", "--only", tipi, "--limit", quanti, "--log")
    if not r:
        sys.exit(f"FERMO: il giro non e' partito o non e' finito, codice {codice}. Se dice «another run», aspetta 30 minuti. Se no foto a Claude.")
    rapporto = json.loads(boto3.client("s3", region_name=REGIONE).get_object(
        Bucket=os.environ["CV_SECCHIO"], Key=f"{RADICE}reports/ej200/runs/{r['run_id']}/report.json")["Body"].read())
    fatti = [e for e in rapporto["outcomes"] if e["doc_type"] and not e["skipped"] and not e["duplicate_of"]]
    print("\nTipo  letti adesso  a posto  da controllare  non letti  resta quello di prima       $")
    for tipo in sorted({e["doc_type"] for e in fatti}):
        suoi = [e for e in fatti if e["doc_type"] == tipo]
        rotti = sum(bool(e["error_type"]) or "failed" in (e["json"], e["markdown"]) for e in suoi)
        bene = sum(e["status"] == "ok" and not e["kept"] and not e["error_type"] and e["json"] == "complete" for e in suoi)
        print(f"{tipo:<5} {len(suoi):>12}  {bene:>7}  {len(suoi) - bene - rotti:>14}  {rotti:>9}  {sum(e['kept'] for e in suoi):>21}  {sum(e['cost_usd'] for e in suoi):>6.2f}")
    print(f"Spesa: {r['cost_usd']:.2f} $ su un tetto di {float(tetto):.2f} $, {r['model_calls']} domande")
    print("Fermato prima della fine:", rapporto["stopped"] or "no")
    print("Indice:", r["knowledge"])
    indice(env)


def main(tipi, quanti, tetto, insieme, torna, riparti, davvero):
    os.environ["AWS_DEFAULT_REGION"] = REGIONE
    logging.disable(logging.ERROR)
    try:
        env = ambiente(insieme, tetto)
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: 2.0 e rilancia.")
    print("Modelli:", env["INGESTION_MODEL_ID"].rpartition(".")[2], "e", env["INGESTION_THIRD_MODEL_ID"].rpartition(".")[2], "| documenti:",
          "copia di prova" if "test-qa" in env["INGESTION_SOURCE_PREFIXES"] else "originali", flush=True)
    si = ["--yes"] if davvero == "True" else []
    if torna or riparti == "True":
        indice(env, *(["--to", torna] if torna else ["--release"]), *si)
        return print("Fatto." if si else "Non ho cambiato niente: per farlo aggiungi -Davvero")
    if si:
        return leggi_davvero(env, tipi, quanti, tetto)
    indice(env)
    conta(env, tipi, int(quanti))


if __name__ == "__main__":
    main(*sys.argv[1:])
'@ | Set-Content $f -Encoding utf8
    $dati = @($f, $Tipi, "$Quanti", $Tetto.ToString([Globalization.CultureInfo]::InvariantCulture), "$Insieme", $Torna, "$Riparti", "$Davvero")
    uv sync --frozen --no-dev --quiet 2>$null
    $(if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 --with python-docx==1.2.0 python @dati 2>&1 } else { uv run --frozen --no-dev python @dati 2>&1 }) | ForEach-Object { "$_" } | Where-Object { $_ -notmatch '^model ' }
  } finally { Remove-Item $f -ErrorAction SilentlyContinue; $env:CV_SECCHIO = $null; $env:PYTHONPATH = $null; Pop-Location }
}
"Pronto: adesso scrivi  giro"
```

4. Scrivi `giro` e premi Invio. Legge soltanto.

- **Deve uscire:** i modelli (`claude-haiku-5-5 e claude-sonnet-5-5`), `Indice in uso: …`, e una riga per tipo con quanti documenti restano da leggere.
- **Scrivi da qualche parte il numero dopo `Indice in uso:`** È l'indice di adesso: serve per tornare indietro.
- **Mandami:** la foto. Non ci sono nomi di documenti.

**Attenzione:** alla fine di ogni blocco l'indice si aggiorna da solo, e la validazione lo legge entro 5 minuti. Secondo `MEMORIA.md` della validazione è lo stesso indice che usa la v2, quindi anche la QA. Se in quei giorni qualcuno usa la QA e non vuoi cambiarle niente, prima del blocco 1 fermalo:

```powershell
giro -Torna NUMERO_DELL_INDICE_DI_ADESSO -Davvero
```

Con l'indice fermo i blocchi dicono `Indice: held`: in quel caso va bene. Per sbloccarlo alla fine: «Tornare indietro, e finire», qui sotto.

#### Lanciare un blocco

Sempre due comandi, **uno alla volta**: il primo conta (0 $), il secondo legge davvero (si paga). Se il primo dice una stima più alta del tetto, fermati e mandami la foto.

**Blocco 1**

```powershell
giro -Tipi RI -Quanti 7
```

```powershell
giro -Tipi RI -Quanti 7 -Tetto 2 -Davvero
```

**Blocco 2**

```powershell
giro -Tipi RDR -Quanti 20
```

```powershell
giro -Tipi RDR -Quanti 20 -Tetto 5 -Davvero
```

**Blocco 3**

```powershell
giro -Tipi RDR -Quanti 100
```

```powershell
giro -Tipi RDR -Quanti 100 -Tetto 10 -Davvero
```

**Blocco 4**

```powershell
giro -Tipi RDR -Quanti 204
```

```powershell
giro -Tipi RDR -Quanti 204 -Tetto 8 -Davvero
```

**Blocco 5**

```powershell
giro -Tipi RN -Quanti 20
```

```powershell
giro -Tipi RN -Quanti 20 -Tetto 9 -Davvero
```

**Blocco 6**

```powershell
giro -Tipi RN -Quanti 80
```

```powershell
giro -Tipi RN -Quanti 80 -Tetto 17 -Davvero
```

**Blocco 7, poi blocco 8**

```powershell
giro -Tipi RN -Quanti 120
```

```powershell
giro -Tipi RN -Quanti 120 -Tetto 16 -Davvero
```

```powershell
giro -Tipi RN -Quanti 151
```

```powershell
giro -Tipi RN -Quanti 151 -Tetto 12 -Davvero
```

Se dopo il blocco 2 o il 5 la stima nuova è diversa dalla tabella, cambiamo i tetti prima di andare avanti.

#### Che cosa controllare prima del blocco dopo

Le ultime righe del comando. Vai avanti solo se è tutto così:

| Riga | Deve dire |
|---|---|
| `Fermato prima della fine` | `no` |
| `non letti` | 0 |
| `a posto` 🔶 | RI almeno 6 su 7; RDR almeno 95 su 100; RN almeno 75 su 100 |
| `Spesa` | non più di una volta e mezza la stima del primo comando |
| `Indice` | `published` o `unchanged` (`held` se l'hai fermato tu) |
| `Indice in uso` | circa gli stessi documenti di prima (l'ultimo giro che conosco ne aveva 693) |

Le soglie di `a posto` le ho scelte io, un po' sotto le ultime prove: RI 7 su 7, RDR 27 su 27, RN 20 su 26.

Dopo il blocco 1, in più: apri la validazione e prova un ciclo EJ200 che conosci già. L'esito deve restare sensato.

**Mandami** la foto dalla riga `fine` in giù. Il dettaglio sta su S3, in `reports/ej200/ultimo.md` e `documenti.md`: lì ci sono i nomi, quindi niente foto.

#### Se si ferma

**La regola:** lancia `giro` (0 $) e guarda `da leggere`. Poi rilancia lo stesso blocco. I documenti già letti si saltano e non si pagano di nuovo.

| Che cosa vedi | Che cosa vuol dire | Che cosa fare |
|---|---|---|
| `Fermato prima della fine: spend_cap` | è finito il tetto; le risposte già pagate sono salvate | `giro`, guarda la stima di quello che resta, rilancia con quel tetto |
| `FERMO (…)` o `Token has expired` | è scaduto l'accesso | `aws sso login`, poi la regola |
| `another run of this program is in progress` | un giro è morto senza liberare il posto, o ce n'è un altro | aspetta 30 minuti, poi la regola. Non cancellare niente su S3 |
| terminale chiuso, PC spento, rete caduta | si perdono solo i documenti in lavorazione (al massimo 8), da ripagare | aspetta 30 minuti, poi la regola |
| `non letti` più di 0 | quei documenti tengono il risultato di prima | rilancia una volta; se restano, foto a Claude. Dopo 3 volte il programma li lascia stare |
| `Indice: drop_blocked` | l'indice nuovo è troppo più piccolo; resta quello di prima | fermati, foto a Claude |
| `Indice: skipped_too_many_failures` | più del 10% non riusciti; resta l'indice di prima | fermati, foto a Claude |

- **Fermarlo tu:** `Ctrl` e `C`, una volta sola, e aspetta. Sul PC non è provato: meglio lasciar finire il blocco, sono pochi minuti.
- **Tra un blocco e l'altro non rifare 2.1** senza chiedermelo: se cambiano modelli o domande, il programma rilegge e ripaga tutto.

#### Tornare indietro, e finire

**Rimettere l'indice di prima.** Senza `-Davvero` controlla soltanto.

```powershell
giro -Torna NUMERO_DELL_INDICE
```

```powershell
giro -Torna NUMERO_DELL_INDICE -Davvero
```

Poi l'indice resta fermo lì. Torna indietro l'indice, cioè quello che legge la validazione. I file dei singoli documenti invece restano quelli nuovi: i vecchi sono stati sovrascritti.

**Sbloccarlo.** Il secondo comando pubblica: se i documenti sono già tutti letti costa 0 $.

```powershell
giro -Riparti -Davvero
giro -Tipi RI -Quanti 1 -Tetto 1 -Davvero
```

**È finito quando** `giro` dice `da leggere` 0 per RI, RDR e RN. Mandami quella foto.

---

## 3. Se qualcosa non va

| Cosa vedi | Cosa fare |
|---|---|
| `Token has expired`, `SSO session`, `FERMO (…)` | 2.0, poi rilancia; se resta, foto a Claude |
| nelle foto una colonna sola, o il testo troppo piccolo | `q`, poi `Ctrl` e `-` (o `Ctrl` e `+`), e incolla di nuovo il blocco |
| `FERMO: …`, `failed`, scritte rosse, push rifiutato | foto a Claude; mai `--force` |
