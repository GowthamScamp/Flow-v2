# backend/app/operations

Background work that survives a reload and can be cancelled, such as pulling an Ollama model.
`manager.py` coordinates it within the process; `models.py` holds its public models, which the
REST API and the frontend's task list use.
