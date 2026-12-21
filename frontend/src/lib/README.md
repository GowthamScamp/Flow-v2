# frontend/src/lib

Helpers with no UI of their own.

| File                                      | What it does                                                         |
| ----------------------------------------- | -------------------------------------------------------------------- |
| `shortcuts.ts`                            | The configurable keyboard shortcuts and their parsing                |
| `runStatus.ts`                            | A task's state in words: Needs you, Working, Failed, Stopped…        |
| `sessionTitle.ts`                         | An untitled task's name in the app's words ("Untitled task")         |
| `folderPath.ts`                           | Whether two folder paths are one folder (case matters on Linux only) |
| `webSearch.ts`                            | The web search choice (Off, Ask, Auto) and its menu text per mode    |
| `researchCapability.ts`                   | How research search will behave, for the surfaces that show it       |
| `permissionModes.ts`                      | The ways a coding agent may act                                      |
| `sandboxTier.ts`                          | What a sandbox means for how far a command can reach                 |
| `legal.ts`                                | The licence agreement and version, for Settings, About               |
| `time.ts`                                 | Dates and counts shown to people                                     |
| `toolLine.ts`                             | How a tool call reads in one line                                    |
| `canvas.ts`                               | Opens transcript text as an editable, versioned canvas               |
| `markdownMath.ts`, `streamingMarkdown.ts` | Math in answers, and splitting streamed Markdown safely              |
| `syntaxHighlight.ts`                      | Code highlighting with Shiki, loaded lazily                          |
| `modeMemory.ts`                           | What each mode was showing when the user left it                     |
| `recentWorkspaces.ts`                     | Recently used workspaces                                             |
| `returnFocus.ts`                          | Returns focus after a dialog opened from a shortcut closes           |
| `rollback.ts`                             | What a rollback will do, led by what could be lost                   |
| [`storage/`](storage/README.md)           | Migrating preferences saved under earlier product names              |
