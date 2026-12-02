# ML & Safety Integrity Audit

- **ONNX Artifacts Verified:** `mtad_gat.onnx` (opset 18), `patchtst_ttf.onnx` (opset 18), `risk_fusion.onnx` (opset 18).
- **Safety Invariants:**
  - Deterministic safety rules (`CrossAttnRiskScorer.score`) override ML probability (`score >= 85` on `CRITICAL` rule, `score >= 80` on gas above threshold).
  - `PatchTSTForecaster` uses raw physical units for TTF and falls back to `analytical_fallback` when ONNX is unavailable.
  - `ZoneFeatureBuffer` rejects negative/non-finite sensor readings and out-of-order timestamps.
