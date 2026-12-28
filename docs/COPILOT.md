# L'ingestion: che cosa fare sul PC aziendale

Sul PC non cambia niente: si guarda e basta.

**Fatto:** 26 file copiati, identici al PC. Contati i motivi: il problema sono le RN, 305 incomplete su 370.

| Passo | Che cosa fai | Quando |
|:-:|---|---|
| 1 | Capire perché le pagine delle RN sono bocciate | **adesso** |
| 2 | Le foto del codice che manca | **adesso**, anche un pezzo alla volta |

Fino alla fine **non aggiornare** `ingestion_v2` (niente `git pull`): i numeri dei file cambierebbero.

---

## Passo 1: perché le pagine delle RN sono bocciate

Il blocco rilegge le RN e le RI incomplete da S3 e rifà il controllo. Non chiama il modello, non costa, non cambia niente su S3 e non
salva documenti sul PC. Si ferma da solo dopo circa 10 minuti: se i documenti letti non sono tutti, va bene lo stesso.

1. Apri un terminale nuovo in VS Code.
2. Incolla `aws sso login`, premi Invio e conferma nel browser.
3. Copia tutto il blocco qui sotto, incollalo e premi Invio. La prima volta scarica qualche libreria.

```powershell
if ($true) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" } else {
    Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
    $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim(); $prima = $env:PYTHONPATH; $env:PYTHONPATH = Join-Path $i[0].FullName "src"
    $f = Join-Path ([IO.Path]::GetTempPath()) "conto_ingestion.py"
    @'
import json, os, re, sys, time
from collections import Counter
from multiprocessing import Pool

MINUTI = 10
RADICE = "Manufacturing AI/ingestion-v2-test-qa-output/"
DOVE = os.environ["CV_SECCHIO"]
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
    return re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", valore)))[:16]


def fascia(n, limiti):
    prima = 0
    for x in limiti:
        if n <= x:
            return f"{prima}-{x}"
        prima = x + 1
    return f"oltre {limiti[-1]}"


def esamina(esito):
    try:
        return _esamina(esito)
    except Exception as errore:
        return {"errore": type(errore).__name__}


def _esamina(esito):
    from ingestion.extractors.repair_verify import _squash, judge_page, parse_markdown
    from ingestion.models import StepVersion
    from ingestion.readers.pdf import PdfReader
    from ingestion.verify.cross_read import _squash as largo
    from ingestion.verify.evidence import extract_candidates

    nome = esito["bundle"].split("/")[-1]
    estratto = json.loads(leggi(RADICE + esito["bundle"] + "/" + nome + ".json"))["extraction"]
    testi = {int(k): v for k, v in estratto["page_markdown"].items()}
    passo = StepVersion(name="conto", version="1")
    c, classi = Counter(), set()
    with PdfReader().open(leggi(esito["source"])) as pdf:
        profili = {p.page_number: p for p in pdf.analyze_pages()}
        for pagina in estratto["pages"]:
            n, male = pagina["page_number"], pagina["outcome"] in ("needs_review", "failed")
            testo, profilo = testi.get(n) or "", profili.get(n)
            c["pagine"] += 1
            c["male"] += male
            if profilo is None or not testo.strip():
                c["vuote"] += male
                continue
            prova = pdf.read_native(n) if profilo.has_text else None
            if prova is not None and not (prova.lines or prova.cells):
                prova = None
            letto = parse_markdown(n, testo, step=passo, model="m", prompt_version="v")
            dati = len({_squash(t) for t in extract_candidates(letto.flat)})
            if prova is None:
                f = fascia(dati, (0, 5, 15, 40))
                c["scan", f, male] += 1
                c["scan male"] += male
                c["scan illeggibile"] += male and "[ILLEGIBLE]" in testo
                if male:
                    classi.add("scan")
                continue
            parole_pdf = len(" ".join([r.text for r in prova.lines] + [x.text for x in prova.cells]).split())
            parole = len(letto.flat.split())
            poco = parole_pdf < parole * 0.3
            c["poco testo", male] += poco
            if poco:
                if male:
                    classi.add("poco")
                    c["poco immagine"] += profilo.image_cover >= 0.5
                continue
            c["testo", male] += 1
            if not male:
                continue
            classi.add("testo")
            g = judge_page(n, profilo, prova, prova, testo, step=passo, model="m", prompt_version="v")
            tutto = "".join(_squash(x) for x in [r.text for r in prova.lines] + [x.text for x in prova.cells] + prova.header_footer)
            motivi = set()
            if g.omitted:
                motivi.add("saltati")
                c["n saltati", fascia(len(g.omitted), (0, 1, 3, 10))] += 1
                intero = largo(letto.flat)
                c["saltati uguali"] += all(largo(t) in intero for t in g.omitted)
                for t in g.omitted:
                    c["forma saltati", forma(t)] += 1
            for r in g.findings:
                tipo = r.kind.value
                if tipo == "token_not_in_proof":
                    presente = _squash(r.value) in tutto
                    tipo = "ripetuti" if presente else "inventati"
                    if not presente:
                        c["forma inventati", forma(r.value)] += 1
                motivi.add(tipo)
            c["insieme", " + ".join(sorted(motivi)) or "nessuno (ora passa)"] += 1
    c["documento", " + ".join(sorted(classi)) or "altro"] += 1
    return c


def scelta():
    pagine = s3().get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=RADICE + "reports/ej200/runs/")
    rapporti = sorted(o["Key"] for p in pagine for o in p.get("Contents", []) if o["Key"].endswith("/report.json"))
    ultimi, presenti = {}, set()
    for r in rapporti:
        esiti = json.loads(leggi(r))["outcomes"]
        presenti = {e["source"] for e in esiti}
        for e in esiti:
            if not e["skipped"] and not e["duplicate_of"] and e["doc_type"] in ("RN", "RI"):
                ultimi[e["source"]] = e
    import hashlib
    scelti = [e for s, e in ultimi.items() if s in presenti and e["status"] == "needs_review"]
    return sorted(scelti, key=lambda e: hashlib.md5(e["source"].encode()).hexdigest())


def prime(c, nome, quante):
    voci = sorted(((k[1], n) for k, n in c.items() if isinstance(k, tuple) and k[0] == nome), key=lambda v: -v[1])
    return voci[:quante]


def main():
    try:
        import ingestion.extractors.repair_verify  # noqa: F401
        docs = scelta()
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: aws sso login e rilancia.")
    c, errori, letti, fine = Counter(), Counter(), 0, time.time() + MINUTI * 60
    with Pool(min(6, os.cpu_count() or 2)) as gruppo:
        for r in gruppo.imap_unordered(esamina, docs):
            if "errore" in r:
                errori[r["errore"]] += 1
            else:
                letti += 1
                c.update(r)
            if (letti + sum(errori.values())) % 10 == 0:
                print(f"  {letti} su {len(docs)}...", end="\r", file=sys.stderr, flush=True)
            if time.time() > fine:
                break
        gruppo.terminate()
    print(f"\ndocumenti letti: {letti} su {len(docs)}, non letti: {dict(errori)}")
    print(f"pagine: {c['pagine']}, da rivedere: {c['male']} (vuote: {c['vuote']})")
    print("documenti per causa:", dict(prime(c, "documento", 9)))
    print(f"\n1 SCANSIONI: {c['scan male']} da rivedere, con [ILLEGIBLE]: {c['scan illeggibile']}")
    for f in ("0-0", "1-5", "6-15", "16-40", "oltre 40"):
        print(f"   dati nella pagina {f:9} da rivedere {c['scan', f, True]:5}  buone {c['scan', f, False]:5}")
    print(f"\n2 SCANSIONI CON POCO TESTO SOPRA: da rivedere {c['poco testo', True]}, buone {c['poco testo', False]}, con immagine grande {c['poco immagine']}")
    print(f"\n3 PAGINE CON TESTO: da rivedere {c['testo', True]}, buone {c['testo', False]}")
    for nome, n in prime(c, "insieme", 9):
        print(f"{n:6} {nome}")
    print("   dati saltati per pagina:", dict(prime(c, "n saltati", 5)), "| solo scritti in altro modo:", c["saltati uguali"])
    print("   forma dei saltati:  ", "  ".join(f"{f}={n}" for f, n in prime(c, "forma saltati", 14)))
    print("   forma degli inventati:", "  ".join(f"{f}={n}" for f, n in prime(c, "forma inventati", 14)))


if __name__ == "__main__":
    main()
'@ | Set-Content $f -Encoding utf8
    uv sync --frozen --no-dev --quiet 2>$null
    if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 python $f } else { uv run --frozen --no-dev python $f }
    Remove-Item $f; $env:PYTHONPATH = $prima; $env:CV_SECCHIO = $null; Pop-Location
  }
}
```

**Deve uscire:** `documenti letti: …`, poi tre gruppi: `1 SCANSIONI`, `2 SCANSIONI CON POCO TESTO SOPRA`, `3 PAGINE CON TESTO`. I valori
non si vedono: al loro posto c'è solo la forma, per esempio `99.9` o `AA99`.

**Mandami:** la foto di tutto quello che esce.

| Se vedi | Che cosa fai |
|---|---|
| `FERMO (…)` | rifai il punto 2 e riprova; se torna, manda la foto |
| `FERMO: non trovo …` o una scritta rossa | manda la foto a Claude |

---

## Passo 2: le foto del codice che manca

Con questi tre gruppi qui c'è tutto il codice del programma. Fai un gruppo alla volta, in quest'ordine.

| Gruppo | Che cos'è | Numeri da scrivere | Foto, circa |
|:-:|---|---|:-:|
| D | RDR, DR, schede, targhe, avvisi | `156-164, 166, 177-179, 184, 185, 203-205, 208-210, 217, 220, 221, 225` | 33 |
| E | l'indice della conoscenza | `189-200` | 21 |
| F | il giro di notte e le correzioni a mano | `155, 212-216, 226` | 21 |

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**.
2. Premi `Ctrl` e `B`: nasconde l'elenco delle cartelle a sinistra.
3. Incolla il **blocco delle foto**, in fondo a questa pagina. Se chiede le parole da nascondere, scrivile divise da `;` e premi Invio.
4. Quando chiede i **numeri dei file**, copia quelli del gruppo.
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
