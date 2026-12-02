# User Experience Audit

- **RiskGauge (`frontend/src/components/RiskGauge.jsx`):** Displays global risk score (`0-100`), TTF badge (`Beyond forecast horizon` when `>= 120m` or `AT THRESHOLD` when `0`), MTAD-GAT `Model Attribution` pill, and Cross-Attention `topInteraction` pill.
- **Alerts (`frontend/src/pages/Alerts.jsx`):** Separates `Acknowledge` from `False Positive` (`PATCH /api/alerts/{id}/false-positive`).
- **IncidentReports (`frontend/src/pages/IncidentReports.jsx`):** Displays `severity`, `generation_provider`, `retrieval_provider`, `cited_sop_sections` badges, executive summary, root-cause chain, and 4 prioritized actions.
