# ADR 0001: Keep the invoice system a modular monolith

- **State:** accepted
- **Date:** 2026-12-12
- **Applies to:** the Python invoice-processing application

## Context

The project will grow from a synthetic generator into extraction, deterministic checks, history, and a review workflow. Jon wants the design to accommodate that growth without starting with infrastructure that makes early learning harder. The series' default is a modular monolith, with ports only at real boundaries that have or soon need a second implementation or a test fake.

## Decision

Keep one deployable Python application with cohesive modules and a visible composition root. Keep generator logic, rendering, and later workflow concerns in clear module boundaries. Add an adapter or port only where an actual second implementation or test fake warrants it. Do not introduce services, queues, or distributed orchestration to the generator spike.

## Alternatives considered

- **A single script with all future concerns inline:** cheapest initially, but makes later extraction and review responsibilities harder to isolate.
- **Separate services or a task queue now:** offers independent deployment and scaling, but adds operations and coordination before the project has measured a need.
- **Modular monolith (chosen):** keeps local setup simple while making later module-level changes possible; boundaries still need tests and clear ownership.

## Consequences

- The spike may use a compact module layout to probe interfaces, but it remains disposable and does not define production packages.
- Future modules stay in-process unless measured scale, isolation, or reliability needs justify another deployment boundary.
- The project accepts some module-boundary discipline and may later need a migration if a genuine operational boundary appears.

## Revisit when

Measured throughput, failure isolation, or independent release needs cannot be met within the modular monolith without disproportionate cost.
