# API Audit

- `GET /api/risk-score` & `GET /api/dashboard`: Returns `risk_score`, `risk_level`, `zone_risks`, `triggered_rules`.
- `GET /api/alerts`, `PATCH /api/alerts/{alert_id}/acknowledge`, `PATCH /api/alerts/{alert_id}/false-positive`, `DELETE /api/alerts/{alert_id}`: Verified in `backend/api/alerts.py`.
- `WebSocket`: Broadcasts `sensor_update`, `equipment_update`, `permit_update`, `risk_score` (enriched with `ttf_minutes`, `limiting_gas`, `top_interaction`), and `alert`.
