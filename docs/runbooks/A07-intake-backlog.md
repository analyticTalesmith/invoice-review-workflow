# Runbook A.7: intake backlog and recovery

**What it covers:** pages arrive faster than they are read, or reading stops partway, for example because the vision model went away. Pages pile up in the incoming folder, or sit read but never routed.

**Who acts:** the operator of the workbench. No reviewer decision is needed.

## How the intake works

- **One page at a time.** `invoice-review intake <folder>` reads every page in the folder in name order: OCR, the vision model, the checks, recovery when it applies, then routing to a list.
- **Each page is one durable run.** Its id is the file's SHA-256, and LangGraph checkpoints it after every step (ADR 0012).
- **Stopped runs carry on by themselves** when the server starts and after each intake (ADR 0022). A page that killed the process three times in a row waits for "Try again".
- **Every file is accounted for.** The intake reads PNG pages directly in the folder. Anything else in it is listed as not read.
- **Sending a page again is safe.** A page already routed comes back as `already_received` and is not read twice. A page whose run stopped partway resumes from its last checkpoint.

## Symptoms

| You see | It means |
|---|---|
| `invoice-review backlog` shows `stuck` above 0 | Runs stopped partway: a page never reached a list, or a decision's result was not saved. Each is listed with its error. A page being read right now also counts, without an error |
| The intake prints `failed` for a page, with an error such as `ConnectionError`, and exits with 1 | That page failed; the others were still processed. `ConnectionError` or a timeout usually means the vision model was not reachable |
| The intake or `backlog` prints `not read` for a file | `not_a_page`: it isn't a PNG. `subfolder`: the intake doesn't look inside folders. `waiting`: an intake is still running, or was cut short. Otherwise the error that stopped it. The intake exits with 1 |
| `backlog` shows `blocked` above 0 | The approval policy refused the invoice, for the reason shown |
| "Needs attention" appears on the review screen | The same stuck and blocked invoices, and files that were not read |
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

   One page can also be resumed with "Try again" on the review screen.

4. **Check that `stuck` is 0** with the backlog command.
5. **If one page stays stuck** after the cause is fixed, the page itself fails every time. Move it out of the incoming folder, and record it in the inbox with the error.
6. **If a decision was not saved,** restart the server, run the intake, or press "Finish saving it" on the review screen. The decision already given stands, and it can't be changed there.
7. **If an invoice is blocked,** fix the reason in `config/autonomy.json`, restart the API, and press "Send it again" on the review screen.
8. **If a file was not read,** convert it to PNG or move it out of its subfolder, then run the intake again.

## What not to do

- **Do not delete the workbench's `checkpoints.sqlite` or `workflow.sqlite`** to clear a stuck page. Those files hold every waiting review and the reviewer's labels.
- **Do not rename a stuck page to get it read again.** The run is keyed by the file's content, not its name. A renamed copy resumes the same run.

## Drill

Proved by `test_a_run_that_stopped_partway_resumes_when_the_page_is_sent_again`, and by a live drill with Ollama made unreachable. `test_one_failing_page_does_not_stop_the_intake` and `test_an_approval_that_could_not_be_saved_is_visible_and_can_be_finished` cover the rest. `tests/test_no_invoice_lost.py` kills the process at every write.
