# backend/app/tools/office

Work's Office tools: Word, Excel, PowerPoint and PDF files in the folders the user shared. PDFs
are read; Word, Excel and PowerPoint files are read and written.

| Module        | What it does                                                            |
| ------------- | ----------------------------------------------------------------------- |
| `tools.py`    | `office_read`, `office_write` and `office_edit`                         |
| `places.py`   | Where a tool may read or write: the folders the user granted            |
| `formats.py`  | Which files the tools handle, and the library each one needs            |
| `files.py`    | Reading a file within bounds, and writing one atomically                |
| `previous.py` | The copy of a document kept before it is changed, for 30 days           |
| `readers.py`  | Office and PDF files as the Markdown lines `office_read` pages through  |
| `writers.py`  | Making Office files from `office_write`'s lines, and editing Word files |
| `markdown.py` | The Markdown-style text `office_write` takes, one line at a time        |
| `paging.py`   | Reading long text a page at a time, as `read_file` does                 |

Tests are in [`../../../tests/office/`](../../../tests/office/).

## Tests

From the repository root:

```powershell
backend/.venv/Scripts/python.exe -m pytest backend/tests/office -q
```

[Up: backend/app/tools](../README.md) · [Using Flow: Work](../../../../docs/USING_FLOW.md#work)
