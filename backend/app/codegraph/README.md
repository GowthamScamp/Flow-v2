# backend/app/codegraph

The code graph (ADR-029): Flow's own incremental index of a workspace, built locally with
tree-sitter (Python, JavaScript, TypeScript, Rust, Go, Java, C and C++). No model and no network
are involved. It feeds the agent's `graph_query` tool and the Graph panel's code map.

| Module                | What it does                                                                            |
| --------------------- | --------------------------------------------------------------------------------------- |
| `extract.py`          | One source file to its outline: symbols, imports, calls and inheritance                 |
| `project.py`          | Project files that change what an import means: `tsconfig` paths and `go.mod`           |
| `index.py`            | The workspace graph: outlines on disk, resolved edges in memory                         |
| `standard_library.py` | Which imported names are Python's own, whatever the app is frozen with                  |
| `services.py`         | Questions about the graph with bounded answers: search, callers, path, impact, insights |
| `runtime.py`          | One graph per workspace, built in the background and kept current by a file watcher     |
| `source.py`           | Source lines for the map's connection details                                           |
| `schemas.py`          | Response models for the code graph REST API                                             |
