# The scaling path: from one desk to many organizations

**Status:** design, not built. **Date:** 2026-12-15.

This project runs on one machine for one reviewer. That was deliberate ([ADR 0001](decisions/0001-modular-monolith.md), [ADR 0012](decisions/0012-review-workflow-and-autonomy-gate.md)): measure first, then add infrastructure the measurements call for. This document says what would change, in what order, and **what would trigger each change**, if the system had to serve:

- a whole company, with many departments receiving invoices and one central accounts-payable team;
- many organizations, from a sole trader to a group with business clients, branches and locations.

Each change is tied to a limit in today's code, with the file it lives in. Nothing here is built. Building it before a trigger is met would add cost and failure modes with nothing to show for them.

## How to read it

- [Part 1](#part-1-what-limits-the-system-today) lists today's limits, each with where it is in the code.
- [Part 2](#part-2-the-shapes-of-organization-it-would-have-to-serve) lists the kinds of customer, and what each one needs that today's design lacks.
- [Part 3](#part-3-the-domain-model-that-serves-all-of-them) is the data model that serves all of them, and the one decision most of the rest depends on: **who the payer is**.
- [Part 4](#part-4-the-capabilities-quality-by-quality) goes through the qualities: scalability, reliability, correctness, security, compliance, privacy, operability and cost.
- [Part 5](#part-5-the-path-in-stages) is the path in stages, each with its trigger.
- [Part 6](#part-6-what-not-to-do) is what not to do.

---

## Part 1: What limits the system today

```mermaid
flowchart LR
  subgraph machine["One machine"]
    folder[/"incoming folder"/] --> intake["intake CLI"]
    intake --> wf["Workflow<br/>LangGraph + checks"]
    api["Review API<br/>FastAPI"] --> wf
    wf --> sqlite[("5 SQLite files<br/>workflow, ledger, checkpoints,<br/>audit, inbox")]
    wf --> ocr["RapidOCR<br/>in process"]
    wf --> ollama["Ollama<br/>qwen3-vl 4B on the GPU"]
    key[/"digest key file"/] --> wf
    cfg[/"autonomy.json<br/>limits.json"/] --> wf
  end
  reviewer(("one reviewer")) -->|"loopback only"| screen["Review screen"] --> api
```

| # | Limit | Where it is | What it would break first |
|---|---|---|---|
| L1 | **Intake speed.** 7.2 s a page end to end, so about 500 pages an hour. One worker runs each step in turn: OCR on the CPU (about 0.7 s), the vision model on an 8 GB GPU (about 2.1 s, [ADR 0009](decisions/0009-local-vision-model.md)), the checks, checkpoints and, for some pages, recovery re-reads (about 50 s on those, runbook A.7). | [evidence/batch-50.md](../evidence/batch-50.md) | Month-end volume. Reading, not the API, sets the pace, and much of it is serial work a pipelined worker could overlap. |
| L2 | **One writer.** Five SQLite files and a process lock (`threading.Lock` in `Workflow`). The API runs as one replica with the Recreate strategy. | `workflow.py`, `deploy/helm/.../api.yaml` | A second API replica, or intake running beside the server: two processes don't share the lock. |
| L3 | **History checks read the whole ledger.** `_context` loads every earlier invoice (`ledger.entries()`) for each new one, and a recovered invoice loads it twice. | `workflow.py` `_context`, `_recover`, `ledger.py` | Cost grows with every invoice ever recorded. The largest ledger measured is 323 invoices ([evidence/history-v1.md](../evidence/history-v1.md)), so where it stops being cheap is unmeasured. |
| L4 | **Checking and recording aren't one atomic step.** Two invoices from the same vendor checked at the same moment could each miss the other: a double bill not flagged. Today only the in-process lock prevents it. | `workflow.py` `_check` | Correctness, as soon as there are two workers. |
| L5 | **One identity, trusted by network position.** The reviewer comes from `INVOICE_REVIEWER` and must be in the policy's reviewers. The API trusts whoever reaches it: Compose publishes it on loopback only, and the API checks the request's host and origin. | [ADR 0012](decisions/0012-review-workflow-and-autonomy-gate.md), as-built notes 1 and 3; `review_api.py` | Any second person, or any network. ADR 0012 already says what a second reviewer triggers: the large-payment and override tools move to two approvers (tier 4), and the inbox gets authenticated identities. |
| L6 | **One global configuration.** One vendor list (from the generator's constants), one cadence table, one set of money limits, one policy file. | `review_server.py`, [ADR 0017](decisions/0017-money-limits-in-a-settings-file.md) | A second department with different vendors or limits. |
| L7 | **Pages on local disk,** stored as paths relative to `PAGES_DIR`. | `workflow.py` | A second machine. |
| L8 | **One audit chain** (hash-chained, append-only) and one HMAC key file on disk. | `autonomy/audit.py`, `autonomy/key.py` | Throughput: writers queue on one chain (correctly, inside `BEGIN IMMEDIATE`). Key rotation. Separating one tenant's records from another's. |
| L9 | **The model and traces stay on this machine.** Three guards accept only local host names: the vision reader's, the Ollama client's and the trace exporter's. | `vision.py` `_OLLAMA_HOSTS`, `ollama.py`, `telemetry.py` | A shared inference service or a central trace store. The local-only boundary is a choice, so it would become a per-tenant setting, applied in all three places, not a removed rule. |
| L10 | **Calibration belongs to one model and one page population.** Confidence is calibrated on our corpus ([ADR 0011](decisions/0011-reader-disagreement-and-calibrated-confidence.md)). On unseen layouts reading accuracy fell about 2 points, vision only ([evidence/fatura-v1.md](../evidence/fatura-v1.md)); calibration on them is unmeasured. | `confidence.py` | A new model version, or a tenant whose invoices look different. |
| L11 | **PNG pages only.** Intake takes `*.png` files: no PDF, no multi-page invoice, no structured invoice. | `workflow.py` `intake_folder` | Real inboxes: PDFs with several pages, and a growing share of structured e-invoices that need no reading at all. |

What does **not** limit it, and should be kept:
- **Content-hash idempotency:** a run's thread is the file's SHA-256, and the ledger refuses the same file twice.
- **Resumable runs:** checkpoints let a run continue after a crash, as runbook A.7 drills.
- **The gate as the only door to a payment action,** with its tiers.
- **Deterministic checks**, separate from reading.

These are the properties a distributed version needs. They are already there.

---

## Part 2: The shapes of organization it would have to serve

| Shape | Example | Who reviews | What they need that today lacks |
|---|---|---|---|
| **Solo** | A consultant paying their own suppliers | The owner, now and then | Sign-in, hosted storage, email intake. Little else. Today's design fits almost as it is. |
| **Small team** | A firm of 20, one bookkeeper | One or two people | Several reviewers with real identities, roles (bookkeeper versus owner approving large payments), and export to the accounting system. |
| **One company, many departments** | A manufacturer whose plants and offices each receive invoices | Department approvers, plus a central AP team | An **org hierarchy**: a department's budget owner approves and AP pays. Limits and vendors per department. Central AP sees across departments. Duplicate detection across departments of the same paying company. |
| **Central finance for a group** | A holding company with several legal entities, each with branches | Shared-service AP for all entities | **Legal entity as the payer:** taxes, vendor master and duplicate scope belong to the entity. Branches inherit settings from their entity. Group-level reporting. |
| **A provider serving many clients** | An outsourced bookkeeping firm handling invoices for 300 client companies | The firm's staff, per client | **Hard isolation between clients,** with one staff member working across several. Per-client configuration, billing and data retention. Often a client asks for its own data location. |
| **A large company as a platform customer** | An enterprise with thousands of suppliers and its own ERP and identity provider | Many teams | SSO, provisioning, ERP integration, structured e-invoices, its own encryption keys, possibly its own deployment. |

The last three are where architecture decisions bite, because two needs pull against each other:
- **Seeing across:** central AP must see across departments, and duplicate detection must too.
- **Separating:** a provider's clients must never see, or be compared with, each other.

The data model has to say exactly where each boundary falls.

---

## Part 3: The domain model that serves all of them

```mermaid
flowchart TD
  T["Tenant<br/>(the customer account, the isolation boundary)"]
  T --> P1["Payer: legal entity A<br/>(tax ID, vendor master, duplicate scope)"]
  T --> P2["Payer: legal entity B"]
  P1 --> U1["Org unit: Plant North"]
  P1 --> U2["Org unit: Head office"]
  U2 --> U3["Org unit: Marketing"]
  P2 --> U4["Org unit: Branch East"]
  T -.->|"settings inherited down,<br/>overridden lower"| U3
```

- **Tenant:** the account and the isolation boundary. Nothing is compared or shown across tenants, ever. A provider serving 300 clients has 300 tenants, plus staff who belong to several.
- **Payer:** the legal entity that owes the money. This is the decision most others depend on:
  - **Duplicate and double-billing checks are scoped to the payer.** The same supplier invoicing Plant North and Marketing for the same order is a double bill, because the same company pays twice. Today's check compares within one vendor (`history_matches`). At scale it compares within payer and vendor.
  - **The vendor master belongs to the payer,** since suppliers contract with a legal entity.
  - **The shard key is the tenant, and within a very large tenant the payer** (see scalability below). The duplicate check then never crosses a shard.
- **Org unit:** a department, branch or location, nested to any depth. It decides **who approves** and **which settings apply**, not what counts as a duplicate.
- **Settings inherit down the tree:** money limits (ADR 0017), the policy file's tiers and reviewers, cadences and approval chains. They are set at the tenant and overridden lower down, and each change is audited.
  - **ADR 0017's rules carry over:** the person a limit controls can't change it, and the clean-list limit stays below the large-payment one at every node.
  - **New:** a lower level may make a rule stricter, never looser, unless a role with that power allows it.
  - **What it replaces:** settings changed at run time, per node, would need a new ADR replacing ADR 0017's decisions 1, 4 and 5 (read once at start, waiting invoices keep their list, a change is a deploy).
- **People** have roles per node: submitter, approver up to an amount, AP processor, auditor, administrator. Access is the role plus the node (RBAC scoped by node, with attributes for amounts).

**Routing then answers two questions:**
1. **Is it safe?** The checks and the gate, as today.
2. **Who decides?** The approval chain of the org unit the invoice is coded to, by amount. Today one reviewer decides everything. This is the largest functional change.

---

## Part 4: The capabilities, quality by quality

### Scalability

| Need | Capability | Replaces |
|---|---|---|
| Read more pages an hour | **A work queue and a pool of reader workers.** The GPU workers scale on queue depth (for example with KEDA), across month-end peaks. | L1: intake reading in sequence |
| More than one API process | **Postgres** for workflow state, ledger, inbox and audit. LangGraph's Postgres checkpointer. A stateless API behind a load balancer. This would supersede ADR 0010 decision 1 (the SQLite ledger) and ADR 0012 decision 2 (the SQLite checkpointer). | L2: SQLite and the process lock |
| History checks at millions of rows | **Indexed lookups,** loading only the candidates for each rule: (payer, vendor key, invoice number) for reused numbers; (payer, vendor key, issue date) and (payer, vendor key, received date) for the double-billing window, which checks both dates so that a misread issue date can't hide a double bill (ADR 0010); the last accepted row for recurring vendors. The vendor key is stored as a column, not computed in Python. | L3: the full scan |
| Very large tenants | **Partitioning by tenant,** then by payer. Sharding only when one Postgres can't keep up, with tenant (and payer) as the key, so no check crosses a shard. | Nothing yet: one database is enough for a long way |
| Blast radius | **Cells:** groups of tenants on their own stack (database, queue, workers), with a thin router in front. A failure, a bad deploy or a noisy tenant affects one cell. | Nothing: one stack |

The arithmetic for workers, from the measured 500 pages an hour for one serial worker:
- **Workers needed** = peak pages an hour ÷ 500. A pipelined worker, overlapping OCR on the CPU with the next page's vision call, would do more; that is unmeasured.
- **Example:** a tenant receiving 50,000 one-page invoices a month, a third of them in the last 3 days, gets about 16,700 in 72 hours.
  - **Spread evenly,** that is 230 an hour: 46% of one worker.
  - **But month-end isn't even.** At twice the average in busy hours it is 460 an hour (92%). At three times it is 690, more than one worker can take.
  - **Several pages per invoice,** and the pages that need recovery (about 50 s each), push it higher still.
  - **So:** one GPU on average, a second for the peak, and the queue absorbs the rest.
- **The GPU count grows with the total peak across tenants.** Many small tenants sharing one pool use it better than one GPU each, with each tenant's share capped (see noisy neighbours).

Caching matters less than it seems:
- **There is no reading cache today, and none is needed yet.** The content hash is the run key: the same file gets one run, and the workflow store and the ledger refuse it twice.
  - **That key must become tenant plus hash, never the hash alone:** the unique keys, the ledger column and LangGraph's thread id all change.
  - **Otherwise** a supplier's identical PDF sent to two tenants would come back to the second as "already received", pointing at the first tenant's invoice. Any future cache follows the same rule.
- **Vendor masters and settings** can be cached briefly per tenant. Invalidating them on change is simple, because only administrators change them.

### Reliability

- **At-least-once queue, idempotent consumers.** The content hash is already the idempotency key, so a delivered-twice page is one run.
- **Runs resume from checkpoints.** Already built: a stopped run continues when sent again (runbook A.7). At scale, a sweeper re-queues runs that stopped partway.
- **Retries with a dead-letter queue.** A page that fails three times goes to a person with the error, not back into the queue forever.
- **The outbox pattern for anything leaving the system,** such as ERP export or notifications. The state change and the message are written in one transaction, then sent. An approved invoice is never paid twice or lost between systems.
- **Degrade safely.** If the model service is down, pages wait. They are never accepted unread. Only a person approves a payment, in every failure mode, as long as `auto_approve_clean` stays without consent (tier 2, [ADR 0016](decisions/0016-clean-invoices-in-a-batch-lane.md)).
- **Backups:** Postgres point-in-time recovery, and object storage with versioning for pages. A restore drill is part of the runbooks, with RPO and RTO targets chosen per service tier.
- **Backpressure:** intake accepts pages while the queue fills, and reports the backlog (the `backlog` command, runbook A.14). Reading slows down; nothing is dropped.

### Correctness under concurrency

This is the part a scaled version is most likely to get wrong:
- **A duplicate must be caught even when the two copies arrive at the same second** (L4).
- **What makes it hard:** a duplicate here is a **flag, not a rejection.** The second invoice is recorded in the ledger, shown side by side, and a person may override the flag (ADR 0010, ADR 0012). A returned invoice's reissue may reuse its number (ADR 0015). So no unique constraint on the invoice number can do the job: the flagged second invoice must still be recorded.
- **Options:**
  1. **A transaction-scoped Postgres advisory lock** (`pg_advisory_xact_lock` on a hash of payer and vendor key), held across checking and recording. One invoice per vendor at a time per payer; different vendors run in parallel. Transaction-scoped, because session locks don't survive a connection pooler.
  2. **Partition the queue by (payer, vendor key),** so one consumer handles a vendor at a time.
- **Recommended: option 1,** with:
  - the unique constraint the ledger already has on the file hash (made tenant plus hash) as the backstop for the same file;
  - a test that sends two copies of one invoice at the same moment and expects one flag.

  Option 2 ties correctness to queue configuration, which is easy to break quietly.
- **What the lock can't fix:** a misread vendor name gives a different vendor key, so the two copies are never compared. That limit is in ADR 0010 already. At scale it argues for matching vendors by tax ID from the vendor master, not by name.

### Security and isolation

| Concern | Today | At scale |
|---|---|---|
| Identity | One name from an environment variable, trusted by loopback (L5) | **SSO (OIDC or SAML)**, provisioning by SCIM, MFA from the identity provider |
| Authorization | One reviewer, everything | **Roles per org-unit node,** approval limits by amount, and **separation of duties**: whoever corrects an invoice's reading can't also approve it above a set amount. This starts with ADR 0012's own rule for a second reviewer: large payments and duplicate overrides need two approvers (tier 4). |
| Tenant isolation | One tenant | **Pool:** shared tables with `tenant_id` and Postgres row-level security, so a missing filter in code returns nothing, not someone else's data. That holds only if the application connects as a role that doesn't own the tables (or with `FORCE ROW LEVEL SECURITY`) and sets the tenant per transaction (`SET LOCAL`), which matters behind a connection pooler. LangGraph's checkpoint tables have no tenant column, so the tenant goes into the thread id, or each tenant gets its own schema. **Silo:** a separate database or cell for tenants that require it. Every request carries the tenant from the signed token, never from the request body. |
| Keys | One HMAC key file (L8) | **A KMS with a key per tenant** (envelope encryption). A tenant may bring its own key. Rotation is scheduled and audited. |
| Cross-site requests | The origin check (ADR 0012) | Kept, plus CSRF tokens once there are cookies across subdomains |
| Pages | Local files (L7) | **Object storage with a prefix per tenant,** encrypted with the tenant's key, reached only through short-lived signed URLs |

### Auditability and compliance

- **One audit chain per tenant,** not one global chain (L8). Writers then don't contend, and a tenant's chain can be exported or verified on its own. A periodic hash of each chain's head is stored somewhere the operator can't edit, so tampering by the operator is visible too.
- **Every settings change is an audit event,** including limits, tiers, approvers and vendor master entries. ADR 0017's "the reviewer can't widen their own list" becomes an enforced rule with a record.
- **Retention per tenant and jurisdiction:** invoice records often have to be kept for years. Deletion at the end is itself audited.
  - The audit log already holds identifiers, not content, so it can outlive the pages.
  - **The checkpoints hold each page's full OCR text** (ADR 0012, as-built note 4), so retention, encryption and deletion must cover them as well as the pages.
- **Seeding** (ADR 0016) becomes a control the operator can show an auditor: each reviewer's catch rate, per period.

### Privacy and data residency

- **The local-only boundary becomes a per-tenant policy** (L9). One tenant may allow a hosted model. Another requires the model to run in its region or its own cell. The guard stays; its allowed hosts come from the tenant's policy, not a constant.
- **Region pinning:** a tenant's cell lives in the region it chose, and its pages, ledger, audit and model calls stay there.
- **Card and bank numbers:** today they are scrubbed from the review summary and return reasons (`redact.py`), and the workflow writes no logs. At scale, every log, trace, support tool and analytics export that carries page text needs the same scrubbing.

### Model lifecycle

- **Pin the model per tenant,** and roll out a new one like any risky change: shadow-read a sample, compare, then switch.
- **Recalibrate per model** (L10). Confidence calibration belongs to a model and a page population, so a new model, or a tenant with unfamiliar layouts, gets a new calibration before its confidence routes anything to the clean list. Until then, its invoices go to full review.
- **Watch for drift per tenant:** flag rate, false-flag rate (reviewer approves a flagged invoice) and the seeded catch rate, compared with that tenant's baseline.
- **Widen intake** (L11). Today it reads PNG pages only.
  - **PDFs with several pages** come first: most real invoices arrive that way.
  - **Structured e-invoices skip reading.** A UBL invoice, for example one delivered over the Peppol network, needs an access point or a parser, then goes straight to the checks.
  - **The reading share shrinks** as e-invoicing mandates spread.

### Operability

- **SLOs per tenant tier,** for example:
  - time from arrival to ready-for-review, 95th percentile;
  - share of pages read without a person's correction;
  - API availability.
- **Per-tenant metrics and traces** (OpenTelemetry is already in the project), so one tenant's slowdown is visible as theirs.
- **Runbooks become alerts:** A.7 (stuck intake) and A.14 (approval backlog) are the first two, with their thresholds per tenant.

### Cost and fairness

- **The GPU is the cost.** Metering pages read per tenant gives both the bill and the capacity plan.
- **Noisy neighbours:** a fair-share queue, with each tenant's maximum share of the reader pool capped. One tenant's month-end can't starve another's.
- **Two lanes:** an interactive one (a page a reviewer is waiting on) and a bulk one (backfills, migrations), so bulk never delays someone at the screen.

---

## Part 5: The path in stages

Each stage is entered when its trigger is measured, not before.

```mermaid
flowchart LR
  S0["Stage 0 (today)<br/>one machine, one reviewer"] -->|"a second reviewer,<br/>or the machine can't be down"| S1["Stage 1<br/>one team, in production"]
  S1 -->|"a second department<br/>with its own approvers"| S2["Stage 2<br/>one company,<br/>org hierarchy"]
  S2 -->|"a second organization"| S3["Stage 3<br/>multi-tenant"]
  S3 -->|"one database can't keep up,<br/>or a tenant needs its own region"| S4["Stage 4<br/>cells and regions"]
```

### Stage 1: one team, in production

**Trigger:** a second person must review, or the service must survive the machine going down.

```mermaid
flowchart LR
  mail[/"email or upload"/] --> api
  idp["Identity provider (SSO)"] -.-> api
  api["Review API x N<br/>(stateless)"] --> pg[("Postgres<br/>state, ledger,<br/>checkpoints, audit, inbox")]
  api --> obj[("Object storage<br/>pages")]
  api --> q[["Queue<br/>(once reading scales out)"]]
  q --> w["Reader worker<br/>(GPU; a pool later)"]
  w --> pg
  w --> obj
  w --> model["Model server"]
  kms["KMS"] -.-> api
  kms -.-> w
```

- **What changes:**
  - SQLite → Postgres (L2), local disk → object storage (L7), key file → KMS (L8).
  - Loopback trust → SSO and roles (L5), with ADR 0012's two-approver rule for large payments and overrides.
  - Full ledger scan → indexed lookups (L3), with the advisory lock (L4).
  - **The API and intake become two processes** of the same package. That is safe only once Postgres and the lock replace the in-process lock.
- **What stays:**
  - **One codebase and one deployable** (ADR 0001); only the entry point differs.
  - **One GPU worker** for reading, until the next trigger.
- **Cost:**
  - Postgres operations, and the new seams this needs. Today only the page reader and region reader are interfaces. The workflow store, ledger, checkpointer, audit log, page storage and key loader are built directly from file paths, and each needs an interface with a Postgres, object-storage or KMS version.
  - Concurrency tests, including two copies of an invoice checked at the same moment.
- **Breaks:** nothing in the check rules, the gate or the screen, once those seams exist.

### Scaling out reading (at any stage)

**Trigger:** a measured peak above what one worker reads (about 500 pages an hour), or reading needs to run on other machines than the API. That is ADR 0001's own condition for a queue: measured throughput, failure isolation or independent release.

- **What changes:** a queue, and a pool of reader workers on GPU machines, scaled on queue depth (for example with KEDA). **This is the only part that becomes its own deployment,** and only because it needs different hardware, not because the code needed splitting.
- **Cost:** a queue to run, a dead-letter path, and a sweeper for runs that stopped partway.

### Stage 2: one company, an org hierarchy

**Trigger:** a second department with its own approvers or vendors, or central AP asking to see across departments.

- **What changes:**
  - Payer and org-unit tables. Invoices are coded to an org unit, by the submitter or by rules such as the PO number or the ship-to address on the page.
  - Settings inherit down the tree (L6).
  - Approval chains by org unit and amount.
  - **Duplicate scope moves from one vendor list to payer and vendor.**
  - Export to the ERP through the outbox.
- **Cost:**
  - Approval-chain configuration is the biggest product surface to build.
  - Coding invoices to the right department is a new source of error, with its own review step.
- **Breaks:** the single "review queue" becomes one queue per approver. The clean list (ADR 0016) becomes one per approver too.

### Stage 3: multi-tenant

**Trigger:** a second organization.

- **What changes:**
  - A tenant on every row, with row-level security.
  - The tenant comes from the token.
  - Every unique key and run id becomes tenant plus hash.
  - A key per tenant.
  - Configuration per tenant: vendors, limits, tiers, model policy and retention.
  - Fair-share queues and metering.
  - Audit chains per tenant.
- **Pool or silo:** pool by default. A silo (own database or cell) for tenants that pay for it, or whose regulation demands it.
- **Cost:**
  - Every query and test must prove isolation. A test suite runs each API call as tenant A against tenant B's data and expects nothing back.
  - Support tooling needs controlled, audited access across tenants.
- **For a provider serving many clients:** staff belong to several tenants. The screen switches tenant explicitly and never shows two tenants' invoices in one list.

### Stage 4: cells and regions

**Trigger:** one Postgres can't keep up even after partitioning, a tenant needs its own region, or an incident must not take down every tenant.

```mermaid
flowchart TD
  r["Router<br/>tenant → cell"] --> c1
  r --> c2
  r --> c3
  subgraph c1["Cell 1: shared, region A"]
    a1["API + workers + Postgres + queue"]
  end
  subgraph c2["Cell 2: shared, region B"]
    a2["API + workers + Postgres + queue"]
  end
  subgraph c3["Cell 3: one large tenant, its own keys and model"]
    a3["API + workers + Postgres + queue"]
  end
```

- **What changes:**
  - A thin router maps each tenant to its cell. Each cell is a full Stage 3 stack.
  - A tenant moves between cells by a planned migration, not by resharding a shared database.
- **Cost:** many stacks to run. It's worth it only with automation that deploys and upgrades every cell the same way. The Helm chart is the start of that.

---

## Part 6: What not to do

- **Don't split the modules into microservices.** The checks, the gate, routing and the ledger change together and share a transaction. Splitting them adds network failures to the one place that needs atomicity (L4). Only the readers move out, for hardware reasons.
- **Don't shard before partitioning, or partition before indexing.** L3 is fixed by an index long before it needs a second database.
- **Don't share a cache across tenants,** even for the same supplier's invoice.
- **Don't scope duplicate checks to departments.** The payer is what pays twice.
- **Don't let a model change route invoices before it is recalibrated.**
- **Don't build multi-region before a tenant asks for it.** It is the most expensive stage and the easiest to defer.

## What would change this plan

- **If most invoices arrive as e-invoices,** reading stops being the bottleneck and the GPU stage shrinks. The order of stages 1–2 matters less than the ERP and approval work.
- **If a hosted model is allowed by most tenants,** the reader pool becomes an API dependency, and the cost and residency questions move to the provider contract.
- **If one customer is far larger than the rest,** that customer starts in its own cell, and stages 3–4 come in the other order.
