# backend/app/api

| Module       | What it holds                                                                 |
| ------------ | ----------------------------------------------------------------------------- |
| `schemas.py` | The strict request and response models of the REST endpoints in `../api_*.py` |

The frontend's TypeScript types are generated from the same schemas. After a change here, run
`npm --prefix frontend run generate:api` and commit the result: the gate fails if they differ.

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_api_v1.py -q
```

[Up: backend/app](../README.md) · [Architecture: API and protocol](../../../docs/ARCHITECTURE.md#api-and-protocol)
