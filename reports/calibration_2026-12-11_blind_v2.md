# Calibration: 2026-12-11_blind_v2.csv

n = 327 (164 high, 163 low)

| Measure | Value |
|---|---|
| Rubric total, mean share of points (high) | 64% |
| Rubric total, mean share of points (low) | 63% |
| AUC, rubric total (0.5 = coin flip) | 0.52 |
| Spearman rho, rubric vs outlier score | 0.01 |
| Videos failing a hard gate (high / low) | 135 / 134 |

| Criterion | Weight v1 | Mean high | Mean low | AUC |
|---|---|---|---|---|
| hook | 2.0 | 1.15 | 1.13 | 0.51 |
| open_loops | 1.5 | 1.00 | 0.98 | 0.53 |
| emotion | 1.0 | 0.57 | 0.54 | 0.54 |
| pacing | 1.0 | 0.66 | 0.67 | 0.48 |
| tamil | 1.0 | 0.92 | 0.92 | 0.47 |
| shareability | 1.0 | 0.54 | 0.52 | 0.53 |
| greeting | not in rubric | 0.31 | 0.31 | 0.50 |
| recap_prev | not in rubric | 0.10 | 0.09 | 0.51 |
