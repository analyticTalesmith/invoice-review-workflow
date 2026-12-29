# Runbook A.7: intake backlog and recovery

**What it covers:** pages arrive faster than they are read, or reading stops partway, for example because the vision model went away. Pages pile up in the incoming folder, or sit read but never routed.

**Who acts:** the operator of the workbench. No reviewer decision is needed.

## How the intake works

- **One page at a time.** `invoice-review intake <folder>` reads every page in the folder in name order: OCR, the vision model, the checks, recovery when it applies, then routing to a list.
- **Each page is one durable run.** Its id is the file's SHA-256, and LangGraph checkpoints it after every step (ADR 0012).
- **Sending a page again is safe.** A page already routed comes back as `already_received` and is not read twice. A page whose run stopped partway resumes from its last checkpoint.

## Symptoms

| You see | It means |
|---|---|
| `invoice-review backlog` shows `stuck` above 0 | Runs stopped before routing: the page was received, but never reached a list |
| The intake ends with a traceback naming Ollama or a connection error | The vision model was not reachable; the page it was on is stuck |
| Pages in the incoming folder are not in any list | The intake has not reached them yet, or has not been run since they arrived |
| Intake time per page well above 6 s, or above about 50 s on pages that need recovery | The GPU is shared or busy (see evidence/recovery-v1.md for the normal times) |

## Steps

1. **Look at the backlog.**

   ```powershell
   docker compose run --rm review-api python -m invoice_processing.review_server backlog
   ```

2. **If pages are stuck, fix the cause first.** Usually Ollama:

   ```powershell
   ollama list
   ```

   The vision model (`qwen3-vl:4b-instruct`) must be listed, and `http://localhost:11434` must answer.

3. **Run the intake again on the same folder.** Routed pages are skipped, and stuck ones carry on from their last checkpoint. Nothing is read twice.

   ```powershell
   docker compose run --rm review-api python -m invoice_processing.review_server intake /data/incoming
   ```

4. **Check that `stuck` is 0** with the backlog command.
5. **If one page stays stuck** after the cause is fixed, the page itself fails every time. Move it out of the incoming folder, and record it in the inbox with the error.

## What not to do

- **Do not delete the workbench's `checkpoints.sqlite` or `workflow.sqlite`** to clear a stuck page. Those files hold every waiting review and the reviewer's labels.
- **Do not rename a stuck page to get it read again.** The run is keyed by the file's content, not its name. A renamed copy resumes the same run.

## Drill

Proved by `test_a_run_that_stopped_partway_resumes_when_the_page_is_sent_again`, and by a live drill with Ollama made unreachable.
