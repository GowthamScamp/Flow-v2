# Frontend

Flow's renderer: React 18 with TypeScript, built by Vite, styled with Tailwind 4 and design
tokens, with state in Zustand stores. The desktop app loads the built files from the backend.

| Path                                      | What it is                                                                                                                                    |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| [`src/`](src/README.md)                   | The application source                                                                                                                        |
| [`scripts/`](scripts/README.md)           | Build checks and the API type generator                                                                                                       |
| `index.html`                              | The page the app mounts into                                                                                                                  |
| `vite.config.ts`                          | Bundling: lazy chunks, the licence module, and stubbing Mermaid's unused ELK layout                                                           |
| `licensePlugin.ts`                        | Makes `LICENSE.txt` importable for Settings, About                                                                                            |
| `vitest.config.ts`                        | Unit tests in jsdom                                                                                                                           |
| `tailwind.config.js`, `postcss.config.js` | Styling; Tailwind 4 runs through its Vite plugin                                                                                              |
| `tsconfig.json`, `tsconfig.node.json`     | TypeScript settings for the app and its tooling                                                                                               |
| `.env.example`                            | Development settings, documented                                                                                                              |
| `public/`                                 | Files copied into the build as they are: `favicon.svg`, written by `desktop/scripts/generate-icons.py`. Anything put there ships with the app |
| `package.json`, `package-lock.json`       | The npm scripts below, and exact versions                                                                                                     |

```powershell
npm --prefix frontend ci                 # install the exact versions
npm --prefix frontend run dev            # Vite dev server
npm --prefix frontend test               # Vitest
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build          # into frontend/dist, with the bundle-size check
npm --prefix frontend run generate:api   # refresh src/api/generated.ts from the backend
```

The dev server needs a backend on port 8000: see
[Run the interface with hot reload](../docs/DEVELOPMENT.md#run-the-interface-with-hot-reload). The desktop app
serves `frontend/dist`, so build before `npm --prefix desktop start` shows a change.

## Rules

- Do not edit `src/api/generated.ts` or `src/api/openapi.generated.json`; generate them.
- The build fails when the entry chunk passes 500 KiB or a lazy chunk 700 KiB. Load large features lazily.
- Colours, spacing, type and z-indexes come from the design tokens in `src/styles/`; tests reject literal ones.
- Text from a model or a web page is rendered through the sanitised Markdown pipeline
  (`MarkdownMessage`), never as HTML. `src/test/security-gate.test.ts` rejects HTML injection, `eval` and
  `new Function`.

[Up: the repository](../README.md) · [Architecture: frontend modules](../docs/ARCHITECTURE.md#frontend-modules)
