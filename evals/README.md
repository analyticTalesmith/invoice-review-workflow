# Eval cases and error-cost profiles

Every case records its evaluation kind and one error-cost profile. The profile communicates which kind of error matters most; it does not calculate a decision threshold or statistical claim by itself.

| Profile | Priority | Default use |
|---|---|---|
| `must-never-miss` | False negatives are unacceptable; favor recall and route extra flags for review. | Safety or privacy constraints |
| `must-never-falsely-flag` | False positives are unacceptable; protect legitimate cases from being blocked. | Access or correctness gates |
| `balanced` | Consider false negatives and false positives together. | Ordinary exact regression checks |
| `ranked-not-gated` | Report an ordered score without pass/fail. | Preference or subjective quality |

These profiles align with the S1 series' 05 eval-platform brief. The starter runs an exact check only. It does not claim psychometric reliability, validity, judge calibration, confidence intervals, fairness, or real-world quality. Those analyses are optional modules for a later project.
