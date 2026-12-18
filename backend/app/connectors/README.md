# backend/app/connectors

Flow's built-in connectors, each an MCP server that runs inside Flow (no subprocess) on
[`../mcp/inprocess.py`](../mcp/inprocess.py). Outlook and Teams ship in 3.0; Slack and Gmail
are planned for 3.1.

| Module       | What it does                                                                  |
| ------------ | ----------------------------------------------------------------------------- |
| `outlook.py` | Outlook mail and calendar through Microsoft Graph                             |
| `teams.py`   | Microsoft Teams chats and channels through Microsoft Graph                    |
| `oauth.py`   | Signing in to Microsoft (and, for later connectors, Google and Slack)         |
| `api.py`     | Calling a service's web API for a connector, and declaring its tools          |
| `base.py`    | What every connector shares: its errors, its arguments, short plain text      |
| `text.py`    | Mail and chat bodies as plain text, from HTML, with the standard library only |

Outlook and Teams need a Microsoft Entra app (client) id, entered in Settings → Apps &
connectors, until Flow ships its own. Tools that send stay blocked until the user turns on
Sending. Tests are in [`../../tests/connectors/`](../../tests/connectors/).
