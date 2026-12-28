# L'ingestion: che cosa fare sul PC aziendale

Sul PC non cambia niente: si guarda e basta.

**Fatto:** il codice del programma e i primi test sono copiati, identici al PC. Nessuna foto da rifare. Trovata una
parte dei motivi per cui le RN sono bocciate: i primi tre difetti sono corretti qui, non ancora sul PC.

| Passo | Che cosa fai | Quando |
|:-:|---|---|
| 1 | Provare le correzioni sulle RN vere | **adesso** |
| 2 | Le foto degli ultimi test | dopo il passo 1 |

Fino alla fine **non aggiornare** `ingestion_v2` (niente `git pull`): i numeri dei file cambierebbero.

---

## Passo 1: provare le correzioni sulle RN vere

Il blocco rifà il controllo delle RN e delle RI incomplete due volte: com'è ora e con le correzioni. Così si vede quante pagine tornano a
posto **prima** di cambiare il codice. Le correzioni stanno solo dentro il blocco.

Non chiama il modello, non costa, non cambia niente su S3 e non salva documenti sul PC. Si ferma da solo dopo circa 10 minuti: se i
documenti letti non sono tutti, va bene lo stesso.

1. Apri un terminale nuovo in VS Code.
2. Incolla `aws sso login`, premi Invio e conferma nel browser.
3. Copia tutto il blocco qui sotto, incollalo e premi Invio.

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
PAROLE = "DATE DATA DATUM ISSUE ISSUED REV PAGE SHEET SEITE PRINTED PRINT SIGNED PREPARED CHECKED APPROVED VALID COPY UNCONTROLLED EXPORT NAME".split()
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


def quante(n, su):
    return "solo qui" if n <= 1 else "meta' o meno" if n <= su / 2 else "oltre meta'"


def trattino(testo):
    testo = re.sub(r"(?<=[a-z])[\ufffe\x02](?=[a-z])", "", testo)
    return re.sub(r"[\ufffe\x02]", "-", testo)


def spezzati(testi):
    righe, trovati = [t.split() for t in testi], []
    for i, parole in enumerate(righe):
        codice, k = parole[-1] if parole else "", i + 1
        while len(codice) > 1 and codice[-1] in "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212" and k < len(righe) and righe[k]:
            codice += righe[k][0]
            k = k + 1 if len(righe[k]) == 1 else len(righe)
        if parole and codice != parole[-1] and re.search(r"\d", codice):
            trovati.append((i, codice.strip(".,;:()[]")))
    return trovati


def esamina(esito):
    try:
        return _esamina(esito)
    except Exception as errore:
        return {"errore": type(errore).__name__}


def _esamina(esito):
    from ingestion.extractors.repair_verify import _proof_texts, _squash, judge_page, parse_markdown
    from ingestion.models import StepVersion
    from ingestion.readers.cross_check import normalize_token
    from ingestion.readers.pdf import PdfReader
    from ingestion.verify import evidence

    originale = evidence._collect_alt_tokens

    def nuovi(prova):
        trovati = originale(prova)
        for i, codice in spezzati([r.text for r in prova.lines]):
            trovati.append(evidence.ProofToken(raw=codice, key=normalize_token(codice), bbox=prova.lines[i].bbox,
                                               cell=None, line_unit=("line", i), pdfium=True))
        for x in prova.cells:
            for _, codice in spezzati(x.text.split("\n")):
                trovati.append(evidence.ProofToken(raw=codice, key=normalize_token(codice), bbox=x.bbox, cell=None))
        return trovati

    nome = esito["bundle"].split("/")[-1]
    estratto = json.loads(leggi(RADICE + esito["bundle"] + "/" + nome + ".json"))["extraction"]
    testi = {int(k): v for k, v in estratto["page_markdown"].items()}
    passo = StepVersion(name="conto", version="1")
    c, male = Counter(), Counter()

    def giudica(n, profilo, prova, testo):
        g = judge_page(n, profilo, prova, prova, testo, step=passo, model="m", prompt_version="v")
        return g, g.result.outcome.value == "needs_review"

    with PdfReader().open(leggi(esito["source"])) as pdf:
        profili = {p.page_number: p for p in pdf.analyze_pages()}
        prove = {n: pdf.read_native(n) for n, p in profili.items() if p.has_text}
        pagine_con = Counter()
        for prova in prove.values():
            righe = [r.text for r in prova.lines] + [x.text for x in prova.cells] + prova.header_footer
            pagine_con.update({_squash(t) for r in righe for t in evidence.extract_candidates(trattino(r))})
        for pagina in estratto["pages"]:
            n, bocciata = pagina["page_number"], pagina["outcome"] in ("needs_review", "failed")
            testo, profilo, prova = testi.get(n) or "", profili.get(n), prove.get(n)
            if not bocciata:
                continue
            c["bocciate"] += 1
            if profilo is None or not testo.strip() or prova is None or not (prova.lines or prova.cells):
                male["prima"] += 1; male["corretta"] += 1; male["ripetuti"] += 1
                c["scan o vuote"] += 1
                continue
            propri, _ = _proof_texts(prova, profilo)
            if profilo.image_cover >= 0.5 and sum(not x.isspace() for t in propri for x in t) < 50:
                c["scan con firma"] += 1
                male["prima"] += 1; male["corretta"] += 1; male["ripetuti"] += 1
                continue
            c["con testo"] += 1
            evidence._collect_alt_tokens = originale
            prima = giudica(n, profilo, prova, testo)[1]
            nuova = prova.model_copy(update={
                "lines": [r.model_copy(update={"text": trattino(r.text)}) for r in prova.lines],
                "header_footer": [trattino(r) for r in prova.header_footer]})
            evidence._collect_alt_tokens = nuovi
            g, ancora = giudica(n, profilo, nuova, testo)
            evidence._collect_alt_tokens = originale
            c["male prima"] += prima
            c["male corretta"] += ancora
            male["prima"] += prima
            male["corretta"] += ancora
            restano = [t for t in g.omitted if pagine_con[_squash(t)] <= len(prove) / 2 or len(prove) < 3]
            ultima = ancora and bool(restano or g.findings)
            c["male ripetuti"] += ultima
            male["ripetuti"] += ultima
            if not ancora:
                continue
            alta = pdf._height(n)
            for t in g.omitted:
                f, chiave = forma(t), _squash(t)
                tipo = "date" if re.fullmatch(r"9{1,2}[/.\-]9{1,2}[/.\-](99){1,2}", f) else "x/y" if re.fullmatch(r"9+/9+", f) else "altri"
                c["saltati", tipo] += 1
                c["pagine " + tipo, "meno di 3 pagine" if len(prove) < 3 else quante(pagine_con[chiave], len(prove))] += 1
                riga = next((r for r in nuova.lines if chiave in _squash(r.text)), None)
                if riga is None:
                    c["dove " + tipo, "cella"] += 1
                    continue
                c["dove " + tipo, f"{min(9, int(riga.bbox.top / alta * 10))}0%" if riga.bbox else "?"] += 1
                if tipo == "date":
                    resto = riga.text.replace(t, "")
                    c["riga date", "sola" if not re.search(r"\w", resto) else f"con {min(len(resto.split()), 9)} parole"] += 1
                    for p in set(re.findall(r"[A-Z]+", resto.upper())) & set(PAROLE):
                        c["parola", p] += 1
            tutto = "".join(_squash(x) for x in [r.text for r in nuova.lines] + [x.text for x in nuova.cells] + nuova.header_footer)
            letto = parse_markdown(n, testo, step=passo, model="m", prompt_version="v")
            titoli = {_squash(r.strip("# *").split()[0]) for r in testo.splitlines() if r.lstrip().startswith("#") and r.strip("# *").split()}
            inizi = {_squash(r.split()[0]) for r in letto.body_lines if r.split()}
            celle = "|".join(_squash(x.text) for x in letto.check.cells)
            barrato = "".join(_squash(x.text) for x in nuova.deleted_text)
            altro, contati = None, 0
            for r in g.findings:
                v = _squash(r.value or "")
                if r.kind.value != "token_not_in_proof":
                    c["altri motivi", r.kind.value] += 1
                    continue
                presente = v in tutto
                gruppo = "ripetuti" if presente else "inventati"
                tipo = "codici" if len(v) >= 9 else "numeri"
                c[gruppo, tipo] += 1
                posto = "titolo" if v in titoli else "inizio riga" if v in inizi else "tabella" if v in celle else "testo"
                c["posto " + gruppo + " " + tipo, posto] += 1
                if presente:
                    continue
                contati += 1
                if altro is None:
                    with pdf._plumber_page(n) as foglio:
                        altro = _squash(foglio.extract_text() or "")
                meta = len(v) // 2
                c["perche " + tipo, "barrato" if v in barrato else "in pdfplumber" if v in altro
                  else "in un'altra pagina" if pagine_con[v] else "meta' c'e'" if tipo == "codici" and (v[:meta] in tutto or v[meta:] in tutto)
                  else "non c'e'"] += 1
            if contati:
                c["inventati per pagina", "1" if contati == 1 else "2-5" if contati < 6 else "6-20" if contati < 21 else "oltre 20"] += 1
                c["pagine inventati", "immagine " + ("grande" if profilo.image_cover >= 0.5 else "media" if profilo.image_cover >= 0.1 else "piccola") + ", caratteri " + profilo.glyph_health.value] += 1
    for quale in ("prima", "corretta", "ripetuti"):
        c["documenti a posto", quale] += male[quale] == 0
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


def voci(c, nome, quante_voci=8):
    trovate = sorted(((k[1], n) for k, n in c.items() if isinstance(k, tuple) and k[0] == nome), key=lambda v: -v[1])
    return "  ".join(f"{k}={n}" for k, n in trovate[:quante_voci]) or "nessuno"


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
    print(f"pagine bocciate: {c['bocciate']} = scansioni {c['scan o vuote']}, scansioni con firma {c['scan con firma']}, con testo {c['con testo']}")
    print("\n1 LE CORREZIONI, sulle pagine con testo")
    print(f"   bocciate com'e' ora {c['male prima']}, con i codici a capo corretti {c['male corretta']}, e senza i dati ripetuti {c['male ripetuti']}")
    print("   documenti che tornano a posto:", voci(c, "documenti a posto"))
    print("\n2 DATI SALTATI:", voci(c, "saltati"))
    for tipo in ("date", "x/y", "altri"):
        print(f"   {tipo}: su quante pagine del documento: {voci(c, 'pagine ' + tipo)}")
        print(f"   {tipo}: altezza nella pagina: {voci(c, 'dove ' + tipo, 11)}")
    print("   riga delle date:", voci(c, "riga date", 10))
    print("   parole vicine:", voci(c, "parola", 12))
    print("\n3 DATI INVENTATI:", voci(c, "inventati"), "| per pagina:", voci(c, "inventati per pagina"))
    for tipo in ("numeri", "codici"):
        print(f"   {tipo}: posto: {voci(c, 'posto inventati ' + tipo)} | perche': {voci(c, 'perche ' + tipo)}")
    print("   pagine:", voci(c, "pagine inventati", 6))
    print("\n4 DATI RIPETUTI:", voci(c, "ripetuti"), "| posto numeri:", voci(c, "posto ripetuti numeri"), "| posto codici:", voci(c, "posto ripetuti codici"))
    print("   altri motivi:", voci(c, "altri motivi"))


if __name__ == "__main__":
    main()
'@ | Set-Content $f -Encoding utf8
    uv sync --frozen --no-dev --quiet 2>$null
    if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 python $f } else { uv run --frozen --no-dev python $f }
    Remove-Item $f; $env:PYTHONPATH = $prima; $env:CV_SECCHIO = $null; Pop-Location
  }
}
```

**Deve uscire:** `documenti letti: …`, poi quattro gruppi: `1 LE CORREZIONI`, `2 DATI SALTATI`, `3 DATI INVENTATI`, `4 DATI RIPETUTI`.
Ci sono solo conteggi: i valori dei documenti non si vedono.

**Mandami:** la foto di tutto quello che esce.

| Se vedi | Che cosa fai |
|---|---|
| `FERMO (…)` | rifai il punto 2 e riprova; se torna, manda la foto |
| `FERMO: non trovo …` o una scritta rossa | manda la foto a Claude |

---

## Passo 2: le foto degli ultimi test

I test controllano che una modifica non rompa quello che già funziona. Mancano questi quattro: circa 16 foto.

Numeri da scrivere:

```text
275, 300, 331, 333
```

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**.
2. Premi `Ctrl` e `B`: nasconde l'elenco delle cartelle a sinistra.
3. Incolla il **blocco delle foto**, in fondo a questa pagina. Se chiede le parole da nascondere, scrivile divise da `;` e premi Invio.
4. Quando chiede i **numeri dei file**, copia quelli qui sopra.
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
