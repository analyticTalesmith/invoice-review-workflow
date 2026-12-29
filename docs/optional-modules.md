# Optional modules

The paved road's core stays small. Add a module only when a project needs its behavior; none of these modules is installed or enabled by default. Each module should preserve a local, zero-incremental-cost path. A hosted service, paid plan, account, or key must remain an explicit project-owner choice, with the local alternative documented.

| Module | Adds | Keep optional because |
|---|---|---|
| Evaluation statistics | Agreement, calibration, uncertainty intervals, and construct-specific measurement | These methods need suitable labels, sample sizes, and interpretation; a starter exact eval cannot support them |
| Local retrieval and storage | A retrieval port and a simple local implementation for projects that need persistent knowledge | Many agents need no index or durable state; SQLite/files are the first local options |
| Additional model providers | Adapters for providers beyond the default local Ollama gateway | Credentials, data egress, terms, and possible usage charges vary by provider |
| Red-team evaluation | Prompt-injection and adversarial-input fixtures with regression gates | Threats depend on each project's tools, data, and boundaries |
| Approval review interface | A keyboard-accessible local inbox for evidence and consequential decisions | Projects may already have a trusted host UI; a UI does not authenticate approvers by itself |
| Trace exporters | Optional exporters beyond local Phoenix | Exporting traces can move sensitive metadata off-device and requires an explicit destination decision |

Before enabling one, record the user outcome, the simpler alternative, data and cost boundaries, the failure behavior, and evidence that shows it works. Do not imply a module is installed, secure, or statistically valid merely because this catalog lists it.
