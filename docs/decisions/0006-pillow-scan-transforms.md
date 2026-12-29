# ADR 0006: Simulate scan damage with seeded Pillow transforms, not Augraphy

- **State:** accepted
- **Date:** 2026-12-13
- **Applies to:** synthetic invoice generator v1 (scan-quality factor)
- **Series reference:** the generator spec names Augraphy for scan quality

## Context

ADR 0005 separates scan quality (none, light, heavy) from layout clarity and requires truth regions that point into the transformed PNG. The generator spec suggests Augraphy. The generator's hard requirements are byte-identical output for the same seed and exact region geometry after the transform.

## Decision

Implement the scan factor in `generator_v1.apply_scan` with Pillow only: a seeded rotation (light 0.3–1.0°, heavy 1.0–2.5°, either direction) with the canvas expanded, a fold shadow and coffee-ring stains (heavy only), reduced contrast, Gaussian blur, and additive noise drawn from `random.Random(seed).randbytes`. Scanned pages are saved as grayscale. Field boxes are rotated with the same angle and stored as the axis-aligned envelope on the output image.

## Alternatives considered

- **Augraphy (spec default):** richer, more realistic degradations (ink bleed, bad photocopy, folding). But it adds OpenCV, scikit-image and numba to the dependency tree, its augmentations draw from global NumPy randomness, and geometric augmentations do not return the transform, so region mapping and byte-level reproducibility would need extra work.
- **Pillow transforms (chosen):** Pillow is already a pinned dependency; every random draw comes from one seeded `random.Random`; the only geometric change is a rotation whose mapping is computed exactly and tested.

## Consequences

- Same seed, same tool versions → byte-identical scanned PNGs (checked by `tests/test_generator_v1.py`).
- Damage is less varied than Augraphy's: no perspective warp, ink bleed, or shadows from page curl. OCR results on `heavy` are therefore optimistic relative to real phone photos.
- Axis-aligned envelopes of rotated boxes are slightly larger than the text they cover; evidence scoring should use overlap, not exact equality.

## Revisit when

Milestone 5 measures the clarity × scan heatmap and `heavy` turns out not to degrade extraction measurably, or a reviewer judges the scans unrealistic. Then try Augraphy in a spike behind the same `apply_scan` signature.
