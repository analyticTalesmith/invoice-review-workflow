# Generator v1 spike

This is throwaway code isolated from `src/`. It answers only whether a tiny seeded batch can render HTML with Jinja and write matching ground truth without external services. See [hypothesis.md](hypothesis.md) for the pre-run hypothesis and no-criteria.

Run from this directory with the isolated spike environment:

```powershell
.\.venv\Scripts\python.exe .\spike.py --seed 304 --output .\render-a
.\.venv\Scripts\python.exe .\spike.py --seed 304 --output .\render-b
```

Compare all files in `render-a` and `render-b` byte-for-byte. The 2-invoice output is still only a spike: its `split: "spike"` label is not part of the Project 06 data contract.

Keep the code and outputs here until Jon decides whether to discard it, keep it as a reference, or rebuild it in `src/` with pinned project dependencies.
