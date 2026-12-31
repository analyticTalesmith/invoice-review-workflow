# Invoice Processing

**Reading an invoice is the easy part. Knowing which readings to trust is the job.** This accounts-payable workflow reads scanned invoices on your own machine, checks them, and sends each one to a person with the reason it needs attention.

**Result: on 456 synthetic invoices, it accepted none of the 179 that contained an error.** It passed 91% of the correct ones without a warning.

![The review screen: an invoice flagged because its line amounts do not add up to its subtotal, with the fields it read outlined on the page](docs/images/review-flagged.png)

> [!WARNING]
> **This is a portfolio and learning project, not a tool for processing real invoices.**
>
> - **The data is synthetic.** Every invoice, vendor, and amount comes from this project's own generator. The one exception is an outside check that read invoices from FATURA, a public dataset, without storing them here. No real company's invoices were used.
> - **Don't use it to approve or pay real invoices.** It makes no payments: "approve for payment" only sets a status. It hasn't been audited or hardened for that use, and it comes with no warranty ([LICENSE](LICENSE)).

## Results

| Question | Result | Evidence |
|---|---|---|
| Does an invoice with an error get through? | **0 of 179 accepted** (true rate could be up to about 1.7%) | [checks](evidence/checks-v1.md) |
| Does it catch a repeated or double-billed invoice? | **0 of 78 accepted**: 76 flagged, 2 sent to review | [history](evidence/history-v1.md) |
| Does it mistake subscriptions and repeat orders for duplicates? | **0 of 80** raised a duplicate or billing flag | [history](evidence/history-v1.md) |
| When it flags an invoice, is there really an error? | **About 6 times in 10** (61%, interval 48–79%) if 5% of invoices have errors | [precision](evidence/precision-at-5.md) |
| How long does a batch take? | **50 invoices in 6 minutes** on one consumer GPU: 3 of 3 errors flagged, 3 of 47 correct ones flagged by mistake | [batch](evidence/batch-50.md) |
| Can it read layouts someone else designed? | **97% of key fields** (446 of 460) on 100 FATURA pages, reading only | [FATURA](evidence/fatura-v1.md) |

**What these numbers don't show:**

- **Nothing here was tested on real invoices.** The errors were planted by the same project that wrote the checks, so real mistakes may be of kinds it doesn't look for.
- **False alarms are the weak spot.** Most come from the model misreading an amount or a line's tax mark. At a 5% error rate, about 4 in 10 invoices sent to a person really have an error.
- **The false-alarm figures aren't from a fully untouched test.** A re-reading step raised flag precision from 41% to 50%, but its rules were revised between runs on the same pages. A later change to 61% was prompted by false alarms on those pages too. The 0 of 179 held throughout. The duplicate and billing figures were likewise rescored after two fixes made on that same set.

## How it works

```mermaid
flowchart LR
  page["Invoice scan"] --> ocr["OCR<br/>(RapidOCR)"]
  page --> vision["Local vision model<br/>(Qwen3-VL 4B)"]
  ocr --> agree["Compare the<br/>two readings"]
  vision --> agree
  agree --> checks["Check arithmetic, dates,<br/>vendor and past invoices"]
  checks -->|"doubtful reading"| reread["Re-read<br/>(3 steps at most)"]
  reread --> checks
  checks -->|"clean, $1,000 or less"| clean["Clean list"]
  checks -->|"everything else"| queue["Review queue"]
  clean --> person["A person decides"]
  queue --> person
  person --> status["Approve, hold or<br/>return to vendor"]
```

- **Two readers, not one.** The vision model reads the whole invoice. OCR then has to find seven of its values on the page: vendor, tax ID, invoice number, issue date, due date, subtotal and total. One it can't confirm is marked for a person instead of being trusted. Line items, taxes, shipping and discounts come from the vision model alone; the arithmetic checks are what catch a misreading there.
- **Ordinary code decides, not a model.** Arithmetic, dates, vendors and duplicates are checked by tested rules, so every flag has a reason a reviewer can read.
- **A doubtful reading gets a second look.** Fixed rules choose at most three re-reading steps, and none of them can clear a duplicate warning.
- **A person approves every invoice.** Clean, small invoices wait in a list that can be approved together. Known-bad invoices can be planted in it to test whether anyone is still looking.
- **Money limits are settings,** in [config/limits.json](config/limits.json).
- **Vendors and billing cycles are edited in the app,** and every change is recorded.

When an invoice looks like one already received, the screen shows both:

![The review screen comparing a duplicate invoice with the scanned original received earlier](docs/images/review-duplicate.png)

## Try it

**The quick look** needs [uv](https://docs.astral.sh/uv/) and Python, with no model or GPU. The tests use a browser to draw sample invoices, so the second line downloads one:

```console
uv sync --locked --all-groups
uv run playwright install chromium
uv run python -m pytest
```

**The full workflow** also needs Docker, Node.js, and [Ollama](https://ollama.com/) with the vision model (`ollama pull qwen3-vl:4b-instruct`). I ran it on Windows with an 8 GB GPU. In PowerShell:

```powershell
# 1. Generate 90 synthetic invoices (after the quick-look setup above)
uv run invoice-pilot generate-v1 --seed 304 --output .cache\v1-output

# 2. Put some of the page images in the intake folder
New-Item -ItemType Directory -Force .workbench\incoming
Get-ChildItem .cache\v1-output\*.png | Select-Object -First 20 | Copy-Item -Destination .workbench\incoming

# 3. Read and check them, then start the review screen
docker compose run --rm -T review-api python -m invoice_processing.review_server intake /data/incoming
docker compose up -d review-api
cd ui; npm ci; npm run dev
```

Then open http://127.0.0.1:5173. Everything stays on your machine: the API answers only on the local address, and no hosted model is called.

[docs/development.md](docs/development.md) covers the full test runs, tracing and the other commands.

## Find your way around

| To see | Read |
|---|---|
| How the parts fit together, and the terms these notes use | [Project overview](docs/README.md) |
| Why each main choice was made | [Decision records](docs/decisions/) |
| How it was built, slice by slice | [Architecture journal](docs/architecture-journal.md) |
| What is still wrong or missing | [Known issues](docs/known-issues.md) |
| What failed along the way | [What failed](evidence/what-failed.md) |
| Every measurement, with its method | [Evidence](evidence/README.md) |
| How it would grow to serve many companies (a design, not built) | [Scaling path](docs/scaling-path.md) |
| What to do when invoices back up | [Runbooks](docs/runbooks/) |

## License

[MIT](LICENSE). The FATURA results in `evidence/fatura-v1/` are scored against values from the FATURA dataset (CC BY 4.0); the attribution is in [evidence/fatura-v1.md](evidence/fatura-v1.md).
