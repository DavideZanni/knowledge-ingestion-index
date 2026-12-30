# Lavorare sul PC aziendale: l'ingestion

**Tu** lanci i blocchi e mandi le foto; **Claude** corregge il codice qui e dice il passo dopo; **Copilot** sempre su **Ask**.
Un passo alla volta, dall'alto in basso. L'ordine tra i due progetti è all'inizio del `COPILOT.md` di `cycle-validation-v2`.

## 1. Da fare

| | Che cosa | Blocco | Quando | Costo |
|:-:|---|:-:|---|:-:|
| 1 | Portare le correzioni sul PC: la testata del foglio non boccia più la pagina | 2.1 | **adesso, per primo** (circa 2 minuti) | 0 $ |
| 2 | Confrontare prima e dopo sulle RN vere: pagine bocciate da 1.213 a 403 | 2.4 | ✅ fatto il 30-12 | 0 $ |
| 3 | Le foto del programma dei grafici e di cinque file d'appoggio dei test | 2.5 | dopo l'1, anche insieme al 4 | 0 $ |
| 4 | Quante pagine «da guardare» restano con la correzione, e chi ha ragione su quelle solo immagine | 2.8 Blocchi 3 e 4 | dopo l'1 (circa 3 minuti) | circa 1 $ |
| 5 | Rifare i grafici: così passa anche l'ultimo test | lo scrive Claude | dopo le foto del 3 | 0 $ |
| 6 | Salvare tutto nel repository aziendale | 2.2 | quando Claude dice che 1, 2, 4 e 5 vanno bene | 0 $ |
| 7 | S3 in ordine, con calma: una cartella ordinata per tipo e documento, riempita quando lanci l'ingestion | si decide insieme | quando c'è tempo | 0 $ |
| 8 | Il rapporto con i grafici: qualità, tempi e costi rispetto a prima | lo scrive Claude | quando i numeri sono definitivi | 0 $ |
| 9 | La grande ingestion, di giorno e lanciata da te | lo scrive Claude | dopo il 6 e il 7, decidi tu | **si paga**, lo dice il 4 |
| 10 | Tornare su `develop` | 2.3 | dopo il 6 | 0 $ |
| 11 | Cancellare un ramo vecchio su GitHub | – | quando vuoi | – |

**Niente va in QA:** le correzioni stanno solo sul ramo `feature/ingestion-improvements`. Il rilascio parte da `develop`, e lì ci
vanno solo quando lo dici tu. **Niente parte da solo:** nessun orario e nessun lavoro automatico.

**Due terminali insieme.** Il 2.5 e il 2.8 Blocchi 3 e 4 si possono lanciare insieme: leggono soltanto. Gli altri blocchi uno alla
volta. **Prima si finisce l'ingestion, poi si passa a `cycle-validation-v2`** (deciso il 30-12).

**1. Portare le correzioni sul PC.** Entra in `ingestion_v2` (primo blocco della parte 2), poi 2.1. Lancia tutti i test del PC, più di uno alla volta.
Le correzioni di prima si sostituiscono da sole, e i file che non servono più si tolgono da soli.
- **Deve uscire:** `Correzioni messe: …`, poi **un solo** `FAILED`, `test_experiment_layout`: manca un grafico, non dipende dalle correzioni.
  Esce due volte: i test che non passano si riprovano da soli, e vale l'ultima riga.
- **Mandami:** la foto da `Correzioni messe` fino in fondo.

**2. Confrontare prima e dopo:** fatto. Non va rifatto: la prova del 4 rilegge i documenti davvero e dice di più.

**3. Le foto.** Entra in `ingestion_v2` (primo blocco della parte 2) e incolla questa riga: dice al blocco quali file mostrare.

```powershell
$cosa = "esperimenti/genera_grafici_sintesi.py, fixtures/canary.py, fixtures/pdf_builder.py, integrazione/ingest_folder.py, integrazione/local_folder_ingestion.py, integrazione/test_file_ingestion_store.py"
```

Poi, nello stesso terminale, il blocco 2.5: non chiede più i nomi dei file. Le foto dell'elenco dei file sono già arrivate, non servono più.
- **A che cosa servono:** il primo file dice come si rifanno i grafici; gli altri cinque servono per provare qui i test delle RDR.
- **Deve uscire:** il codice, con `=== 131 …genera_grafici_sintesi.py` in alto (il numero può cambiare). Se c'è `… non trovato`, va bene lo stesso.
- **Mandami:** tutte le foto. Deve vedersi anche l'ultima riga, `foto 1 di …`.

**4. Le pagine da guardare.** Nella prova del 30-12 (60 documenti, 0 errori) le pagine da guardare sono 107 su 365, tutte RN e RI. In 42 l'unico
motivo era la testata del foglio ricopiata nel testo: corretto. In 28, che sono solo un'immagine, le due letture non dicono lo stesso.
Lancia il 2.8 Blocco 3 (0 $), poi il Blocco 4 (circa 1 $): il 4 rilegge solo quelle pagine con Haiku e con Sonnet, e dice chi conferma.
- **Deve uscire:** `Con il codice di adesso ne restano …`, i motivi e, dal Blocco 4, due righe `conferma … pagine su …`.
- **Mandami:** la foto dell'uscita del Blocco 4: contiene anche quella del 3.

**5. Rifare i grafici.** Il blocco lo scrive Claude quando ha visto il programma. Oggi git li esclude di proposito (`eval/.gitignore`): per far
passare il test anche nel rilascio, le immagini vanno aggiunte al repository.

**6. Salvare.** 2.2, solo quando Claude dice che va bene.
- **Deve uscire:** `## feature/ingestion-improvements...origin/feature/ingestion-improvements`.
- **Mandami:** la foto delle ultime righe.

**7. S3, con calma.** L'idea: quando lanci l'ingestion, per prima cosa i documenti nuovi finiscono in una cartella ordinata per tipo e documento,
e da lì si leggono. Prima di scrivere il codice si decide insieme come è fatta (proposta e domande in `MEMORIA.md`, «S3 in ordine»). L'elenco di
che cosa c'è oggi è il 2.7, in sola lettura.

**8. Il rapporto con i grafici.** Pochi grafici semplici in `docs/`: pagine buone prima e dopo, numeri ritrovati, costo e tempo per tipo di documento.
Ogni prova salva i suoi conteggi in `prove/<data>/numeri.json`, senza nomi: i grafici si fanno da lì.

**9. La grande ingestion.** Rilegge una volta sola tutti i documenti già letti, che oggi hanno ancora i difetti di prima: prima 20, poi il resto. La
lanci tu, di giorno. **Prima di cominciare:** dimmi il modello, dopo aver visto il 4, e quanto si può spendere al massimo.

**10. Tornare su `develop`.** 2.3.
- **Deve uscire:** `Sei in ingestion_v2, ramo develop`. **Mandami:** questa riga.

**11. Cancellare il ramo vecchio.** Dal browser, sul GitHub personale: <https://github.com/DavideZanni/knowledge-ingestion-index/branches>.
Premi il cestino accanto a `pulizia-codice`: il suo contenuto è già tutto in `main`.
- **Non toccare** `main`, né i rami del repository aziendale: `develop`, `feature/ingestion-improvements`.
- **Deve uscire:** resta solo `main`. **Mandami:** «ramo cancellato».

**Quando Claude fa correzioni nuove** si rifanno sempre il 1 e il 6.

---

## 2. I blocchi (terminale di VS Code)

Ogni blocco si copia tutto, si incolla e si preme Invio.

**Entrare in `ingestion_v2`** (serve prima di 2.1, 2.2 e 2.3, se il terminale è nuovo):

```powershell
$c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
function prompt { "PS " + (Split-Path -Leaf (Get-Location).ProviderPath) + "> " }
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

Va da solo sul ramo di prova (la prima volta lo crea, partendo da `develop`), mette le correzioni di Claude, toglie i file che non servono più
e lancia tutti i test. Il resto del codice resta com'è. La prima volta scarica anche le librerie dei test.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"; $tmp = Join-Path ([IO.Path]::GetTempPath()) "ingestion-aggiornamento"; $qui = (Get-Location).ProviderPath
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
    $soli = "$tmp/strumenti/test-del-pc.patch"; if ($toppe -and (Test-Path $soli)) { $toppe += $soli; $file += @(Select-String -LiteralPath $soli -Pattern '^\+\+\+ b/(.+)$' | ForEach-Object { $_.Matches[0].Groups[1].Value }) }
    $via_file = @(if (Test-Path "$tmp/strumenti/da-togliere-sul-pc.txt") { Get-Content "$tmp/strumenti/da-togliere-sul-pc.txt" | Where-Object { $_ } })
    $rete = @(Receive-Job $rete -Wait -AutoRemoveJob)[-1]
    if (-not $toppe -or -not $rete) { "FERMO: download non riuscito (foto a Claude). Niente cambiato." } else {
      if (git rev-parse --quiet --verify "refs/heads/$ramo") { git checkout --quiet $ramo } elseif (git rev-parse --quiet --verify "refs/remotes/origin/$ramo") { git checkout --quiet --track "origin/$ramo" } else { git checkout --quiet --no-track -b $ramo origin/develop }
      $ok = (git branch --show-current) -eq $ramo
      if ($ok) { git merge --quiet --no-edit origin/develop; $ok = $LASTEXITCODE -eq 0; if (-not $ok) { git merge --abort } }
      if ($ok) {
        $vecchi = @(git ls-tree -r --name-only origin/develop -- $file); $nuovi = @($file | Where-Object { $_ -notin $vecchi })
        if ($vecchi) { git checkout --quiet origin/develop -- $vecchi }; if ($nuovi) { git rm --quiet --force --ignore-unmatch -- $nuovi }
        foreach ($t in $toppe) {
          git -C $radice apply --index --unidiff-zero --whitespace=nowarn "--directory=$dentro" $t 2>$null; $ok = $LASTEXITCODE -eq 0
          if (-not $ok) { git -C $radice apply --index --unidiff-zero --ignore-whitespace --whitespace=nowarn "--directory=$dentro" $t; $ok = $LASTEXITCODE -eq 0 }
          if (-not $ok) { break }
        }
        if ($ok) { $tolti = @(git ls-files -- $via_file); foreach ($f in $via_file) { git rm -r --quiet --force --ignore-unmatch -- $f } }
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
        $insieme = [Math]::Max(2, [Math]::Min(8, [Environment]::ProcessorCount - 1)); "Test, $insieme alla volta:"
        uv @prove -n $insieme --dist loadfile tests | ForEach-Object $pulisci
        if ($LASTEXITCODE) { "Quelli non passati, di nuovo uno alla volta:"; uv @prove --lf -rfE tests | ForEach-Object $pulisci }
      }
    }
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
}
```

- **Deve uscire:** `Correzioni messe: 43, file: 109, ramo feature/ingestion-improvements`, `La notte: tolte 4 celle dal notebook, ne restano 15, 2 righe da .gitignore`,
  poi i test. Al posto del percorso si vede `…`.

### 2.2 Salvare nel repository aziendale

Commit e push, solo sul ramo di prova. Il messaggio del commit lo scrive Claude ogni volta: dice che cosa cambia.

```powershell
if ($true) {
  $ramo = "feature/ingestion-improvements"
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2" -or (git branch --show-current) -ne $ramo) { "FERMO: non sei in ingestion_v2 sul ramo $ramo (prima 2.1). Niente salvato." } else {
    git status --short --untracked-files=no
    git commit --quiet -m "Ingestion: un guasto non toglie i risultati buoni, giro delle sole RDR, più documenti insieme, controllo dei numeri più preciso, ritorno a un indice di prima, disegni con un comando a parte, tolto il giro di notte anche dal notebook, piccole prove in una cartella a parte, test aggiornati alle frasi nuove, rapporti e documenti più chiari, guasti del modello e stato dei documenti trattati in un modo solo, una linea obliqua o una pagina rotta non fanno più perdere il documento, la testata del foglio ricopiata si toglie e non boccia la pagina"
    $dentro = git rev-parse --show-prefix
    $fuori = git diff --name-only origin/develop...HEAD | Where-Object { $_ -notmatch ("^" + [regex]::Escape($dentro) + "((src|prompts|tests)/|(notte\.py|avvio_sagemaker\.ipynb|\.gitignore)$)") }
    if ($fuori) { "FERMO: ci sono file che non dovevano cambiare. Niente push:"; $fuori } else { git push --quiet -u origin $ramo; git log --oneline -1; git status -sb | Select-Object -First 1 }
  }
}
```

- **Deve uscire:** righe `M`, `A` e `D` solo in `src`, `prompts`, `tests`, `notte.py`, `avvio_sagemaker.ipynb` e `.gitignore`, poi `## feature/ingestion-improvements...origin/feature/ingestion-improvements`
  senza `[ahead ...]`. `nothing to commit` va bene.

### 2.3 Tornare su `develop`

```powershell
if ($true) {
  if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2)." }
  elseif ($sporchi = git status --short --untracked-files=no) { "FERMO: file cambiati e non salvati (prima 2.2). Niente cambiato:"; $sporchi } else { git checkout --quiet develop; "Sei in ingestion_v2, ramo " + (git branch --show-current) }
}
```

- **Deve uscire:** `Sei in ingestion_v2, ramo develop`. Le correzioni non si perdono: restano sul loro ramo.

### 2.4 Confrontare prima e dopo sulle RN vere

Va lanciato dopo 2.1, con `ingestion_v2` sul ramo di prova. Si ferma da solo dopo circa 10 minuti.

```powershell
if ($true) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  elseif ((git -C $i[0].FullName branch --show-current) -ne "feature/ingestion-improvements") { "FERMO: ingestion_v2 non è sul ramo di prova (prima 2.1)." } else {
    Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
    $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim()
    $t = Join-Path ([IO.Path]::GetTempPath()) "conto-ingestion"; Remove-Item -Recurse -Force $t -ErrorAction SilentlyContinue; New-Item -ItemType Directory $t | Out-Null
    git archive --format=zip "--output=$t/prima.zip" origin/develop src prompts; Expand-Archive "$t/prima.zip" "$t/prima"
    $dopo = Join-Path $i[0].FullName "src"; $f = "$t/conto.py"
    @'
import hashlib, json, logging, os, re, subprocess, sys, tempfile, time
from collections import Counter
from multiprocessing import Pool

MINUTI, RADICE, DOVE = 10, "Manufacturing AI/ingestion-v2-test-qa-output/", os.environ["CV_SECCHIO"]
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
    return re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", valore or "")))[:14]


def esamina(esito):
    logging.disable(logging.CRITICAL)
    try:
        return esito["source"], _esamina(esito)
    except Exception as errore:
        return esito["source"], type(errore).__name__


def _esamina(esito):
    from ingestion.extractors import repair_verify as v
    from ingestion.models import StepVersion
    from ingestion.readers.pdf import PdfReader

    nome = esito["bundle"].split("/")[-1]
    testi = json.loads(leggi(RADICE + esito["bundle"] + "/" + nome + ".json"))["extraction"]["page_markdown"]
    passo, pagine = StepVersion(name="conto", version="1"), {}
    with PdfReader().open(leggi(esito["source"])) as pdf:
        fogli = [(p, pdf.read_native(p.page_number) if p.has_text else None) for p in pdf.analyze_pages()]
        altro = {"frame": v.page_frame([t for _, t in fogli])} if hasattr(v, "page_frame") else {}
        for p, prova in fogli:
            testo = testi.get(str(p.page_number)) or ""
            poche = prova is None or sum(not x.isspace() for r in prova.lines for x in r.text) < 50 and p.image_cover >= 0.5
            if poche or not testo.strip():
                continue
            g = v.judge_page(p.page_number, p, prova, prova, testo, step=passo, model="m", prompt_version="v", **altro)
            motivi = [["saltato", forma(t)] for t in g.omitted] + [[r.kind.value, forma(r.value)] for r in g.findings]
            solo_testata = not prova.lines and not prova.cells
            pagine[p.page_number] = [g.result.outcome.value == "needs_review" and not solo_testata, motivi, solo_testata]
    return pagine


def scelta():
    pagine = s3().get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=RADICE + "reports/ej200/runs/")
    rapporti = sorted(o["Key"] for p in pagine for o in p.get("Contents", []) if o["Key"].endswith("/report.json"))
    ultimi, presenti = {}, set()
    for r in rapporti:
        esiti = json.loads(leggi(r))["outcomes"]
        presenti = {e["source"] for e in esiti}
        ultimi.update({e["source"]: e for e in esiti if not e["skipped"] and not e["duplicate_of"]
                       and e["doc_type"] in ("RN", "RI") and e["json"] == "complete"})
    return sorted((e for s, e in ultimi.items() if s in presenti), key=lambda e: hashlib.md5(e["source"].encode()).hexdigest())


def giudica(elenco, uscita):
    docs, fine = json.load(open(elenco, encoding="utf-8")), time.time() + MINUTI * 60
    with Pool(max(1, min(8, (os.cpu_count() or 2) // 2))) as gruppo, open(uscita, "w", encoding="utf-8") as f:
        for n, r in enumerate(gruppo.imap(esamina, docs), 1):
            f.write(json.dumps(r) + "\n")
            print(f"  {n} su {len(docs)}...", end="\r", file=sys.stderr, flush=True)
            if time.time() > fine:
                break
        gruppo.terminate()


def voci(c, quante=8):
    return "  ".join(f"{k}={n}" for k, n in c.most_common(quante)) or "nessuno"


def main(vecchio, nuovo):
    try:
        docs = scelta()
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: aws sso login e rilancia.")
    with tempfile.TemporaryDirectory() as t:
        elenco = os.path.join(t, "elenco.json")
        json.dump(docs, open(elenco, "w", encoding="utf-8"))
        usciti = [os.path.join(t, n) for n in ("prima", "dopo")]
        lavori = [subprocess.Popen([sys.executable, __file__, "giudica", elenco, u], env={**os.environ, "PYTHONPATH": src})
                  for u, src in zip(usciti, (vecchio, nuovo))]
        if any([x.wait() for x in lavori]):
            sys.exit("FERMO: uno dei due controlli si e' fermato (foto a Claude).")
        prima, dopo = ({a: b for a, b in map(json.loads, open(u, encoding="utf-8"))} for u in usciti)
    errori = Counter(str(x) for d in (prima, dopo) for x in d.values() if isinstance(x, str))
    insieme = [s for s in prima if isinstance(prima[s], dict) and isinstance(dopo.get(s), dict)]
    c, tornate, nuove, restano, forme, resto = (Counter() for _ in range(6))
    for s in insieme:
        a, b = prima[s], dopo[s]
        c["doc prima"] += not any(x[0] for x in a.values())
        c["doc dopo"] += not any(x[0] for x in b.values())
        for n in a.keys() & b.keys():
            c["pagine"] += 1
            c["prima"] += a[n][0]
            c["dopo"] += b[n][0]
            c["testata"] += b[n][2]
            tipi = {m for m, _ in (a if a[n][0] and not b[n][0] else b)[n][1]}
            if a[n][0] and not b[n][0]:
                c["tornate"] += 1
                tornate.update(tipi)
            elif b[n][0]:
                (restano if a[n][0] else nuove).update(tipi)
                if not a[n][0]:
                    c["nuove"] += 1
                    forme.update(f for _, f in b[n][1])
                else:
                    c["restano"] += 1
                    c["uno solo"] += len(b[n][1]) == 1
                    resto.update({m[:7] + " " + f for m, f in b[n][1]})
    print(f"\ndocumenti confrontati: {len(insieme)} su {len(docs)}, non letti: {dict(errori)}")
    print(f"pagine con testo: {c['pagine']}, di cui con la sola testata: {c['testata']} (le controlla la seconda lettura: qui non contano)")
    print(f"bocciate PRIMA: {c['prima']}   DOPO: {c['dopo']}")
    print(f"documenti senza pagine bocciate PRIMA: {c['doc prima']}   DOPO: {c['doc dopo']}")
    print(f"\ntornano a posto: {c['tornate']} | motivo di prima: {voci(tornate)}")
    print(f"bocciate solo ora: {c['nuove']} | motivo: {voci(nuove)}")
    print(f"   forma dei valori: {voci(forme, 12)}")
    print(f"restano bocciate: {c['restano']} (con un motivo solo: {c['uno solo']}) | motivo: {voci(restano)}")
    print(f"   forma dei valori: {voci(resto, 24)}")


if __name__ == "__main__":
    giudica(*sys.argv[2:]) if sys.argv[1] == "giudica" else main(*sys.argv[1:])
'@ | Set-Content $f -Encoding utf8
    uv sync --frozen --no-dev --quiet 2>$null
    if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 python $f "$t/prima/src" $dopo } else { uv run --frozen --no-dev python $f "$t/prima/src" $dopo }
    Remove-Item -Recurse -Force $t; $env:CV_SECCHIO = $null; Pop-Location
  }
}
```

- **Deve uscire:** `documenti confrontati: …`, le pagine bocciate prima e dopo, quali tornano a posto e quali sono bocciate solo ora.

### 2.5 Le foto del codice

Con i **numeri** dei file va lanciato su `develop`, senza `git pull` prima: se no i numeri cambiano. Con i **nomi** va bene qualsiasi ramo.
Per vedere solo alcuni pezzi: `file.py::funzione1+funzione2`.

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

### 2.6 Chi usa ancora il codice vecchio

Cerca i nomi in tutto il repository, fuori da `ingestion_v2/src`. Legge e basta.

```powershell
if ((Split-Path -Leaf (Get-Location).ProviderPath) -ne "ingestion_v2") { "FERMO: il terminale non è in ingestion_v2 (primo blocco della parte 2)." } else {
  $radice = git rev-parse --show-toplevel; $dentro = (git rev-parse --show-prefix) + "src/"
  $nomi = "ingestion\.publish|from ingestion import publish", "report_page", "artifact_statuses", "PROMPT_PARTS", "sp_edition", "pick_tm_current", "MemoryStore", "task_ranges", "call_text",
    "STOP_NIGHT_CAP", "FakeNotifier", "notifier_from_env", "REASON_NOT_INHERITED", "REASON_NOT_APPLICABLE", "plan_prune", "SHEET_REASONS", "write_report", "LocalExtractionStore"
  $parole = "INCOMPLETO|Native PDF text only|DOCX numbering|revision highlighting|Pagine PDF"
  "Frasi di prima rimaste nei test:"; git grep -nE $parole -- tests | ForEach-Object { "  " + $_.Substring(0, [Math]::Min($_.Length, 150)) }
  "Grafici di eval: in git " + @(git ls-files "eval/*.png").Count + ", sul disco " + @(Get-ChildItem eval -Recurse -Filter *.png -File -ErrorAction SilentlyContinue).Count + ", esclusi da git " + @(git ls-files --others --ignored --exclude-standard "eval/*.png").Count
  git ls-files "eval/*" | Where-Object { $_ -match '(^|/)E1' } | Select-Object -First 8 | ForEach-Object { "  $_" }
  foreach ($n in $nomi) {
    $f = @(git -C $radice grep -lE $n -- "*.py" "*.ipynb" "*.yml" "*.toml" | Where-Object { -not $_.StartsWith($dentro) })
    "{0,-24} {1,3}  {2}" -f $n.Split("|")[0].Replace("\", ""), $f.Count, (($f | ForEach-Object { Split-Path -Leaf $_ }) -join ", ")
  }
}
```

- **Deve uscire:** prima le frasi di prima e i grafici (poche righe), poi 18 righe, per esempio `call_text   2  test_errori_di_rete.py, test_rapporto_semplice.py`.

### 2.7 L'elenco di S3

Conta che cosa c'è su S3, cartella per cartella, e che cosa sembra non servire più. **Legge solo i nomi e le date: non apre documenti e non
cancella niente.** Si può lanciare in un altro terminale mentre va il 2.4.

```powershell
if ($true) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2)
  if ($c.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { "FERMO: non trovo app_cycle_validation_v2 o il file data\bucket.txt" } else {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
    $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim()
    $f = Join-Path ([IO.Path]::GetTempPath()) "elenco-s3.py"
    @'
import json, os, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import boto3

DOVE, CASA = os.environ["CV_SECCHIO"], "Manufacturing AI/"
COPIA, USCITA = CASA + "ingestion-v2-test-qa/", CASA + "ingestion-v2-test-qa-output/"
s3 = boto3.client("s3", region_name="eu-south-1")


def sotto(prefisso):
    """Le cartelle subito sotto e i file sciolti."""
    cartelle, sciolti = [], []
    for p in s3.get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=prefisso, Delimiter="/"):
        cartelle += [c["Prefix"] for c in p.get("CommonPrefixes", [])]
        sciolti += p.get("Contents", [])
    return cartelle, sciolti


def tutto(prefisso):
    return [o for p in s3.get_paginator("list_objects_v2").paginate(Bucket=DOVE, Prefix=prefisso) for o in p.get("Contents", [])]


def leggi(chiave):
    return json.loads(s3.get_object(Bucket=DOVE, Key=chiave)["Body"].read())


def nome(testo):
    """Il nome di una cartella senza codici: i numeri lunghi e le fonti delle RDR non si vedono."""
    testo = re.sub(r"^RDR - .*", "RDR - …", testo.replace(DOVE, "…"))
    return re.sub(r"\d{5,}", "#", testo)[:44]


def mega(file):
    return sum(o["Size"] for o in file) / 1e6


def riga(testo, file):
    date = [o["LastModified"] for o in file]
    print(f"{testo:<58} {len(file):>7} file {mega(file):>9.1f} MB   {min(date):%d-%m-%y} / {max(date):%d-%m-%y}" if file else f"{testo:<58} vuota")


def albero(prefisso, file, livello, massimo):
    figli = defaultdict(list)
    for o in file:
        resto = o["Key"][len(prefisso):]
        figli[resto.split("/")[0] + "/" if "/" in resto else ""].append(o)
    vere = [f for f in figli if f]
    if livello and len(vere) > 14:
        return print("  " * livello + f"({len(vere)} cartelle)")
    unite = defaultdict(list)
    for figlio in sorted(vere):
        unite[nome(figlio)].append(figlio)
    for scritto, quali in unite.items():
        riga("  " * livello + scritto + (f" ({len(quali)})" if len(quali) > 1 else ""), [o for q in quali for o in figli[q]])
        if livello < massimo and len(quali) == 1:
            albero(prefisso + quali[0], figli[quali[0]], livello + 1, massimo)
    if vere and figli[""]:
        riga("  " * livello + "(file sciolti)", figli[""])


def main():
    cartelle, sciolti = sotto(CASA)
    parti = [p for c in cartelle for p in ([*(sotto(c)[0])] if c in (COPIA, USCITA, CASA + "raw/") else [c])]
    fuori = [o for c in cartelle if c in (COPIA, USCITA, CASA + "raw/") for o in sotto(c)[1]]
    with ThreadPoolExecutor(12) as insieme:
        file = {o["Key"]: o for pezzo in insieme.map(tutto, parti) for o in pezzo}
    file.update({o["Key"]: o for o in [*sciolti, *fuori] if not o["Key"].endswith("/")})
    tutti = [o for o in file.values() if not o["Key"].endswith("/")]
    print("=== Le cartelle: file, peso, data più vecchia e più nuova")
    albero(CASA, tutti, 0, 2)
    print("=== Tipi di file")
    for titolo, inizio in (("originali", CASA + "raw/"), ("copia di prova", COPIA), ("risultati", USCITA)):
        tipi = Counter(os.path.splitext(o["Key"])[1].lower() or "senza" for o in tutti if o["Key"].startswith(inizio))
        print(f"{titolo}: " + (", ".join(f"{t} {n}" for t, n in tipi.most_common(10)) or "niente"))
    print("=== Che cosa sembra non servire (da decidere insieme)")
    segni = lambda o: {(o["ETag"], o["Size"]), (o["Key"].rsplit("/", 1)[1], o["Size"])}  # stesso contenuto, o stesso nome e peso
    originali = {s for o in tutti if not o["Key"].startswith((COPIA, USCITA)) for s in segni(o)}
    copie = [o for o in tutti if o["Key"].startswith(COPIA)]
    riga("copia di prova: uguali a un file fuori dalla copia", [o for o in copie if segni(o) & originali])
    copiati = {s for o in copie for s in segni(o)}
    print("Originali in raw/: quanti sono già nella copia di prova, cioè quelli che oggi si leggono")
    tipi = defaultdict(list)
    for o in tutti:
        if o["Key"].startswith(CASA + "raw/"):
            tipi[nome(o["Key"][len(CASA + "raw/"):].split("/")[0])].append(o)
    for tipo, quali in sorted(tipi.items()):
        riga(f"  {tipo}: nella copia {sum(bool(segni(o) & copiati) for o in quali)}, in tutto", quali)
    visti, doppi = set(), []
    for o in sorted(copie, key=lambda o: o["Key"]):
        doppi += [o] if segni(o) & visti else []
        visti |= segni(o)
    riga("copia di prova: doppi al suo interno", doppi)
    risultati = [o for o in tutti if o["Key"].startswith(USCITA)]
    for programma in ("civil", "ej200"):
        giri = sorted(k for k in file if k.startswith(f"{USCITA}reports/{programma}/runs/") and k.endswith("/report.json"))
        print(f"{programma}: giri con il rapporto {len(giri)}")
        if giri:
            usati = {USCITA + e["bundle"].rstrip("/") + "/" for giro in giri[-3:] for e in leggi(giro)["outcomes"] if e["bundle"]}
            documenti = [o for o in risultati if o["Key"].startswith(f"{USCITA}file_ingestion/{programma}/")]
            riga(f"{programma}: documenti che gli ultimi 3 giri non nominano", [o for o in documenti if o["Key"].rsplit("/", 1)[0] + "/" not in usati])
            riga(f"{programma}: rapporti dei giri di prima", [o for o in risultati if o["Key"].startswith(f"{USCITA}reports/{programma}/runs/") and not o["Key"].startswith(giri[-1].rsplit("/", 1)[0] + "/")])
        base = f"{USCITA}knowledge/{programma}/"
        if base + "current.json" in file:
            in_uso = leggi(base + "current.json")["version"]
            versioni = defaultdict(list)
            for o in risultati:
                if o["Key"].startswith(base + "v/"):
                    versioni[o["Key"][len(base + "v/"):].split("/")[0]].append(o)
            print(f"{programma}: versioni dell'indice {len(versioni)}, quella in uso {'si trova' if in_uso in versioni else 'NON SI TROVA'}")
            riga(f"{programma}: versioni non in uso", [o for v, pezzi in versioni.items() if v != in_uso for o in pezzi])
    riga("piccole prove", [o for o in risultati if o["Key"].startswith(USCITA + "prove/")])


try:
    main()
except Exception as errore:
    sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: 2.0 e rilancia, se no foto a Claude.")
'@ | Set-Content $f -Encoding utf8
    uv run --no-project --no-build --python 3.13 --with boto3==1.43.123 python $f
    Remove-Item $f; $env:CV_SECCHIO = $null
  }
}
```

- **Deve uscire:** le cartelle con file, peso e date, poi i tipi di file e `Che cosa sembra non servire`.
- **Prima della foto** guarda se si vede il nome dell'azienda o di una persona in una cartella: se c'è, dimmelo invece di mandarla.

### 2.8 La prova vera: 60 documenti con Haiku

Rilegge 60 documenti veri, un po' per tipo, con il codice nuovo e con **Haiku**, che costa circa 20 volte meno di Sonnet. Mette tutto in una cartella a parte su S3, `prove/<data>/`. **Non cambia né i documenti né
l'indice.** Li confronta con i risultati in uso: quanti sono letti
bene e quanti numeri di prima si ritrovano. Legge 8 documenti insieme. Sul PC non resta niente. Va lanciato dopo 2.1; se l'accesso è scaduto, prima 2.0.

**Blocco 1** – prepara il comando `prova` e dice solo quali documenti sceglierebbe (0 $):

```powershell
function prova([string]$Tipi = "", [int]$Quanti = 60, [double]$Tetto = 5, [string]$Motore = "ej200", [string]$Modello = "haiku", [int]$Insieme = 8, [switch]$Davvero) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  if (-not (Test-Path (Join-Path $i[0].FullName "src/ingestion/trial_run.py"))) { return "FERMO: il codice nuovo non c'è ancora (prima 2.1)." }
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
        if len(modelli) == 2:
            break
    else:
        sys.exit("FERMO: non trovo i modelli dell'ultimo giro (foto a Claude).")
    voluti = [m for m in modelli if os.environ["CV_MODELLO"] in m] if os.environ["CV_MODELLO"] else modelli
    if not voluti:
        sys.exit("FERMO: nell'ultimo giro non c'e' il modello " + os.environ["CV_MODELLO"] + " (foto a Claude).")
    copia = any(e["source"].startswith(batch.SAMPLE_ROOT) for e in esiti)
    cartelle = {("civil", True): batch.CIVIL_SAMPLE_PREFIXES, ("civil", False): (batch.CIVIL_PREFIX,),
                ("ej200", True): batch.EJ200_SAMPLE_PREFIXES, ("ej200", False): tuple(batch.EJ200_FOLDERS)}[programma, copia]
    return {"INGESTION_SOURCE_BUCKET": dove, "INGESTION_STORE_BUCKET": dove, "INGESTION_STORE_PREFIX": RADICE,
            "INGESTION_SOURCE_PREFIXES": ",".join(cartelle), "INGESTION_MODEL_ID": voluti[0],
            "INGESTION_CROSS_MODEL_ID": voluti[-1], "INGESTION_MODEL_REGION": REGIONE, "INGESTION_RUN_WORKERS": os.environ["CV_INSIEME"]}


def conta(numeri):
    nomi = {"ok": "letti bene", "to_check": "da controllare", "incomplete": "incompleti", "missing": "senza risultato", "duplicate": "uguali a un altro"}
    return ", ".join(f"{n} {nomi.get(k, k)}" for k, n in sorted(numeri.items())) or "niente"


def main(programma, tipi, quanti, tetto, davvero):
    from ingestion import cli

    os.environ["AWS_DEFAULT_REGION"] = REGIONE
    logging.disable(logging.ERROR)  # gli errori li dice il diario
    try:
        env = ambiente(programma)
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: aws sso login e rilancia.")
    print("Modelli:", ", ".join(m.rpartition(".")[2] for m in (env["INGESTION_MODEL_ID"], env["INGESTION_CROSS_MODEL_ID"])), flush=True)
    detto = io.StringIO()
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
        return print("Finora non ha letto niente: 0 $. Per leggerli davvero: prova -Davvero")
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
    print(f"Chiamate al modello: {r['calls']}, rifiutate e ripetute: {r['refused']}")
    print(f"Spesa: {r['cost_usd']:.2f} $ ({r['cost_usd'] / scelti:.3f} $ a documento). Tempo: {r['seconds']} secondi ({r['seconds'] / scelti:.0f} a documento)")
    print("Fermata prima della fine:", r["stopped"] or "no")
    print("Su S3, sotto ingestion-v2-test-qa-output:", r["folder"] + "report.md")


if __name__ == "__main__":
    main(*sys.argv[1:])
'@ | Set-Content $f -Encoding utf8
  $env:CV_MODELLO = $Modello; $env:CV_INSIEME = "$Insieme"
  $dati = @($f, $Motore, $Tipi, "$Quanti", $Tetto.ToString([Globalization.CultureInfo]::InvariantCulture), "$Davvero")
  uv sync --frozen --no-dev --quiet 2>$null
  $(if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 --with python-docx==1.2.0 python @dati 2>&1 } else { uv run --frozen --no-dev python @dati 2>&1 }) | ForEach-Object { "$_" } | Where-Object { $_ -notmatch '^model ' }
  Remove-Item $f; $env:CV_SECCHIO = $null; $env:CV_MODELLO = $null; $env:CV_INSIEME = $null; $env:PYTHONPATH = $null; Pop-Location
}
prova
```

- **Deve uscire:** `Modelli: anthropic…haiku…`, due volte Haiku, poi i tipi scelti, le pagine e `Finora non ha letto niente: 0 $`.
- **Mandami la foto** e aspetta: se le pagine sono troppe ne togliamo qualcuna.

**Blocco 2** – li legge davvero. **Si paga**: circa 1 $, mai più di 5 $ (si ferma da solo).

```powershell
prova -Davvero
```

- **Mentre lavora** scrive una riga per ogni documento finito: `OK`, `AVVISO` con il motivo, oppure `ERRORE` con il tipo e il punto del codice; poi quante
  pagine, quanto è costato e quanto ci ha messo. Se per 15 secondi non finisce niente, dice `in corso` e a che punto è. In fondo, `fine` e gli errori
  contati. `RN n. 7` è la riga 7 di `report.md`: a schermo non ci sono nomi.
- **Deve uscire:** `Prima: …`, `Adesso: …`, quanto costa un documento e una pagina, tipo per tipo, quanto costerebbe rifarli tutti, le chiamate rifiutate, la spesa e il tempo. Sono solo numeri: puoi mandare la foto.
- **Come si legge:** più è alta la parte dei «numeri di prima ritrovati», più Haiku legge come il modello di oggi. Un numero che manca può anche
  essere un errore di prima: per questo si guardano due o tre documenti.
- **Poi guarda tu** su S3 `prove/<data>/report.md` e due o tre `.md` dei documenti. Non fotografarli: ci sono i codici veri.
- Altre prove: `prova -Tipi RN -Quanti 3`, `prova -Tipi RDR`, `prova -Tipi DR,SP,TM -Motore civil`; con i modelli dell'ultimo giro `prova -Modello ""`.
  Per leggere davvero si aggiunge `-Davvero`.

**Blocco 3** – perché ci sono pagine «da guardare»: prepara il comando `perche` e rilegge l'ultima prova, RN e RI (0 $, circa un minuto, sola
lettura). Va lanciato dopo il 2.1, sul ramo di prova:

```powershell
function perche([switch]$Rileggi) {
  $c = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter app_cycle_validation_v2); $i = @(Get-ChildItem $env:CV_PROGETTI -Directory -Depth 1 -Filter ingestion_v2)
  if ($c.Count -ne 1 -or $i.Count -ne 1 -or -not (Test-Path (Join-Path $c[0].FullName "data/bucket.txt"))) { return "FERMO: non trovo app_cycle_validation_v2, ingestion_v2 o il file data\bucket.txt" }
  if (-not (Select-String -Quiet "def without_running_header" (Join-Path $i[0].FullName "src/ingestion/extractors/repair_verify.py"))) { return "FERMO: il codice nuovo non c'è ancora (prima 2.1)." }
  Push-Location $i[0].FullName; [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = "utf-8"
  $env:CV_SECCHIO = (Get-Content (Join-Path $c[0].FullName "data/bucket.txt") -Raw).Trim(); $env:PYTHONPATH = Join-Path $i[0].FullName "src"; $env:CV_RILEGGI = "$Rileggi"
  $f = Join-Path ([IO.Path]::GetTempPath()) "perche.py"
  @'
import json, logging, os, re, sys, unicodedata
from collections import Counter
from multiprocessing import Pool

RADICE, DOVE = "Manufacturing AI/ingestion-v2-test-qa-output/prove/", os.environ["CV_SECCHIO"]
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


def esamina(chiave):
    logging.disable(logging.CRITICAL)
    try:
        return _esamina(json.loads(leggi(chiave)))
    except Exception as errore:
        return type(errore).__name__


def _esamina(dati):
    from ingestion.extractors import repair_verify as v
    from ingestion.models import StepVersion
    from ingestion.readers.cross_check import normalize_token
    from ingestion.readers.pdf import PdfReader
    from ingestion.verify.cross_read import CrossVerdict
    from ingestion.verify.evidence import extract_candidates

    passo, fuori, rileggi = StepVersion(name="conto", version="1"), [], []
    esiti = {p["page_number"]: p for p in dati["extraction"]["pages"]}
    testi = dati["extraction"]["page_markdown"]
    with PdfReader().open(leggi(dati["document"]["source"]["key"])) as pdf:
        fogli, sopra = [], {}
        for p in pdf.analyze_pages():
            prova = None
            try:
                prova = pdf.read_native(p.page_number)
            except Exception:
                pass
            if prova is not None and (not p.has_text or not (prova.lines or prova.cells) or v.text_only_over_scan(prova, p)):
                sopra[p.page_number] = [*prova.header_footer, *(r.text for r in prova.lines)]
                prova = None
            fogli.append((p, prova))
        frame = v.page_frame([t for _, t in fogli])
    for p, prova in fogli:
        esito, testo = esiti.pop(p.page_number), testi.get(str(p.page_number)) or ""
        voci = []
        if esito["outcome"] == "failed":
            motivi = ["non letta: " + ", ".join(esito["reasons"])]
        elif esito["outcome"] != "needs_review":
            motivi = []
        elif prova is None:
            testata = [v.judge_page(p.page_number, p, None, None, testo, step=passo, model="m", prompt_version="v",
                                    cross=CrossVerdict(agree=True), stamped=s).findings for s in ((), sopra.get(p.page_number, ()))]
            motivi = ["pagina solo immagine: " + ("la testata ricopiata" if testata[0] and not testata[1] else "le due letture non dicono lo stesso")]
            rileggi.append((dati["document"]["source"]["key"], p.page_number, testo))
        else:
            g = v.judge_page(p.page_number, p, prova, prova, testo, step=passo, model="m", prompt_version="v", frame=frame)
            scritti = [*(r.text for r in prova.lines), *(c.text for c in prova.cells), *prova.header_footer]
            nel_pdf, nel_testo = stretto(" ".join(scritti)), stretto(testo)
            interi = {normalize_token(x) for t in scritti for x in extract_candidates(t, claim=True)}
            for t in g.omitted:
                voci.append(("saltato: " + ("c'e', scritto in un altro modo" if stretto(t) in nel_testo else "manca davvero"), forma(t)))
            for r in g.findings:
                dove = ""
                if r.kind.value == "token_not_in_proof":
                    dove = (": c'e' nel PDF, ma il modello lo ripete piu' volte" if normalize_token(r.value) in interi else
                            ": c'e' nel PDF solo attaccato ad altro" if len(stretto(r.value)) > 3 and stretto(r.value) in nel_pdf else
                            ": nel testo del PDF non c'e', la pagina ha immagini" if p.image_cover >= 0.03 else
                            ": nel testo del PDF non c'e', niente immagini")
                voci.append((r.kind.value + dove, forma(r.value)))
            motivi = sorted({m for m, _ in voci}) or ["ora passerebbe: era la testata ricopiata"]
        fuori.append((prova is None, motivi, voci))
    fuori += [(True, ["non letta: " + ", ".join(e["reasons"])], []) for e in esiti.values()]
    return fuori, rileggi


def modelli(documento):
    """Il modello della seconda lettura e quello piu' bravo, presi dal risultato in uso dello stesso documento."""
    uso = documento.replace(RADICE, RADICE[:-len("prove/")]).replace(documento[len(RADICE):].split("/")[0] + "/", "", 1)
    nomi = re.findall(r"eu\.anthropic\.[\w.:-]+", json.loads(leggi(uso[:-len(".json")] + ".source.json")).get("model") or "")
    return sorted(set(nomi), key=lambda n: "haiku" not in n)


def rilettura(pagine, nomi):
    """Rilegge le pagine solo immagine con il secondo modello e con quello piu' bravo, e dice chi conferma la prima lettura."""
    from multiprocessing.pool import ThreadPool

    from ingestion.extractors.repair_verify import parse_markdown
    from ingestion.llm import ModelClient, ModelSettings
    from ingestion.models import StepVersion
    from ingestion.readers.pdf import PdfReader
    from ingestion.verify.cross_read import CrossReader, CrossReadSettings, Reading

    logging.disable(logging.CRITICAL)
    fogli = {}
    for chiave in {k for k, _, _ in pagine}:
        with PdfReader().open(leggi(chiave)) as pdf:
            fogli.update({(k, n): pdf.render_png(n, 200) for k, n, _ in pagine if k == chiave})
    for nome in nomi:
        impostazioni = ModelSettings(model_id=nome, region="eu-south-1", spend_cap_usd=2)
        cliente = ModelClient.from_settings(impostazioni)

        def controlla(pagina):
            chiave, n, testo = pagina
            t = parse_markdown(n, testo, step=StepVersion(name="conto", version="1"), model="m", prompt_version="v")
            prima = Reading(body="\n".join([*t.body_lines, *(c.text for c in t.check.cells)]), full=t.flat)
            lettore = CrossReader(cliente, CrossReadSettings(model=impostazioni, dpi=200), render=lambda _: fogli[chiave, n])
            return lettore.check(n, prima)

        with ThreadPool(8) as gruppo:
            esiti = gruppo.map(controlla, pagine)
        no = [e for e in esiti if not e.agree and not e.failure]
        print(f"=== {nome.rpartition('.')[2]}: conferma {sum(e.agree for e in esiti)} pagine su {len(pagine)}, guasti {sum(bool(e.failure) for e in esiti)}, spesa {cliente.cost_usd:.2f} $")
        print(f"  non confermate per una sola voce: {sum(len(e.missing_in_first) + len(e.missing_in_second) == 1 for e in no)}, solo per le parole: {sum(not e.missing_in_first and not e.missing_in_second for e in no)}")
        for titolo, voci in (("solo nella prima lettura", [x for e in no for x in e.missing_in_second]), ("solo nella rilettura", [x for e in no for x in e.missing_in_first])):
            print(f"  {titolo} ({len(voci)}): " + "  ".join(f"{x}={n}" for x, n in Counter(map(forma, voci)).most_common(10)))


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
    restano = [[f for f in d if f[1] and not f[1][0].startswith("ora passerebbe")] for d in letti]
    print(f"Con il codice di adesso ne restano {sum(map(len, restano))}. Documenti senza pagine da guardare: prima {sum(not any(f[1] for f in d) for d in letti)}, adesso {sum(not d for d in restano)}")
    quante = Counter(map(len, restano))
    print("Documenti per numero di pagine da guardare:", "  ".join(f"{k} pagine={n}" for k, n in sorted(quante.items())))
    print("=== Motivo: pagine che ce l'hanno | pagine che hanno solo quello")
    con, solo = Counter(m for f in male for m in f[1]), Counter(f[1][0] for f in male if len(f[1]) == 1)
    for m, n in con.most_common():
        print(f"  {n:>3} | {solo[m]:>3}  {m}")
    print(f"Pagine con un solo valore dubbio: {sum(len(f[2]) == 1 for f in male)}")
    print("=== Come sono fatti i valori (9 = cifra, a = lettera)")
    for m, _ in con.most_common():
        forme = Counter(x for f in male for k, x in f[2] if k == m)
        if forme:
            print(f"  {m} ({sum(forme.values())}): " + "  ".join(f"{x}={n}" for x, n in forme.most_common(9)))
    pagine = [p for d in esiti if isinstance(d, tuple) for p in d[1]]
    if os.environ.get("CV_RILEGGI") == "True" and pagine:
        rilettura(pagine, modelli(docs[0]))


if __name__ == "__main__":
    try:
        main()
    except Exception as errore:
        sys.exit("FERMO (" + type(errore).__name__ + "). Se e' scaduto l'accesso: 2.0 e rilancia, se no foto a Claude.")
'@ | Set-Content $f -Encoding utf8
  uv sync --frozen --no-dev --quiet 2>$null
  if ($LASTEXITCODE) { uv run --no-project --no-build --python 3.13 --with pydantic==2.14.2 --with pdfplumber==0.11.10 --with pypdfium2==5.14.0 --with boto3==1.43.123 python $f } else { uv run --frozen --no-dev python $f }
  Remove-Item $f; $env:CV_SECCHIO = $null; $env:PYTHONPATH = $null; $env:CV_RILEGGI = $null; Pop-Location
}
perche
```

- **Deve uscire:** quante pagine sono da guardare e quante ne restano con il codice nuovo, i motivi contati e la forma dei valori (9 = cifra,
  a = lettera). Nessun nome e nessun testo: puoi mandare la foto.

**Blocco 4** – chi ha ragione sulle pagine che sono solo un'immagine: le rilegge con Haiku e con Sonnet. **Si paga**: circa 1 $, mai più di 4 $.

```powershell
perche -Rileggi
```

- **Deve uscire:** le righe di prima, poi per ogni modello `conferma … pagine su …`. Se dice `perche` non riconosciuto, prima il Blocco 3.

---

## 3. I comandi nuovi

Si lanciano **a mano**, dove oggi si lancia il giro (`run`), con le stesse impostazioni. Per ora non servono: si usano dal passo 6. Davanti a
tutti va `python -m ingestion.cli`.

| Che cosa vuoi | Comando |
|---|---|
| lavorare solo le RDR; l'indice resta intero | `run --program ej200 --only RDR` |
| vedere l'indice in uso | `index --program ej200` |
| tornare a un indice di prima, e fermarlo lì | `index --program ej200 --to VERSIONE --yes` |
| togliere il fermo | `index --program ej200 --release --yes` |
| rileggere pochi documenti in una cartella a parte (**costa**; sul PC c'è il 2.8) | `trial --program ej200 --only RN --limit 6 --cap 5 --yes` |
| lasciar passare un indice più piccolo, una volta | `index --program ej200 --accept-drop --yes` |
| leggere disegni e foto di pochi documenti (**costa**) | `figures --program ej200 --only RN --limit 10 --yes` |
| dare la forma nuova ai documenti già letti (0 $) | `markdown --program ej200 --yes` |

- Senza `--yes` i comandi che ce l'hanno dicono solo che cosa farebbero.
- Quanti documenti e quante pagine insieme: `INGESTION_RUN_WORKERS` e `INGESTION_PAGE_WORKERS`. Se non ci sono, 4 e 4.

**Che cosa aprire su S3 dopo un giro** (i nomi sono sempre gli stessi)

| File | Che cosa dice |
|---|---|
| `LEGGIMI.md` | dove trovare ogni cosa: si parte da qui |
| `reports/ej200/ultimo.md` | com'è andato il giro, che cosa guardare e che cosa fare |
| `reports/ej200/documenti.md` | tutti i documenti: ✅ letto, ⚠️ da controllare, ⛔ incompleto, con le pagine |
| `reports/ej200/indice.md` | che cosa legge la validazione |

Per i motori civili c'è `civil` al posto di `ej200`.

---

## 4. Se qualcosa non va

| Cosa vedi | Cosa fare |
|---|---|
| `Token has expired`, `SSO session`, `FERMO (…)` nel 2.4 | 2.0, poi rilancia; se resta, foto a Claude |
| nelle foto una colonna sola, o il testo troppo piccolo | `q`, poi `Ctrl` e `-` (o `Ctrl` e `+`), e incolla di nuovo il blocco |
| `FERMO: …`, `failed`, scritte rosse, push rifiutato | foto a Claude; mai `--force` |
