# frontend/src/ws

The WebSocket that carries a conversation's run.

| File            | What it is                                                                                                               |
| --------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `client.ts`     | `ChatSocket`: the connection, with reconnection                                                                          |
| `events.ts`     | The event types the backend sends: agent state, plan steps, tool calls, usage                                            |
| `contract.json` | One sample of every event, written by the backend's `test_event_contract.py` and read by `contract.test.ts`. Do not edit |

Tests: `npm --prefix frontend test -- src/ws/`

[Up: frontend/src](../README.md) · [Architecture: API and protocol](../../../docs/ARCHITECTURE.md#api-and-protocol)
