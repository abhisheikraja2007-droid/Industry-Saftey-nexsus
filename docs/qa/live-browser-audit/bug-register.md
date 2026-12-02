# Bug Register

1. **BUG-01 (Critical — Resolved):** Backend server (`uvicorn` on port `8000`) was not running, causing `net::ERR_CONNECTION_REFUSED` on `ws://localhost:8000/ws` and `/api/*`. Resolved by starting FastAPI backend in `.venv` with `DATABASE_URL=sqlite+aiosqlite:///./safety_dev.db`.
2. **BUG-02 (High — Resolved):** Docker Desktop / Postgres / Mosquitto were not running on Windows, causing `POST /api/sensor-data` to hang/timeout on Postgres connection. Resolved by using SQLite (`aiosqlite`) for local development and feeding per-sensor payloads from `data.synthetic.generator` via HTTP `POST /api/sensor-data`.
3. **BUG-03 (Low — Open):** `backend/tests/test_phase2_phase3.py` fails collection due to missing `onnx` package in `.venv`.
4. **BUG-04 (Low — Open):** `/history` route logged 2 console errors during navigation; `/favicon.ico` returns 404.
