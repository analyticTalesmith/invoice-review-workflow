# Development

Commands and setup for working on the code. The [README](../README.md) covers what the project does and how to try it.

This repository was generated from the Python variant of Agent Paved Road, a project template. Python dependencies are locked in `uv.lock`.

## Checks and tools

```console
uv sync --locked --all-groups
uv run python -m pytest  # not `uv run pytest`: Windows Smart App Control can block the pytest.exe launcher
uv run ruff check .
uv run pyright
uv run cyclonedx-py environment --output-format JSON --output-file sbom-python.cdx.json
npm ci
npm run sbom
npm run eval
invoice-processing
```

## Review workflow

The review workflow, its API and their tests run in a Linux container, because Windows Smart App Control blocks one of LangGraph's native libraries ([ADR 0013](decisions/0013-workflow-runs-in-a-linux-container.md)). Every payment action goes through the policy gate with one human reviewer ([ADR 0012](decisions/0012-review-workflow-and-autonomy-gate.md)); no payment is ever made, only a status set.

Both test runs must pass before a commit:

```powershell
uv run python -m pytest            # Windows: everything except the workflow and API
docker compose run --rm workflow-tests   # Linux: the workflow and API
```

To review invoices, put page PNGs (and optionally a JSON file per page with its `received_date`) in `.workbench\incoming`, then:

```powershell
docker compose run --rm -T review-api python -m invoice_processing.review_server intake /data/incoming
docker compose up -d review-api
cd ui; npm ci; npm run dev          # the review screen at http://127.0.0.1:5173
```

The API answers only on 127.0.0.1:8000. Ollama runs on Windows; the container reaches it at `host.docker.internal`. From Git Bash, prefix the intake command with `MSYS_NO_PATHCONV=1` so `/data/incoming` is not rewritten as a Windows path.

## Generator and OCR pilot

The generator uses Playwright's matching Chromium build. Set its browser location in PowerShell when using the project-local browser cache:

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = ".cache\playwright-browsers"
uv run playwright install chromium   # first time only
uv run invoice-pilot generate --seed 304 --output .cache\pilot-output
uv run invoice-pilot evaluate --input-dir .cache\pilot-output
uv run invoice-pilot generate-v1 --seed 304 --output .cache\v1-output
```

`invoice-pilot evaluate` runs RapidOCR locally through ONNX Runtime's CPU provider. The clean 20-invoice pilot was measured at 100% exact accuracy on its synthetic printed fields; this small clean sample does not predict performance on real or degraded invoices. It never falls back to a hosted OCR or model service.

## Evals and tracing

The starter eval uses a deterministic fake provider through the model gateway. It needs no model, API key, or paid service. Install Ollama and pull `qwen3:1.7b` only when you want to try a real local model. Set `OLLAMA_MODEL` if you use another installed model. If Ollama is stopped or the model is missing, the example returns a useful unavailable message.

Create an SBOM for the Python environment with the `cyclonedx-py` command above and for locked Promptfoo dependencies with `npm run sbom`. Build the container locally with `docker build --tag invoice-processing:local .`.

Every eval declares an `eval_kind` and `error_cost_profile`. The included profile set is `must-never-miss`, `must-never-falsely-flag`, `balanced`, and `ranked-not-gated`; see [`evals/README.md`](../evals/README.md). The starter uses an exact deterministic case with the balanced profile. Statistical calibration, confidence intervals, agreement, and validity analysis belong in the optional evaluation-statistics module, not this starter gate.

To inspect local traces, start Phoenix with `docker compose up -d`, then run the command. Open `http://localhost:6006`. Stop it with `docker compose down`; its local trace data remains in the named Docker volume.

The gateway accepts only loopback Ollama and trace endpoints. Spans contain provider, model, token counts, and outcome metadata; prompt and completion content are never recorded. Phoenix product analytics and Promptfoo telemetry/update checks are disabled by default. Promptfoo documents a possible one-time opt-out acknowledgment to its service; see its [telemetry FAQ](https://www.promptfoo.dev/docs/faq/).
