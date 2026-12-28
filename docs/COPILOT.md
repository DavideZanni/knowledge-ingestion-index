# L'ingestion: che cosa fare sul PC aziendale

Sul PC non cambia niente: si guarda e basta.

**Fatto:** i 26 file dei gruppi A, B e C sono copiati qui, identici al PC. Non serve rifare nessuna foto.

| Passo | Che cosa fai | Quando |
|:-:|---|---|
| 1 | Contare perché i documenti sono incompleti | **adesso** |
| 2 | Le foto degli ultimi file | dopo: Claude ti dice i numeri |

---

## Passo 1: perché i documenti sono incompleti

Il blocco legge da S3 i rapporti dei giri EJ200. Non salva niente sul PC, non chiama il modello e non costa.

1. Apri un terminale nuovo in VS Code.
2. Incolla `aws sso login`, premi Invio e conferma nel browser.
3. Copia tutto il blocco qui sotto, incollalo e premi Invio. Aspetta: può metterci qualche minuto.

```powershell
if ($true) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2)
  if ($c.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data\bucket.txt"))) { "FERMO: non trovo app_cycle_validation_v2 o il suo file data\bucket.txt" } else {
    Push-Location $c[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
    @'
import json, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import boto3
from botocore.config import Config

dove = open("data/bucket.txt", encoding="utf-8-sig").read().strip()
radice = "Manufacturing AI/ingestion-v2-test-qa-output/"
s3 = boto3.client("s3", region_name="eu-south-1", config=Config(max_pool_connections=16))


def leggi(chiave):
    return json.loads(s3.get_object(Bucket=dove, Key=radice + chiave)["Body"].read())


def pagine(esito):
    try:
        nome = esito["bundle"].split("/")[-1]
        estratto = leggi(esito["bundle"] + "/" + nome + ".json").get("extraction") or {}
        return esito["doc_type"], [p["outcome"] for p in estratto.get("pages") or []]
    except Exception:
        return esito["doc_type"], None


try:
    elenco = s3.get_paginator("list_objects_v2").paginate(Bucket=dove, Prefix=radice + "reports/ej200/runs/")
    rapporti = sorted(o["Key"][len(radice):] for p in elenco for o in p.get("Contents", []) if o["Key"].endswith("/report.json"))
except Exception as errore:
    sys.exit("FERMO: S3 non risponde (" + type(errore).__name__ + "). Fai aws sso login e rilancia.")
ultimi, presenti = {}, set()
for r in rapporti:
    esiti = leggi(r)["outcomes"]
    presenti = {e["source"] for e in esiti}
    for e in esiti:
        if not e["skipped"] and not e["duplicate_of"] and e["doc_type"]:
            ultimi[e["source"]] = e
docs = [e for s, e in ultimi.items() if s in presenti]
print(f"giri letti: {len(rapporti)}, file nell'ultimo: {len(presenti)}, documenti contati: {len(docs)}")
rifare = [e for e in docs if e["status"] in ("needs_review", "blocked") or e["markdown"] != "complete"]
with ThreadPoolExecutor(16) as gruppo:
    lette = defaultdict(list)
    for tipo, p in gruppo.map(pagine, rifare):
        lette[tipo].append(p)
for tipo in sorted({e["doc_type"] for e in docs}):
    miei = [e for e in docs if e["doc_type"] == tipo]
    print(f"\n=== {tipo}: {len(miei)} documenti")
    print("stato:    ", dict(Counter(e["status"] or "nessuno" for e in miei)))
    print("markdown: ", dict(Counter(e["markdown"] for e in miei)))
    motivi = Counter(m for e in miei for m in {re.sub(r"\d+(\W+\d+)*", "#", x)[:90] for x in e["reasons"]})
    for m, n in motivi.most_common(12):
        print(f"{n:6} {m}")
    buone = [p for p in lette[tipo] if p]
    male = [sum(x in ("needs_review", "failed") for x in p) for p in buone]
    quota = [n / len(p) for n, p in zip(male, buone)]
    print("pagine dei documenti incompleti:", dict(Counter(x for p in buone for x in p)))
    print("pagine sbagliate per documento: nessuna", male.count(0), "| una", male.count(1), "| 2-3", sum(1 < n < 4 for n in male), "| di piu'", sum(n > 3 for n in male))
    print("quota di pagine sbagliate: fino al 10%", sum(0 < q <= .1 for q in quota), "| 10-50%", sum(.1 < q <= .5 for q in quota), "| oltre", sum(q > .5 for q in quota))
    print("senza pagine da leggere:", len(lette[tipo]) - len(buone))
'@ | uv run --extra aws python -
    Pop-Location
  }
}
```

**Deve uscire:** `giri letti: …`, poi un gruppo di righe per ogni tipo: `RDR`, `RI`, `RN`. Sono solo numeri e motivi, nessun nome di
documento.

**Mandami:** la foto di tutto quello che esce. Se è lungo, due foto.

| Se vedi | Che cosa fai |
|---|---|
| `FERMO: S3 non risponde` | rifai il punto 2, poi incolla di nuovo il blocco |
| `FERMO: non trovo …` o una scritta rossa | manda la foto a Claude |

---

## Passo 2: le foto degli ultimi file

**Aspetta i numeri da Claude:** dipendono da che cosa esce al passo 1. Intanto **non aggiornare** `ingestion_v2` (niente `git pull`):
i numeri dei file cambierebbero.

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**.
2. Premi `Ctrl` e `B`: nasconde l'elenco delle cartelle a sinistra.
3. Incolla il **blocco delle foto**, in fondo a questa pagina. Se chiede le parole da nascondere, scrivile divise da `;` e premi Invio.
4. Quando chiede i **numeri dei file**, scrivi quelli che ti ha dato Claude.
5. Fai una foto per ogni schermata, come le ultime.

| Tasto | Che cosa fa |
|:-:|---|
| Invio | va avanti |
| `b` + Invio | torna indietro |
| `q` + Invio | finisce |

**Deve uscire:** il codice su **due colonne**. Se la colonna è una sola: `q`, `Ctrl` e `-`, e incolla di nuovo il blocco.

**Mandami:** tutte le foto, anche in più messaggi. Deve vedersi anche l'ultima riga, `foto 1 di …`.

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

## Il blocco delle foto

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
