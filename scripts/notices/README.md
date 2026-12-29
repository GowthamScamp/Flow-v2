# scripts/notices

Licence texts for packages that ship without one, copied from each project's own repository.
`../generate-notices.py` reads them by name (its `FROM_UPSTREAM` table) into
`THIRD_PARTY_NOTICES.txt`, along with the runtime components' licences.

| File                                              | For                                                               |
| ------------------------------------------------- | ----------------------------------------------------------------- |
| `uiw.txt`                                         | `@uiw/react-codemirror`, `@uiw/codemirror-extensions-basic-setup` |
| `react-remove-scroll-bar.txt`                     | `react-remove-scroll-bar`                                         |
| `remark-math.txt`                                 | `remark-math`, `rehype-katex`                                     |
| `lazy-val.txt`                                    | `lazy-val`, whose repository has no licence file                  |
| `flatbuffers.txt`, `tokenizers.txt`, `loguru.txt` | The Python packages of those names                                |
| `openssl.txt`, `zlib-ng.txt`                      | Native libraries in the Python runtime                            |
| `elevate.txt`                                     | `elevate.exe`, which electron-builder adds for the updater        |

Keep each text exactly as published.

[Up: scripts](../README.md) · [Packaging](../../docs/DEVELOPMENT.md#packaging-signing-and-updates)
