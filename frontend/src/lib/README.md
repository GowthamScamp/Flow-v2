# frontend/src/lib

Helpers with no UI of their own.

| File                                      | What it does                                                                                           |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `shortcuts.ts`                            | The configurable keyboard shortcuts and their parsing                                                  |
| `apiErrors.ts`                            | Whether a failure means "not there" (404)                                                              |
| `runStatus.ts`                            | A task's state in words: Needs you, Working, Failed, Stopped…                                          |
| `healthLabel.ts`                          | How the last test of a model or search service went, in words                                          |
| `providerHints.ts`                        | What to do about a model that did not answer its test                                                  |
| `mergeSettings.ts`                        | Keeps an open Settings window and the saved settings in step                                           |
| `sessionTitle.ts`                         | An untitled task's name in the app's words ("Untitled task")                                           |
| `folderPath.ts`                           | Whether two folder paths are one folder (case matters on Linux only)                                   |
| `webSearch.ts`                            | The web search choice (Off, Ask, Auto) and its menu text per mode                                      |
| `researchCapability.ts`                   | How research search will behave, for the surfaces that show it                                         |
| `permissionModes.ts`                      | The ways a coding agent may act                                                                        |
| `sandboxTier.ts`                          | What a sandbox means for how far a command can reach                                                   |
| `legal.ts`                                | The licence (MIT) and version, for Settings, About                                                     |
| `time.ts`                                 | Dates and counts shown to people                                                                       |
| `toolLine.ts`                             | How a tool call reads in one line                                                                      |
| `canvas.ts`                               | Opens transcript text as an editable, versioned canvas                                                 |
| `fileName.ts`                             | A title as the name of a file, in any script                                                           |
| `markdownMath.ts`, `streamingMarkdown.ts` | Math in answers, and splitting streamed Markdown safely                                                |
| `syntaxHighlight.ts`                      | Code highlighting with Shiki, loaded lazily                                                            |
| `modeMemory.ts`                           | What each mode was showing when the user left it                                                       |
| `recentWorkspaces.ts`                     | Recently used workspaces                                                                               |
| `keepsHistory.ts`                         | Whether history is kept, so what is typed may be stored                                                |
| `secretFiles.ts`                          | Whether a path looks like a file of credentials; the same list as the backend's `sandbox/protected.py` |
| `returnFocus.ts`                          | Returns focus after a dialog opened from a shortcut closes                                             |
| `rollback.ts`                             | What a rollback will do, led by what could be lost                                                     |
| [`storage/`](storage/README.md)           | Migrating preferences saved under earlier product names                                                |

Tests: `npm --prefix frontend test -- src/lib/`

[Up: frontend/src](../README.md)
