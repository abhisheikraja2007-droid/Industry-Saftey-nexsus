# Security Audit

- **Authentication & RBAC:** `backend/utils/auth.py` (`get_current_user`, `require_role`) protects `PATCH /api/alerts/{alert_id}/acknowledge`, `PATCH /api/alerts/{alert_id}/false-positive`, and `DELETE /api/alerts/{alert_id}`.
- **Secrets:** `.env.example` contains no real secrets; `OPENAI_API_KEY` and `JWT_SECRET` are loaded from environment variables.
- **SQL Injection:** Parameterized SQLAlchemy queries and Alembic migrations used throughout.
- **LLM Safety:** Structured `IncidentReport` Pydantic v2 validation prevents arbitrary HTML/script injection; LLM outputs never trigger physical control actions.
