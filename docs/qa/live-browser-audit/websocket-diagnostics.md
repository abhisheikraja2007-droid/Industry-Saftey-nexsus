# WebSocket Diagnostics

- **Endpoint:** `ws://localhost:8000/ws`
- **Initial State (Phase 1):** `net::ERR_CONNECTION_REFUSED` (`Reconnecting...` in UI).
- **Restored State (Phase 3):** `101 Switching Protocols` (`Live Data` in UI), `ws_clients: 2` reported by `/health`.
