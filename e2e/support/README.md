# e2e/support

Helpers the specs share.

| File                   | What it does                                                                                          |
| ---------------------- | ----------------------------------------------------------------------------------------------------- |
| `app.ts`               | Opens a page wired as the desktop shell wires the renderer, seeds data, and collects console problems |
| `check-backend-log.ts` | Fails a run whose backend logged an error, even if every test passed                                  |
| `layout.ts`            | Finds controls and text cut off at the side, by the window or by a box inside the app                 |
| `ports.ts`             | The fixed loopback ports for the test servers                                                         |

[Up: e2e](../README.md)
