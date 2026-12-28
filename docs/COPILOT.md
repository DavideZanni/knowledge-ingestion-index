# Lavorare sul PC aziendale: l'ingestion

**Tu** lanci i blocchi e mandi le foto; **Claude** corregge il codice qui e dice il passo dopo; **Copilot** sempre su **Ask**.
Un passo alla volta, nell'ordine.

## 1. Da fare

| | Che cosa | Blocco | Quando |
|:-:|---|:-:|---|
| 1 | Provare le correzioni sulle RN vere | 2.0 e 2.4 | **adesso** |
| 2 | Le foto di cinque file d'appoggio dei test | 2.5 | dopo il 1 |
| 3 | Portare le correzioni sul PC, in un ramo di prova | 2.1 | dopo il 2 |
| 4 | Salvarle nel repository aziendale | 2.2 | dopo il 3 |
| 5 | Tornare su `develop` | 2.3 | dopo il 4 |
| 6 | Rileggere le RN incomplete con il codice corretto | lo scrive Claude | dopo le foto del 1 e del 3; **costa**, decidi tu |

**Niente va in QA:** le correzioni stanno solo sul ramo `feature/ingestion-improvements`. Il rilascio parte da `develop`, e lì ci
vanno solo quando lo dici tu.

**1. Provare le correzioni** (0 $, circa 10 minuti). 2.0, poi 2.4. Rifà il controllo delle RN e RI incomplete due volte, com'è ora e
con le correzioni: così si vede quante pagine tornano a posto. Non cambia niente, né sul PC né su S3.
- **Deve uscire:** `documenti letti: …`, poi quattro gruppi: `1 LE CORREZIONI`, `2 DATI SALTATI`, `3 DATI INVENTATI`,
  `4 DATI RIPETUTI`. Se i documenti letti non sono tutti, va bene lo stesso.
- **Mandami:** la foto di tutto quello che esce. Sono solo conteggi.

**2. Le foto di cinque file d'appoggio.** Senza questi, qui non si provano i test delle RDR. 2.5; quando chiede numeri o nomi, incolla:
`fixtures/canary.py, fixtures/pdf_builder.py, integrazione/ingest_folder.py, integrazione/local_folder_ingestion.py, integrazione/test_file_ingestion_store.py`
- **Deve uscire:** il codice su due colonne. Se c'è `… non trovato`, va bene lo stesso.
- **Mandami:** tutte le foto. Deve vedersi anche l'ultima riga, `foto 1 di …`.

**3. Portare le correzioni sul PC.** Entra in `ingestion_v2` (primo blocco della parte 2), poi 2.1.
- **Deve uscire:** `Correzioni messe: …`, poi `... passed` e nessun `failed`.
- **Mandami:** la foto delle ultime righe.

**4. Salvarle.** 2.2, solo se nel 3 non c'è nessun `failed`.
- **Deve uscire:** `## feature/ingestion-improvements...origin/feature/ingestion-improvements`.
- **Mandami:** la foto delle ultime righe.

**5. Tornare su `develop`.** 2.3.
- **Deve uscire:** `Sei in ingestion_v2, ramo develop`. **Mandami:** questa riga.

**Quando Claude fa correzioni nuove** si rifanno sempre il 3, il 4 e il 5.

---

## 2. I blocchi (terminale di VS Code)

Ogni blocco si copia tutto, si incolla e si preme Invio.

**Entrare in `ingestion_v2`** (serve prima di 2.1, 2.2 e 2.3, se il terminale è nuovo):

```powershell
$c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
if ($c.Count -eq 1) { Set-Location $c[0].FullName; "Sei in ingestion_v2, ramo " + (git branch --show-current) } else { "FERMO: cartelle ingestion_v2 trovate: " + $c.Count }
```

- **Deve uscire:** `Sei in ingestion_v2, ramo develop`.

### 2.0 Accesso ad AWS

Si apre il browser: conferma e torna qui.

```powershell
aws sso login
```

- **Deve uscire:** `Successfully logged into Start URL: …`. Niente foto: c'è il link dell'azienda.

### 2.1 Aggiornare il codice sul PC

Va da solo sul ramo di prova (la prima volta lo crea, partendo da `develop`), mette le correzioni di Claude e lancia i test dei file
cambiati. Il resto del codice resta com'è.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"; $tmp = Join-Path ([IO.Path]::GetTempPath()) "ingestion-aggiornamento"; $qui = (Get-Location).ProviderPath
  if ((Split-Path -Leaf $qui) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2). Niente cambiato." }
  elseif ($sporchi = git status --short --untracked-files=no) { "FERMO: file cambiati e non salvati. Se sei sul ramo di prova, prima 2.2; se no foto a Claude. Niente cambiato:"; $sporchi } else {
    $da = git branch --show-current; $radice = git rev-parse --show-toplevel; $dentro = git rev-parse --show-prefix
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    git clone --quiet https://DavideZanni@github.com/DavideZanni/knowledge-ingestion-index.git $tmp
    $commit = @(if (Test-Path "$tmp/src") { git -C $tmp log --reverse --format=%H --grep="^miglioria:" })
    $toppe = @(foreach ($x in $commit) { $t = "$tmp/$x.patch"; git -C $tmp show --format= --binary "--output=$t" $x -- src prompts tests; $t })
    $file = @(foreach ($x in $commit) { git -C $tmp show --format= --name-only $x -- src prompts tests }) | Sort-Object -Unique
    git fetch --quiet origin; $rete = $LASTEXITCODE -eq 0
    if (-not $toppe -or -not $rete) { "FERMO: download non riuscito (foto a Claude). Niente cambiato." } else {
      if (git rev-parse --quiet --verify "refs/heads/$ramo") { git checkout --quiet $ramo } elseif (git rev-parse --quiet --verify "refs/remotes/origin/$ramo") { git checkout --quiet --track "origin/$ramo" } else { git checkout --quiet --no-track -b $ramo origin/develop }
      $ok = (git branch --show-current) -eq $ramo
      if ($ok) { git merge --quiet --no-edit origin/develop; $ok = $LASTEXITCODE -eq 0; if (-not $ok) { git merge --abort } }
      if ($ok) {
        foreach ($f in $file) { if (git ls-tree --name-only origin/develop -- $f) { git checkout --quiet origin/develop -- $f } else { git rm --quiet --force --ignore-unmatch -- $f } }
        git -C $radice apply --index --whitespace=nowarn "--directory=$dentro" @toppe; $ok = $LASTEXITCODE -eq 0
        if (-not $ok) { git reset --quiet --hard HEAD }
      }
      if (-not $ok) { git checkout --quiet $da; "FERMO: le correzioni non entrano nel codice del PC (foto a Claude). Niente cambiato, sei su " + (git branch --show-current) } else {
        "Correzioni messe: " + $toppe.Count + ", file: " + $file.Count + ", ramo " + (git branch --show-current)
        uv run --frozen --no-dev --with pytest==9.2.0 pytest -q tests/verify tests/readers/test_pdf.py tests/readers/test_visual_pdf.py tests/extractors/test_repair.py tests/test_documents.py tests/test_scansioni_con_firma.py
      }
    }
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
}
```

- **Deve uscire:** `Correzioni messe: 2, file: 6, ramo feature/ingestion-improvements`, poi `... passed`, nessun `failed`.

### 2.2 Salvare nel repository aziendale

Commit e push, solo sul ramo di prova. Il messaggio del commit lo scrive Claude ogni volta: dice che cosa cambia.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2" -or (git branch --show-current) -ne $ramo) { "FERMO: non sei in ingestion_v2 sul ramo $ramo (prima 2.1). Niente salvato." } else {
    git status --short --untracked-files=no
    git commit --quiet -m "RN e RI: codici spezzati a fine riga riconosciuti, scansioni con una firma digitale lette due volte"
    $dentro = git rev-parse --show-prefix
    $fuori = git diff --name-only origin/develop...HEAD | Where-Object { $_ -notmatch ("^" + [regex]::Escape($dentro) + "(src|prompts|tests)/") }
    if ($fuori) { "FERMO: ci sono file fuori da src, prompts e tests. Niente push:"; $fuori } else { git push --quiet -u origin $ramo; git log --oneline -1; git status -sb | Select-Object -First 1 }
  }
}
```

- **Deve uscire:** righe `M` e `A` solo in `src`, `prompts` e `tests`, poi `## feature/ingestion-improvements...origin/feature/ingestion-improvements`
  senza `[ahead ...]`. `nothing to commit` va bene.

### 2.3 Tornare su `develop`

```powershell
if ($true) {
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2)." }
  elseif ($sporchi = git status --short --untracked-files=no) { "FERMO: file cambiati e non salvati (prima 2.2). Niente cambiato:"; $sporchi } else { git checkout --quiet develop; "Sei in ingestion_v2, ramo " + (git branch --show-current) }
}
```

- **Deve uscire:** `Sei in ingestion_v2, ramo develop`. Le correzioni non si perdono: restano sul loro ramo.

### 2.4 Provare le correzioni sulle RN vere

Va lanciato con `ingestion_v2` su `develop`. Le correzioni stanno solo dentro il blocco. Si ferma da solo dopo circa 10 minuti.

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

### 2.5 Le foto del codice

Va lanciato con `ingestion_v2` su `develop`, senza `git pull` prima: se no i numeri dei file cambiano.

1. Clicca nel terminale. Tasto destro sulla sua barra in alto, **Maximize Panel Size**. Poi `Ctrl` e `B`.
2. Incolla il blocco. Se chiede le parole da nascondere, scrivile divise da `;`. Poi scrivi i numeri o i nomi del passo.
3. Una foto per ogni schermata. Invio = avanti, `b` = indietro, `q` = fine.

**Prima di ogni foto guarda lo schermo.** Se vedi una password, il bucket, l'azienda o il nome di una persona, non farla: `q`, poi
`Remove-Item Env:CV_NASCONDI`, incolla di nuovo il blocco e aggiungi quella parola. Email, account e il tuo utente li nasconde da solo.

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
    $scelta = (Read-Host "Numeri o nomi dei file, divisi da una virgola (solo Invio = la mappa)").Trim()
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
        if ($pezzo -match '^\d+(-\d+)?$') { $a, $b = $pezzo -split '-'; if (-not $b) { $b = $a }; [int]$a..[int]$b }
        else { $trovati = @(1..$file.Count | Where-Object { ("/" + $file[$_ - 1]).EndsWith("/" + $pezzo) }); if ($trovati) { $trovati } else { $schermo.Add("=== $pezzo non trovato") } }
      }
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

---

## 3. Se qualcosa non va

| Cosa vedi | Cosa fare |
|---|---|
| `Token has expired`, `SSO session`, `FERMO (…)` nel 2.4 | 2.0, poi rilancia; se resta, foto a Claude |
| nelle foto una colonna sola, o il testo troppo piccolo | `q`, poi `Ctrl` e `-` (o `Ctrl` e `+`), e incolla di nuovo il blocco |
| `FERMO: …`, `failed`, scritte rosse, push rifiutato | foto a Claude; mai `--force` |
