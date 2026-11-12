# Frontend

Flow's renderer: React 18 with TypeScript, built by Vite, styled with Tailwind 4 and design
tokens, with state in Zustand stores. The desktop app loads the built files from the backend.

| Path                                      | What it is                                                                          |
| ----------------------------------------- | ----------------------------------------------------------------------------------- |
| [`src/`](src/README.md)                   | The application source                                                              |
| [`scripts/`](scripts/README.md)           | Build checks and the API type generator                                             |
| `index.html`                              | The page the app mounts into                                                        |
| `vite.config.ts`                          | Bundling: lazy chunks, the licence module, and stubbing Mermaid's unused ELK layout |
| `licensePlugin.ts`                        | Makes `LICENSE.txt` importable for Settings, About                                  |
| `vitest.config.ts`                        | Unit tests in jsdom                                                                 |
| `tailwind.config.js`, `postcss.config.js` | Styling; Tailwind 4 runs through its Vite plugin                                    |
| `tsconfig.json`, `tsconfig.node.json`     | TypeScript settings for the app and its tooling                                     |
| `.env.example`                            | Development settings, documented                                                    |
| `public/`                                 | Files copied into the build as they are (the favicon)                               |

```powershell
npm --prefix frontend install
npm --prefix frontend run dev            # Vite dev server
npm --prefix frontend test               # Vitest
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build          # into frontend/dist, with the bundle-size check
npm --prefix frontend run generate:api   # refresh src/api/generated.ts from the backend
```
