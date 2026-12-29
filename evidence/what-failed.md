# What failed

Recorded the day it failed.

## 2026-12-13

- **Non-deterministic screenshots.** The v1 reproducibility test failed with one PNG in 90 (`inv-000086`, template `typical-05`) differing between runs. A stress run showed two different hashes across 18 renders of the same HTML. Waiting for `document.fonts.ready` plus two animation frames gave 18/18 identical renders, but the full test still failed once more. Sizing the viewport to the page before capture (instead of `full_page=True`) was added after that; since then, six regenerations and every suite run have been byte-identical. Treat any future reproducibility failure as a regression in this area first.
- **Docker engine not responding.** `docker info` and `docker version` hung with Docker Desktop's processes running, so `docker build` (the last CI step) is **unverified** for the Python 3.14 image.
- **`npm audit`: three critical advisories** in `cross-spawn` (Windows command and argument injection), pulled in by the dev-only `promptfoo` toolchain. Production dependencies audit clean. Not fixed: `npm audit fix --force` would make breaking upgrades. Listed in [known issues](../docs/known-issues.md).
