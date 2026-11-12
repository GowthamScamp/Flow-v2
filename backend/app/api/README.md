# backend/app/api

Building blocks for the HTTP API. `schemas.py` holds the strict request and response models the
REST endpoints in `../api_*.py` use. The frontend's TypeScript types are generated from the same
schemas (`npm --prefix frontend run generate:api`), and the gate fails if they drift.
