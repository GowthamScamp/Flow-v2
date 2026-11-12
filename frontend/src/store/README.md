# frontend/src/store

Zustand stores: the state the components share.

| Store                  | What it holds                                                                      |
| ---------------------- | ---------------------------------------------------------------------------------- |
| `session.ts`           | The open conversation: its timeline, artifacts and run state, fed by the WebSocket |
| `app.ts`               | App-wide state: the bootstrap data, settings, and which panel and report are open  |
| `activity.ts`          | A reply's thinking, searching and reading, as one block                            |
| `researchRun.ts`       | The next research run's mode and format, and the current run's progress            |
| `composer.ts`          | The message box's draft and focus requests                                         |
| `conversationModel.ts` | What the composer needs to know about the conversation's model                     |
| `modelRuntime.ts`      | Where the local model is: running, loading, in memory, or not                      |
| `codeGraphLive.ts`     | The code graph's build progress and recent changes                                 |
| `projects.ts`          | Projects, shared by every mode                                                     |
| `runs.ts`              | Runs still working on the backend                                                  |
| `theme.ts`             | Theme, accent and family                                                           |
| `toasts.ts`            | Client-side notifications                                                          |
