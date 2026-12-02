# Performance Audit

Measured via `python scripts/benchmark.py` (`1000` iterations, `CPUExecutionProvider`, `onnxruntime 1.20.2`):

| Component | P50 (ms) | P95 (ms) | P99 (ms) | Mean (ms) |
|---|---:|---:|---:|---:|
| MTAD-GAT | 0.469 | 0.792 | 8.981 | 0.700 |
| PatchTST | 0.562 | 0.963 | 10.288 | 0.773 |
| Cross-Attention | 0.282 | 0.418 | 0.992 | 0.353 |
| **Combined 3-model pipeline** | **1.316** | **2.463** | **13.321** | **1.825** |

- Combined P95 (`2.463 ms`) meets the `< 5.0 ms` target.
