"""The code graph: our own incremental index of a workspace (Phase 6, ADR-029).

``extract`` turns one source file into an outline with tree-sitter; ``index``
keeps every file's outline in SQLite under app data and resolves the edges
between them; ``services`` answers questions about the resulting graph; and
``runtime`` builds, watches and serves one index per workspace.
"""
