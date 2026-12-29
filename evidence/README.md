# Evidence guide

Store dated evidence that supports a user-visible claim, eval, design decision, or acceptance check.

Each record should say what was run, exact commands/tool versions, environment, expected and observed result, limitations, and links to relevant decisions/cards. Separate verified, partially verified, and unverified work.

Use synthetic fixtures. Never store credentials, tokens, private prompts, personal records, or production data. Redact machine-specific paths and identifiers before sharing evidence.

## Where each finish-line claim is (project 03 handoff)

| Claim | Evidence |
|---|---|
| The 50-invoice batch, recorded | [batch-50.md](batch-50.md) |
| The review screen, on video | Recorded by Jon (not yet in this folder) |
| The clarity × scan-quality heatmap | [calibration-v1/heatmap.svg](calibration-v1/heatmap.svg), in [calibration-v1.md](calibration-v1.md) |
| Flag precision at a realistic 5% error rate | [precision-at-5.md](precision-at-5.md) |
| Duplicates and double billing against subscription false alarms | [history-v1.md](history-v1.md): 0 of 56 recurring charges and 0 of 24 repeat orders drew a history flag |
| DSPy against hand-written prompts | [dspy-v1.md](dspy-v1.md) |
| The k3d deploy | [k3d-v1.md](k3d-v1.md) |
| Approval-fatigue seeding | [batch-lane-v1.md](batch-lane-v1.md) |
| Runbooks A.7 and A.14 | [docs/runbooks](../docs/runbooks/), drilled in tests and on the dev workbench |
| Outside check on real-style invoices | [fatura-v1.md](fatura-v1.md) |
| Bounded recovery (demo moment 3) | [recovery-v1.md](recovery-v1.md) |
