# e2e/support

Helpers the specs share.

| File                   | What it does                                                                                          |
| ---------------------- | ----------------------------------------------------------------------------------------------------- |
| `app.ts`               | Opens a page wired as the desktop shell wires the renderer, seeds data, and collects console problems |
| `check-backend-log.ts` | Fails a run whose backend logged an error, even if every test passed                                  |
| `ports.ts`             | The fixed loopback ports for the test servers                                                         |
