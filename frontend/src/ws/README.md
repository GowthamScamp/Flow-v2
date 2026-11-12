# frontend/src/ws

The WebSocket that carries a conversation's run.

| File        | What it is                                                                    |
| ----------- | ----------------------------------------------------------------------------- |
| `client.ts` | `ChatSocket`: the connection, with reconnection                               |
| `events.ts` | The event types the backend sends: agent state, plan steps, tool calls, usage |
