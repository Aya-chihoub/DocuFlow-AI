# DocuFlow AI

[![CPU checks](https://github.com/Aya-chihoub/DocuFlow-AI/actions/workflows/test.yml/badge.svg)](https://github.com/Aya-chihoub/DocuFlow-AI/actions/workflows/test.yml) ![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB) ![Offline CPU](https://img.shields.io/badge/Offline-CPU-087F76)

**Review invoices against purchase orders and delivery notes on a laptop.** DocuFlow AI reads PDFs and scans, links related records, checks line items and totals, and shows reviewers the evidence behind each discrepancy. The default workflow runs locally without a GPU or API key.

[Quick start](#quick-start) · [Architecture](#architecture) · [Evaluation](#evaluation-at-a-glance) · [Limitations](#trust-boundaries-and-limitations)

![From inbox to review, approval and evaluation](docs/walkthrough.gif)

In the demo, a supplier bills **$94** for an order that adds up to **$77**. The reviewer can inspect the original invoice, check the matched documents, correct the amount and export the approved record.

[Dashboard](docs/workspace.png) · [Review screen](docs/review.png) · [Evaluation dashboard](docs/evaluation.png)

## Evaluation at a glance

| Sample | Result | What it measures |
|---|---|---|
| [58 synthetic transaction documents](#synthetic-regression-benchmark) | 50/58 strict passes vs. 42/58 for single-pass OCR | Correct type, fields, links and discrepancy flags together |
| [180 real receipt scans and photos](#real-receipt-benchmark) | 76.79% field F1 | Selected labeled fields across SROIE and CORD |
| [16 separate real simplified invoices](#separate-invoice-check-and-modern-delivery-notes) | 14/16 classified, 54.55% field F1 | Supplier and VAT extraction remain difficult |
| [15 modern synthetic delivery notes](#separate-invoice-check-and-modern-delivery-notes) | 15/15 classified | Seven had field labels and informed development |

These samples use different scoring protocols. The [full business-document results](#invoices-orders-and-delivery-notes) include the development invoices, municipal purchase orders and two historical delivery notes.

## Quick start

```sh
git clone https://github.com/Aya-chihoub/DocuFlow-AI.git
cd DocuFlow-AI
```

### Windows

Use 64-bit Python 3.12 with pip. Open PowerShell in this folder. Double-click `run.cmd` for first-time setup with the Windows Python launcher, or run these commands manually.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8876
```

Open [the dashboard](http://127.0.0.1:8876). Use one worker. The initial pip installation needs internet. Offline processing uses bundled OCR weights. If ONNX cannot load its DLLs, check the x64 Microsoft Visual C++ runtime. Ctrl+C stops a foreground server.

### Linux and macOS

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8876
```

With Docker Compose, run `docker compose up --build`, then `docker compose down` when done. The named volume preserves the archive. The browser workflow was tested on Windows. Docker and macOS have not been verified.

### Developer checks

With the virtual environment active, run `python -m ruff check .` and `python -m pytest -q`. The tests generate local fixtures and require no private documents. [GitHub Actions](https://github.com/Aya-chihoub/DocuFlow-AI/actions/workflows/test.yml) runs the same checks on Ubuntu.

### Three-minute walkthrough

1. On an empty archive select **Load synthetic demo**. Eight documents cover two transactions. The demo generator also writes sample files to `samples/`.
2. Open **Review queue** and select INV-4202. Its printed total is $94.00. Four binders at $12.50 plus four folders at $5.00 and $7.00 tax give $77.00. Check the original image, matching order, delivery and receipt, then expand the agent history.
3. For this synthetic exercise, simulate supplier confirmation by entering 77.00 and choosing **Save & approve**. This changes the stored fields and records the edit. The preview stays intact. A real dispute requires evidence from the supplier. Any remaining checks prevent release.
4. Upload `samples/RC-4206.png` to see rotation recovery. Upload it again to trigger duplicate review. For a quantity conflict, drop the four files ending in 4203.pdf together. Click a related row to switch sources.
5. Export validated records as JSON or CSV. CSV encodes the item list as JSON in one cell. The full verification report includes blocked records, extracted text, evidence, file hashes, links, policy excerpts, checks and history. Treat downloaded reports as sensitive.
6. **Evaluation** shows the invoice, delivery note, receipt and transaction benchmarks independently of dashboard uploads. Refresh after rerunning a benchmark.

The UI remembers records in `documents.db`. For a separate archive set `$env:DOCUFLOW_DB="demo2.db"` before launching a fresh server. Keep local databases and generated samples out of source control. The archive stops accepting files at 200 documents.

## Architecture

FastAPI serves the browser interface and stores records in SQLite. A rule-based agent combines native PDF text with RapidOCR on ONNX Runtime. Pydantic validates structured outputs before the verification and review steps.

```mermaid
flowchart LR
  UI[Browser] --> API[FastAPI intake]
  API --> Gate{File checks}
  Gate -->|Reject| Error[4xx]
  Gate -->|Accept| Agent[Extraction orchestrator]
  Agent --> Store[(SQLite)]
  Store --> Link[Group by order]
  Link --> Check[Verify amounts and compare peers]
  Policy[Local policy vectors] --> Report[Generate evidence report]
  Check --> Report
  Report --> Decision{Issues}
  Decision -->|Yes| Queue[Reviewer]
  Queue -->|Versioned edits| Store
  Decision -->|No| Export[CSV or JSON]
```

```mermaid
flowchart TD
  Source{PDF has words} -->|Yes| Native[Group PDF words into rows]
  Source -->|No| OCR[OCR and row grouping]
  Native --> Parse[Classify and parse fields]
  OCR --> Parse
  Parse --> Coverage{Required fields complete}
  Coverage -->|Yes| Rules[Deterministic checks]
  Coverage -->|No| Retry{Attempts left}
  Retry -->|Yes| OCR
  Retry -->|No| Best[Select best coverage]
  Best --> Optional{Vision enabled}
  Optional -->|No| Rules
  Optional -->|Yes| Model[Validate suggestion and require review if used]
  Model --> Rules
```

- **engine.py** groups words by vertical center and sorts left to right. Label patterns capture headers and item rows with description, integer quantity, unit price and line amount. Evidence records page and source line. A candidate loses 1/8 coverage per missing required field. This heuristic measures completeness, never calibrated correctness. OCR tries 0 and ±90 degrees in aspect-ratio order, stopping when complete. The selected candidate retains its rendered preview.
- **invoice_layout.py** recognizes Portuguese invoice titles and FT/FS references, seller headings and contact blocks, delivery note IDs and order references. It prefers explicit supplier labels. It reads labeled VAT amounts and checks supported VAT tables using decimal arithmetic. Each reported amount must match the base times the rate within one cent, and the sum of bases and taxes must match the total within two cents. Multiple rate lines alone are insufficient. Changed fields carry source evidence and trigger review.
- **verify.py** groups exact normalized order references and compares item multisets, supplier and prices. Invoices require an order and delivery, deliveries require an order, receipts can stand alone. Later identical SHA-256 files or repeated type/supplier/number combinations are blocked. Decimal arithmetic with half-up rounding verifies available row extensions and subtotal plus stated tax. The app cannot determine the legally applicable rate.
- **policies.json** provides four fictional clauses. Retrieval ranks sparse term counts by cosine similarity up to a constant query factor. A deterministic report builder combines rule results with top policy passages. This is lightweight retrieval-augmented generation using templates. No vector service or generative model is needed. Rules are code and must be kept synchronized with policy text.
- **app.py** serializes writes, rechecks the entire archive and blocks stale reviewer revisions. **index.html** renders the queue, side-by-side evidence and comparison views. **capture.py** uses a temporary database and local Edge to exercise review, upload and download.

## Supplier precision

On **40 additional SROIE scans** the revised parser returned 25 correct names, three incorrect names and 12 blanks. The previous parser returned 19 correct names, 15 incorrect names and six blanks from exactly the same OCR. Precision measures how often a returned name was right. Recall measures coverage of all labeled names.

| Supplier sample | Prior precision | Current precision | Prior recall | Current recall |
|---|---:|---:|---:|---:|
| Final 40 scans | 55.88% | **89.29%** | 47.50% | **62.50%** |
| 17 of those scans with unseen vendor names | 41.18% | 77.78% | 41.18% | 41.18% |

The vendor subset improved through abstention. Both versions found the same number of correct names, seven. The updated parser made two incorrect predictions, down from ten. This small, nonrandom sample does not establish a general supplier accuracy rate.

The extractor prioritizes an explicit supplier role, strips attached registration numbers, recognizes legal suffixes and joins adjacent lines only with continuation evidence. It rejects address fragments and avoids guessing a supplier from the buyer's letterhead on purchase orders. Inferred values retain the source lines and require human review.

**Protocol.** SROIE rows 3i for i from 0 to 99 formed the original development and regression samples. We inspected supplier errors on that regression set. The first 40 additional rows (6i + 1 for i from 0 to 39) exposed a precision drop and were used for further development. The final 40 (6i + 2 over the same range) were scored after the rules were fixed. Exact image duplicates of prior rows are excluded from the final comparison. The unseen-vendor subset excludes normalized company names present in either earlier set. Near-duplicate layouts may remain. [Supplier and receipt results](real_results.json) include both additional groups.

## Invoices, orders and delivery notes

### Real documents with the full offline agent

[Prior results](business_before.json) · [Current results](business_results.json) · [Evaluation script](business_benchmark.py) · [File manifest and SHA-256 digests](business_sources.json)

These 14 development documents informed the rules. Each file ran separately with a neutral filename, native PDF parsing or OCR, orientation retries where needed, validation and review routing. We scored fields independently of the predicted class.

| Document type | Class correct | Supplier correct | Scored fields correct | Field F1 | Sent to review |
|---|---:|---:|---:|---:|---:|
| Delivery Note | 2 / 2 | 0 / 2 | 0 / 4 | 0.00% | 2 / 2 |
| Purchase Order | 4 / 4 | 2 / 4 | 10 / 12 | 86.96% | 4 / 4 |
| Invoice | 8 / 8 | 6 / 8 | 28 / 32 | 90.32% | 8 / 8 |

On the eight Portuguese FT invoices, correct classifications rose from **4 to 8**, supplier matches from **0 to 6** and VAT matches from **0 to 7**. All eight dates matched again and correct totals rose from six to seven. Field F1 rose from 60.87% to 90.32%. Two supplier guesses were wrong and one VAT value was missing. All four municipal order dates and totals matched. The two handwritten historical delivery notes yielded no correct supplier or date. All 14 records went to review.

### Separate invoice check and modern delivery notes

[Before and after by field](extended_results.json) · [Paired evaluation](extended_benchmark.py) · [Image hashes](modern_hashes.json)

The extended benchmark covers 32 real Portuguese simplified invoices and 54 external synthetic documents. Both parser versions received identical rows from a single upright RapidOCR pass per image. The baseline disables the new invoice and delivery rules. Filenames, annotations and reference text never enter the parser. This isolates parsing from orientation retries and approval decisions. The following counts show **before → after**. F1 pools all labeled fields, including dates and totals where scored.

| Portuguese simplified invoices | Class correct | Supplier correct | VAT correct | Field F1 |
|---|---:|---:|---:|---:|
| Development, 16 | 15 → 16 | 0 → 8 of 16 | 1 → 6 of 16 | 55.32% → 69.03% |
| Separate check, 16 | 13 → 14 | 0 → 3 of 15 | 0 → 3 of 16 | 45.65% → 54.55% |

We sorted the annotation filenames for references starting with `FS `, inspected the first 16 for development and reserved the last 16 for a separate check. Sellers or layouts can overlap. **Supplier precision was only 3/8 (37.5%)** on that check. One document had no usable supplier label. All three VAT predictions matched, but the parser missed 13 of 16 values. Dates matched on 14 and totals on seven. Two documents remained unclassified. Some development annotations appeared to omit a decimal separator or capture one VAT band. We retained the published labels and used the same normalization as the receipt benchmark.

**Modern delivery notes were synthetic.** Both runs classified all 15 Hyperbots delivery notes or challans correctly. On the seven stamped examples, correct note numbers and purchase order references each rose from zero to seven. All dates matched in both runs. We inspected stamped examples while developing the rules. Performance on genuine modern shipments remains unverified.

| External synthetic sample | Class correct | Supplier correct | Tax correct | Field F1 |
|---|---:|---:|---:|---:|
| Stamped delivery notes, 7 | 7 → 7 | 2 → 7 | — | 46.15% → 100.00% |
| Classification-only delivery notes, 8 | 8 → 8 | — | — | — |
| Stamped invoices, 16 | 16 → 16 | 5 → 14 | 8 → 8 | 56.41% → 78.48% |
| Stamped purchase orders, 7 | 2 → 5 | 0 → 0 | 4 → 4 | 56.25% → 56.25% |
| Classification-only invoices, 8 | 8 → 8 | — | — | — |
| Classification-only orders, 8 | 0 → 8 | — | — | — |

The controls include eight stamped tax invoices. The classification-only orders informed a rule for titles merged into an address line. Two stamped orders were still called receipts, and neither of the two supplier predictions on stamped orders matched. A dash means no field labels. These samples cannot establish supplier performance on unseen document families.

### Sources and reuse

- **Invoices.** Francisco Cruz and Mauro Castelli, [Dataset of personal invoices and receipts including annotation of relevant fields](https://doi.org/10.5281/zenodo.7213544), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). From this mixed Portuguese collection we selected all eight references starting with the literal prefix `FT ` including the space. We scored seller, date, total and VAT from the authors' annotations. No buyer or tax identification numbers are used in scoring.
- **Purchase orders.** Four published [Municipality of Lingayen procurement records](https://www.lingayen.gov.ph/), with individual PDF URLs in the manifest. These are similar government forms. We manually transcribed supplier, order date and total. Government works are subject to [Philippine IP Code §176](https://lawphil.net/statutes/repacts/ra1997/ra_8293_1997.html). The local evaluation is noncommercial. Review the permission requirements before commercial exploitation.
- **Historical delivery notes.** [Alloa Coal Company Limited, 1946](https://commons.wikimedia.org/wiki/File:Delivery_Note_for_Alloa_Coal_Company_Craigrie_Best_coal.jpg) (marked public domain) and [Donner-Bräu, 1951](https://commons.wikimedia.org/wiki/File:Donnerbr%C3%A4u_(Lieferschein)_1951-11-29_(01).jpg) (© Simon Mannweiler / Wikimedia Commons / [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)). We manually labeled supplier and date.
- **Modern synthetic documents.** Hyperbots Inc., [Synthetic Stamped Documents](https://huggingface.co/datasets/hyperbots-inc/synthetic-stamped-documents) and [Synthetic Document Classification](https://huggingface.co/datasets/hyperbots-inc/synthetic-doc-classification), both [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The script pins revisions, selects test rows for delivery notes, invoices, purchase orders and stamped tax invoices, maps labels and computes normalized aggregate scores.
- Preprocessing includes local decoding, resizing, rendering and OCR. No source images, transformed scans, document text or signatures are distributed. Selected business facts for the six manually annotated forms are included in the benchmark script. These records are unrelated, so this test cannot assess real three-way matching or approval accuracy.

```powershell
.\.venv\Scripts\python.exe business_benchmark.py --download
.\.venv\Scripts\python.exe extended_benchmark.py --download
```

Both commands share the Portuguese archives, including 114.5 MB of images containing personal information. Keep `runtime/` private. Both scripts check SHA-256 digests and run locally without an API key. Omit `--download` for offline reruns. The extended benchmark caches OCR by image digest. Add `--refresh` to recompute it. The full-agent script reruns OCR and writes current scores only. The previous full-agent run is saved separately.

## Real receipt benchmark

[Paired results by field](real_results.json) · [Evaluation script](real_benchmark.py) · [Layout rules](receipt_layout.py)

The experiment compares the original parser with the updated parser on the same local RapidOCR rows. Each input passes through the application's size checks, image decoder, resizing and one upright OCR pass. Neither parser sees reference transcripts, bounding boxes, filenames or annotations. This isolates field extraction. The full agent can also rotate pages, link orders and request review. The real datasets do not support evaluating approval accuracy, transaction reconciliation or all four document types.

### Data and attribution

- **[ICDAR 2019 SROIE](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE)** by Huang et al., extended and corrected by jsdnrs. Mostly Malaysian scans. See the [original challenge](https://rrc.cvc.uab.es/?ch=13&com=downloads) and [attribution notice](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE/blob/main/NOTICE). Used company, date and total annotations.
- **[CORD v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2)** by NAVER CLOVA, Park et al., [Consolidated Receipt Dataset](https://github.com/clovaai/cord). Indonesian shop and restaurant receipts. Used `gt_parse.total.total_price` and `gt_parse.sub_total.tax_price` when supplied.
- Both releases specify [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). DocuFlow selected rows, resized images locally, generated OCR text, mapped fields and normalized labels for comparison. Only aggregate findings ship with the project. Images, OCR caches and original labels stay under the ignored `runtime/` directory and never enter the application database. Keep that folder private.

### Protocol

The selection was fixed before rule development. From the pinned test Parquet files, take zero-based indices 3i for SROIE and i for CORD, with i from 0 to 99. The first ten selected rows per corpus informed development. The remaining 90 per corpus were the initial evaluation set, now reused for regression testing. This is a custom split of the public releases, unsuitable for official leaderboard comparisons. No training or paid API was involved.

Match company names after Unicode normalization, case folding to uppercase and removing punctuation and whitespace. Compare dates by calendar day with day-first interpretation for ambiguous numeric dates. Compare decimal money values after stripping supported currency prefixes and standardizing separators. A trailing group of three digits is interpreted as thousands. Ambiguous dates and amounts need human confirmation. For each labeled slot, a wrong value costs one false positive and one false negative. An abstention costs one false negative. Missing annotations are excluded, with predictions on those slots reported separately. Micro F1 is twice the correct count divided by labeled plus predicted counts. Empty OCR and rejected files remain in the denominator wherever labels exist.

### Run locally

```powershell
.\.venv\Scripts\python.exe -m pip install pyarrow==27.0.0
.\.venv\Scripts\python.exe real_benchmark.py --download
```

The first run downloads about 425 MB and verifies both SHA-256 digests before loading data. Later runs use local files and OCR caches. Run with `--refresh` to repeat OCR, or `--dev` for development rows only. Development scores print without overwriting the published results. The full command also scores the two additional supplier samples. PyArrow is optional for normal dashboard use.

### Findings

| Regression sample | Previous release F1 | Current F1 | Current correct / labeled |
|---|---:|---:|---:|
| SROIE · 90 scans | 67.11% | 80.51% | 190 / 270 |
| CORD v2 · 90 photos | 61.38% | 68.00% | 68 / 125 |
| **Pooled · 180 documents** | **65.43%** | **76.79%** | **258 / 395** |

| Field | Previous correct | Current correct | Current precision | Current recall |
|---|---:|---:|---:|---:|
| SROIE company | 37 / 90 | 56 / 90 | 91.80% | 62.22% |
| SROIE date | 73 / 90 | 83 / 90 | 96.51% | 92.22% |
| SROIE total | 43 / 90 | 51 / 90 | 92.73% | 56.67% |
| CORD total | 44 / 86 | 51 / 86 | 89.47% | 59.30% |
| CORD tax | 14 / 39 | 17 / 39 | 94.44% | 43.59% |

[Previous release](receipt_v1.json) versus [current release](real_results.json) compares changes to both intake and parsing. Pooled precision reached 93.14% and recall reached 65.32%. One prediction lacked a CORD total reference and was excluded. The dashboard also compares today's parser with the original label-only parser on the same decoded inputs. That older baseline is distinct from the previous release.

The rerun reused successful, hash-matched OCR rows with unchanged preprocessing. All 19 previously rejected evaluation files (ten large JPEG scans and nine large PNG files) passed intake and produced text. One other CORD photo still yielded no text. Misses remain in the denominator. The 90 SROIE scans now serve as regression cases because inspection of their errors informed supplier rules. See the separate 40-scan comparison above for fresh results.

## Synthetic regression benchmark

```powershell
.\.venv\Scripts\python.exe fixtures.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe benchmark.py
# Optional screenshots and browser smoke test with Edge installed
.\.venv\Scripts\python.exe -m pip install playwright==1.66.1
.\.venv\Scripts\python.exe capture.py
```

The benchmark regenerates all documents and `samples/truth.json`, disables cloud fallback and writes `results.json`. Capture uses port 8877. The 53 pytest cases cover invoice and receipt layouts, supplier roles, multi-rate VAT, delivery references, scoring, review, concurrent edit protection, invalid files, access checks, formula escaping, duplicate detection, quantity and amount errors, rotated OCR, validation and provider failure. A Starlette TestClient deprecation warning remains with these pinned dependencies.

**Dataset** — exclusively synthetic, 14 four-document transactions plus two copied invoices, 34 native PDFs and 24 raster images split evenly between ordinary, rotated and blurred renders. Deliberate exceptions include missing dates, bad totals, changed delivery quantities and duplicates. All examples share one designed layout and three fictitious suppliers. These synthetic fixtures use known transaction links and seeded exceptions.

| Windows CPU, 58 documents | Agent | Single-pass OCR |
|---|---:|---:|
| Classification accuracy | 100% | 86.21% |
| Field precision | 99.12% | 98.98% |
| Field recall | 97.41% | 83.86% |
| Field F1 | 98.26% | 90.80% |
| Character error rate* | 0.10% | 11.11% |
| Exact peer matching | 100% | 86.21% |
| Discrepancy precision | 63.64% | 43.75% |
| Discrepancy recall | 100% | 100% |
| Strict success | 86.21% | 72.41% |
| Review rate | 37.93% | 51.72% |
| Mean processing time | 1370.3 ms | 2298.7 ms |
| Estimated API cost | $0 | $0 |

*CER uses cumulative Levenshtein edits over lowercased text without whitespace divided by reference characters. The agent OCR subset covers 24 raster inputs. The baseline renders all 58 inputs for OCR. These populations differ. Whitespace loss can hurt exact field scores without affecting CER.*

Both modes use the same verifier. The baseline skips native parsing and rotation retries. Field scores micro-average exact non-null key/value pairs including indexed item names, quantities and prices. Derived line amounts are checked separately. Matching requires the exact peer list. Issue metrics count unique document/issue-code pairs. A quantity conflict affects every peer. Strict success requires correct type, facts, links and issues together. Correctly identified exceptions can pass. Timing includes parsing, rendering, extraction and amortized batch verification, excluding UI, storage and file reads. The OCR model is reused in process. Concurrent OCR jobs ran during part of this test, so timings reflect shared CPU load.

Eight agent outputs failed strict scoring. Blurred scans dropped a quantity or merged supplier words, producing additional review flags. The run caught all labeled issues but only 14 of 22 flagged document/issue pairs matched labels. No external API calls were made. Vision quality and cost were not measured.

## Trust boundaries and limitations

Offline mode is the default. To enable the optional OpenAI image fallback, supply `OPENAI_API_KEY` through a server-side secret manager and explicitly set `ENABLE_VISION=1` before launch. The default model is `gpt-4o-mini`, configurable via `VISION_MODEL`. This sends rendered pages of incomplete extractions to an external provider and may incur charges. Use only approved material. The live integration was not tested. No keys belong in the repository or browser.

One upload body is admitted at a time with a 60-second body timeout. The app checks declared and streamed length against an 18,000,000-byte ceiling. PDF content keeps a separate 6,000,000-byte limit and a maximum of four pages. Split long PDFs before upload. Invalid inputs and rejected files do not create archive records.

For JPEG and PNG the app checks image dimensions before decoding. It accepts a single frame, up to 10,000 pixels on either side. PNG is capped at 13 MP. For JPEG originals up to 40 MP, the decoder must reduce the initial raster to 13 MP or below before loading it. OCR input is capped at 1,600 pixels on the long side. Excess files receive an error instead of being silently cropped or partially processed. Downsampling can lose small text.

The parser checks content, limits render dimensions and rejects encrypted inputs requiring a password. OCR work is serialized. The browser escapes source text, uses a same-origin session header, blocks framing and neutralizes common spreadsheet formula prefixes on CSV export. Vision receives untrusted content, no tools and a constrained response schema. Model suggestions need human review. Prompt instructions alone cannot guarantee safety.

This is a local single-user portfolio application. The session header is a browser request safeguard, not user authentication. Keep the port local. SQLite stores unencrypted previews and extracted data. PDF rendering runs in process without a hard timeout. Avoid hostile files and sensitive records. Production deployment needs sandboxed workers, authenticated roles, retention controls, stronger audit logging and independent approval of overrides. Long or mixed-layout documents, handwriting, hidden PDF text, split shipments, non-ISO dates, negative amounts, multiple currencies and unexpected columns can fail. The UI shows amounts without currency symbols. The audit rules still assume two decimal places. Reviewers edit item arrays as JSON. No payment or ERP action is executed.
