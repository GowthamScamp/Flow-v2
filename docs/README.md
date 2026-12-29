# docs

Flow's documents, by reader. The front page is the [root README](../README.md).

**To use Flow**

| Document                                 | What it covers                                                                |
| ---------------------------------------- | ----------------------------------------------------------------------------- |
| [USING_FLOW.md](USING_FLOW.md)           | What Flow can do and where to find it: models, Work, research, Code, settings |
| [USE_FLOW_SAFELY.md](USE_FLOW_SAFELY.md) | What Flow can reach, what it always asks about, and how to stop it            |

**To change or release Flow**

| Document                           | What it covers                                                                         |
| ---------------------------------- | -------------------------------------------------------------------------------------- |
| [DEVELOPMENT.md](DEVELOPMENT.md)   | Running from source, environment variables, the data folder, packaging and updates     |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How Flow is built: processes, the agent loop, each mode, storage, security             |
| [../workflow.md](../workflow.md)   | What happens at run time, step by step                                                 |
| [CODING_AGENT.md](CODING_AGENT.md) | The coding agent: its harness, safety, and what is and is not enforced                 |
| [DECISIONS.md](DECISIONS.md)       | Architecture decision records (ADR-001 onward)                                         |
| [VERIFICATION.md](VERIFICATION.md) | How a release is checked, the results of the last builds, and what is not verified yet |
| [CODE_SIGNING.md](CODE_SIGNING.md) | Which certificate to buy and how to build a signed release                             |
| [../UBUNTU.md](../UBUNTU.md)       | Building the Linux packages                                                            |

**Folders**

| Folder                        | What it holds                                                                           |
| ----------------------------- | --------------------------------------------------------------------------------------- |
| [v3/](v3/README.md)           | The design of 3.0: the plan, the interface, the threat model and the research behind it |
| [evals/](evals/README.md)     | Evaluation reports for the coding agent and Work, and the release checks around them    |
| [history/](history/README.md) | Earlier plans and records (the 2.x overhaul, 2.1.3's verification), kept for reference  |
| [images/](images/README.md)   | The pictures the root README shows                                                      |

The defect log is [AUDIT.md](../AUDIT.md) and the change log [CHANGELOG.md](../CHANGELOG.md), both at the
repository root. The rules for a change are in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Adding to the documents

- A new decision goes at the end of `DECISIONS.md` with the next ADR number; a defect and its fix go in
  `AUDIT.md`, a change people notice in `CHANGELOG.md`.
- Reports in `evals/` and records in `history/` describe the code of their day. They are not rewritten when
  the code changes.
