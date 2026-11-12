# backend/app/realtime

Contracts for the WebSocket transport. `schemas.py` validates every client-to-server message
strictly before `../ws.py` acts on it; the server-to-client envelopes are in `../protocol.py`.
