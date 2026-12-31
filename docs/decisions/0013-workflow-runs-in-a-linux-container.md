# ADR 0013: The LangGraph workflow and review API run in a Linux container

- **State:** accepted (Jon, 2026-12-14: "I would REALLY like to learn LangGraph")
- **Date:** 2026-12-14
- **Applies to:** milestone 6 onward: workflow, review API, their tests
- **Related:** [ADR 0012](0012-review-workflow-and-autonomy-gate.md) (LangGraph, FastAPI), series ADR 0009 (local-first)

## Context

LangGraph 1.3 imports `meteorjson`, a native JSON library, from its SDK, its SQLite checkpointer and LangSmith.

- **The block:** Smart App Control is on and enforcing on the development PC. It blocks the unsigned `meteorjson` DLL. The Code Integrity log names the Smart App Control policy.
- **No narrow exception:** Smart App Control has no per-file exception. The only switch is off for the whole machine, so we keep it on.
- **Docker works:** Docker Desktop runs Linux containers, where the policy does not apply. A probe in the container found:
  - LangGraph and FastAPI import;
  - RapidOCR reads pages with output identical to Windows (3 of 3 sample pages, every line's text);
  - Ollama on the Windows host answers at `host.docker.internal:11434`.

## Decision

1. **Where code runs:** the workflow, the review API and their tests run in the Dockerfile's `dev` stage, with `src`, `tests` and `config` mounted, so code changes need no rebuild.
   - **Docker Compose services:** `workflow-tests` and `review-api`.
   - **Ports:** the API publishes on `127.0.0.1` only.
   - **Data:** the working data lives under the mounted `.workbench/` folder, which git ignores.
2. **Everything else stays on Windows:** the generator, the evaluation spikes, the rest of the test suite, and the React review screen, which only calls the API.
   - **Windows suite:** workflow and API test modules skip with a named reason when LangGraph cannot load (`pytest.importorskip`). The container run covers them.
   - **Two commands:** the README lists both test commands. Both must pass before a commit.
3. **Ollama address:** the vision reader's address becomes a setting, `OLLAMA_BASE_URL`, defaulting to `http://localhost:11434`.
   - **Allowed hosts:** loopback, plus `host.docker.internal`, which Docker Desktop resolves to this same machine. Any other host is refused at start-up.
   - **Data boundary:** page images still never leave the machine.

## Alternatives considered

- **A hand-rolled SQLite workflow on Windows:** one test command and no container, but Jon wants to learn LangGraph, and the brief names it.
- **Turning Smart App Control off:** it protects the whole machine, and on many builds turning it back on needs a Windows reset.
- **Older LangGraph pinned to before meteorjson:** orjson may be blocked too, and old pins drift from current docs.
- **Developing entirely in WSL2 or a dev container:** this would also clear the earlier h5py and pytest.exe blocks. It is a bigger change to the working setup, so it is parked in the inbox for Jon.

## Consequences

- Two test runs, on Linux and on Windows, and "it works" has to hold on both.
- Milestone 8 (k3d + Helm) starts from an image that already runs the workflow.
- Revisit if `meteorjson` gains a signature or reputation that Smart App Control accepts, or if development moves to WSL2.

## Notes

**2026-12-31: every test now runs on Linux** (Jon's call). Smart App Control began blocking the project's own unsigned `python.exe`, a file unchanged since 2026-12-13, so nothing in Python started on Windows. This replaces decision 2 for the tests and the type check.

- **The `test` image** adds to `dev` what only the tests need: Chromium's headless shell, Node.js for pyright, and a named account. The Compose service is `tests`, and it replaces `workflow-tests`.
- **Smart App Control stays on.**
- **One test fails there,** because Linux substitutes another font for Georgia (see [development](../development.md)). It is left failing, not loosened.
- **Pages drawn on Linux are not the ones the evidence was measured on,** since the fonts differ. Don't compare results across the two.
