# Project overview

**Status:** all eight planned milestones are built and measured on synthetic invoices. It runs on one machine, for one reviewer.
**Start with** the [main README](../README.md) for the results and how to try it. This page covers how the system is put together, what it is allowed to do, and the terms the other notes use.

## The idea

**Reading an invoice is the easy part. Knowing which readings to trust is the job.** Every invoice comes from this project's own generator, so the right answer is always known and each check can be scored against it.

There were no accounts-payable staff to interview. The [persona and process map](discovery/ap-persona.md) are assumptions drawn from public material, and are labelled that way.

## The parts

```mermaid
flowchart TB
  gen["Invoice generator<br/>(makes pages and their right answers)"] --> pages["Page images"]
  subgraph container["Linux container"]
    intake["Intake"] --> flow["Review workflow<br/>(LangGraph)"]
    flow --> readers["Readers<br/>(OCR and vision model client)"]
    flow --> checks["Checks, verdict and re-reading"]
    flow --> gate["Policy gate<br/>(approvals and audit log)"]
    api["Review API"] --> flow
    flow --> db["SQLite files<br/>(ledger, workflow state)"]
  end
  pages --> intake
  readers --> ollama["Ollama, on the host"]
  screen["Review screen (React)"] --> api
  person["Reviewer"] --> screen
```

It is one Python application, not a set of services ([ADR 0001](decisions/0001-modular-monolith.md)). The workflow runs in a container because Windows blocked one of its libraries ([ADR 0013](decisions/0013-workflow-runs-in-a-linux-container.md)).

## What it may do on its own

Each action has a tier in [config/autonomy.json](../config/autonomy.json), which the software never changes itself.

| Action | Tier | What that means |
|---|---:|---|
| Record a correction as a label, record a re-reading, record a return to the vendor, change the vendor list | 1 | Recorded in the audit log; moves no money |
| Approve a clean invoice automatically | 2 | **Off.** It needs a track record and the owner's consent, and there is no way to give that consent yet, so a person approves clean invoices ([ADR 0016](decisions/0016-clean-invoices-in-a-batch-lane.md)) |
| Approve for payment, clear a duplicate or billing flag, approve a large payment, override a duplicate | 3 | One person must approve each one ([ADR 0012](decisions/0012-review-workflow-and-autonomy-gate.md)) |

"Approve for payment" only sets a status. Nothing here can move money.

## Privacy and safety

- **Everything runs on your machine.** The review API is published only on the local address, and the model runs in Ollama.
- **Invoice text is treated as data.** The model only fills in fields. Ordinary code makes every decision, so text on an invoice can't approve it.
- **Card and bank numbers are scrubbed** from the text sent with approval requests and from return-to-vendor reasons.
- **It has no login.** It assumes one trusted person at one computer.

## Terms used in these notes

The decision records, journal and evidence were written during the work, and they use some shorthand:

| Term | Meaning |
|---|---|
| The series | A set of portfolio projects planned together. Its planning folder is private. "Series ADR" means a decision recorded there |
| 03, Project 03 | This project |
| S1, Agent Paved Road | The project template this repository was generated from. The policy gate comes from it |
| Project 06 | A [separate fine-tuning project](https://github.com/analyticTalesmith/invoice-ocr-llm-finetune) that uses invoices from this project's generator. This project doesn't use its model |
| Project 05 | A separate evaluation tool |
| Milestone, slice | A stage of the plan, and a piece of work within it |
| The inbox | A private to-do list. What is still open is in [known issues](known-issues.md) |
| Jon | The author |

## Where to go next

- [Architecture journal](architecture-journal.md): how it was built, slice by slice.
- [Decision records](decisions/): what was chosen, and what was turned down.
- [Evidence](../evidence/README.md): every measurement and its method.
- [Known issues](known-issues.md): what is still wrong or missing.
- [Scaling path](scaling-path.md): what would change to serve many companies. This is a design, not something built.
- [Development](development.md): commands and setup.
