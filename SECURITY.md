# Security

Flow can read files, run commands and use apps on the computer it runs on, but only where its user allows it. A
way around those limits is the most serious kind of fault it can have. Please report one privately first, so that
it can be fixed before it is public.

## Report a problem

1. Open [Report a vulnerability](https://github.com/GowthamScamp/Flow-v2/security/advisories/new) on GitHub (the
   **Security** tab of the repository). Only the maintainer sees what you write there.
2. Say which version you used (Settings → About & license), what you did, what happened and what you expected.
   The shortest steps that show the problem help most.
3. Leave out real keys, passwords and private files. Make-believe ones show the problem just as well.

If that page is not available, open an ordinary issue that says only that you have a security problem to report,
without any detail of it.

Flow is maintained by one person, in their own time. You will get an answer, but no fixed deadline is promised.

## Which versions get fixes

| Version                          | Fixes |
| -------------------------------- | ----- |
| The newest build of 3.0.0-beta.1 | Yes   |
| Earlier builds of 3.0.0-beta.1   | No    |
| 2.x and before                   | No    |

## What counts

- An action that should have asked and did not: a command, a file outside the project or the granted folders, a
  click, a message sent, something deleted, bought or installed.
- Content that makes Flow act for someone else: a web page, a mail, a document or a window with instructions in it
  that Flow follows without asking.
- A key, password or sign-in token that reaches the screen, a log, a file, the model or another service.
- Access to Flow's local server, its data or its window from another program, another user of the computer or a
  website.
- The stop key or **Stop** not stopping an action.

A wrong answer from a model is not a security problem, and neither are commands that **Auto** or **Full auto**
are described as running. Please open an ordinary issue for those.

## More

- [Use Flow safely](docs/USE_FLOW_SAFELY.md): what Flow can reach, what it always asks about, and how to stop it.
- [Threat model](docs/v3/THREAT_MODEL.md): what is protected, from whom, how, and what is still open.
