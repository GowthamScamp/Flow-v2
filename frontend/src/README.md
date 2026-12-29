# frontend/src

The renderer's source. `main.tsx` imports the stylesheets in order and mounts `App.tsx`, which shows
onboarding or the workbench.

| Path                                  | What it holds                                                          |
| ------------------------------------- | ---------------------------------------------------------------------- |
| [`components/`](components/README.md) | Every screen and control                                               |
| [`store/`](store/README.md)           | Zustand stores: the open conversation, app state, research runs, theme |
| [`api/`](api/README.md)               | The REST client and its types                                          |
| [`ws/`](ws/README.md)                 | The WebSocket client and event types                                   |
| [`lib/`](lib/README.md)               | Helpers with no UI: shortcuts, time, highlighting, web search choices  |
| [`hooks/`](hooks/README.md)           | React hooks                                                            |
| [`app/`](app/README.md)               | Providers, routing, the error boundary and chunk-load recovery         |
| [`styles/`](styles/README.md)         | Stylesheets, design tokens, and tests that keep them consistent        |
| [`test/`](test/README.md)             | Test setup and source-wide checks                                      |
| `providers.ts`                        | The two ways to run a model: Ollama on this computer, or OpenRouter    |
| `styles.css`                          | The Tailwind directives and the semantic colour layer                  |
| `vite-env.d.ts`                       | Types of the desktop bridge (`window.flowDesktop`) and of Vite         |

Tests sit beside the code they test (`*.test.ts`, `*.test.tsx`) and run with
`npm --prefix frontend test`.

[Up: frontend](../README.md) · [Architecture: frontend modules](../../docs/ARCHITECTURE.md#frontend-modules)
