# frontend/src/components/graph

The code map in the Graph panel: the workspace's code graph drawn with WebGL (Sigma and
graphology), with details for whatever is selected.

| File                                              | What it does                                                                    |
| ------------------------------------------------- | ------------------------------------------------------------------------------- |
| `CodeGraphMap.tsx`                                | The map itself                                                                  |
| `codeGraphLayout.ts`, `codeGraphLayout.worker.ts` | Layouts as pure functions, run off the UI thread                                |
| `graphStyle.ts`                                   | Colours and sizes from the design tokens                                        |
| `NodeDetails.tsx`                                 | Everything the graph knows about one node, as the accessible view of the map    |
| `EdgeDetails.tsx`                                 | Why two things connect: imports by name, calls, inheritance, and the lines      |
| `CallHierarchy.tsx`                               | Callers or callees as a tree that opens a level at a time                       |
| `CodePreview.tsx`                                 | The selected symbol's source, highlighted                                       |
| `GraphInsights.tsx`                               | The repository at a glance: where to start, its areas, what it leans on, cycles |
| `useReducedMotion.ts`                             | Whether the map should hold still: the system's setting, or Flow's own          |
| `ImpactPanel.tsx`, `impact.ts`                    | What a change reaches: the tests to run and what depends on it                  |

Tests: `npm --prefix frontend test -- src/components/graph/`

[Up: frontend/src/components](../README.md) · [Using Flow: the code map](../../../../docs/USING_FLOW.md#the-code-map)
