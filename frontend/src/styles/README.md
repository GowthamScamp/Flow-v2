# frontend/src/styles

The stylesheets. Colours, spacing, type, motion and breakpoints come from design tokens, and the
tests here keep every stylesheet to them.

| File             | What it styles                                                      |
| ---------------- | ------------------------------------------------------------------- |
| `tokens.css`     | The design tokens and the two breakpoints (820 px and 1100 px)      |
| `themes.css`     | Maps tokens to the light and dark themes and their accents          |
| `globals.css`    | Primitives shared by more than one surface                          |
| `shell.css`      | The shell: sidebar, top bar, title bar and the artifact panel       |
| `chat.css`       | The conversation: transcript, Markdown, tool cards and the composer |
| `artifacts.css`  | Panels: the code workspace, diffs, research reports and sources     |
| `hub.css`        | All tasks, task rows and the Task Center                            |
| `settings.css`   | Settings                                                            |
| `onboarding.css` | First run and the status screens before the workbench               |

The tests check that every class a component uses has a rule, that tokens exist, that media
queries come last, that motion is reduced when the user asks, that focus and selection stay visible
in a Windows contrast theme, that message text takes its direction from its words, that large
text has the room it needs, and the type scale.

Tests: `npm --prefix frontend test -- src/styles/`

[Up: frontend/src](../README.md) · [Architecture: styling](../../../docs/ARCHITECTURE.md#styling)
